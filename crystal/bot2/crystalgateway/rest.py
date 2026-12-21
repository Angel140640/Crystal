"""
CrystalREST — cliente REST assíncrono do Crystal Gateway (só a API oficial do Discord).

· Requisições SOB DEMANDA: GET de user/member/channel/guild/message.
· Respeita rate limits: buckets por rota (X-RateLimit-*), limite global e 429/Retry-After.
  Nunca tenta contornar nada: se o Discord manda esperar, espera.
· Cache TTL + cache negativo (404) + deduplicação de requisições iguais em voo.
· Reaproveita a conexão (uma ClientSession) e limita a concorrência.
· O token só vai no header Authorization; nunca em log, exceção ou repr.
"""
import asyncio
import re
import time

import aiohttp

from .cache import TTLCache

API = "https://discord.com/api/v10"
_MAJOR = {"channels", "guilds", "webhooks"}
_ID = re.compile(r"/\d{15,22}")
_NAO_ENCONTRADO = object()


class RESTError(Exception):
    """Erro HTTP do Discord (status + mensagem; sem dados sensíveis)."""

    def __init__(self, status: int, mensagem: str = "", codigo: int = 0, erros=None):
        super().__init__(f"{status}: {mensagem}")
        self.status, self.mensagem, self.codigo, self.erros = status, mensagem, codigo, erros


def chave_rota(metodo: str, caminho: str) -> str:
    """Normaliza o caminho: mantém o ID "major" (canal/guild/webhook), troca os demais por :id."""
    partes = caminho.split("/")
    saida, anterior = [], ""
    for p in partes:
        if re.fullmatch(r"\d{15,22}", p) and anterior not in _MAJOR:
            saida.append(":id")
        else:
            saida.append(p)
        anterior = p
    return f"{metodo.upper()} {'/'.join(saida)}"


class _Bucket:
    __slots__ = ("restante", "reseta_em")

    def __init__(self):
        self.restante = 1
        self.reseta_em = 0.0


class CrystalREST:
    def __init__(self, token_getter, *, base_url: str = API, session_getter=None, metrics=None,
                 max_concorrencia: int = 8, timeout: float = 15.0, tentativas: int = 3):
        self._token_getter = token_getter
        self.base_url = base_url.rstrip("/")
        self._session_getter = session_getter
        self._session: aiohttp.ClientSession | None = None
        self.metrics = metrics
        self._sem = asyncio.Semaphore(max_concorrencia)
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._tentativas = tentativas
        self._buckets: dict[str, _Bucket] = {}
        self._global_ate = 0.0
        self._voo: dict = {}
        self.users = TTLCache("rest_users", max_entries=400, default_ttl=300)
        self.members = TTLCache("rest_members", max_entries=400, default_ttl=10)
        self.channels = TTLCache("rest_channels", max_entries=200, default_ttl=120)
        self.guilds = TTLCache("rest_guilds", max_entries=50, default_ttl=120)
        self.messages = TTLCache("rest_messages", max_entries=200, default_ttl=30)
        self.caches = (self.users, self.members, self.channels, self.guilds, self.messages)

    def __repr__(self):  # nunca expõe o token
        return f"<CrystalREST base={self.base_url} buckets={len(self._buckets)}>"

    # ------------------------------------------------------------------ sessão
    def _sessao(self) -> aiohttp.ClientSession:
        if self._session_getter is not None:
            s = self._session_getter()
            if s is not None and not s.closed:
                return s
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(limit=10, limit_per_host=10, ttl_dns_cache=300, keepalive_timeout=30)
            )
        return self._session

    async def close(self):
        if self._session is not None and not self._session.closed:
            await self._session.close()

    # ---------------------------------------------------------------- rate limit
    async def _esperar(self, rota: str):
        agora = time.monotonic()
        if self._global_ate > agora:
            await asyncio.sleep(self._global_ate - agora)
        b = self._buckets.get(rota)
        if b is not None and b.restante <= 0:
            agora = time.monotonic()
            if b.reseta_em > agora:
                await asyncio.sleep(b.reseta_em - agora)
            b.restante = 1

    def _atualizar_bucket(self, rota: str, headers):
        try:
            restante = headers.get("X-RateLimit-Remaining")
            apos = headers.get("X-RateLimit-Reset-After")
            if restante is None or apos is None:
                return
            b = self._buckets.setdefault(rota, _Bucket())
            b.restante = int(restante)
            b.reseta_em = time.monotonic() + float(apos)
        except (TypeError, ValueError):
            pass

    # ------------------------------------------------------------------ request
    async def request(self, metodo: str, caminho: str, *, params=None, json=None, form=None, reason: str | None = None):
        """Faz a requisição respeitando rate limit. Devolve o JSON (ou None em 204)."""
        rota = chave_rota(metodo, caminho)
        token = self._token_getter()
        if not token:
            raise RESTError(0, "token indisponível")
        headers = {
            "Authorization": f"Bot {token}",
            "User-Agent": "DiscordBot (https://crystalbot.xyz, crystalgateway 1.0)",
        }
        if reason:
            from urllib.parse import quote
            headers["X-Audit-Log-Reason"] = quote(reason, safe="/ ")
        ultimo = None
        for tentativa in range(self._tentativas):
            async with self._sem:
                await self._esperar(rota)
                if self.metrics:
                    self.metrics.http_crystal += 1
                try:
                    async with self._sessao().request(
                        metodo, self.base_url + caminho, params=params, json=json,
                        data=form() if form else None, headers=headers, timeout=self._timeout,
                    ) as r:
                        self._atualizar_bucket(rota, r.headers)
                        if r.status == 429:
                            try:
                                corpo = await r.json()
                            except Exception:
                                corpo = {}
                            espera = float(corpo.get("retry_after", r.headers.get("Retry-After", 1)) or 1)
                            if self.metrics:
                                self.metrics.http_429 += 1
                            if corpo.get("global") or r.headers.get("X-RateLimit-Global"):
                                self._global_ate = time.monotonic() + espera
                            else:
                                b = self._buckets.setdefault(rota, _Bucket())
                                b.restante, b.reseta_em = 0, time.monotonic() + espera
                            ultimo = RESTError(429, "rate limited")
                            continue          # solta o semáforo e tenta de novo depois de esperar
                        if r.status >= 500:
                            ultimo = RESTError(r.status, "erro do servidor")
                            await asyncio.sleep(min(2 ** tentativa, 5))
                            continue
                        if r.status == 204:
                            return None
                        if r.status >= 400:
                            try:
                                corpo = await r.json()
                            except Exception:
                                corpo = {}
                            raise RESTError(r.status, str(corpo.get("message", "")), int(corpo.get("code", 0) or 0),
                                            corpo.get("errors") if isinstance(corpo.get("errors"), dict) else None)
                        return await r.json()
                except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                    ultimo = RESTError(0, type(e).__name__)
                    await asyncio.sleep(min(2 ** tentativa, 5))
        raise ultimo or RESTError(0, "falhou")

    # --------------------------------------------------------- GET com cache
    async def _get_cache(self, cache: TTLCache, chave, caminho: str, *, neg_ttl: float = 30.0):
        """GET com cache, cache negativo (404 -> None) e deduplicação de requisições em voo."""
        achado = cache.get(chave, _NAO_ENCONTRADO)
        if achado is not _NAO_ENCONTRADO:
            if self.metrics:
                self.metrics.http_cache_hits += 1
            return achado
        fut = self._voo.get((cache.nome, chave))
        if fut is not None:
            if self.metrics:
                self.metrics.http_cache_hits += 1
            return await asyncio.shield(fut)
        fut = asyncio.get_running_loop().create_future()
        self._voo[(cache.nome, chave)] = fut
        try:
            try:
                dados = await self.request("GET", caminho)
                cache.set(chave, dados)
            except RESTError as e:
                if e.status == 404:
                    dados = None
                    cache.set(chave, None, ttl=neg_ttl)
                else:
                    raise
            fut.set_result(dados)
            return dados
        except BaseException as e:
            if not fut.done():
                fut.set_exception(e)
                fut.exception()          # marca como "lida" (evita aviso se ninguém mais esperava)
            raise
        finally:
            self._voo.pop((cache.nome, chave), None)

    async def get_user(self, user_id: int):
        return await self._get_cache(self.users, int(user_id), f"/users/{int(user_id)}")

    async def get_member(self, guild_id: int, user_id: int):
        return await self._get_cache(self.members, (int(guild_id), int(user_id)),
                                     f"/guilds/{int(guild_id)}/members/{int(user_id)}")

    async def get_channel(self, channel_id: int):
        return await self._get_cache(self.channels, int(channel_id), f"/channels/{int(channel_id)}")

    async def get_guild(self, guild_id: int):
        return await self._get_cache(self.guilds, int(guild_id), f"/guilds/{int(guild_id)}")

    async def get_message(self, channel_id: int, message_id: int):
        return await self._get_cache(self.messages, (int(channel_id), int(message_id)),
                                     f"/channels/{int(channel_id)}/messages/{int(message_id)}")

    def purge(self) -> int:
        return sum(c.purge() for c in self.caches)
