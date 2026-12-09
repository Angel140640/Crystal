"""Dispatcher assíncrono de eventos e wait_for."""
from __future__ import annotations
import asyncio
import inspect
from collections import defaultdict
from typing import Any, Callable

class EventDispatcher:
    def __init__(self) -> None:
        self._listeners: dict[str, list[Callable[..., Any]]] = defaultdict(list)
        self._waiters: dict[str, list[tuple[asyncio.Future, Callable[..., bool] | None]]] = defaultdict(list)

    def add_listener(self, callback: Callable[..., Any], name: str | None = None) -> None:
        event = (name or callback.__name__).removeprefix("on_").upper()
        if callback not in self._listeners[event]: self._listeners[event].append(callback)

    def remove_listener(self, callback: Callable[..., Any], name: str | None = None) -> None:
        event = (name or callback.__name__).removeprefix("on_").upper()
        try: self._listeners[event].remove(callback)
        except (KeyError, ValueError): pass

    async def dispatch(self, event: str, *args: Any) -> None:
        event = event.upper()
        for future, predicate in tuple(self._waiters.get(event, ())):
            if future.done(): continue
            try: matched = predicate(*args) if predicate else True
            except Exception as exc: future.set_exception(exc); continue
            if matched: future.set_result(args[0] if len(args) == 1 else args)
        for callback in tuple(self._listeners.get(event, ())):
            try:
                result = callback(*args)
                if inspect.isawaitable(result): await result
            except Exception:
                # Um listener com erro não deve derrubar o loop do Gateway.
                import logging
                logging.getLogger("crystal_gateway.events").exception("Erro no listener %s", event)

    async def wait_for(self, event: str, *, timeout: float | None = None,
                       check: Callable[..., bool] | None = None) -> Any:
        event = event.removeprefix("on_").upper()
        future = asyncio.get_running_loop().create_future()
        entry = (future, check)
        self._waiters[event].append(entry)
        try: return await asyncio.wait_for(future, timeout=timeout)
        finally:
            try: self._waiters[event].remove(entry)
            except ValueError: pass
