"""Gateway WebSocket próprio da Crystal (sem discord.py).

Um objeto ``Shard`` mantém UMA conexão: HELLO -> IDENTIFY/RESUME -> heartbeat
assíncrono -> eventos. Reconecta sozinho (RESUME quando possível), detecta
conexão zumbi (sem ACK) e descarta eventos não usados ANTES de decodificar o
JSON de ``d`` já foi feito pelo zlib; o filtro evita apenas o despacho.
Documentação oficial: https://discord.com/developers/docs/events/gateway
"""
from __future__ import annotations

import asyncio
import json
import random
import sys
import time
import zlib

import aiohttp

GATEWAY_URL = "wss://gateway.discord.gg"
_SUFIXO_ZLIB = b"\x00\x00\xff\xff"

OP_DISPATCH, OP_HEARTBEAT, OP_IDENTIFY, OP_PRESENCE = 0, 1, 2, 3
OP_RESUME, OP_RECONNECT, OP_INVALID, OP_HELLO, OP_ACK = 6, 7, 9, 10, 11

# códigos de fechamento que NÃO adianta tentar de novo
FATAL = {4004, 4010, 4011, 4012, 4013, 4014}


class GatewayFatal(Exception):
    """Fechamento irrecuperável (token inválido, intent não autorizada...)."""


class Shard:
    def __init__(self, shard_id: int, shard_count: int, token_getter, intents: int, *,
                 on_dispatch, session_getter, url: str = GATEWAY_URL, metrics=None,
                 eventos_ignorados=frozenset(), eventos_permitidos=None, large_threshold: int = 50,
                 identify_lock: asyncio.Lock | None = None, presence=None, log=print):
        self.id, self.count = shard_id, shard_count
        self._token = token_getter
        self.intents = intents
        self._on_dispatch = on_dispatch
        self._sessao = session_getter
        self.url = url
        self.m = metrics
        self.ignorados = frozenset(eventos_ignorados)
        self.permitidos = None if eventos_permitidos is None else frozenset(eventos_permitidos)
        self.large_threshold = large_threshold
        self._lock = identify_lock or asyncio.Lock()
        self.presence = presence
        self.log = log
        self.session_id: str | None = None
        self.resume_url: str | None = None
        self.seq: int | None = None
        self.latencia: float = float("nan")
        self.pronto = asyncio.Event()
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._zlib = None
        self._buf = bytearray()
        self._ack = True
        self._t_beat = 0.0
        self._hb: asyncio.Task | None = None
        self._parar = False

    def __repr__(self):  # nunca imprime o token
        return f"<Shard {self.id}/{self.count} sess={'sim' if self.session_id else 'não'} seq={self.seq}>"

    # ---------------------------------------------------------------- envio
    async def enviar(self, payload: dict):
        if self._ws is not None and not self._ws.closed:
            await self._ws.send_str(json.dumps(payload, separators=(",", ":")))

    async def atualizar_presenca(self, presence: dict):
        self.presence = presence
        await self.enviar({"op": OP_PRESENCE, "d": presence})

    # ------------------------------------------------------------ ciclo vida
    async def executar(self):
        """Loop de vida do shard: conecta, lê, reconecta. Só sai em ``parar()`` ou erro fatal."""
        espera = 1.0
        while not self._parar:
            try:
                await self._conectar_e_ler()
                espera = 1.0
            except GatewayFatal:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                self.log(f"[gw {self.id}] rede: {type(e).__name__}; reconectando em {espera:.0f}s")
                await asyncio.sleep(espera + random.random())
                espera = min(espera * 2, 60)
            finally:
                await self._parar_heartbeat()
        
    async def parar(self, codigo: int = 1000):
        """Fecha mantendo a sessão se ``codigo`` != 1000/1001 (permite RESUME ao voltar)."""
        self._parar = True
        await self._parar_heartbeat()
        if self._ws is not None and not self._ws.closed:
            await self._ws.close(code=codigo)

    def _url_ws(self, base: str) -> str:
        return f"{base}/?v=10&encoding=json&compress=zlib-stream"

    async def _conectar_e_ler(self):
        base = (self.resume_url if self.session_id else self.url) or self.url
        self._zlib = zlib.decompressobj()
        self._buf = bytearray()
        self._ack = True
        self._ws = await self._sessao().ws_connect(self._url_ws(base), max_msg_size=0,
                                                   heartbeat=None, timeout=30)
        if self.m: self.m.ws_conexoes += 1
        try:
            async for msg in self._ws:
                if msg.type == aiohttp.WSMsgType.BINARY:
                    self._buf.extend(msg.data)
                    if len(msg.data) < 4 or msg.data[-4:] != _SUFIXO_ZLIB:
                        continue
                    txt = self._zlib.decompress(self._buf)
                    self._buf.clear()
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    txt = msg.data
                else:
                    break
                if await self._tratar(json.loads(txt)):
                    break                                # pedido de reconexão
        finally:
            codigo = self._ws.close_code
            if not self._ws.closed:
                await self._ws.close(code=4000 if self.session_id else 1000)
        self.log(f"[gw {self.id}] conexão fechada (código {codigo}); reconectando")
        if codigo in FATAL:
            raise GatewayFatal(f"shard {self.id}: gateway fechou com {codigo}")
        if codigo in (4007, 4009):                       # seq inválida / sessão expirou
            self._limpar_sessao()
        await asyncio.sleep(random.random() * 2)

    def _limpar_sessao(self):
        self.session_id = self.resume_url = None
        self.seq = None

    # --------------------------------------------------------------- opcodes
    async def _tratar(self, p: dict) -> bool:
        """Retorna True quando é preciso derrubar a conexão atual."""
        op, s = p.get("op"), p.get("s")
        if s is not None:
            self.seq = s                      # sequência atualiza mesmo p/ eventos descartados
        if op == OP_DISPATCH:
            return await self._dispatch(p.get("t"), p.get("d"))
        if op == OP_HELLO:
            await self._hello(p["d"]["heartbeat_interval"] / 1000)
        elif op == OP_ACK:
            self._ack = True
            self.latencia = time.perf_counter() - self._t_beat
            if self.m: self.m.heartbeats += 1
        elif op == OP_HEARTBEAT:              # servidor pediu batida imediata
            await self._beat()
        elif op == OP_RECONNECT:
            return True
        elif op == OP_INVALID:
            self.log(f"[gw {self.id}] INVALID_SESSION (resumível={bool(p.get('d'))}); reidentificando")
            if not p.get("d"):
                self._limpar_sessao()
            await asyncio.sleep(random.uniform(1, 5))
            await self._identificar()         # se d=True tenta RESUME de novo
        return False

    async def _hello(self, intervalo: float):
        await self._parar_heartbeat()
        self._hb = asyncio.create_task(self._loop_heartbeat(intervalo))
        await self._identificar()

    async def _identificar(self):
        if self.session_id and self.seq is not None:
            await self.enviar({"op": OP_RESUME, "d": {"token": self._token(),
                               "session_id": self.session_id, "seq": self.seq}})
            if self.m: self.m.ws_resumes += 1
            return
        async with self._lock:                # IDENTIFY: 1 por vez (limite de 5 s por shard-bucket)
            d = {"token": self._token(), "intents": self.intents,
                 "properties": {"os": sys.platform, "browser": "crystal-gateway", "device": "crystal-gateway"},
                 "compress": False, "large_threshold": self.large_threshold,
                 "shard": [self.id, self.count]}
            if self.presence: d["presence"] = self.presence
            self.log(f"[gw {self.id}] IDENTIFY enviado")
            await self.enviar({"op": OP_IDENTIFY, "d": d})
            await asyncio.sleep(5.0 if self.count > 1 else 0.0)

    # ------------------------------------------------------------- heartbeat
    async def _beat(self):
        self._t_beat = time.perf_counter()
        await self.enviar({"op": OP_HEARTBEAT, "d": self.seq})

    async def _loop_heartbeat(self, intervalo: float):
        try:
            await asyncio.sleep(intervalo * random.random())      # jitter do 1º batimento
            while True:
                if not self._ack:                                  # zumbi
                    if self.m: self.m.ws_zumbis += 1
                    self.log(f"[gw {self.id}] sem ACK; derrubando conexão (4000) p/ RESUME")
                    if self._ws is not None: await self._ws.close(code=4000)
                    return
                self._ack = False
                await self._beat()
                await asyncio.sleep(intervalo)
        except (asyncio.CancelledError, ConnectionResetError):
            pass

    async def _parar_heartbeat(self):
        t, self._hb = self._hb, None
        if t and t is not asyncio.current_task():
            t.cancel()
            try: await t
            except BaseException: pass

    # --------------------------------------------------------------- eventos
    async def _dispatch(self, nome: str, d) -> bool:
        if self.m: self.m.ev_recebidos += 1
        if nome == "READY":
            self.session_id = d["session_id"]
            self.resume_url = d.get("resume_gateway_url") or self.url
            self.pronto.set()
            self.log(f"[gw {self.id}] READY (shard {self.id}/{self.count})")
        elif nome == "RESUMED":
            self.pronto.set()
        if nome in self.ignorados or (self.permitidos is not None and nome not in self.permitidos):
            if self.m: self.m.ev_descartados += 1
            return False
        await self._on_dispatch(self.id, nome, d)
        if self.m: self.m.ev_processados += 1
        return False
