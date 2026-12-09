"""
CrystalWebSocket — conexão com o Discord Gateway (v10) do Crystal Gateway.

Faz o que o discord.py fazia no `DiscordWebSocket`, com estas diferenças:
  · Heartbeat é uma TAREFA assíncrona (o discord.py usa 1 thread por shard).
    Sem ACK do heartbeat anterior = conexão zumbi -> fecha e retoma (RESUME).
  · IDENTIFY com os intents enxutos (só categorias de evento realmente usadas).
  · Eventos do gateway que ninguém escuta são descartados ANTES do parse.
  · Métricas (eventos recebidos/processados/descartados, resumes, zumbis).
  · Compressão zlib-stream/zstd (mesmo contexto do discord.py), RESUME e reconexão
    sinalizados com as mesmas exceções que o `Shard` do discord.py já trata
    (ReconnectWebSocket / ConnectionClosed), então a camada de shards continua igual.
Se algo inesperado (bug nosso) acontecer ao conectar, cai para o gateway padrão do
discord.py e registra o fallback — o bot nunca fica offline por causa daqui.
"""
import asyncio
import random
import sys
import time

import aiohttp
import yarl
from discord import utils
from discord.errors import ConnectionClosed, GatewayNotFound, HTTPException
from discord.gateway import DiscordWebSocket, ReconnectWebSocket
from discord.http import INTERNAL_API_VERSION

_PASSA = (OSError, aiohttp.ClientError, asyncio.TimeoutError, asyncio.CancelledError,
          ReconnectWebSocket, ConnectionClosed, HTTPException, GatewayNotFound)


class AsyncKeepAlive:
    """Heartbeat assíncrono, com a mesma interface que o resto do discord.py usa."""

    def __init__(self, ws: "CrystalWebSocket", interval: float):
        self.ws = ws
        self.interval = interval
        self.latency = float("inf")
        self._ack = True
        self._enviado = time.perf_counter()
        self._task: asyncio.Task | None = None

    def start(self):
        self._task = self.ws.loop.create_task(self._run(), name=f"crystal-heartbeat:{self.ws.shard_id}")

    def stop(self):
        t, self._task = self._task, None
        if t is not None and not t.done() and t is not asyncio.current_task():
            t.cancel()

    def get_payload(self):
        return {"op": DiscordWebSocket.HEARTBEAT, "d": self.ws.sequence}

    def beat(self):
        self._enviado = time.perf_counter()
        return self.get_payload()

    def tick(self):
        pass

    def ack(self):
        self._ack = True
        self.latency = time.perf_counter() - self._enviado

    async def _run(self):
        try:
            await asyncio.sleep(self.interval * random.random())      # jitter do 1º heartbeat (docs)
            while True:
                if not self._ack and not self.ws._armado:
                    self._ack = True          # ainda no handshake (before_identify pode demorar): sem polling, sem ACK lido
                if not self._ack:
                    # sem ACK do heartbeat anterior: conexão zumbi -> fecha (não-1000) e retoma
                    self.ws._crystal.metrics.ws_zumbis += 1
                    self._task = None
                    await self.ws.close(4000)
                    return
                self._ack = False
                self._enviado = time.perf_counter()
                try:
                    await self.ws.send_heartbeat(self.get_payload())
                except Exception:
                    return
                self.ws._crystal.metrics.heartbeats += 1
                await asyncio.sleep(self.interval)
        except asyncio.CancelledError:
            pass


class CrystalWebSocket(DiscordWebSocket):
    _crystal = None            # CrystalGateway (definido pela ponte)

    # ------------------------------------------------------------------ conexão
    @classmethod
    async def from_client(cls, client, *, initial=False, gateway=None, shard_id=None, session=None,
                          sequence=None, resume=False, encoding="json", compress=True):
        gw = cls._crystal
        kwargs = dict(initial=initial, gateway=gateway, shard_id=shard_id, session=session,
                      sequence=sequence, resume=resume, encoding=encoding, compress=compress)
        if gw is None or not gw.ativo:
            return await DiscordWebSocket.from_client(client, **kwargs)
        try:
            return await cls._conectar(client, gw, **kwargs)
        except _PASSA:
            raise
        except Exception as e:                     # bug nosso: não derruba o bot
            gw.desativar(f"erro inesperado no CrystalWebSocket: {type(e).__name__}: {e}")
            gw.metrics.fallbacks += 1
            return await DiscordWebSocket.from_client(client, **kwargs)

    @classmethod
    async def _conectar(cls, client, gw, *, initial, gateway, shard_id, session, sequence, resume,
                        encoding, compress):
        gateway = gateway or cls.DEFAULT_GATEWAY
        query = {"v": INTERNAL_API_VERSION, "encoding": encoding}
        if compress:
            query["compress"] = utils._ActiveDecompressionContext.COMPRESSION_TYPE
        socket = await client.http.ws_connect(str(gateway.with_query(**query)))
        ws = cls(socket, loop=client.loop)

        ws.token = client.http.token
        ws._connection = client._connection
        ws._discord_parsers = client._connection.parsers
        ws._dispatch = client.dispatch
        ws.gateway = gateway
        ws.call_hooks = client._connection.call_hooks
        ws._initial_identify = initial
        ws.shard_id = shard_id
        ws._rate_limiter.shard_id = shard_id
        ws.shard_count = client._connection.shard_count
        ws.session_id = session
        ws.sequence = sequence
        ws._max_heartbeat_timeout = client._connection.heartbeat_timeout
        ws._descartar = gw.descartar
        ws._armado = False             # detecção de zumbi só vale depois do IDENTIFY/RESUME enviado
        if client._enable_debug_events:
            ws.send = ws.debug_send
            ws.log_receive = ws.debug_log_receive
        client._connection._update_references(ws)

        gw.metrics.ws_conexoes += 1
        await ws.poll_event()                      # HELLO
        if not resume:
            await ws.identify()
        else:
            await ws.resume()
        ws._armado = True
        if ws._keep_alive:
            ws._keep_alive._ack = True
        return ws

    # ----------------------------------------------------------------- identify
    async def identify(self) -> None:
        gw = self._crystal
        payload = {
            "op": self.IDENTIFY,
            "d": {
                "token": self.token,
                "properties": {"os": sys.platform, "browser": "crystal-gateway", "device": "crystal-gateway"},
                "compress": True,
                "large_threshold": gw.large_threshold,
            },
        }
        if self.shard_id is not None and self.shard_count is not None:
            payload["d"]["shard"] = [self.shard_id, self.shard_count]
        st = self._connection
        if st._activity is not None or st._status is not None:
            payload["d"]["presence"] = {"status": st._status, "game": st._activity, "since": 0, "afk": False}
        intents = gw.intents_gateway if gw.intents_gateway is not None else st._intents
        if intents is not None:
            payload["d"]["intents"] = intents.value
        await self.call_hooks("before_identify", self.shard_id, initial=self._initial_identify)
        await self.send_as_json(payload)

    # ------------------------------------------------------------- recebimento
    async def received_message(self, msg, /) -> None:
        gw = self._crystal
        if type(msg) is bytes:
            msg = self._decompressor.decompress(msg)
            if msg is None:
                return
        self.log_receive(msg)
        msg = utils._from_json(msg)

        event = msg.get("t")
        if event:
            self._dispatch("socket_event_type", event)
        op = msg.get("op")
        data = msg.get("d")
        seq = msg.get("s")
        if seq is not None:
            self.sequence = seq                   # sempre atualiza, mesmo se o evento for descartado

        if op != self.DISPATCH:
            if op == self.RECONNECT:
                await self.close()
                raise ReconnectWebSocket(self.shard_id)
            if op == self.HEARTBEAT_ACK:
                if self._keep_alive:
                    self._keep_alive.ack()
                return
            if op == self.HEARTBEAT:
                if self._keep_alive:
                    await self.send_as_json(self._keep_alive.beat())
                return
            if op == self.HELLO:
                self._keep_alive = AsyncKeepAlive(self, data["heartbeat_interval"] / 1000.0)
                self._keep_alive.start()
                return
            if op == self.INVALIDATE_SESSION:
                if data is True:
                    await self.close()
                    raise ReconnectWebSocket(self.shard_id)
                self.sequence = None
                self.session_id = None
                self.gateway = self.DEFAULT_GATEWAY
                await self.close(code=1000)
                raise ReconnectWebSocket(self.shard_id, resume=False)
            return

        gw.metrics.ev_recebidos += 1
        if event == "READY":
            self.sequence = msg["s"]
            self.session_id = data["session_id"]
            self.gateway = yarl.URL(data["resume_gateway_url"])
        elif event == "RESUMED":
            data["__shard_id__"] = self.shard_id
            gw.metrics.ws_resumes += 1
        elif event in self._descartar:
            gw.metrics.ev_descartados += 1
            return

        func = self._discord_parsers.get(event)
        if func is not None:
            gw.metrics.ev_processados += 1
            func(data)

        removidos = []
        for i, entry in enumerate(self._dispatch_listeners):
            if entry.event != event:
                continue
            fut = entry.future
            if fut.cancelled():
                removidos.append(i)
                continue
            try:
                ok = entry.predicate(data)
            except Exception as exc:
                fut.set_exception(exc)
                removidos.append(i)
            else:
                if ok:
                    fut.set_result(data if entry.result is None else entry.result(data))
                    removidos.append(i)
        for i in reversed(removidos):
            del self._dispatch_listeners[i]
