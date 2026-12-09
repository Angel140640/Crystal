"""Bot compatível: usa o núcleo Crystal (gateway/REST próprios) e expõe a API do commands.Bot/AutoShardedBot."""
from __future__ import annotations

import asyncio
import importlib
import inspect
import os
import sys
import time
import traceback

from ..cache import TTLCache
from ..core.client import CrystalClient
from .canais import DMChannel
from .commands import ComandosMixin
from .eventos import Traducao
from .intents import Intents
from .misc import AllowedMentions
from .models import User, _req
from .ui import DynamicRegistro, _Select


class Bot(ComandosMixin, Traducao):
    def __init__(self, command_prefix=None, *, intents=None, help_command=None, case_insensitive=False,
                 shard_count=None, shard_ids=None, allowed_mentions=None, max_messages=None, member_cache_flags=None,
                 chunk_guilds_at_startup=None, activity=None, status=None, owner_id=None, owner_ids=None,
                 strip_after_prefix=False, description=None, **_ignorados):
        self.command_prefix = command_prefix
        self.intents = intents or Intents.default()
        self.allowed_mentions = allowed_mentions
        self.owner_id, self.owner_ids = owner_id, owner_ids or set()
        self.case_insensitive, self.strip_after_prefix, self.description = case_insensitive, strip_after_prefix, description
        self.shard_count, self.shard_ids = shard_count or 1, list(shard_ids) if shard_ids is not None else list(range(shard_count or 1))
        self.membros_modo = os.environ.get("CRYSTAL_MEMBERS", "compact")
        self.user: User | None = None
        self.application_id: int | None = None
        self.extra_events: dict[str, list] = {}
        self._listeners: dict[str, list] = {}
        self._esperando: dict[str, list] = {}          # wait_for
        self._cogs: dict[str, object] = {}
        self._extensoes: dict[str, object] = {}
        self._users = TTLCache("users", max_entries=3000, default_ttl=600)
        self._ready_ev = asyncio.Event() if _loop() else None
        self._views: dict[tuple, tuple] = {}           # (message_id|None, custom_id) -> (view, item)
        self._modais: dict[str, object] = {}
        self._dinamicos = DynamicRegistro()
        self._core: CrystalClient | None = None
        self._tarefas_fundo: set = set()
        self._fechando = False
        self._presenca = {"activity": activity, "status": status}
        self.http = _HttpCompat(self)
        self.extensions = self._extensoes
        self.cogs = self._cogs
        self._iniciar_traducao()
        self._iniciar_comandos()

    # ------------------------------------------------------------------ utilidades
    def _sessao(self):
        return self._core._sessao() if self._core else None
    @property
    def session(self): return getattr(self, "_sessao_usuario", None) or self._sessao()
    @session.setter
    def session(self, v): self._sessao_usuario = v     # app.py faz `bot.session = sessao_http()` (sessão HTTP própria dos cogs)
    @property
    def rest(self): return self._core.rest
    @property
    def loop(self): return asyncio.get_event_loop()
    @property
    def guilds(self): return list(self._guilds.values())
    @property
    def users(self): return list(self._users._d.values()) if False else []
    @property
    def emojis(self): return [e for g in self._guilds.values() for e in g.emojis]
    @property
    def latency(self): return self._core.latencia if self._core else float("nan")
    @property
    def shards(self): return {i: _Shard(i, s) for i, s in (self._core.shards if self._core else {}).items()}
    @property
    def metrics(self): return self._core.metrics if self._core else None
    def is_ready(self): return self._ready_ev is not None and self._ready_ev.is_set()
    def is_closed(self): return self._fechando
    async def wait_until_ready(self):
        if self._ready_ev is None: self._ready_ev = asyncio.Event()
        await self._ready_ev.wait()

    def get_guild(self, i): return self._guilds.get(int(i)) if i is not None else None
    def get_emoji(self, i): return next((e for e in self.emojis if e.id == int(i)), None)
    def get_channel(self, i):
        if i is None: return None
        i = int(i)
        for g in self._guilds.values():
            c = g._channels.get(i)
            if c is not None: return c
        return None
    def get_user(self, i):
        i = int(i)
        if self.user and self.user.id == i: return self.user
        u = self._users.get(i)
        if u is not None: return u
        for g in self._guilds.values():
            m = g.get_member(i) if i in g._raw else None
            if m is not None: return m._user
        return None
    def get_all_channels(self):
        for g in self._guilds.values(): yield from g.channels
    def get_all_members(self):
        for g in self._guilds.values(): yield from g.members
    def get_partial_messageable(self, id, *, guild_id=None, type=None):
        return self.get_channel(id) or DMChannel(state=self, data={"id": id})

    # ---- usuários (cache TTL curto: nunca guardamos todos)
    def _user_de_payload(self, d: dict) -> User:
        i = int(d["id"]); u = self._users.get(i)
        if u is None or d.get("username") is not None:
            if u is None: u = User(state=self, data=d)
            else: u._atualizar(d)
            self._users.set(i, u)
        return u
    def _users_cache_set(self, u): self._users.set(u.id, u)
    def _users_cache_get(self, i): return self._users.get(i)
    def _limitar_membros(self, guild):
        while len(guild._membros) > 512: guild._membros.pop(next(iter(guild._membros)))
    def _invalidar_membro(self, gid, uid):
        self._core.rest.members.pop((gid, uid)) if self._core and hasattr(self._core.rest, "members") else None

    # ---- REST sob demanda
    async def fetch_user(self, uid):
        from .errors import de_resterror
        from ..rest import RESTError
        try: d = await self._core.rest.get_user(int(uid))
        except RESTError as e: raise de_resterror(e) from None
        return self._user_de_payload(d)
    async def fetch_channel(self, cid):
        from .canais import novo_canal
        d = await _req(self, "GET", f"/channels/{int(cid)}")
        g = self.get_guild(d.get("guild_id")) if d.get("guild_id") else None
        return novo_canal(g, d) if g else DMChannel(state=self, data=d)
    async def fetch_guild(self, gid):
        from .canais import Guild
        return Guild(state=self, data=await _req(self, "GET", f"/guilds/{int(gid)}"))
    async def fetch_invite(self, url, **kw): return await _req(self, "GET", f"/invites/{str(url).rsplit('/', 1)[-1]}", params={"with_counts": "true"})
    async def application_info(self): return await _req(self, "GET", "/oauth2/applications/@me")
    async def is_owner(self, user):
        if self.owner_id: return user.id == self.owner_id
        if self.owner_ids: return user.id in self.owner_ids
        info = await self.application_info(); self.owner_id = int((info.get("owner") or {}).get("id", 0)); return user.id == self.owner_id

    async def change_presence(self, *, activity=None, status=None, afk=False):
        self._presenca = {"activity": activity, "status": status}
        if not self._core: return
        p = _presenca_payload(activity, status)
        for sh in self._core.shards.values(): await sh.atualizar_presenca(p)

    # ------------------------------------------------------------------ eventos
    def event(self, fn):
        if not inspect.iscoroutinefunction(fn): raise TypeError("event deve ser corrotina")
        setattr(self, fn.__name__, fn); return fn

    def add_listener(self, fn, name=None): self._listeners.setdefault((name or fn.__name__).removeprefix("on_"), []).append(fn)
    def remove_listener(self, fn, name=None):
        try: self._listeners.get((name or fn.__name__).removeprefix("on_"), []).remove(fn)
        except ValueError: pass
    def listen(self, name=None):
        def deco(fn): self.add_listener(fn, name); return fn
        return deco

    def dispatch(self, evento: str, *args, **kw):
        # wait_for
        for fut, check in list(self._esperando.get(evento, ())):
            if fut.done(): self._esperando[evento].remove((fut, check)); continue
            try:
                if check is None or check(*args):
                    fut.set_result(args[0] if len(args) == 1 else args); self._esperando[evento].remove((fut, check))
            except Exception as e:  # noqa: BLE001
                fut.set_exception(e); self._esperando[evento].remove((fut, check))
        metodo = getattr(self, f"on_{evento}", None)
        alvos = ([metodo] if metodo else []) + list(self._listeners.get(evento, ()))
        for fn in alvos:
            t = asyncio.create_task(self._rodar_evento(fn, evento, args, kw), name=f"on_{evento}")
            self._tarefas_fundo.add(t); t.add_done_callback(self._tarefas_fundo.discard)

    async def _rodar_evento(self, fn, evento, args, kw):
        try: await fn(*args, **kw)
        except asyncio.CancelledError: raise
        except Exception as e:  # noqa: BLE001
            if evento == "error": return
            await self.on_error(evento, e, *args)

    async def on_error(self, evento, erro=None, *a, **kw):
        if evento == 'command_error': return
        print(f"Erro ignorado em {evento}:", file=sys.stderr)
        if isinstance(erro, BaseException): traceback.print_exception(type(erro), erro, erro.__traceback__)
        else: traceback.print_exc()

    def wait_for(self, evento: str, *, check=None, timeout=None):
        fut = asyncio.get_running_loop().create_future()
        self._esperando.setdefault(evento.lower(), []).append((fut, check))
        return asyncio.wait_for(fut, timeout)

    # ------------------------------------------------------------------ views / modais
    def add_view(self, view, *, message_id=None):
        if not view.is_persistent(): raise ValueError("View persistente precisa de timeout=None e custom_id em todos os itens")
        self._registrar_view(view, message_id)
    def add_dynamic_items(self, *classes): self._dinamicos.add(*classes)
    def remove_dynamic_items(self, *classes):
        for c in classes:
            if c in self._dinamicos._itens: self._dinamicos._itens.remove(c)
    @property
    def persistent_views(self): return list({id(v): v for (_, _), (v, _) in self._views.items()}.values())

    def _registrar_view(self, view, message_id, interaction=None):
        for it in view.walk_children():
            cid = getattr(it, "custom_id", None)
            if cid is not None and it.is_dispatchable(): self._views[(message_id, cid)] = (view, it)
        if len(self._views) > 4000: self._limpar_views()
    def _limpar_views(self):
        for k in [k for k, (v, _) in self._views.items() if v.is_finished()]: self._views.pop(k, None)
    def _registrar_modal(self, modal): self._modais[modal.custom_id] = modal
    def _apagar_depois(self, msg, segundos, webhook=None):
        async def _():
            await asyncio.sleep(segundos)
            try:
                if webhook is not None: await webhook.followup.delete_message(msg.id)
                else: await msg.delete()
            except Exception: pass
        t = asyncio.create_task(_()); self._tarefas_fundo.add(t); t.add_done_callback(self._tarefas_fundo.discard)
    def _apagar_depois_interacao(self, i, segundos):
        async def _():
            await asyncio.sleep(segundos)
            try: await i.delete_original_response()
            except Exception: pass
        t = asyncio.create_task(_()); self._tarefas_fundo.add(t); t.add_done_callback(self._tarefas_fundo.discard)

    async def _rotear_interacao(self, i):
        """Componentes, modais e dynamic items; comandos/autocomplete vão para a camada de comandos (tree)."""
        try:
            if i.type_id == 3:
                cid = i.data.get("custom_id")
                mid = i.message.id if i.message else None
                par = self._views.get((mid, cid)) or self._views.get((None, cid))
                if par and par[0].is_finished(): par = None
                if par:
                    if (mid, cid) not in self._views and mid is not None: self._views[(mid, cid)] = par
                    view, item = par
                    if item.view is None: item._view = view
                    await view._despachar(item, i); return
                din = await self._dinamicos.resolver(i)
                if din is not None:
                    await din.callback(i)
            elif i.type_id == 5:
                m = self._modais.pop(i.data.get("custom_id"), None)
                if m is not None: await m._despachar_submit(i)
            elif i.type_id in (2, 4):
                await self.tree._despachar(i)
        except Exception as e:  # noqa: BLE001
            await self.on_error("interaction", e, i)

    # ------------------------------------------------------------------ cogs / extensões
    async def add_cog(self, cog, *, override=False, guild=None, guilds=None):
        nome = cog.qualified_name
        if nome in self._cogs and not override: raise RuntimeError(f"Cog já carregada: {nome}")
        for ev, fn in cog.get_listeners(): self.add_listener(fn, ev)
        self._cogs[nome] = cog
        if hasattr(self, "_registrar_cog_comandos"): self._registrar_cog_comandos(cog)
        await cog.cog_load()
    async def remove_cog(self, nome):
        cog = self._cogs.pop(nome, None)
        if cog is None: return None
        for ev, fn in cog.get_listeners(): self.remove_listener(fn, ev)
        if hasattr(self, "_remover_cog_comandos"): self._remover_cog_comandos(cog)
        await cog.cog_unload(); return cog
    def get_cog(self, nome): return self._cogs.get(nome)

    async def load_extension(self, nome, *, package=None):
        if nome in self._extensoes: raise RuntimeError(f"Extensão já carregada: {nome}")
        # Os arquivos têm nomes com hífen/acentos, então importamos por caminho quando preciso
        mod = importlib.import_module(nome)
        setup = getattr(mod, "setup", None)
        if setup is None: raise RuntimeError(f"Extensão {nome!r} sem setup()")
        try:
            r = setup(self)
            if inspect.isawaitable(r): await r
        except Exception:
            for n in [c for c, o in self._cogs.items() if type(o).__module__ == nome]: await self.remove_cog(n)
            raise
        self._extensoes[nome] = mod
    async def unload_extension(self, nome, *, package=None):
        mod = self._extensoes.pop(nome, None)
        if mod is None: raise RuntimeError(f"Extensão não carregada: {nome}")
        for n in [c for c, o in self._cogs.items() if type(o).__module__ == nome]: await self.remove_cog(n)
        td = getattr(mod, "teardown", None)
        if td: r = td(self); inspect.isawaitable(r) and await r
        sys.modules.pop(nome, None)
    async def reload_extension(self, nome, *, package=None):
        await self.unload_extension(nome); await self.load_extension(nome)

    # ------------------------------------------------------------------ ciclo de vida
    async def setup_hook(self): pass

    async def start(self, token: str, *, reconnect=True):
        self._core = CrystalClient(token, self.intents.value, shard_ids=self.shard_ids, shard_count=self.shard_count,
                                   **getattr(self, "_url_overrides", {}))
        if self._ready_ev is None: self._ready_ev = asyncio.Event()
        self._core.on_tudo = self._tratar_gateway          # recebe TODOS os eventos usados
        self._core.eventos_usados = self.eventos_usados
        await self.setup_hook()
        p = _presenca_payload(**self._presenca) if any(self._presenca.values()) else None
        self._core.presence = p
        try: await self._core.start()
        finally: self._fechando = True

    async def close(self):
        self._fechando = True
        if self._core: await self._core.close()
        for t in list(self._tarefas_fundo): t.cancel()

    def run(self, token, **kw):
        async def _():
            try: await self.start(token)
            finally: await self.close()
        try: asyncio.run(_())
        except KeyboardInterrupt: pass

    async def __aenter__(self): return self
    async def __aexit__(self, *a): await self.close()


class AutoShardedBot(Bot):
    pass


class _Shard:
    def __init__(self, i, s): self.id, self._s = i, s
    @property
    def latency(self): return self._s.latencia
    def is_closed(self): return self._s._ws is None or self._s._ws.closed
    def is_ws_ratelimited(self): return False


class _HttpCompat:
    """bot.http.request(...) / Route usados por 3 cogs: tenta mapear para o CrystalREST."""
    def __init__(self, bot): self._b = bot
    async def request(self, route, **kw):
        return await _req(self._b, route.metodo, route.caminho, json=kw.get("json"), params=kw.get("params"), reason=kw.get("reason"))


def _presenca_payload(activity=None, status=None):
    a = []
    if activity is not None:
        a.append({"name": getattr(activity, "name", str(activity)), "type": int(getattr(getattr(activity, "type", 0), "value", getattr(activity, "type", 0))),
                  **({"url": activity.url} if getattr(activity, "url", None) else {})})
    st = getattr(status, "value", status) or "online"
    return {"since": None, "activities": a, "status": st, "afk": False}


def _loop():
    try: asyncio.get_running_loop(); return True
    except RuntimeError: return False
