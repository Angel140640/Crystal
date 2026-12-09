"""
Ponte Crystal Gateway <-> discord.py.

O discord.py continua cuidando de modelos (Guild/Member/Message...), comandos e UI —
é isso que mantém as ~50 cogs funcionando sem reescrever. O que passa a ser do Crystal Gateway:
  · a conexão com o gateway (CrystalWebSocket: heartbeat, identify, resume, reconexão, filtro de eventos);
  · os intents enviados no IDENTIFY (só o que o projeto usa);
  · o REST sob demanda (fetch_user / fetch_member passam por CrystalREST: rate limit, TTL e dedupe);
  · as métricas.

Liga com `instalar(bot)` (depois de carregar as cogs, antes de `bot.start`).
Desliga com CRYSTAL_GATEWAY=0 no .env ou chamando `desativar()`.
"""
import asyncio
import copy
import os

import discord
import discord.client
import discord.shard
from discord.gateway import DiscordWebSocket

from . import intents_calc as _intents
from ..metrics import Metrics
from ..rest import CrystalREST
from .ws import CrystalWebSocket


def _log(msg: str):
    print(f"[CrystalGateway] {msg}")


class _Resp404:
    status = 404
    reason = "Not Found"


class CrystalGateway:
    def __init__(self, bot, *, pastas=("cogs", "desenvolvimento", "utils"), instance: str | None = None,
                 rest_base: str | None = None):
        self.bot = bot
        self.pastas = pastas
        self.instance = instance or os.getenv("INSTANCE_ID", "default")
        self.metrics = Metrics()
        kw = {"base_url": rest_base} if rest_base else {}
        self.rest = CrystalREST(lambda: getattr(bot.http, "token", None),
                                session_getter=lambda: getattr(bot, "session", None),
                                metrics=self.metrics, **kw)
        self.ativo = False
        self.large_threshold = int(os.getenv("CRYSTAL_LARGE_THRESHOLD", "250"))
        self.intents_gateway: discord.Intents | None = None
        self.desligadas: list[str] = []
        self.descartar: frozenset = frozenset()
        self.ultimo: dict = {}
        self._orig: dict = {}
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ ligar
    def instalar(self):
        if os.getenv("CRYSTAL_GATEWAY", "1").strip().lower() in ("0", "false", "off", "no"):
            _log("desligado por CRYSTAL_GATEWAY=0 — usando o gateway padrão do discord.py.")
            self.bot.crystal = self
            return self
        bot = self.bot
        novas, self.desligadas, descartar = _intents.calcular(bot, bot._connection._intents, self.pastas)
        self.intents_gateway = novas
        self.descartar = frozenset(descartar)

        CrystalWebSocket._crystal = self
        self._orig["shard_ws"] = discord.shard.DiscordWebSocket
        self._orig["client_ws"] = discord.client.DiscordWebSocket
        discord.shard.DiscordWebSocket = CrystalWebSocket
        discord.client.DiscordWebSocket = CrystalWebSocket
        self._patch_fetch()
        self._contar_http()
        self.ativo = True
        bot.crystal = self
        try:
            self._task = asyncio.get_running_loop().create_task(self._manutencao(), name="crystal-gateway-manutencao")
        except RuntimeError:
            self._task = None
        _log(f"ativo | intents desligados: {', '.join(self.desligadas) or 'nenhum'} | "
             f"eventos descartáveis: {len(self.descartar)} | large_threshold={self.large_threshold}")
        return self

    def desativar(self, motivo: str = ""):
        """Volta ao gateway padrão do discord.py (as conexões novas já saem pelo caminho original)."""
        if not self.ativo:
            return
        self.ativo = False
        if self._orig.get("shard_ws"):
            discord.shard.DiscordWebSocket = self._orig["shard_ws"]
            discord.client.DiscordWebSocket = self._orig["client_ws"]
        _log(f"DESATIVADO{': ' + motivo if motivo else ''} — usando o gateway padrão do discord.py.")

    async def fechar(self):
        if self._task:
            self._task.cancel()
        await self.rest.close()

    # --------------------------------------------------------------- fetch_*
    def _patch_fetch(self):
        gw = self
        orig_user = discord.Client.fetch_user
        orig_member = discord.Guild.fetch_member

        async def fetch_user(client, user_id, /):
            if not gw.ativo:
                return await orig_user(client, user_id)
            try:
                dados = await gw.rest.get_user(user_id)
            except Exception:
                return await orig_user(client, user_id)
            if dados is None:
                raise discord.NotFound(_Resp404(), "Unknown User")
            return discord.User(state=client._connection, data=copy.deepcopy(dados))

        async def fetch_member(guild, member_id, /):
            if not gw.ativo:
                return await orig_member(guild, member_id)
            try:
                dados = await gw.rest.get_member(guild.id, member_id)
            except Exception:
                return await orig_member(guild, member_id)
            if dados is None:
                raise discord.NotFound(_Resp404(), "Unknown Member")
            return discord.Member(data=copy.deepcopy(dados), state=guild._state, guild=guild)

        fetch_user.__doc__, fetch_member.__doc__ = orig_user.__doc__, orig_member.__doc__
        discord.Client.fetch_user = fetch_user
        discord.Guild.fetch_member = fetch_member
        self._orig["fetch_user"], self._orig["fetch_member"] = orig_user, orig_member

    def _contar_http(self):
        http = self.bot.http
        orig = http.request
        m = self.metrics

        async def contado(*args, **kwargs):
            m.http_discordpy += 1
            return await orig(*args, **kwargs)

        http.request = contado

    # ------------------------------------------------------------ manutenção
    async def _manutencao(self):
        while True:
            await asyncio.sleep(60)
            try:
                self.rest.purge()
                self.ultimo = self.snapshot()
            except Exception as e:
                _log(f"manutenção: {type(e).__name__}: {e}")

    def snapshot(self) -> dict:
        s = self.metrics.snapshot(self.bot, self.rest.caches)
        s["gateway"] = {
            "ativo": self.ativo,
            "intents_desligados": self.desligadas,
            "eventos_descartaveis": sorted(self.descartar),
        }
        return s


def instalar(bot, **kwargs) -> CrystalGateway:
    return CrystalGateway(bot, **kwargs).instalar()
