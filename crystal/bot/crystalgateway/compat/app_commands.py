"""discord.app_commands compatível: Command, Group, CommandTree, describe/choices/rename/autocomplete, checks, erros."""
from __future__ import annotations

import copy
import enum
import types as _types
import inspect
import time
import typing
from typing import Any, Callable

from .errors import DiscordException
from .permissions import FLAGS, Permissions

# ------------------------------------------------------------------ erros
class AppCommandError(DiscordException): pass
class CommandInvokeError(AppCommandError):
    def __init__(self, command, e): self.command, self.original = command, e; super().__init__(f"Erro no comando {getattr(command, 'name', '?')!r}: {e}")
class TransformerError(AppCommandError):
    def __init__(self, value, type_, transformer): self.value, self.type, self.transformer = value, type_, transformer; super().__init__(f"valor inválido: {value!r}")
class CheckFailure(AppCommandError): pass
class NoPrivateMessage(CheckFailure):
    def __init__(self, message=None): super().__init__(message or "Este comando não pode ser usado em mensagens privadas.")
class MissingPermissions(CheckFailure):
    def __init__(self, missing, *a): self.missing_permissions = missing; super().__init__("Você não tem as permissões: " + ", ".join(missing))
class BotMissingPermissions(CheckFailure):
    def __init__(self, missing, *a): self.missing_permissions = missing; super().__init__("Eu não tenho as permissões: " + ", ".join(missing))
class CommandOnCooldown(CheckFailure):
    def __init__(self, cooldown, retry_after): self.cooldown, self.retry_after = cooldown, retry_after; super().__init__(f"Em cooldown. Tente em {retry_after:.2f}s")
class CommandNotFound(AppCommandError):
    def __init__(self, name, parents=(), type=1): self.name, self.parents = name, list(parents); super().__init__(f"Comando {name!r} não encontrado")
class MissingRole(CheckFailure): pass
class MissingAnyRole(CheckFailure): pass


# ------------------------------------------------------------------ tipos de parâmetro
class Choice:
    __slots__ = ("name", "value")
    def __init__(self, *, name: str, value, name_localizations=None): self.name, self.value = name, value
    def __class_getitem__(cls, item): return _ChoiceTipo(item)
    def to_dict(self): return {"name": self.name, "value": self.value}
    def __repr__(self): return f"Choice(name={self.name!r}, value={self.value!r})"
    def __eq__(self, o): return isinstance(o, Choice) and (self.name, self.value) == (o.name, o.value)
    def __hash__(self): return hash((self.name, self.value))


class _ChoiceTipo:
    def __init__(self, tipo): self.type = tipo
    def __repr__(self): return f"Choice[{getattr(self.type, '__name__', self.type)}]"


class _Range:
    def __init__(self, tipo, minimo, maximo): self.type, self.min, self.max = tipo, minimo, maximo
    def __repr__(self): return f"Range[{self.type.__name__}, {self.min}, {self.max}]"


class Range:
    def __class_getitem__(cls, args):
        tipo, mn, mx = (*args, None) if len(args) == 2 else args
        if tipo not in (int, float, str): raise TypeError("Range só aceita int, float ou str")
        return _Range(tipo, mn, mx)


class Transform:
    def __class_getitem__(cls, args): return args[0]
class Transformer: pass


T_SUB, T_GROUP, T_STR, T_INT, T_BOOL, T_USER, T_CHAN, T_ROLE, T_MENT, T_NUM, T_ATT = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11


def _tipo_param(anot, nome):
    """anotação -> (tipo_opção, extras, conversor). Conversor resolve o valor cru da interação."""
    from . import canais, models
    origem = typing.get_origin(anot)
    if isinstance(anot, _ChoiceTipo):
        return {int: T_INT, float: T_NUM}.get(anot.type, T_STR), {}, None
    if isinstance(anot, _Range):
        t = {int: T_INT, float: T_NUM, str: T_STR}[anot.type]
        ex = ({"min_length": anot.min, "max_length": anot.max} if anot.type is str else {"min_value": anot.min, "max_value": anot.max})
        ex = {k: v for k, v in ex.items() if v is not None}
        return t, ex, None
    if origem is typing.Union or origem is _types.UnionType:
        args = [a for a in typing.get_args(anot) if a is not type(None)]
        if len(args) == 1: return _tipo_param(args[0], nome)
        if all(a in (models.User, models.Member) for a in args): return T_USER, {}, None
        if all(isinstance(a, type) and issubclass(a, (canais._CanalGuild,)) for a in args):
            ids = sorted({i for a in args for i in _CANAL_TIPOS.get(a, ())}); return T_CHAN, {"channel_types": ids} if ids else {}, None
        return T_MENT, {}, None
    if origem is typing.Literal:
        vals = typing.get_args(anot)
        t = T_INT if all(isinstance(v, int) and not isinstance(v, bool) for v in vals) else T_NUM if all(isinstance(v, (int, float)) for v in vals) else T_STR
        return t, {"choices": [{"name": str(v), "value": v} for v in vals]}, None
    if isinstance(anot, type) and issubclass(anot, enum.Enum):
        vals = list(anot)
        t = T_INT if all(isinstance(v.value, int) for v in vals) else T_STR
        return t, {"choices": [{"name": v.name, "value": v.value} for v in vals]}, lambda x: anot(x)
    if anot is str or anot is inspect.Parameter.empty or anot is None: return T_STR, {}, None
    if anot is int: return T_INT, {}, None
    if anot is float: return T_NUM, {}, None
    if anot is bool: return T_BOOL, {}, None
    if isinstance(anot, type):
        if issubclass(anot, (models.User, models.Member)): return T_USER, {}, None
        if issubclass(anot, models.Role): return T_ROLE, {}, None
        if issubclass(anot, models.Attachment): return T_ATT, {}, None
        if anot in _CANAL_TIPOS:
            ids = list(_CANAL_TIPOS[anot]); return T_CHAN, ({"channel_types": ids} if ids else {}), None
        if issubclass(anot, canais._CanalGuild): return T_CHAN, {}, None
    if callable(getattr(anot, "transform", None)): return T_STR, {}, None
    return T_STR, {}, None


def _canal_tipos():
    from . import canais
    return {canais.TextChannel: (0, 5), canais.VoiceChannel: (2,), canais.CategoryChannel: (4,), canais.Thread: (10, 11, 12),
            canais.ForumChannel: (15, 16), canais._CanalGuild: ()}
class _Lazy(dict):
    def __missing__(self, k):
        self.update(_canal_tipos()); return dict.__getitem__(self, k) if k in self else (_ for _ in ()).throw(KeyError(k))
    def __contains__(self, k): self.update(_canal_tipos()); return dict.__contains__(self, k)
    def get(self, k, d=None): self.update(_canal_tipos()); return dict.get(self, k, d)
_CANAL_TIPOS = _Lazy()


class Parameter:
    def __init__(self, nome, display, desc, tipo, obrigatorio, extras, default, conversor=None, anot=None):
        self.name, self.display_name, self.description, self.type = nome, display, desc, tipo
        self.required, self.extras, self.default, self.conversor, self.anot = obrigatorio, extras, default, conversor, anot
        self.choices: list[Choice] | None = None
        self.autocomplete: Callable | None = None
    def to_dict(self):
        d = {"type": self.type, "name": self.display_name, "description": self.description, "required": self.required}
        d.update(self.extras)
        if self.choices is not None: d["choices"] = [c.to_dict() for c in self.choices]
        if self.autocomplete is not None: d["autocomplete"] = True
        return d


def _params_de(func, binding_skip=1) -> list[Parameter]:
    sig = inspect.signature(func)
    try: hints = typing.get_type_hints(func, globalns=getattr(func, "__globals__", None), include_extras=False)
    except Exception: hints = {}
    ps = list(sig.parameters.values())
    skip = 1 + (1 if ps and ps[0].name == "self" else 0)         # (self,) interaction/ctx
    descs = getattr(func, "__discord_app_commands_param_description__", {})
    ren = getattr(func, "__discord_app_commands_param_rename__", {})
    out = []
    for p in ps[skip:]:
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD): continue
        anot = hints.get(p.name, p.annotation)
        t, ex, conv = _tipo_param(anot, p.name)
        obrig = p.default is inspect.Parameter.empty
        if typing.get_origin(anot) in (typing.Union, _types.UnionType) and type(None) in typing.get_args(anot): obrig = False
        par = Parameter(p.name, ren.get(p.name, p.name), descs.get(p.name, "…"), t, obrig, ex,
                        None if obrig else p.default, conv, anot)
        ch = getattr(func, "__discord_app_commands_param_choices__", {}).get(p.name)
        if ch is not None: par.choices = list(ch)
        ac = getattr(func, "__discord_app_commands_param_autocomplete__", {}).get(p.name)
        if ac is not None: par.autocomplete = ac
        out.append(par)
    return out


# ------------------------------------------------------------------ decoradores de metadados
def _meta(obj, chave, valor, mesclar=False):
    alvo = obj.callback if hasattr(obj, "_e_comando_app") else obj
    if hasattr(obj, "_e_comando_app") and chave in ("guild_only", "contexts", "installs", "default_perms", "nsfw"):
        setattr(obj, "_" + chave, valor); return obj
    if mesclar:
        atual = dict(getattr(alvo, chave, {})); atual.update(valor); valor = atual
    setattr(alvo, chave, valor)
    if hasattr(obj, "_e_comando_app"): obj._recarregar_params()
    return obj


def describe(**descs):
    def deco(f): return _meta(f, "__discord_app_commands_param_description__", descs, True)
    return deco
def rename(**nomes):
    def deco(f): return _meta(f, "__discord_app_commands_param_rename__", nomes, True)
    return deco
def choices(**ch):
    def deco(f): return _meta(f, "__discord_app_commands_param_choices__", {k: [c if isinstance(c, Choice) else Choice(name=str(c), value=c) for c in v] for k, v in ch.items()}, True)
    return deco
def autocomplete(**cbs):
    def deco(f): return _meta(f, "__discord_app_commands_param_autocomplete__", cbs, True)
    return deco
def guild_only(func=None):
    def deco(f): return _meta(f, "_guild_only", True) if not hasattr(f, "_e_comando_app") else _meta(f, "guild_only", True)
    return deco(func) if func is not None else deco
def allowed_contexts(guilds=None, dms=None, private_channels=None):
    ctx = [i for i, v in ((0, guilds), (1, dms), (2, private_channels)) if v]
    def deco(f): return _meta(f, "_contexts", ctx) if not hasattr(f, "_e_comando_app") else _meta(f, "contexts", ctx)
    return deco
def allowed_installs(guilds=None, users=None):
    inst = [i for i, v in ((0, guilds), (1, users)) if v]
    def deco(f): return _meta(f, "_installs", inst) if not hasattr(f, "_e_comando_app") else _meta(f, "installs", inst)
    return deco
def default_permissions(**perms):
    valor = Permissions(**perms).value
    def deco(f): return _meta(f, "_default_perms", valor) if not hasattr(f, "_e_comando_app") else _meta(f, "default_perms", valor)
    return deco
def check(predicate):
    def deco(f):
        alvo = f.callback if hasattr(f, "_e_comando_app") else f
        lst = list(getattr(alvo, "__discord_app_commands_checks__", [])); lst.append(predicate)
        alvo.__discord_app_commands_checks__ = lst
        if hasattr(f, "_e_comando_app"): f.checks = lst
        return f
    return deco


class _Checks:
    @staticmethod
    def has_permissions(**perms):
        falta = lambda it: [p for p, v in perms.items() if v and not getattr(it.permissions, p)]
        async def pred(interaction):
            f = falta(interaction)
            if f: raise MissingPermissions(f)
            return True
        return check(pred)
    @staticmethod
    def bot_has_permissions(**perms):
        async def pred(interaction):
            p = interaction.app_permissions
            f = [n for n, v in perms.items() if v and not getattr(p, n)]
            if f: raise BotMissingPermissions(f)
            return True
        return check(pred)
    @staticmethod
    def cooldown(rate, per, *, key=lambda i: i.user.id):
        usos: dict = {}
        async def pred(interaction):
            k = key(interaction); agora = time.monotonic(); lst = [t for t in usos.get(k, []) if agora - t < per]
            if len(lst) >= rate: raise CommandOnCooldown(None, per - (agora - lst[0]))
            lst.append(agora); usos[k] = lst; return True
        return check(pred)
    @staticmethod
    def has_role(item):
        async def pred(interaction):
            if not any((r.id == item if isinstance(item, int) else r.name == item) for r in getattr(interaction.user, "roles", [])): raise MissingRole(item)
            return True
        return check(pred)
checks = _Checks()


# ------------------------------------------------------------------ Command / Group
_NOVO = object()


class _BaseApp:
    _e_comando_app = True
    parent: Any = None

    @property
    def qualified_name(self): return (self.parent.qualified_name + " " if self.parent is not None else "") + self.name
    @property
    def root_parent(self):
        p = self
        while p.parent is not None: p = p.parent
        return p if p is not self else None


class Command(_BaseApp):
    def __init__(self, *, name, description="…", callback, parent=None, nsfw=False, auto_locale_strings=True, extras=None):
        self.name, self.description, self.callback, self.parent, self.nsfw = name, inspect.cleandoc(description or "…"), callback, parent, nsfw
        self.binding = None
        self.checks = list(getattr(callback, "__discord_app_commands_checks__", []))
        self._guild_only = getattr(callback, "_guild_only", None)
        self._contexts = getattr(callback, "_contexts", None)
        self._installs = getattr(callback, "_installs", None)
        self._default_perms = getattr(callback, "_default_perms", None)
        self.extras = extras or {}
        self.on_error = None
        self._recarregar_params()

    def _recarregar_params(self): self._params = _params_de(self.callback)
    @property
    def parameters(self): return self._params
    def get_parameter(self, nome): return next((p for p in self._params if p.display_name == nome or p.name == nome), None)
    def autocomplete(self, param):
        def deco(cb): self.get_parameter(param).autocomplete = cb; return cb
        return deco
    def error(self, fn): self.on_error = fn; return fn
    def check(self, p): self.checks.append(p); return p
    def _bind(self, cog, parent=None):
        c = copy.copy(self); c.binding = cog; c.parent = parent if parent is not None else self.parent; c.checks = list(self.checks); return c

    # gerado como o discord.py
    @property
    def _guild_only_efetivo(self):
        if self._guild_only is not None: return self._guild_only
        return self.parent._guild_only_efetivo if self.parent is not None and hasattr(self.parent, "_guild_only_efetivo") else False

    def _to_option(self):
        d = {"name": self.name, "description": self.description, "type": T_SUB}
        d["options"] = [p.to_dict() for p in sorted(self._params, key=lambda p: not p.required)]
        return d

    def to_dict(self, tree=None):
        d = {"name": self.name, "description": self.description, "type": 1, "options": [p.to_dict() for p in sorted(self._params, key=lambda p: not p.required)],
             "nsfw": self.nsfw, "dm_permission": not bool(self._guild_only),
             "default_member_permissions": self._default_perms,
             "contexts": self._contexts, "integration_types": self._installs}
        return d

    # execução
    async def _converter(self, interaction, par, valor):
        from . import models
        r = (interaction.data.get("resolved") or {})
        if par.type == T_USER:
            uid = str(valor)
            m = (r.get("members") or {}).get(uid); u = (r.get("users") or {}).get(uid)
            g = interaction.guild
            if g is not None and m is not None and u is not None:
                v = g._guardar_membro(m, u)
                if par.anot is not None and isinstance(par.anot, type) and par.anot is models.User: return v._user
                return v
            if u is not None: return interaction._state._user_de_payload(u)
            return None
        if par.type == T_ROLE: return interaction.guild.get_role(int(valor)) if interaction.guild else None
        if par.type == T_CHAN:
            return interaction.guild.get_channel(int(valor)) if interaction.guild else (interaction._state.get_channel(int(valor)))
        if par.type == T_ATT:
            a = (r.get("attachments") or {}).get(str(valor)); return models.Attachment(data=a, state=interaction._state) if a else None
        if par.type == T_MENT: return str(valor)
        if par.conversor: return par.conversor(valor)
        a = par.anot
        if typing.get_origin(a) in (typing.Union, _types.UnionType): a = next((x for x in typing.get_args(a) if x is not type(None)), a)
        if isinstance(a, _ChoiceTipo):
            nome = next((c.name for c in (par.choices or []) if c.value == valor), str(valor)); return Choice(name=nome, value=valor)
        return valor

    async def _montar_args(self, interaction, opcoes):
        por_nome = {o["name"]: o["value"] for o in opcoes if "value" in o}
        kwargs = {}
        for par in self._params:
            if par.display_name in por_nome:
                v = await self._converter(interaction, par, por_nome[par.display_name])
                if par.type == T_MENT: pass
                kwargs[par.name] = v
            elif par.required: kwargs[par.name] = None
            else: kwargs[par.name] = par.default
        return kwargs

    async def _checar(self, interaction):
        # Igual ao discord.py: checks do grupo RAIZ não valem para os subcomandos (cada um tem os seus);
        # só grupos aninhados (que têm pai) repassam os checks.
        cadeia = [self]
        p = self.parent
        while p is not None and getattr(p, "parent", None) is not None: cadeia.append(p); p = p.parent
        if self._guild_only_efetivo and interaction.guild_id is None: raise NoPrivateMessage()
        for c in reversed(cadeia):
            for pred in getattr(c, "checks", []):
                r = pred(interaction)
                if inspect.isawaitable(r): r = await r
                if not r: raise CheckFailure(f"Check falhou: {getattr(pred, '__name__', pred)}")
        if self.binding is not None:
            r = await self.binding.interaction_check(interaction)
            if not r: raise CheckFailure("interaction_check da cog falhou")

    async def _invocar(self, interaction, opcoes):
        interaction.command = self
        kwargs = await self._montar_args(interaction, opcoes)
        interaction.namespace = type("Namespace", (), kwargs)()
        interaction.kwargs = kwargs
        await self._checar(interaction)
        try:
            if self.binding is not None: await self.callback(self.binding, interaction, **kwargs)
            else: await self.callback(interaction, **kwargs)
        except AppCommandError: raise
        except Exception as e:  # noqa: BLE001
            raise CommandInvokeError(self, e) from e

    async def _autocompletar(self, interaction, opcoes, foco):
        par = self.get_parameter(foco["name"])
        if par is None or par.autocomplete is None: return []
        cb = par.autocomplete
        interaction.namespace = type("Namespace", (), {o["name"]: o.get("value") for o in opcoes})()
        r = await (cb(self.binding, interaction, foco.get("value", "")) if self.binding is not None and "self" in inspect.signature(cb).parameters else cb(interaction, foco.get("value", "")))
        return r


class Group(_BaseApp):
    def __init__(self, *, name=None, description="…", parent=None, guild_only=_NOVO, allowed_contexts=None, allowed_installs=None,
                 nsfw=False, default_permissions=None, extras=None):
        self.name = name or type(self).__name__.lower(); self.description = inspect.cleandoc(description or "…"); self.parent = parent; self.nsfw = nsfw
        self._guild_only = None if guild_only is _NOVO else guild_only
        self._contexts = None if allowed_contexts is None else [i for i, v in ((0, allowed_contexts.guild), (1, allowed_contexts.dm_channel), (2, allowed_contexts.private_channel)) if v]
        self._installs = None
        self._default_perms = None if default_permissions is None else default_permissions.value
        self._filhos: dict[str, Any] = {}
        self.checks: list = []; self.binding = None; self.on_error = None; self.extras = extras or {}
        for nome, v in list(vars(type(self)).items()):          # subclasses: comandos como métodos
            if isinstance(v, Command) or isinstance(v, Group):
                v.parent = self; self._filhos[v.name] = v
        if parent is not None and hasattr(parent, "_filhos"): parent._filhos[self.name] = self
    @property
    def commands(self): return list(self._filhos.values())
    def get_command(self, nome): return self._filhos.get(nome)
    def add_command(self, c, *, override=False): c.parent = self; self._filhos[c.name] = c
    def remove_command(self, nome): return self._filhos.pop(nome, None)
    def command(self, *, name=None, description="…", nsfw=False, auto_locale_strings=True, extras=None):
        def deco(f):
            c = Command(name=name or f.__name__, description=description if description is not None else "…", callback=f, parent=self, nsfw=nsfw, extras=extras)
            self._filhos[c.name] = c; return c
        return deco
    def group(self, *, name=None, description="…", nsfw=False, **kw):
        def deco(f):
            g = Group(name=name or f.__name__, description=description, parent=self, nsfw=nsfw); self._filhos[g.name] = g; return g
        return deco
    def error(self, fn): self.on_error = fn; return fn
    def check(self, p): self.checks.append(p); return p
    def interaction_check(self, i): return True
    @property
    def _guild_only_efetivo(self):
        if self._guild_only is not None: return self._guild_only
        return self.parent._guild_only_efetivo if self.parent is not None else False

    def _bind(self, cog, parent=None):
        g = copy.copy(self); g.binding = cog; g.parent = parent if parent is not None else self.parent
        g._filhos = {n: c._bind(cog, g) for n, c in self._filhos.items()}; g.checks = list(self.checks); return g

    def _to_option(self):
        return {"name": self.name, "description": self.description, "type": T_GROUP if self.parent is not None else T_SUB,
                "options": [c._to_option() for c in self._filhos.values()]}
    def to_dict(self, tree=None):
        return {"name": self.name, "description": self.description, "type": 1,
                "options": [c._to_option() for c in self._filhos.values()], "nsfw": self.nsfw,
                "dm_permission": not bool(self._guild_only), "default_member_permissions": self._default_perms,
                "contexts": self._contexts, "integration_types": self._installs}


class AppCommandContext:
    def __init__(self, guild=None, dm_channel=None, private_channel=None): self.guild, self.dm_channel, self.private_channel = guild, dm_channel, private_channel
class AppInstallationType: pass


def command(*, name=None, description="…", nsfw=False, auto_locale_strings=True, extras=None):
    def deco(f):
        if not inspect.iscoroutinefunction(f): raise TypeError("callback deve ser corrotina")
        return Command(name=name or f.__name__, description=description if description is not None else "…", callback=f, nsfw=nsfw, extras=extras)
    return deco


class ContextMenu(_BaseApp):
    @staticmethod
    def _inferir_tipo(callback) -> int:
        """Como o discord.py: o tipo vem da anotação do 2º parâmetro (Message → 3; Member/User → 2)."""
        try:
            params = [p for p in inspect.signature(callback).parameters.values()]
            alvo = params[1] if len(params) > 1 and params[0].name not in ("interaction",) and params[0].name in ("self", "cls") else (params[1] if len(params) > 1 else None)
            if alvo is not None:
                ann = alvo.annotation
                txt = ann if isinstance(ann, str) else getattr(ann, "__name__", "") or str(ann)
                if "Message" in str(txt): return 3
                if "Member" in str(txt) or "User" in str(txt): return 2
        except (TypeError, ValueError):
            pass
        return 3 if "message" in str(getattr(callback, "__name__", "")).lower() else 2

    def __init__(self, *, name, callback, type=None, nsfw=False, **kw):
        if type is None: type = self._inferir_tipo(callback)
        type = int(getattr(type, "value", type))
        self.name, self.callback, self.type, self.nsfw, self.parent, self.checks, self.binding = name, callback, type, nsfw, None, [], None
        self._guild_only = getattr(callback, "_guild_only", None); self._contexts = getattr(callback, "_contexts", None)
        self._installs = getattr(callback, "_installs", None); self._default_perms = None
    def to_dict(self, tree=None):
        return {"name": self.name, "type": self.type, "nsfw": self.nsfw, "dm_permission": not bool(self._guild_only),
                "default_member_permissions": None, "contexts": self._contexts, "integration_types": self._installs}
    async def _invocar(self, interaction, opcoes):
        alvo_id = interaction.data.get("target_id"); r = interaction.data.get("resolved") or {}
        if self.type == 2:
            u = (r.get("users") or {}).get(str(alvo_id)); m = (r.get("members") or {}).get(str(alvo_id))
            alvo = interaction.guild._guardar_membro(m, u) if interaction.guild and m and u else interaction._state._user_de_payload(u)
        else:
            from .models import Message
            md = (r.get("messages") or {}).get(str(alvo_id)); alvo = Message(state=interaction._state, channel=interaction.channel or interaction._canal_parcial(), data=md)
        await self.callback(interaction, alvo)


# ------------------------------------------------------------------ CommandTree
class CommandTree:
    def __init__(self, client, *, fallback_to_global=True, allowed_contexts=None, allowed_installs=None):
        self.client = client; self._globais: dict[str, Any] = {}; self._guilds: dict[int, dict] = {}
        self.on_error = self._erro_padrao; self.interaction_check = None
    async def _erro_padrao(self, interaction, error):
        import sys, traceback
        print(f"Erro ignorado no comando {getattr(interaction.command, 'name', '?')}:", file=sys.stderr)
        traceback.print_exception(type(error), error, error.__traceback__)

    def add_command(self, c, *, guild=None, guilds=None, override=False):
        alvos = [guild] if guild is not None else list(guilds or [])
        if not alvos:
            if c.name in self._globais and not override and getattr(self._globais[c.name], "_tipo_ctx", None) == getattr(c, "_tipo_ctx", None): raise CommandAlreadyRegistered(c.name)
            self._globais[c.name if not isinstance(c, ContextMenu) else f"{c.name}:{c.type}"] = c
        for g in alvos: self._guilds.setdefault(getattr(g, "id", g), {})[c.name] = c
    def remove_command(self, nome, *, guild=None, type=None):
        d = self._globais if guild is None else self._guilds.get(getattr(guild, "id", guild), {})
        return d.pop(nome, None)
    def get_command(self, nome, *, guild=None, type=None):
        d = self._globais if guild is None else self._guilds.get(getattr(guild, "id", guild), {})
        return d.get(nome)
    def get_commands(self, *, guild=None, type=None):
        d = self._globais if guild is None else self._guilds.get(getattr(guild, "id", guild), {})
        return list(d.values())
    def walk_commands(self, *, guild=None, type=None):
        def rec(c):
            if isinstance(c, Group):
                for f in c.commands: yield from rec(f)
            else: yield c
        for c in self.get_commands(guild=guild): yield from rec(c)
    def clear_commands(self, *, guild=None, type=None):
        (self._globais if guild is None else self._guilds.setdefault(getattr(guild, "id", guild), {})).clear()
    def copy_global_to(self, *, guild):
        self._guilds.setdefault(getattr(guild, "id", guild), {}).update(self._globais)
    def command(self, *, name=None, description="…", nsfw=False, guild=None, guilds=None, **kw):
        def deco(f):
            c = Command(name=name or f.__name__, description=description, callback=f, nsfw=nsfw); self.add_command(c, guild=guild, guilds=guilds); return c
        return deco
    def context_menu(self, *, name=None, nsfw=False, guild=None, guilds=None, **kw):
        def deco(f):
            c = ContextMenu(name=name or f.__name__, callback=f, type=None, nsfw=nsfw); self.add_command(c, guild=guild, guilds=guilds); return c
        return deco

    def _payload(self, cmds): return [c.to_dict(self) for c in cmds]

    async def sync(self, *, guild=None):
        """PUT /applications/{id}/commands (bulk overwrite) — a mesma chamada do discord.py."""
        from .models import _req
        app = self.client.application_id
        if guild is None: caminho = f"/applications/{app}/commands"; cmds = list(self._globais.values())
        else: caminho = f"/applications/{app}/guilds/{getattr(guild, 'id', guild)}/commands"; cmds = list(self._guilds.get(getattr(guild, 'id', guild), {}).values())
        d = await _req(self.client, "PUT", caminho, json=self._payload(cmds))
        return [_Registrado(x) for x in (d or [])]

    async def fetch_commands(self, *, guild=None):
        from .models import _req
        caminho = f"/applications/{self.client.application_id}/commands" if guild is None else f"/applications/{self.client.application_id}/guilds/{guild.id}/commands"
        return [_Registrado(x) for x in await _req(self.client, "GET", caminho)]

    def _achar(self, interaction):
        nome = interaction.data.get("name"); gid = interaction.guild_id
        tipo = interaction.data.get("type", 1)
        if tipo in (2, 3): return self._globais.get(f"{nome}:{tipo}") or (self._guilds.get(gid, {}).get(nome))
        return (self._guilds.get(gid, {}).get(nome) if gid else None) or self._globais.get(nome)

    @staticmethod
    def _descer(cmd, opcoes):
        """Resolve subcomandos/grupos a partir das opções da interação."""
        while isinstance(cmd, Group) and opcoes:
            o = opcoes[0]
            if o.get("type") not in (T_SUB, T_GROUP): break
            filho = cmd.get_command(o["name"])
            if filho is None: raise CommandNotFound(o["name"], [cmd.name])
            cmd, opcoes = filho, o.get("options", [])
        return cmd, opcoes

    async def _despachar(self, interaction):
        raiz = self._achar(interaction)
        if raiz is None:
            await self.on_error(interaction, CommandNotFound(interaction.data.get("name", "?"))); return
        try:
            cmd, opcoes = self._descer(raiz, interaction.data.get("options", []))
            if interaction.type_id == 4:
                foco = next((o for o in opcoes if o.get("focused")), None)
                if foco is None or not isinstance(cmd, Command): return
                esc = await cmd._autocompletar(interaction, opcoes, foco)
                await interaction.response.autocomplete([c if isinstance(c, Choice) else Choice(name=str(c), value=c) for c in esc]); return
            if isinstance(cmd, Group): return
            if self.interaction_check is not None:
                r = self.interaction_check(interaction)
                if inspect.isawaitable(r): r = await r
                if not r: raise CheckFailure("interaction_check da tree falhou")
            await cmd._invocar(interaction, opcoes)
        except Exception as e:  # noqa: BLE001
            erro = e if isinstance(e, AppCommandError) else CommandInvokeError(getattr(interaction, "command", None), e)
            cmd_atual = getattr(interaction, "command", None)
            handler = getattr(cmd_atual, "on_error", None)
            cog = getattr(cmd_atual, "binding", None)
            if cog is None and cmd_atual is not None:
                p = getattr(cmd_atual, "parent", None)
                while p is not None and cog is None: cog = getattr(p, "binding", None); p = getattr(p, "parent", None)
            from .cog import Cog as _Cog
            cog_trata = cog is not None and type(cog).cog_app_command_error is not _Cog.cog_app_command_error
            try:
                if handler is not None: r = handler(interaction, erro)
                elif cog_trata:
                    try: r = cog.cog_app_command_error(interaction, erro)
                    except Exception: r = self.on_error(interaction, erro)
                else: r = self.on_error(interaction, erro)
                if inspect.isawaitable(r): await r
            except Exception: import traceback; traceback.print_exc()
            if handler is None and not cog_trata and self.on_error == self._erro_padrao: self.client.dispatch("app_command_error", interaction, erro)


class CommandAlreadyRegistered(AppCommandError):
    def __init__(self, name, guild_id=None): super().__init__(f"Comando {name!r} já registrado")


class _Registrado:
    def __init__(self, d): self.id, self.name, self._d = int(d["id"]), d["name"], d
