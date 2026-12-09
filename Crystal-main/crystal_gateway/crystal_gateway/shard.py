"""Gerenciador assíncrono de shards para Crystal Gateway."""
from __future__ import annotations

import asyncio
import logging
import inspect
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from .client import CrystalGatewayClient
from .identify import IdentifyCoordinator

log = logging.getLogger("crystal_gateway.shard")
EventCallback = Callable[[int, str, dict[str, Any]], Awaitable[None] | None]


class ShardManager:
    def __init__(
        self,
        token: str,
        intents: int,
        on_event: EventCallback,
        *,
        shard_ids: Sequence[int],
        shard_count: int,
        identify_coordinator: IdentifyCoordinator,
        session: Any = None,
    ) -> None:
        if shard_count < 1:
            raise ValueError("shard_count precisa ser >= 1")
        if not shard_ids:
            raise ValueError("informe ao menos um shard_id")
        if any(i < 0 or i >= shard_count for i in shard_ids):
            raise ValueError("shard_id fora do intervalo de shard_count")
        if len(set(shard_ids)) != len(shard_ids):
            raise ValueError("shard_ids duplicados")
        self.token = token
        self.intents = int(intents)
        self.on_event = on_event
        self.shard_ids = tuple(int(i) for i in shard_ids)
        self.shard_count = int(shard_count)
        self.identify_coordinator = identify_coordinator
        self.session = session
        self.clients: dict[int, CrystalGatewayClient] = {}
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._closing = False

    async def start(self) -> None:
        if self._tasks:
            raise RuntimeError("ShardManager já foi iniciado")
        self._closing = False
        for shard_id in self.shard_ids:
            async def dispatch(name: str, data: dict[str, Any], sid: int = shard_id) -> None:
                result = self.on_event(sid, name, data)
                if inspect.isawaitable(result):
                    await result

            client = CrystalGatewayClient(
                self.token,
                self.intents,
                dispatch,
                shard=(shard_id, self.shard_count),
                session=self.session,
                identify_coordinator=self.identify_coordinator,
            )
            self.clients[shard_id] = client
            self._tasks[shard_id] = asyncio.create_task(
                client.start(), name=f"crystal-gateway-shard-{shard_id}"
            )

    async def close(self) -> None:
        self._closing = True
        await asyncio.gather(*(client.close() for client in self.clients.values()), return_exceptions=True)
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()
        self.clients.clear()

    async def wait(self) -> None:
        if not self._tasks:
            return
        await asyncio.gather(*self._tasks.values())

    @property
    def states(self) -> dict[int, str]:
        return {shard_id: client.state.value for shard_id, client in self.clients.items()}
