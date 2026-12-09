"""Cliente Crystal: shards + REST + cache seletivo + despachante de eventos (sem discord.py)."""
from __future__ import annotations

import asyncio
import inspect
from collections import defaultdict

import aiohttp

from ..cache import TTLCache
from ..metrics import Metrics
from ..rest import CrystalREST
from .eventos import DESCARTAVEIS
from .gateway import GATEWAY_URL, GatewayFatal, Shard

# Bits de intents oficiais (https://discord.com/developers/docs/events/gateway#gateway-intents)
INTENTS = dict(guilds=1 << 0, members=1 << 1, moderation=1 << 2, expressions=1 << 3,
               integrations=1 << 4, webhooks=1 << 5, invites=1 << 6, voice_states=1 << 7,
               presences=1 << 8, guild_messages=1 << 9, guild_reactions=1 << 10,
               guild_typing=1 << 11, dm_messages=1 << 12, dm_reactions=1 << 13,
               dm_typing=1 << 14, message_content=1 << 15, scheduled_events=1 << 16,
               automod_config=1 << 20, automod_exec=1 << 21, guild_polls=1 << 24, dm_polls=1 << 25)


def intents_de(*nomes: str) -> int:
    v = 0
    for n in nomes:
        v |= INTENTS[n]
    return v


class Dispatcher:
    """Handlers async por nome de evento (``MESSAGE_CREATE``...). Erros de um handler não derrubam os outros."""

    def __init__(self, log=print):
        self._h: dict[str, list] = defaultdict(list)
        self.log = log

    def on(self, evento: str):
        def deco(fn):
            self._h[evento.upper()].append(fn)
            return fn
        return deco

    def add(self, evento: str, fn):
        self._h[evento.upper()].append(fn)

    def remover(self, evento: str, fn):
        try: self._h[evento.upper()].remove(fn)
        except ValueError: pass

    def eventos(self) -> set[str]:
        return {e for e, l in self._h.items() if l}

    async def emitir(self, evento: str, *args):
        for fn in list(self._h.get(evento, ())):
            try:
                r = fn(*args)
                if inspect.isawaitable(r):
                    await r
            except Exception as e:  # noqa: BLE001
                self.log(f"[evento {evento}] {fn.__name__}: {type(e).__name__}: {e}")


class CrystalClient:
    # eventos que o cache interno precisa mesmo sem handler do usuário
    _INTERNOS = {"READY", "RESUMED", "GUILD_CREATE", "GUILD_DELETE", "GUILD_UPDATE"}

    def __init__(self, token: str, intents: int, *, shard_ids=(0,), shard_count=1,
                 gateway_url=GATEWAY_URL, rest_base="https://discord.com/api/v10", log=print):
        self._token = token
        self.intents = intents
        self.shard_ids, self.shard_count = list(shard_ids), shard_count
        self.gateway_url, self.log = gateway_url, log
        self.metrics = Metrics()
        self.dispatcher = Dispatcher(log)
        self._session: aiohttp.ClientSession | None = None
        self.rest = CrystalREST(lambda: self._token, base_url=rest_base,
                                session_getter=self._sessao, metrics=self.metrics)
        # cache seletivo: só o necessário. Mensagens/membros NÃO ficam guardados.
        self.guilds = TTLCache("guilds", max_entries=5000, default_ttl=float("inf"))  # vem do gateway: não expira
        self.user: dict | None = None
        self.presence: dict | None = None
        self.on_tudo = None            # callback(nome, d, shard_id): usado pelo Bot compatível
        self.eventos_usados = None     # callable -> set[str] (filtro de eventos pelo Bot)
        self.shards: dict[int, Shard] = {}
        self._tarefas: list[asyncio.Task] = []
        self._lock_identify = asyncio.Lock()

    def __repr__(self):
        return f"<CrystalClient shards={self.shard_ids}/{self.shard_count}>"

    def _sessao(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=30, ttl_dns_cache=300))
        return self._session

    def on(self, evento: str):
        return self.dispatcher.on(evento)

    def _ignorados(self) -> set[str]:
        usados = self.dispatcher.eventos() | self._INTERNOS
        # tudo que o Discord pode enviar e ninguém escuta é descartado sem despacho
        return {e for e in DESCARTAVEIS if e not in usados}

    async def _despachar(self, shard_id: int, nome: str, d):
        if self.on_tudo is not None:           # o Bot mantém o próprio cache: sem duplicar aqui
            if nome == "READY": self.user = d["user"]
            await self.on_tudo(nome, d, shard_id)
            return
        if nome == "READY":
            self.user = d["user"]
            for g in d.get("guilds", ()):
                self.guilds.set(int(g["id"]), {"id": g["id"], "unavailable": True})
        elif nome == "GUILD_CREATE":
            self.guilds.set(int(d["id"]), self._enxuto(d))      # só o essencial; sem members/presences
        elif nome == "GUILD_UPDATE":
            self.guilds.set(int(d["id"]), {**(self.guilds.get(int(d["id"])) or {}), **self._enxuto(d)})
        elif nome == "GUILD_DELETE":
            self.guilds.pop(int(d["id"]))
        await self.dispatcher.emitir(nome, d, shard_id)

    @staticmethod
    def _enxuto(g: dict) -> dict:
        """Zero Unnecessary Data: guarda só ids/nome/dono/contagem e canais (sem membros, presenças, emojis...)."""
        return {"id": g["id"], "name": g.get("name"), "owner_id": g.get("owner_id"),
                "icon": g.get("icon"), "member_count": g.get("member_count"),
                "channels": [{"id": c["id"], "type": c.get("type"), "name": c.get("name"),
                              "parent_id": c.get("parent_id")} for c in g.get("channels", ())],
                "roles": [{"id": r["id"], "name": r.get("name"), "permissions": r.get("permissions"),
                           "position": r.get("position")} for r in g.get("roles", ())]}

    async def start(self):
        """Roda até erro fatal ou ``close()``."""
        ign = self._ignorados()
        perm = None
        if self.eventos_usados is not None:
            perm = set(self.eventos_usados()) | self._INTERNOS | set(self.dispatcher.eventos())
        for sid in self.shard_ids:
            sh = Shard(sid, self.shard_count, lambda: self._token, self.intents,
                       on_dispatch=self._despachar, session_getter=self._sessao, url=self.gateway_url,
                       metrics=self.metrics, eventos_ignorados=ign, eventos_permitidos=perm, presence=self.presence, identify_lock=self._lock_identify,
                       log=self.log)
            self.shards[sid] = sh
            self._tarefas.append(asyncio.create_task(sh.executar(), name=f"shard-{sid}"))
        try:
            await asyncio.gather(*self._tarefas)
        except GatewayFatal:
            await self.close()
            raise

    async def close(self):
        for sh in self.shards.values():
            await sh.parar()
        for t in self._tarefas:
            t.cancel()
        await asyncio.gather(*self._tarefas, return_exceptions=True)
        await self.rest.close()
        if self._session and not self._session.closed:
            await self._session.close()

    @property
    def latencia(self) -> float:
        v = [s.latencia for s in self.shards.values() if s.latencia == s.latencia]
        return sum(v) / len(v) if v else float("nan")
