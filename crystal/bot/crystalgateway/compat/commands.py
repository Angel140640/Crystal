"""discord.ext.commands compatível: Context, Command/Group, hybrid, checks, conversores, erros e mixin do Bot."""
from __future__ import annotations

import asyncio
import copy
import enum
import types as _types
import inspect
import re
import time
import typing
from typing import Any

from . import app_commands as ac
from .app_commands import AppCommandError, T_SUB
from .errors import DiscordException
from .permissions import Permissions

# ------------------------------------------------------------------ erros
class CommandError(DiscordException):
    def __init__(self, message=None, *args): super().__init__(message or "erro de comando", *args)
class UserInputError(CommandError): pass
class CommandNotFound(CommandError): pass
class MissingRequiredArgument(UserInputError):
    def __init__(self, param): self.param = param; super().__init__(f"{param.name} é um argumento obrigatório que está faltando.")
class TooManyArguments(UserInputError): pass
class BadArgument(UserInputError): pass
class ArgumentParsingError(UserInputError): pass
class BadUnionArgument(UserInputError): pass
class CheckFailure(CommandError): pass
class CheckAnyFailure(CheckFailure): pass
class PrivateMessageOnly(CheckFailure): pass
class NoPrivateMessage(CheckFailure):
    def __init__(self, message=None): super().__init__(message or "Este comando não pode ser usado em mensagens privadas.")
class NotOwner(CheckFailure): pass
class DisabledCommand(CommandError): pass
class MissingPermissions(CheckFailure):
    def __init__(self, missing, *a): self.missing_permissions = missing; super().__init__("Você não tem as permissões: " + ", ".join(missing))
class BotMissingPermissions(CheckFailure):
    def __init__(self, missing, *a): self.missing_permissions = missing; super().__init__("Eu não tenho as permissões: " + ", ".join(missing))
class MissingRole(CheckFailure):
    def __init__(self, item): self.missing_role = item; super().__init__(f"Cargo necessário: {item}")
class MissingAnyRole(CheckFailure):
    def __init__(self, items): self.missing_roles = items; super().__init__("Cargo necessário")
class CommandInvokeError(CommandError):
    def __init__(self, e): self.original = e; super().__init__(f"Erro no comando: {e}")
class HybridCommandError(CommandError):
    def __init__(self, e): self.original = e; super().__init__(f"Erro no comando híbrido: {e}")
class ConversionError(CommandError):
    def __init__(self, converter, original): self.converter, self.original = converter, original; super().__init__(str(original))
class ClientException(DiscordException): pass
class CommandRegistrationError(ClientException):
    def __init__(self, name, *, alias_conflict=False): super().__init__(f"O comando {name!r} já existe")
class ExtensionError(DiscordException): pass
class ExtensionNotFound(ExtensionError): pass
class ExtensionAlreadyLoaded(ExtensionError): pass
class ExtensionNotLoaded(ExtensionError): pass
class NoEntryPointError(ExtensionError): pass
class ExtensionFailed(ExtensionError): pass
class CommandOnCooldown(CommandError):
    def __init__(self, cooldown, retry_after, type): self.cooldown, self.retry_after, self.type = cooldown, retry_after, type; super().__init__(f"Em cooldown. Tente em {retry_after:.2f}s")
class MaxConcurrencyReached(CommandError): pass
TransformerError = ac.TransformerError
AppCommandError = ac.AppCommandError


class BucketType(enum.Enum):
    default = 0; user = 1; guild = 2; channel = 3; member = 4; category = 5; role = 6
    def get_key(self, ctx):
        if self is BucketType.user: return ctx.author.id
        if self is BucketType.guild: return (ctx.guild or ctx.author).id
        if self is BucketType.channel: return ctx.channel.id
        if self is BucketType.member: return ((ctx.guild and ctx.guild.id), ctx.author.id)
        if self is BucketType.category: return (getattr(ctx.channel, "category", None) or ctx.channel).id
        if self is BucketType.role: return (getattr(ctx.author, "top_role", ctx.author)).id
        return 0


# ------------------------------------------------------------------ Context
class Context:
    def __init__(self, *, message=None, bot=None, view=None, args=None, kwargs=None, prefix=None, command=None,
                 invoked_with=None, invoked_parents=None, invoked_subcommand=None, subcommand_passed=None,
                 command_failed=False, current_parameter=None, interaction=None):
        self.message, self.bot, self.view = message, bot, view
        self.args, self.kwargs = args or [], kwargs or {}
        self.prefix, self.command, self.invoked_with = prefix, command, invoked_with
        self.invoked_parents = invoked_parents or []; self.invoked_subcommand = invoked_subcommand
        self.subcommand_passed = subcommand_passed; self.command_failed = command_failed
        self.current_parameter = current_parameter; self.interaction = interaction
        self.current_argument = None; self._tipo_resp = None
        self.author = interaction.user if interaction is not None else (message.author if message else None)
        self.guild = interaction.guild if interaction is not None else (message.guild if message else None)
        self._canal = None
        if interaction is None and message is not None: self._canal = message.channel

    @property
    def channel(self):
        if self.interaction is not None: return self.interaction.channel or self.interaction._canal_parcial()
        return self._canal
    @property
    def me(self): return self.guild.me if self.guild else self.bot.user
    @property
    def permissions(self): return self.channel.permissions_for(self.author) if self.guild else Permissions.text()
    @property
    def bot_permissions(self): return self.channel.permissions_for(self.me) if self.guild and self.me else Permissions.text()
    @property
    def cog(self): return getattr(self.command, "cog", None)
    @property
    def valid(self): return self.prefix is not None and self.command is not None
    @property
    def clean_prefix(self): return (self.prefix or "").strip()
    @property
    def clean_content(self): return getattr(self.message, "content", "")
    @property
    def voice_client(self): return None
    @property
    def created_at(self): return self.message.created_at if self.message else self.interaction.created_at
    @property
    def typing_(self): return self.channel.typing()
    def typing(self, *, ephemeral=False): return self.channel.typing()

    async def send(self, content=None, **kw):
        if self.interaction is not None:
            i = self.interaction
            kw.pop("mention_author", None); kw.pop("reference", None)
            if not i.response.is_done():
                r = await i.response.send_message(content, **kw)
                if r.resource is not None: return r.resource
                return await i.original_response()
            return await i.followup.send(content, **kw)
        kw.pop("ephemeral", None)
        return await self.channel.send(content, **kw)

    async def reply(self, content=None, **kw):
        if self.interaction is not None: return await self.send(content, **kw)
        kw.pop("ephemeral", None)
        return await self.message.reply(content, **kw)

    async def defer(self, *, ephemeral=False):
        if self.interaction is not None:
            if not self.interaction.response.is_done(): await self.interaction.response.defer(ephemeral=ephemeral)
        else:
            await self.channel.trigger_typing()

    async def invoke(self, cmd, /, *args, **kwargs):
        return await cmd.callback(cmd.cog, self, *args, **kwargs) if getattr(cmd, "cog", None) is not None else await cmd.callback(self, *args, **kwargs)
    async def reinvoke(self, *, call_hooks=False, restart=True): await self.command.invoke(self)
    async def fetch_message(self, i): return await self.channel.fetch_message(i)
    async def message_reference(self): return None


# ------------------------------------------------------------------ vista de texto + conversores
_ASPAS = {'"': '"', "'": "'", "“": "”", "‘": "’", "«": "»", "「": "」"}
_ESPACOS = " \t\r\n"


class View:
    def __init__(self, texto: str): self.buf, self.index, self.end, self.previous = texto, 0, len(texto), 0
    @property
    def eof(self): return self.index >= self.end
    def skip_ws(self):
        while self.index < self.end and self.buf[self.index] in _ESPACOS: self.index += 1
    def read_rest(self): r = self.buf[self.index:]; self.index = self.end; return r
    def get_word(self):
        self.skip_ws(); ini = self.index
        while self.index < self.end and self.buf[self.index] not in _ESPACOS: self.index += 1
        return self.buf[ini:self.index]
    def get_quoted_word(self):
        self.skip_ws()
        if self.eof: return None
        c = self.buf[self.index]
        if c in _ASPAS:
            fim = _ASPAS[c]; j = self.index + 1; out = []
            while j < self.end:
                ch = self.buf[j]
                if ch == "\\" and j + 1 < self.end: out.append(self.buf[j + 1]); j += 2; continue
                if ch == fim and (j + 1 == self.end or self.buf[j + 1] in _ESPACOS): self.index = j + 1; return "".join(out)
                out.append(ch); j += 1
            raise ArgumentParsingError("Aspas sem fechamento.")
        return self.get_word()


_ID = re.compile(r"([0-9]{15,20})$")
_MENCAO = lambda pref: re.compile(rf"<{pref}([0-9]{{15,20}})>$")


async def _conv_membro(ctx, arg):
    g = ctx.guild
    m = _MENCAO("@!?").match(arg) or _ID.match(arg)
    if g is None: raise BadArgument(f'Membro "{arg}" não encontrado.')
    if m:
        r = g.get_member(int(m.group(1)))
        if r is None:
            try: r = await g.fetch_member(int(m.group(1)))
            except Exception: r = None
        if r: return r
    else:
        a = arg.lstrip("@").lower()
        for x in g.members:
            if x.name.lower() == a or (x.nick or "").lower() == a or (x.global_name or "").lower() == a or str(x).lower() == a: return x
    raise BadArgument(f'Membro "{arg}" não encontrado.')

async def _conv_usuario(ctx, arg):
    m = _MENCAO("@!?").match(arg) or _ID.match(arg)
    if m:
        i = int(m.group(1)); u = ctx.bot.get_user(i)
        if u is None:
            try: u = await ctx.bot.fetch_user(i)
            except Exception: u = None
        if u: return u
    else:
        if ctx.guild:
            try: return (await _conv_membro(ctx, arg))._user
            except BadArgument: pass
    raise BadArgument(f'Usuário "{arg}" não encontrado.')

async def _conv_cargo(ctx, arg):
    if ctx.guild is None: raise NoPrivateMessage()
    m = _MENCAO("@&").match(arg) or _ID.match(arg)
    r = ctx.guild.get_role(int(m.group(1))) if m else next((x for x in ctx.guild.roles if x.name == arg), None)
    if r is None: raise BadArgument(f'Cargo "{arg}" não encontrado.')
    return r

def _fazer_conv_canal(tipo):
    async def conv(ctx, arg):
        if ctx.guild is None: raise NoPrivateMessage()
        m = _MENCAO("#").match(arg) or _ID.match(arg)
        c = ctx.guild.get_channel(int(m.group(1))) if m else next((x for x in ctx.guild.channels if x.name == arg.lstrip("#")), None)
        if c is None or not isinstance(c, tipo): raise BadArgument(f'Canal "{arg}" não encontrado.')
        return c
    return conv

_VERDADEIRO = {"y", "yes", "on", "true", "t", "1", "enable", "enabled", "sim", "s"}
_FALSO = {"n", "no", "off", "false", "f", "0", "disable", "disabled", "nao", "não"}


async def _converter(ctx, param_nome, anot, arg: str):
    from . import canais, models
    origem = typing.get_origin(anot)
    if origem is typing.Union or origem is _types.UnionType:
        args = typing.get_args(anot); nn = [a for a in args if a is not type(None)]
        erros = []
        for a in nn:
            try: return await _converter(ctx, param_nome, a, arg)
            except (BadArgument, NoPrivateMessage) as e: erros.append(e)
        if type(None) in args: raise erros[-1] if erros else BadArgument()
        raise BadUnionArgument(f'Não consegui converter "{param_nome}"')
    if origem is typing.Literal:
        for v in typing.get_args(anot):
            if str(v) == arg: return v
            try:
                if type(v)(arg) == v: return v
            except Exception: pass
        raise BadArgument(f"{param_nome} deve ser um de {typing.get_args(anot)}")
    if isinstance(anot, ac._Range):
        v = await _converter(ctx, param_nome, anot.type, arg)
        n = len(v) if isinstance(v, str) else v
        if (anot.min is not None and n < anot.min) or (anot.max is not None and n > anot.max):
            raise BadArgument(f"{param_nome} deve estar entre {anot.min} e {anot.max}")
        return v
    if anot is inspect.Parameter.empty or anot is str or anot is None: return arg
    if anot is int:
        try: return int(arg)
        except ValueError: raise BadArgument(f'"{arg}" não é um número inteiro válido.') from None
    if anot is float:
        try: return float(arg)
        except ValueError: raise BadArgument(f'"{arg}" não é um número válido.') from None
    if anot is bool:
        a = arg.lower()
        if a in _VERDADEIRO: return True
        if a in _FALSO: return False
        raise BadArgument(f"{arg} não é um valor booleano reconhecido.")
    if isinstance(anot, type) and issubclass(anot, enum.Enum):
        for m in anot:
            if m.name.lower() == arg.lower() or str(m.value) == arg: return m
        raise BadArgument(f"{arg} não é um valor válido.")
    if isinstance(anot, type):
        if issubclass(anot, models.Member): return await _conv_membro(ctx, arg)
        if issubclass(anot, models.User): return await _conv_usuario(ctx, arg)
        if issubclass(anot, models.Role): return await _conv_cargo(ctx, arg)
        if issubclass(anot, canais._CanalGuild): return await _fazer_conv_canal(anot)(ctx, arg)
        if hasattr(anot, "convert"):
            return await anot().convert(ctx, arg) if inspect.iscoroutinefunction(anot.convert) else anot().convert(ctx, arg)
    return arg


class Converter:
    async def convert(self, ctx, argument): raise NotImplementedError
class MemberConverter(Converter):
    async def convert(self, ctx, a): return await _conv_membro(ctx, a)
class UserConverter(Converter):
    async def convert(self, ctx, a): return await _conv_usuario(ctx, a)
class RoleConverter(Converter):
    async def convert(self, ctx, a): return await _conv_cargo(ctx, a)
class TextChannelConverter(Converter):
    async def convert(self, ctx, a):
        from .canais import TextChannel
        return await _fazer_conv_canal(TextChannel)(ctx, a)
class Greedy:
    def __class_getitem__(cls, item): return typing.List[item]
class clean_content(Converter):
    async def convert(self, ctx, a): return a
Context.__class_getitem__ = classmethod(lambda cls, item: cls)


# ------------------------------------------------------------------ Command / Group (prefixo)
class Cooldown:
    def __init__(self, rate, per): self.rate, self.per = rate, per; self._usos: dict[Any, list[float]] = {}
    def update(self, key):
        agora = time.monotonic(); l = [t for t in self._usos.get(key, []) if agora - t < self.per]
        if len(l) >= self.rate: return self.per - (agora - l[0])
        l.append(agora); self._usos[key] = l; return None
    def __deepcopy__(self, memo): return self


class Command:
    def __init__(self, func, **attrs):
        self.callback = func
        self.name = attrs.get("name") or func.__name__
        self.aliases = list(attrs.get("aliases", []))
        self.description = inspect.cleandoc(attrs.get("description") or "")
        self.help = attrs.get("help") or inspect.getdoc(func) or ""
        self.brief, self.usage, self.hidden = attrs.get("brief"), attrs.get("usage"), attrs.get("hidden", False)
        self.enabled = attrs.get("enabled", True)
        self.rest_is_raw = attrs.get("rest_is_raw", False)
        self.ignore_extra = attrs.get("ignore_extra", True)
        self.checks = list(getattr(func, "__commands_checks__", []))
        self.cooldown_cfg = getattr(func, "__commands_cooldown__", None)
        self.cog = None; self.parent = None; self.on_error = None
        self._params = self._ler_params()
        self.extras = attrs.get("extras", {})
        self.invoke_without_command = False

    def _ler_params(self):
        sig = inspect.signature(self.callback)
        try: hints = typing.get_type_hints(self.callback, globalns=getattr(self.callback, "__globals__", None))
        except Exception: hints = {}
        ps = list(sig.parameters.values()); skip = 2 if ps and ps[0].name == "self" else 1
        r = []
        for p in ps[skip:]: r.append((p, hints.get(p.name, p.annotation)))
        return r

    @property
    def params(self): return {p.name: p for p, _ in self._params}
    @property
    def clean_params(self): return self.params
    @property
    def qualified_name(self): return (self.parent.qualified_name + " " if self.parent else "") + self.name
    @property
    def full_parent_name(self): return self.parent.qualified_name if self.parent else ""
    @property
    def parents(self):
        r, p = [], self.parent
        while p: r.append(p); p = p.parent
        return r
    @property
    def root_parent(self): return self.parents[-1] if self.parents else None
    @property
    def cog_name(self): return type(self.cog).__cog_name__ if self.cog else None
    @property
    def signature(self): return " ".join(f"<{p.name}>" if p.default is p.empty else f"[{p.name}]" for p, _ in self._params)
    def is_on_cooldown(self, ctx): return False
    def error(self, fn): self.on_error = fn; return fn
    def before_invoke(self, fn): self._antes = fn; return fn
    def after_invoke(self, fn): self._depois = fn; return fn
    def add_check(self, f): self.checks.append(f)
    def remove_check(self, f): self.checks.remove(f)
    def __call__(self, *a, **kw): return self.callback(self.cog, *a, **kw) if self.cog is not None else self.callback(*a, **kw)

    def _bind(self, cog, parent=None):
        c = copy.copy(self); c.cog = cog
        if parent is not None: c.parent = parent
        c.checks = list(self.checks)
        c.cooldown = Cooldown(*self.cooldown_cfg[:2]) if self.cooldown_cfg else None
        return c
    cooldown = None

    async def can_run(self, ctx):
        bot_ok = await ctx.bot.can_run(ctx) if hasattr(ctx.bot, "can_run") else True
        if not bot_ok: raise CheckFailure("check global falhou")
        if self.cog is not None:
            r = self.cog.cog_check(ctx)
            if inspect.isawaitable(r): r = await r
            if not r: raise CheckFailure("cog_check falhou")
        for pred in self.checks:
            r = pred(ctx)
            if inspect.isawaitable(r): r = await r
            if not r: raise CheckFailure(f"Check falhou: {getattr(pred, '__name__', pred)}")
        return True

    async def prepare(self, ctx):
        ctx.command = self
        if not self.enabled: raise DisabledCommand(f"{self.name} está desativado")
        await self.can_run(ctx)
        if self.cooldown is not None and self.cooldown_cfg:
            tipo = self.cooldown_cfg[2] if len(self.cooldown_cfg) > 2 else BucketType.default
            esp = self.cooldown.update(tipo.get_key(ctx))
            if esp is not None: raise CommandOnCooldown(self.cooldown, esp, tipo)

    async def _parse(self, ctx, view: View):
        args, kwargs = [], {}
        for p, anot in self._params:
            ctx.current_parameter = p
            if p.kind is p.VAR_POSITIONAL:
                while not view.eof:
                    w = view.get_quoted_word()
                    if w is None: break
                    args.append(await _converter(ctx, p.name, anot, w))
                break
            if p.kind is p.KEYWORD_ONLY and not p.name.startswith("_"):
                view.skip_ws(); rest = view.read_rest().strip()
                if not rest:
                    if p.default is p.empty: raise MissingRequiredArgument(p)
                    kwargs[p.name] = p.default; continue
                kwargs[p.name] = await _converter(ctx, p.name, anot, rest) if anot not in (inspect.Parameter.empty, str) else rest
                continue
            view.skip_ws()
            antes = view.index
            w = view.get_quoted_word()
            if w is None or w == "" and view.eof and antes == view.index and view.index >= view.end and w == "":
                if p.default is p.empty:
                    if typing.get_origin(anot) in (typing.Union, _types.UnionType) and type(None) in typing.get_args(anot): args.append(None); continue
                    raise MissingRequiredArgument(p)
                args.append(p.default); continue
            try: v = await _converter(ctx, p.name, anot, w)
            except (BadArgument, BadUnionArgument):
                if p.default is not p.empty or (typing.get_origin(anot) is typing.Union and type(None) in typing.get_args(anot)):
                    view.index = antes; args.append(None if p.default is p.empty else p.default); continue
                raise
            args.append(v)
        return args, kwargs

    async def invoke(self, ctx):
        await self.prepare(ctx)
        ctx.args, ctx.kwargs = [], {}
        args, kwargs = await self._parse(ctx, ctx.view)
        ctx.args, ctx.kwargs = [ctx, *args], kwargs
        await self._rodar(ctx, args, kwargs)

    async def _rodar(self, ctx, args, kwargs):
        if self.cog is not None: await self.cog.cog_before_invoke(ctx)
        try:
            if self.cog is not None: await self.callback(self.cog, ctx, *args, **kwargs)
            else: await self.callback(ctx, *args, **kwargs)
        except CommandError: raise
        except asyncio.CancelledError: raise
        except Exception as e:  # noqa: BLE001
            raise (HybridCommandError(e) if ctx.interaction is not None else CommandInvokeError(e)) from e
        finally:
            if self.cog is not None: await self.cog.cog_after_invoke(ctx)
        if self.parent is None and hasattr(ctx.bot, "dispatch"): ctx.bot.dispatch("command_completion", ctx)

    def __repr__(self): return f"<Command {self.qualified_name!r}>"


class Group(Command):
    def __init__(self, func, **attrs):
        super().__init__(func, **attrs)
        self.invoke_without_command = attrs.get("invoke_without_command", False)
        self.case_insensitive = attrs.get("case_insensitive", False)
        self.all_commands: dict[str, Command] = {}

    @property
    def commands(self): return list({id(c): c for c in self.all_commands.values()}.values())
    def walk_commands(self):
        for c in self.commands:
            yield c
            if isinstance(c, Group): yield from c.walk_commands()
    def get_command(self, nome):
        if " " in nome:
            p, _, r = nome.partition(" "); c = self.get_command(p)
            return c.get_command(r) if isinstance(c, Group) else None
        return self.all_commands.get(nome.lower() if self.case_insensitive else nome)
    def add_command(self, c):
        c.parent = self
        for n in (c.name, *c.aliases):
            n = n.lower() if self.case_insensitive else n
            if n in self.all_commands: raise CommandRegistrationError(n)
            self.all_commands[n] = c
    def remove_command(self, nome):
        c = self.all_commands.pop(nome, None)
        if c:
            for n in [k for k, v in self.all_commands.items() if v is c]: self.all_commands.pop(n)
        return c
    def command(self, *a, **kw):
        def deco(f): c = _criar(Command, f, a, kw); self.add_command(c); return c
        return deco
    def group(self, *a, **kw):
        def deco(f): c = _criar(Group, f, a, kw); self.add_command(c); return c
        return deco

    def _bind(self, cog, parent=None):
        g = super()._bind(cog, parent); g.all_commands = {}
        vistos = {}
        for n, c in self.all_commands.items():
            if id(c) not in vistos: vistos[id(c)] = c._bind(cog, g); vistos[id(c)].parent = g
            g.all_commands[n] = vistos[id(c)]
        return g

    async def invoke(self, ctx):
        early = not self.invoke_without_command
        if early: await self.prepare(ctx)
        view = ctx.view; anterior = view.index; view.skip_ws(); gatilho = view.get_word()
        ctx.invoked_subcommand = None
        if gatilho:
            ctx.subcommand_passed = gatilho
            ctx.invoked_subcommand = self.all_commands.get(gatilho.lower() if self.case_insensitive else gatilho)
        if early:
            ctx.args, ctx.kwargs = [], {}
            a, k = await self._parse(ctx, View("")); ctx.args = [ctx, *a]
            await self._rodar(ctx, a, k)
        ctx.invoked_parents.append(ctx.invoked_with)
        if gatilho and ctx.invoked_subcommand:
            ctx.invoked_with = gatilho; await ctx.invoked_subcommand.invoke(ctx)
        elif not early:
            view.index = anterior
            await Command.invoke(self, ctx)


def _criar(cls, f, a, kw):
    if not inspect.iscoroutinefunction(f): raise TypeError("callback deve ser corrotina")
    if a: kw = {"name": a[0], **kw}
    return cls(f, **kw)

def command(name=None, **attrs):
    def deco(f): return _criar(Command, f, (name,) if name else (), attrs)
    return deco
def group(name=None, **attrs):
    def deco(f): return _criar(Group, f, (name,) if name else (), attrs)
    return deco


# ------------------------------------------------------------------ híbridos
class _AppHibrido(ac.Command):
    """Comando de barra que reaproveita o callback com Context; checagens de prefixo valem para os dois lados."""
    hybrid = None

    async def _invocar(self, interaction, opcoes):
        interaction.command = self
        kwargs = await self._montar_args(interaction, opcoes)
        interaction.namespace = type("Namespace", (), kwargs)(); interaction.kwargs = kwargs
        await self._checar(interaction)
        h = self.hybrid
        ctx = await interaction._state.get_context(interaction)
        ctx.command = h; ctx.invoked_with = h.name; ctx.prefix = "/"
        ctx.args, ctx.kwargs = [ctx], {}
        try:
            await h.prepare(ctx)
            ctx.kwargs = kwargs
            await h._rodar(ctx, [], kwargs)
        except CommandError as e:                      # híbridos: erros vão para on_command_error (ctx), como no discord.py
            ctx.command_failed = True
            interaction._state.dispatch("command_error", ctx, e)

    def _bind(self, cog, parent=None):
        c = super()._bind(cog, parent); return c


class HybridCommand(Command):
    def __init__(self, func, **attrs):
        super().__init__(func, **attrs)
        self.with_app_command = attrs.get("with_app_command", True)
        self.app_command = None
        if self.with_app_command:
            self.app_command = _AppHibrido(name=self.name, description=self.description or attrs.get("description") or "…", callback=func, nsfw=attrs.get("nsfw", False))
            self.app_command.hybrid = self
    def autocomplete(self, param):
        """@hibrido.autocomplete("param") — delega ao comando slash."""
        def deco(cb):
            if self.app_command is None: raise TypeError("comando híbrido sem app_command não tem autocomplete")
            self.app_command.autocomplete(param)(cb); return cb
        return deco
    def _bind(self, cog, parent=None):
        c = super()._bind(cog, parent)
        if self.app_command is not None:
            c.app_command = self.app_command._bind(cog, parent.app_command if parent is not None and getattr(parent, "app_command", None) is not None else None)
            c.app_command.hybrid = c
        return c


class HybridGroup(Group):
    def __init__(self, func, **attrs):
        super().__init__(func, **attrs)
        self.with_app_command = attrs.get("with_app_command", True)
        self.app_command = ac.Group(name=self.name, description=self.description or "…", guild_only=getattr(func, "_guild_only", ac._NOVO) if getattr(func, "_guild_only", None) is not None else ac._NOVO) if self.with_app_command else None
        if self.app_command is not None:
            self.app_command._contexts = getattr(func, "_contexts", None); self.app_command._installs = getattr(func, "_installs", None)
            self.app_command._default_perms = getattr(func, "_default_perms", None)
            self.app_command.checks = list(getattr(func, "__discord_app_commands_checks__", []))
    def add_command(self, c):
        super().add_command(c)
        if self.app_command is not None and getattr(c, "app_command", None) is not None:
            self.app_command.add_command(c.app_command)
    def command(self, *a, **kw):
        def deco(f): c = _criar(HybridCommand, f, a, kw); self.add_command(c); return c
        return deco
    def group(self, *a, **kw):
        def deco(f): c = _criar(HybridGroup, f, a, kw); self.add_command(c); return c
        return deco
    def _bind(self, cog, parent=None):
        g = Group._bind(self, cog, parent)
        if self.app_command is not None:
            g.app_command = copy.copy(self.app_command); g.app_command.binding = cog
            g.app_command.parent = parent.app_command if parent is not None and getattr(parent, "app_command", None) is not None else None
            g.app_command._filhos = {}
            for c in g.commands:
                if getattr(c, "app_command", None) is not None:
                    g.app_command._filhos[c.name] = c.app_command; c.app_command.parent = g.app_command
        return g


def hybrid_command(name=None, **attrs):
    def deco(f): return _criar(HybridCommand, f, (name,) if name else (), attrs)
    return deco
def hybrid_group(name=None, **attrs):
    def deco(f): return _criar(HybridGroup, f, (name,) if name else (), attrs)
    return deco


# ------------------------------------------------------------------ checks (aplicados no callback ou no comando)
def check(predicate):
    def deco(f):
        alvo = f.callback if isinstance(f, Command) else f
        lst = list(getattr(alvo, "__commands_checks__", [])); lst.append(predicate); alvo.__commands_checks__ = lst
        if isinstance(f, Command): f.checks = lst
        return f
    deco.predicate = predicate
    return deco

def has_permissions(**perms):
    async def pred(ctx):
        if ctx.guild is None: return True
        p = ctx.permissions
        f = [n for n, v in perms.items() if v and not getattr(p, n)]
        if f: raise MissingPermissions(f)
        return True
    return check(pred)
def bot_has_permissions(**perms):
    async def pred(ctx):
        if ctx.guild is None: return True
        p = ctx.bot_permissions
        f = [n for n, v in perms.items() if v and not getattr(p, n)]
        if f: raise BotMissingPermissions(f)
        return True
    return check(pred)
def guild_only():
    def pred(ctx):
        if ctx.guild is None: raise NoPrivateMessage()
        return True
    deco = check(pred)
    def final(f):
        f = deco(f)
        alvo = f.callback if isinstance(f, Command) else f
        alvo._guild_only = True                       # reflete em dm_permission dos híbridos
        return f
    return final
def dm_only():
    def pred(ctx):
        if ctx.guild is not None: raise PrivateMessageOnly()
        return True
    return check(pred)
def is_owner():
    async def pred(ctx):
        if not await ctx.bot.is_owner(ctx.author): raise NotOwner("Você não é o dono do bot.")
        return True
    return check(pred)
def has_role(item):
    async def pred(ctx):
        if ctx.guild is None: raise NoPrivateMessage()
        if not any((r.id == item if isinstance(item, int) else r.name == item) for r in ctx.author.roles): raise MissingRole(item)
        return True
    return check(pred)
def has_any_role(*itens):
    async def pred(ctx):
        if ctx.guild is None: raise NoPrivateMessage()
        if not any((r.id in itens or r.name in itens) for r in ctx.author.roles): raise MissingAnyRole(list(itens))
        return True
    return check(pred)
def cooldown(rate, per, type=BucketType.default):
    def deco(f):
        alvo = f.callback if isinstance(f, Command) else f
        alvo.__commands_cooldown__ = (rate, per, type)
        if isinstance(f, Command): f.cooldown_cfg = alvo.__commands_cooldown__; f.cooldown = Cooldown(rate, per)
        return f
    return deco


# ------------------------------------------------------------------ mixin do Bot
def _ordem_de_definicao(tipo):
    """Nomes dos atributos na ordem em que foram definidos (bases primeiro), como o discord.py."""
    vistos, ordem = set(), []
    for base in reversed(tipo.__mro__):
        for k in base.__dict__:
            if k not in vistos: vistos.add(k); ordem.append(k)
    return ordem


class ComandosMixin:
    """Une comandos de prefixo, híbridos e a CommandTree ao Bot compatível."""

    def _iniciar_comandos(self):
        self.all_commands: dict[str, Command] = {}
        self.tree = ac.CommandTree(self)
        self._check_global = []
        self.extra_events = {}
        self.help_command = None

    @property
    def commands(self): return list({id(c): c for c in self.all_commands.values()}.values())
    def walk_commands(self):
        for c in self.commands:
            yield c
            if isinstance(c, Group): yield from c.walk_commands()
    def get_command(self, nome):
        if " " in nome:
            p, _, r = nome.partition(" "); c = self.all_commands.get(p)
            return c.get_command(r) if isinstance(c, Group) else None
        return self.all_commands.get(nome.lower() if self.case_insensitive else nome)
    def add_command(self, c):
        for n in (c.name, *c.aliases):
            n = n.lower() if self.case_insensitive else n
            if n in self.all_commands: raise CommandRegistrationError(n)
            self.all_commands[n] = c
    def remove_command(self, nome):
        c = self.all_commands.pop(nome, None)
        if c:
            for n in [k for k, v in self.all_commands.items() if v is c]: self.all_commands.pop(n)
        return c
    def command(self, *a, **kw):
        def deco(f): c = _criar(Command, f, a, kw); self.add_command(c); return c
        return deco
    def group(self, *a, **kw):
        def deco(f): c = _criar(Group, f, a, kw); self.add_command(c); return c
        return deco
    def hybrid_command(self, *a, **kw):
        def deco(f): c = _criar(HybridCommand, f, a, kw); self.add_command(c); c.app_command and self.tree.add_command(c.app_command); return c
        return deco
    def check(self, f): self._check_global.append(f); return f
    async def can_run(self, ctx):
        for p in self._check_global:
            r = p(ctx)
            if inspect.isawaitable(r): r = await r
            if not r: return False
        return True

    # ---- registro de cogs
    def _registrar_cog_comandos(self, cog):
        regs = []
        tipo_cog = type(cog)
        grupo = None
        if getattr(tipo_cog, "__cog_is_app_commands_group__", False):
            gs = getattr(tipo_cog, "_guild_only", None)
            grupo = ac.Group(name=tipo_cog.__cog_group_name__ or tipo_cog.__cog_name__.lower(),
                             description=tipo_cog.__cog_group_description__ or tipo_cog.__doc__ or "…",
                             guild_only=ac._NOVO if gs is None else gs, nsfw=tipo_cog.__cog_group_nsfw__)
            grupo._contexts = getattr(tipo_cog, "_contexts", None)
            if grupo._contexts is None and gs: grupo._contexts = [0]
            grupo._installs = getattr(tipo_cog, "_installs", None)
            grupo._default_perms = getattr(tipo_cog, "_default_perms", None); grupo.binding = cog
        for nome in _ordem_de_definicao(tipo_cog):
            obj = getattr(tipo_cog, nome, None)
            if isinstance(obj, Command):
                if obj.parent is not None: continue            # subcomando: entra pelo grupo
                b = obj._bind(cog); self.add_command(b); regs.append(("p", b))
                # no discord.py de verdade cada cog tem a SUA cópia do comando como atributo da
                # instância (self.sub_comando(ctx) chama a cópia ligada ao cog). Sem isso,
                # self.perfil_ver(ctx) caía no objeto da classe, sem cog -> 'missing ctx'.
                for _c in (b, *(b.walk_commands() if isinstance(b, Group) else ())):
                    try: setattr(cog, _c.callback.__name__, _c)
                    except Exception: pass
                if isinstance(b, (HybridCommand, HybridGroup)) and b.app_command is not None:
                    if grupo is not None: grupo.add_command(b.app_command)
                    else: self.tree.add_command(b.app_command); regs.append(("a", b.app_command))
            elif isinstance(obj, (ac.Command, ac.Group, ac.ContextMenu)) and getattr(obj, "_e_comando_app", False):
                if getattr(obj, "parent", None) is not None and not isinstance(obj, ac.ContextMenu): continue      # subcomando: vem pelo grupo
                b = obj._bind(cog) if hasattr(obj, "_bind") else obj
                if isinstance(obj, ac.ContextMenu): b.binding = cog
                if grupo is not None and not isinstance(obj, ac.ContextMenu): grupo.add_command(b)
                else: self.tree.add_command(b); regs.append(("a", b))
        if grupo is not None: self.tree.add_command(grupo); regs.append(("a", grupo))
        cog.__crystal_cmds__ = regs
    def _remover_cog_comandos(self, cog):
        for tipo, c in getattr(cog, "__crystal_cmds__", []):
            if tipo == "p": self.remove_command(c.name)
            else: self.tree.remove_command(c.name, type=getattr(c, "type", None) if isinstance(c, ac.ContextMenu) else None)

    # ---- mensagens
    async def get_prefix(self, message):
        p = self.command_prefix
        if callable(p):
            p = p(self, message)
            if inspect.isawaitable(p): p = await p
        return p

    async def get_context(self, origem, *, cls=Context):
        if hasattr(origem, "type_id"):                         # Interaction
            i = origem
            from .models import Message
            u = i.user
            sint = Message(state=self, channel=i.channel or i._canal_parcial(), data={"id": str(i.id), "channel_id": str(i.channel_id or 0), "content": "", "author": {"id": str(u.id), "username": u.name}})
            return cls(message=sint, bot=self, prefix="/", interaction=i)
        msg = origem
        ctx = cls(prefix=None, view=View(msg.content or ""), bot=self, message=msg)
        if getattr(msg.author, "id", None) == getattr(self.user, "id", None) and False: return ctx
        pref = await self.get_prefix(msg)
        usado = None
        pref = [pref] if isinstance(pref, str) else list(pref or [])
        for p in pref:
            if (msg.content or "").startswith(p): usado = p; break
        if usado is None: return ctx
        ctx.view.index = len(usado); ctx.prefix = usado
        ctx.view.skip_ws() if self.strip_after_prefix else None
        nome = ctx.view.get_word(); ctx.invoked_with = nome
        ctx.command = self.all_commands.get(nome.lower() if self.case_insensitive else nome)
        return ctx

    async def invoke(self, ctx):
        if ctx.command is not None:
            self.dispatch("command", ctx)
            try:
                await ctx.command.invoke(ctx)
            except CommandError as e:
                ctx.command_failed = True; self.dispatch("command_error", ctx, e)
            except Exception as e:  # noqa: BLE001
                ctx.command_failed = True; self.dispatch("command_error", ctx, CommandInvokeError(e))
        elif ctx.invoked_with:
            self.dispatch("command_error", ctx, CommandNotFound(f'Comando "{ctx.invoked_with}" não encontrado.'))

    async def process_commands(self, message):
        if getattr(message.author, "bot", False): return
        ctx = await self.get_context(message)
        await self.invoke(ctx)

    async def on_message(self, message): await self.process_commands(message)

    async def on_command_error(self, ctx, error):
        import sys, traceback
        if self._listeners.get("command_error"): return              # alguma cog trata
        if getattr(ctx.command, "on_error", None): return
        print(f"Erro ignorado no comando {getattr(ctx.command, 'name', None)}:", file=sys.stderr)
        traceback.print_exception(type(error), error, error.__traceback__)


from .cog import Cog  # noqa: E402  (commands.Cog)
from .cog import listener as _listener  # noqa: E402


def __getattr__(nome):          # commands.Bot / AutoShardedBot sem import circular
    if nome in ("Bot", "AutoShardedBot"):
        from . import bot as _b
        return getattr(_b, nome)
    raise AttributeError(nome)
