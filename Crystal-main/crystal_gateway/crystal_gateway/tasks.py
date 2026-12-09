"""Tarefas periódicas simples para Cogs da Crystal."""
from __future__ import annotations
import asyncio, functools, inspect
from typing import Any, Callable

class Loop:
    def __init__(self, coro: Callable[..., Any], *, seconds: float = 0, minutes: float = 0, hours: float = 0, count: int | None = None):
        self.coro=coro; self.interval=float(seconds)+float(minutes)*60+float(hours)*3600
        if self.interval <= 0: raise ValueError("loop precisa de intervalo positivo")
        self.count=count; self.before=None; self.after=None; self.error=None
        self._task: asyncio.Task | None=None; self._instance=None; self._current=0
    def __get__(self, instance, owner=None):
        if instance is None: return self
        bound=BoundLoop(self,instance); return bound
    def before_loop(self, coro): self.before=coro; return coro
    def after_loop(self, coro): self.after=coro; return coro
    def error_handler(self, coro): self.error=coro; return coro
    def start(self, *args, **kwargs):
        if self._task and not self._task.done(): raise RuntimeError("loop já está rodando")
        async def runner():
            try:
                if self.before:
                    result=self.before.__get__(self._instance,type(self._instance))(*args,**kwargs)
                    if inspect.isawaitable(result): await result
                while self.count is None or self._current < self.count:
                    result=self.coro.__get__(self._instance,type(self._instance))(*args,**kwargs)
                    if inspect.isawaitable(result): await result
                    self._current += 1
                    if self.count is not None and self._current >= self.count: break
                    await asyncio.sleep(self.interval)
            except asyncio.CancelledError: raise
            except Exception as exc:
                if self.error:
                    result=self.error.__get__(self._instance,type(self._instance))(exc)
                    if inspect.isawaitable(result): await result
                else:
                    import logging; logging.getLogger("crystal_gateway.tasks").exception("Erro em tarefa periódica")
            finally:
                if self.after:
                    result=self.after.__get__(self._instance,type(self._instance))()
                    if inspect.isawaitable(result): await result
        self._task=asyncio.create_task(runner(),name=f"crystal-loop:{self.coro.__name__}")
        return self._task
    def cancel(self):
        if self._task and not self._task.done(): self._task.cancel()
    def stop(self): self.cancel()
    def is_running(self): return bool(self._task and not self._task.done())
    def get_task(self): return self._task

class BoundLoop:
    def __init__(self, loop: Loop, instance: Any): self._loop,self._instance=loop,instance; loop._instance=instance
    def start(self,*args,**kwargs): return self._loop.start(*args,**kwargs)
    def cancel(self): return self._loop.cancel()
    def stop(self): return self._loop.stop()
    def is_running(self): return self._loop.is_running()
    def get_task(self): return self._loop.get_task()
    def before_loop(self,coro): return self._loop.before_loop(coro)
    def after_loop(self,coro): return self._loop.after_loop(coro)
    def error(self,coro): return self._loop.error_handler(coro)

def loop(*, seconds: float = 0, minutes: float = 0, hours: float = 0, count: int | None = None):
    return lambda coro: Loop(coro,seconds=seconds,minutes=minutes,hours=hours,count=count)
