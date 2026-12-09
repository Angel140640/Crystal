"""Coordenação de Identify entre processos no mesmo dispositivo/host."""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]


class IdentifyCoordinator:
    """Reserva janelas de Identify compartilhadas por processos via arquivo.

    O arquivo deve ser o mesmo para todos os processos que usam o token.
    Em hosts com múltiplas máquinas, use um coordenador distribuído externo.
    """

    def __init__(self, path: str | Path, *, max_concurrency: int = 1) -> None:
        self.path = Path(path)
        self.max_concurrency = max(1, int(max_concurrency))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local_lock = asyncio.Lock()

    async def configure_session_limit(self, limit: dict[str, Any]) -> None:
        await asyncio.to_thread(self._configure, limit)

    def _configure(self, limit: dict[str, Any]) -> None:
        if fcntl is None:
            raise RuntimeError("Coordenação multiprocesso por arquivo requer fcntl")
        with self.path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                try:
                    state: dict[str, Any] = json.load(handle)
                except (json.JSONDecodeError, ValueError):
                    state = {}
                self.max_concurrency = max(1, int(limit.get("max_concurrency", self.max_concurrency)))
                # Não sobrescreve contadores já compartilhados por outro processo.
                if "remaining" not in state:
                    state["total"] = int(limit.get("total", 0))
                    state["remaining"] = int(limit.get("remaining", 0))
                    state["reset_at"] = time.time() + max(0, int(limit.get("reset_after", 0))) / 1000
                state["max_concurrency"] = self.max_concurrency
                handle.seek(0)
                handle.truncate()
                json.dump(state, handle)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    async def wait(self, shard_id: int) -> None:
        bucket = int(shard_id) % self.max_concurrency
        async with self._local_lock:
            while True:
                delay = await asyncio.to_thread(self._reserve, bucket)
                if delay <= 0:
                    return
                await asyncio.sleep(delay)

    def _reserve(self, bucket: int) -> float:
        if fcntl is None:
            raise RuntimeError("Coordenação multiprocesso por arquivo requer fcntl")
        with self.path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                try:
                    state: dict[str, Any] = json.load(handle)
                except (json.JSONDecodeError, ValueError):
                    state = {}
                now = time.time()
                key = str(bucket)
                reset_at = float(state.get("reset_at", 0.0))
                if reset_at and now >= reset_at:
                    state["remaining"] = int(state.get("total", 0))
                    state["reset_at"] = 0.0
                remaining = state.get("remaining")
                if remaining is not None and int(remaining) <= 0:
                    return max(0.25, float(state.get("reset_at", now + 60)) - now)
                next_at = float(state.get(key, 0.0))
                if next_at > now:
                    return next_at - now
                state[key] = now + 5.2
                if remaining is not None:
                    state["remaining"] = int(remaining) - 1
                handle.seek(0)
                handle.truncate()
                json.dump(state, handle)
                handle.flush()
                os.fsync(handle.fileno())
                return 0.0
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
