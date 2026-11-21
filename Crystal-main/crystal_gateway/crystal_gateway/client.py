from __future__ import annotations

import asyncio
import json
import logging
import random
from dataclasses import dataclass
from enum import Enum
from typing import Any, Awaitable, Callable

import aiohttp

log = logging.getLogger("crystal_gateway")
EventCallback = Callable[[str, dict[str, Any]], Awaitable[None] | None]


class GatewayState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    IDENTIFYING = "identifying"
    READY = "ready"
    RESUMING = "resuming"
    CLOSING = "closing"


@dataclass
class Session:
    session_id: str | None = None
    resume_gateway_url: str | None = None
    sequence: int | None = None


class CrystalGatewayClient:
    """Cliente experimental de um shard do Discord Gateway v10.

    O cliente não cria cache de guilds/membros/mensagens. Os eventos são
    encaminhados ao callback e descartados após o processamento.
    Não é ainda um substituto drop-in de discord.py nem gerencia sharding.
    """

    def __init__(
        self,
        token: str,
        intents: int,
        on_event: EventCallback,
        *,
        shard: tuple[int, int] | None = None,
        properties: dict[str, str] | None = None,
        session: aiohttp.ClientSession | None = None,
        max_reconnect_delay: float = 60.0,
    ) -> None:
        if not token:
            raise ValueError("token não pode ser vazio")
        self.token = token
        self.intents = int(intents)
        self.on_event = on_event
        self.shard = shard
        self.properties = properties or {"os": "linux", "browser": "CrystalGateway", "device": "CrystalGateway"}
        self.session = session
        self._owns_session = session is None
        self.max_reconnect_delay = max_reconnect_delay
        self.state = GatewayState.DISCONNECTED
        self.session_data = Session()
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._heartbeat_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._heartbeat_interval: float | None = None
        self._heartbeat_ack = True
        self._resume_requested = False

    async def start(self) -> None:
        if self.session is None:
            timeout = aiohttp.ClientTimeout(total=None, connect=20)
            self.session = aiohttp.ClientSession(timeout=timeout)
        self._stop.clear()
        delay = 1.0
        try:
            while not self._stop.is_set():
                try:
                    await self._connect_and_receive()
                    delay = 1.0
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Falha na conexão Gateway; tentando reconectar")
                if not self._stop.is_set():
                    await asyncio.sleep(min(delay, self.max_reconnect_delay) + random.random() * 0.25)
                    delay = min(delay * 2, self.max_reconnect_delay)
        finally:
            await self._cleanup_socket()
            if self._owns_session and self.session is not None:
                await self.session.close()
                self.session = None
            self.state = GatewayState.DISCONNECTED

    async def close(self) -> None:
        self.state = GatewayState.CLOSING
        self._stop.set()
        if self._ws is not None and not self._ws.closed:
            await self._ws.close(code=aiohttp.WSCloseCode.GOING_AWAY, message=b"client shutdown")
        await self._cleanup_socket()

    async def _gateway_url(self) -> str:
        assert self.session is not None
        async with self.session.get(
            "https://discord.com/api/v10/gateway/bot",
            headers={"Authorization": f"Bot {self.token}"},
        ) as response:
            if response.status != 200:
                body = await response.text()
                raise RuntimeError(f"Gateway discovery HTTP {response.status}: {body[:300]}")
            data = await response.json()
            return data["url"]

    async def _connect_and_receive(self) -> None:
        assert self.session is not None
        self.state = GatewayState.CONNECTING
        base = self.session_data.resume_gateway_url if self._resume_requested and self.session_data.resume_gateway_url else await self._gateway_url()
        url = base + ("&" if "?" in base else "?") + "v=10&encoding=json"
        self._ws = await self.session.ws_connect(url, heartbeat=None, autoping=True, autoclose=True)
        try:
            async for msg in self._ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    payload = json.loads(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    # Esta versão usa encoding=json sem compressão; não solicita zlib-stream.
                    raise RuntimeError("Gateway enviou frame binário inesperado; compressão não habilitada")
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                    break
                else:
                    continue
                await self._handle_payload(payload)
                if self._stop.is_set():
                    break
        finally:
            await self._cleanup_socket()

    async def _handle_payload(self, payload: dict[str, Any]) -> None:
        op = payload.get("op")
        data = payload.get("d")
        if payload.get("s") is not None:
            self.session_data.sequence = payload["s"]
        if op == 10:  # HELLO
            self._heartbeat_interval = float(data["heartbeat_interval"]) / 1000
            self._heartbeat_ack = True
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
            if self._resume_requested and self.session_data.session_id:
                await self._send_resume()
            else:
                await self._send_identify()
        elif op == 11:  # HEARTBEAT_ACK
            self._heartbeat_ack = True
        elif op == 1:  # servidor solicitou heartbeat imediato
            await self._send_heartbeat()
        elif op == 7:  # RECONNECT
            await self._cleanup_socket()
        elif op == 9:  # INVALID_SESSION
            resumable = bool(data)
            if not resumable:
                self.session_data = Session()
            self._resume_requested = resumable and bool(self.session_data.session_id)
            await self._cleanup_socket()
        elif op == 0:  # DISPATCH
            event_name = payload.get("t")
            if event_name == "READY":
                self.session_data.session_id = data.get("session_id")
                self.session_data.resume_gateway_url = data.get("resume_gateway_url")
                self._resume_requested = True
                self.state = GatewayState.READY
            elif event_name == "RESUMED":
                self.state = GatewayState.READY
                self._resume_requested = True
            if event_name:
                result = self.on_event(event_name, data or {})
                if asyncio.iscoroutine(result):
                    await result

    async def _send_identify(self) -> None:
        self.state = GatewayState.IDENTIFYING
        data: dict[str, Any] = {
            "token": self.token,
            "intents": self.intents,
            "properties": self.properties,
        }
        if self.shard is not None:
            data["shard"] = list(self.shard)
        await self._send({"op": 2, "d": data})

    async def _send_resume(self) -> None:
        self.state = GatewayState.RESUMING
        await self._send({"op": 6, "d": {
            "token": self.token,
            "session_id": self.session_data.session_id,
            "seq": self.session_data.sequence,
        }})

    async def _heartbeat_loop(self) -> None:
        assert self._heartbeat_interval is not None
        await asyncio.sleep(random.random() * self._heartbeat_interval)
        while self._ws is not None and not self._ws.closed and not self._stop.is_set():
            if not self._heartbeat_ack:
                log.warning("Heartbeat ACK ausente; encerrando conexão para reconectar")
                await self._ws.close()
                return
            self._heartbeat_ack = False
            await self._send_heartbeat()
            await asyncio.sleep(self._heartbeat_interval)

    async def _send_heartbeat(self) -> None:
        await self._send({"op": 1, "d": self.session_data.sequence})

    async def _send(self, payload: dict[str, Any]) -> None:
        if self._ws is None or self._ws.closed:
            return
        await self._ws.send_str(json.dumps(payload, separators=(",", ":")))

    async def _cleanup_socket(self) -> None:
        task, self._heartbeat_task = self._heartbeat_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        ws, self._ws = self._ws, None
        if ws is not None and not ws.closed:
            await ws.close()
