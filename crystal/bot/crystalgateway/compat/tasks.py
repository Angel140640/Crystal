"""discord.ext.tasks.loop compatível."""
from __future__ import annotations

import asyncio
import datetime
import inspect
import traceback


class Loop:
    def __init__(self, coro, *, seconds=0.0, minutes=0.0, hours=0.0, time=None, count=None, reconnect=True, name=None):
        self.coro = coro
        self._instancia = None
        self.count = count
        self.reconnect = reconnect
        self._tarefa: asyncio.Task | None = None
        self._antes = self._depois = self._erro = None
        self.current_loop = 0
        self._proxima: datetime.datetime | None = None
        self._parando = False
        self._horarios = None
        self.change_interval(seconds=seconds, minutes=minutes, hours=hours, time=time)

    def __get__(self, obj, tipo):
        if obj is None: return self
        # um Loop por instância de cog (como no discord.py)
        l = obj.__dict__.get(f"_loop_{self.coro.__name__}")
        if l is None:
            l = Loop(self.coro, seconds=self.seconds, minutes=self.minutes, hours=self.hours, time=self._horarios, count=self.count, reconnect=self.reconnect)
            l._instancia = obj; l._antes, l._depois, l._erro = self._antes, self._depois, self._erro
            obj.__dict__[f"_loop_{self.coro.__name__}"] = l
        return l

    def change_interval(self, *, seconds=0.0, minutes=0.0, hours=0.0, time=None):
        if time is not None:
            self._horarios = sorted([time] if isinstance(time, datetime.time) else list(time))
            self.seconds = self.minutes = self.hours = 0.0
            self._intervalo = None
        else:
            total = seconds + minutes * 60 + hours * 3600
            if total < 0: raise ValueError("intervalo negativo")
            self.seconds, self.minutes, self.hours, self._horarios, self._intervalo = seconds, minutes, hours, None, total

    @property
    def seconds_(self): return self._intervalo

    def __call__(self, *a, **kw):
        return self.coro(self._instancia, *a, **kw) if self._instancia is not None else self.coro(*a, **kw)

    def start(self, *a, **kw):
        if self._tarefa is not None and not self._tarefa.done():
            raise RuntimeError("Task já está rodando")
        if not inspect.iscoroutinefunction(self.coro): raise TypeError("loop deve ser corrotina")
        self._parando = False; self.current_loop = 0
        self._tarefa = asyncio.get_running_loop().create_task(self._rodar(*a, **kw), name=f"loop-{self.coro.__name__}")
        return self._tarefa

    def _proximo_horario(self):
        agora = datetime.datetime.now(datetime.timezone.utc)
        for h in self._horarios:
            tz = h.tzinfo or datetime.timezone.utc
            alvo = datetime.datetime.combine(agora.astimezone(tz).date(), h.replace(tzinfo=None), tzinfo=tz)
            if alvo > agora: return alvo
        h = self._horarios[0]; tz = h.tzinfo or datetime.timezone.utc
        return datetime.datetime.combine(agora.astimezone(tz).date() + datetime.timedelta(days=1), h.replace(tzinfo=None), tzinfo=tz)

    async def _rodar(self, *a, **kw):
        try:
            if self._antes: await self._chamar(self._antes)
            while not self._parando:
                if self._horarios:
                    alvo = self._proximo_horario(); self._proxima = alvo
                    await asyncio.sleep(max(0.0, (alvo - datetime.datetime.now(datetime.timezone.utc)).total_seconds()))
                else:
                    self._proxima = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=self._intervalo)
                try:
                    await self.coro(self._instancia, *a, **kw) if self._instancia is not None else await self.coro(*a, **kw)
                except asyncio.CancelledError: raise
                except Exception as e:  # noqa: BLE001
                    if self._erro: await self._chamar(self._erro, e)
                    else: traceback.print_exception(type(e), e, e.__traceback__)
                self.current_loop += 1
                if self.count is not None and self.current_loop >= self.count: break
                if self._parando: break
                if not self._horarios: await asyncio.sleep(max(0.0, self._intervalo))
        except asyncio.CancelledError:
            pass
        finally:
            if self._depois:
                try: await self._chamar(self._depois)
                except Exception: traceback.print_exc()

    async def _chamar(self, fn, *a):
        r = fn(self._instancia, *a) if self._instancia is not None else fn(*a)
        if inspect.isawaitable(r): await r

    def stop(self): self._parando = True
    def cancel(self):
        if self._tarefa and not self._tarefa.done(): self._tarefa.cancel()
    def restart(self, *a, **kw): self.cancel(); return self.start(*a, **kw)
    def is_running(self): return self._tarefa is not None and not self._tarefa.done()
    def is_being_cancelled(self): return self._parando
    def failed(self): return bool(self._tarefa and self._tarefa.done() and not self._tarefa.cancelled() and self._tarefa.exception())
    def get_task(self): return self._tarefa
    def next_iteration(self): return self._proxima
    def before_loop(self, fn): self._antes = fn; return fn
    def after_loop(self, fn): self._depois = fn; return fn
    def error(self, fn): self._erro = fn; return fn


def loop(*, seconds=0.0, minutes=0.0, hours=0.0, time=None, count=None, reconnect=True, name=None):
    def deco(fn): return Loop(fn, seconds=seconds, minutes=minutes, hours=hours, time=time, count=count, reconnect=reconnect)
    return deco
