"""Framework de comandos prefixados e Cogs da Crystal, sem discord.py."""
from __future__ import annotations
import asyncio, inspect, time
from dataclasses import dataclass, field
from typing import Any, Callable

class CommandError(Exception): pass
class CommandNotFound(CommandError): pass
class MissingRequiredArgument(CommandError): pass
class CheckFailure(CommandError): pass
class CommandOnCooldown(CommandError):
    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__(f"Comando em cooldown; tente novamente em {retry_after:.1f}s")

@dataclass
class Cooldown:
    rate: int
    per: float
    bucket: str = "user"
    uses: dict[str, list[float]] = field(default_factory=dict)
    def consume(self, ctx: "Context") -> float:
        key = str(ctx.author.id if self.bucket == "user" else ctx.guild.id if self.bucket == "guild" and ctx.guild else ctx.channel.id)
        now = time.monotonic(); history = [t for t in self.uses.get(key, []) if now-t < self.per]
        if len(history) >= self.rate:
            retry = self.per - (now-history[0]); self.uses[key] = history
            return max(0.0, retry)
        history.append(now); self.uses[key] = history
        return 0.0

class Context:
    def __init__(self, bot: Any, message: Any, *, prefix: str, command: "Command | None" = None):
        self.bot, self.message, self.prefix, self.command = bot, message, prefix, command
        self.author, self.channel = message.author, bot.get_channel(message.channel_id)
        self.guild = bot.get_guild(message.guild_id) if message.guild_id else None
        self.args: list[str] = []; self.invoked_with = ""
    async def send(self, content: str | None = None, **kwargs: Any):
        channel = self.channel or self.bot.get_channel(self.message.channel_id)
        if channel is None: raise RuntimeError("Canal não está no cache; use bot.fetch_channel")
        return await channel.send(content, **kwargs)
    async def reply(self, content: str, **kwargs: Any): return await self.message.reply(content, **kwargs)

class Command:
    def __init__(self, callback: Callable[..., Any], *, name: str | None = None, aliases: tuple[str,...] = (), help: str | None = None, parent: "Group | None" = None):
        self.callback, self.name = callback, name or callback.__name__
        self.aliases, self.help, self.parent = tuple(aliases), help or inspect.getdoc(callback), parent
        self.checks = list(getattr(callback, "__crystal_checks__", []))
        self.cooldown = getattr(callback, "__crystal_cooldown__", None)
        self.children: dict[str, Command] = {}
        self.signature = inspect.signature(callback)
    def __get__(self, instance: Any, owner: type | None = None):
        if instance is None: return self
        return BoundCommand(self, instance)
    def can_run(self, ctx: Context) -> bool:
        for check in self.checks:
            result = check(ctx)
            if not result: raise CheckFailure(f"Você não pode usar {self.name}")
        if self.cooldown:
            retry = self.cooldown.consume(ctx)
            if retry: raise CommandOnCooldown(retry)
        return True
    async def invoke(self, ctx: Context, cog: Any, args: list[str]):
        self.can_run(ctx)
        params = list(self.signature.parameters.values())
        if params and params[0].name in {"self", "cls"}: params = params[1:]
        if params and params[0].name in {"ctx", "context"}: params = params[1:]
        call_args: list[Any] = []
        remaining = list(args)
        for param in params:
            if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
                if param.kind == param.VAR_POSITIONAL: call_args.extend(remaining); remaining.clear()
                continue
            if not remaining:
                if param.default is inspect.Parameter.empty: raise MissingRequiredArgument(f"Argumento obrigatório: {param.name}")
                call_args.append(param.default)
            elif param.kind == param.KEYWORD_ONLY:
                call_args.append(" ".join(remaining)); remaining.clear()
            else: call_args.append(remaining.pop(0))
        callback = self.callback.__get__(cog, type(cog)) if cog is not None else self.callback
        result = callback(ctx, *call_args)
        if inspect.isawaitable(result): await result
    def command(self, **kwargs: Any):
        def decorator(func: Callable[..., Any]):
            child = Command(func, parent=self, **kwargs)
            self.children[child.name] = child
            for alias in child.aliases: self.children[alias] = child
            return child
        return decorator

class Group(Command): pass

class BoundCommand:
    def __init__(self, command: Command, cog: Any): self.command, self.cog = command, cog
    def __getattr__(self, key: str): return getattr(self.command, key)

def command(*, name: str | None = None, aliases: tuple[str,...] | list[str] = (), help: str | None = None):
    def decorator(func): return Command(func, name=name, aliases=tuple(aliases), help=help)
    return decorator

def group(*, name: str | None = None, aliases: tuple[str,...] | list[str] = (), help: str | None = None):
    def decorator(func): return Group(func, name=name, aliases=tuple(aliases), help=help)
    return decorator

def check(predicate: Callable[[Context], bool]):
    def decorator(target):
        if isinstance(target, Command): target.checks.append(predicate)
        else: target.__crystal_checks__ = [*getattr(target, "__crystal_checks__", []), predicate]
        return target
    return decorator

_PERMISSION_BITS = {
    "create_instant_invite": 0, "kick_members": 1, "ban_members": 2,
    "administrator": 3, "manage_channels": 4, "manage_guild": 5,
    "add_reactions": 6, "view_audit_log": 7, "priority_speaker": 8,
    "stream": 9, "view_channel": 10, "send_messages": 11,
    "send_tts_messages": 12, "manage_messages": 13, "embed_links": 14,
    "attach_files": 15, "read_message_history": 16, "mention_everyone": 17,
    "use_external_emojis": 18, "view_guild_insights": 19,
    "connect": 20, "speak": 21, "mute_members": 22, "deafen_members": 23,
    "move_members": 24, "use_vad": 25, "change_nickname": 26,
    "manage_nicknames": 27, "manage_roles": 28, "manage_webhooks": 29,
    "manage_emojis_and_stickers": 30, "use_application_commands": 31,
    "request_to_speak": 32, "manage_events": 33, "manage_threads": 34,
    "create_public_threads": 35, "create_private_threads": 36,
    "use_external_stickers": 37, "send_messages_in_threads": 38,
    "use_embedded_activities": 39, "moderate_members": 40,
}

def has_permissions(**permissions: bool):
    unknown = set(permissions) - set(_PERMISSION_BITS)
    if unknown: raise TypeError("Permissões desconhecidas: " + ", ".join(sorted(unknown)))
    def predicate(ctx: Context) -> bool:
        if ctx.guild is None: return False
        member = ctx.guild.members.get(str(ctx.author.id))
        if member is None: return False
        if str(ctx.guild.owner_id) == str(ctx.author.id): return all(permissions.values())
        bits = 0
        everyone = ctx.guild.roles.get(str(ctx.guild.id))
        if everyone: bits |= int(everyone.permissions)
        for role_id in member.roles:
            role = ctx.guild.roles.get(str(role_id))
            if role: bits |= int(role.permissions)
        if bits & (1 << _PERMISSION_BITS["administrator"]): bits = (1 << 53) - 1
        return all(bool(bits & (1 << _PERMISSION_BITS[key])) == expected for key, expected in permissions.items())
    return check(predicate)

def is_owner():
    return check(lambda ctx: str(ctx.author.id) in {str(x) for x in ctx.bot.owner_ids})

def cooldown(rate: int, per: float, bucket: str = "user"):
    if rate < 1 or per <= 0: raise ValueError("rate deve ser >= 1 e per > 0")
    def decorator(target):
        value = Cooldown(rate, per, bucket)
        if isinstance(target, Command): target.cooldown = value
        else: target.__crystal_cooldown__ = value
        return target
    return decorator

class Cog:
    """Classe base. Métodos on_* são registrados como listeners ao adicionar a Cog."""
    def get_commands(self) -> list[Command]:
        found=[]
        for name in dir(type(self)):
            value = getattr(type(self), name, None)
            if isinstance(value, Command): found.append(value)
        return found

class GroupCog(Cog): pass

class ExtensionError(RuntimeError): pass

class CrystalBot:
    def __init__(self, *, command_prefix: str | Callable[..., Any], intents: int, shard: tuple[int,int] | None = None, owner_ids: set[int] | None = None, message_cache_size: int = 1000):
        from .events import EventDispatcher
        from .state import ConnectionState
        self.command_prefix, self.intents, self.shard = command_prefix, int(intents), shard
        self.owner_ids = set(owner_ids or ())
        self.dispatcher = EventDispatcher(); self.state = ConnectionState(dispatcher=self.dispatcher, message_cache_size=message_cache_size)
        self.rest = None; self.gateway = None; self._cogs: dict[str,Cog] = {}; self._commands: dict[str,tuple[Command,Any]] = {}
        self._extensions: dict[str,Any] = {}; self._listeners: list[tuple[Callable[...,Any],str]] = []
        self.user = None; self._closed = False; self._ready = asyncio.Event(); self._cog_loops: dict[int,list[Any]] = {}
        from .slash import SlashCommandTree
        self.tree = SlashCommandTree(self)
    @property
    def application_id(self):
        return getattr(self.user, "id", None)
    @property
    def guilds(self): return list(self.state.guilds.values())
    @property
    def users(self): return list(self.state.users.values())
    @property
    def latency(self): return getattr(self.gateway, "latency", float("nan"))
    def get_guild(self, guild_id): return self.state.get_guild(guild_id)
    def get_channel(self, channel_id): return self.state.get_channel(channel_id)
    def get_user(self, user_id): return self.state.get_user(user_id)
    def get_message(self, message_id): return self.state.get_message(message_id)
    def add_listener(self, callback, name=None):
        self.dispatcher.add_listener(callback, name); self._listeners.append((callback, name or callback.__name__));
    def remove_listener(self, callback, name=None): self.dispatcher.remove_listener(callback, name)
    def event(self, callback): self.add_listener(callback); return callback
    async def wait_for(self, event, *, timeout=None, check=None): return await self.dispatcher.wait_for(event, timeout=timeout, check=check)
    async def wait_until_ready(self): await self._ready.wait()
    def command(self, **kwargs):
        def decorator(func):
            cmd = Command(func, **kwargs); self._register_command(cmd, None); return cmd
        return decorator
    def group(self, **kwargs):
        def decorator(func):
            cmd = Group(func, **kwargs); self._register_command(cmd, None); return cmd
        return decorator
    def _register_command(self, cmd: Command, cog: Cog | None):
        self._commands[cmd.name] = (cmd,cog)
        for alias in cmd.aliases: self._commands[alias] = (cmd,cog)
        if isinstance(cmd, Group):
            for key, child in cmd.children.items(): self._commands[f"{cmd.name} {key}"] = (child,cog)
    async def add_cog(self, cog: Cog):
        name = type(cog).__name__
        if name in self._cogs: raise ExtensionError(f"Cog já carregada: {name}")
        self._cogs[name] = cog
        for cmd in cog.get_commands(): self._register_command(cmd,cog)
        from .tasks import Loop, BoundLoop
        from .slash import SlashCommand
        for attr in dir(type(cog)):
            descriptor = getattr(type(cog), attr, None)
            slash = getattr(descriptor, "__crystal_slash_command__", None)
            if isinstance(slash, SlashCommand):
                import copy
                bound = copy.copy(slash)
                bound.callback = getattr(cog, attr)
                bound.signature = inspect.signature(bound.callback)
                self.tree.add_command(bound)
        loops=[]
        for attr in dir(type(cog)):
            descriptor=getattr(type(cog),attr,None)
            if isinstance(descriptor,Loop):
                bound=getattr(cog,attr); bound.start(); loops.append(bound)
            callback = getattr(cog, attr)
            if callable(callback) and attr.startswith("on_"):
                self.add_listener(callback, attr)
        self._cog_loops[id(cog)]=loops
        hook = getattr(cog, "cog_load", None)
        if hook:
            result = hook()
            if inspect.isawaitable(result): await result
    async def remove_cog(self, name: str):
        cog = self._cogs.pop(name, None)
        if cog is None: return None
        self._commands = {k:v for k,v in self._commands.items() if v[1] is not cog}
        for task in self._cog_loops.pop(id(cog),[]): task.cancel()
        for callback,event in list(self._listeners):
            if getattr(callback, "__self__", None) is cog: self.remove_listener(callback,event); self._listeners.remove((callback,event))
        hook = getattr(cog, "cog_unload", None)
        if hook:
            result=hook()
            if inspect.isawaitable(result): await result
        return cog
    async def load_extension(self, name: str):
        import importlib
        if name in self._extensions: raise ExtensionError(f"Extensão já carregada: {name}")
        module = importlib.import_module(name)
        setup = getattr(module, "setup", None)
        if setup is None: raise ExtensionError(f"Extensão {name} não possui setup(bot)")
        result=setup(self)
        if inspect.isawaitable(result): await result
        self._extensions[name]=module
    async def unload_extension(self, name: str):
        module=self._extensions.pop(name,None)
        if module is None: return
        for cog_name,cog in list(self._cogs.items()):
            if type(cog).__module__ == name or type(cog).__module__.startswith(name + "."): await self.remove_cog(cog_name)
    async def reload_extension(self, name: str):
        import importlib
        await self.unload_extension(name); module=importlib.import_module(name); importlib.reload(module)
        setup=getattr(module,"setup",None)
        if setup is None: raise ExtensionError(f"Extensão {name} não possui setup(bot)")
        result=setup(self)
        if inspect.isawaitable(result): await result
        self._extensions[name]=module
    async def _prefix_for(self, message):
        if callable(self.command_prefix):
            result=self.command_prefix(self,message)
            if inspect.isawaitable(result): result=await result
            return result
        return self.command_prefix
    async def process_commands(self, message):
        if not message or not message.content or not message.author or message.author.bot: return
        prefix=await self._prefix_for(message)
        prefixes=[prefix] if isinstance(prefix,str) else list(prefix or [])
        used=next((p for p in sorted(prefixes,key=len,reverse=True) if message.content.startswith(p)),None)
        if used is None: return
        parts=message.content[len(used):].strip().split()
        if not parts: return
        key=parts.pop(0).lower(); entry=self._commands.get(key)
        if entry is None: return
        cmd,cog=entry
        if isinstance(cmd,Group) and parts and parts[0].lower() in cmd.children:
            child=cmd.children[parts.pop(0).lower()]; cmd=child
        ctx=Context(self,message,prefix=used,command=cmd); ctx.args=parts; ctx.invoked_with=key
        try: await cmd.invoke(ctx,cog,parts)
        except Exception as exc:
            await self.dispatcher.dispatch("COMMAND_ERROR",ctx,exc)
            handler=getattr(self,"on_command_error",None)
            if handler:
                result=handler(ctx,exc)
                if inspect.isawaitable(result): await result
            else:
                import logging
                logging.getLogger("crystal_gateway.commands").warning("Falha ao executar comando %s: %s", ctx.invoked_with, exc)
    async def _on_gateway_event(self, event: str, data: dict[str,Any]):
        if event == "INTERACTION_CREATE":
            from .interactions import Interaction
            interaction = Interaction(data, self.rest)
            await self.dispatcher.dispatch("INTERACTION_CREATE", interaction)
            if interaction.type == 2:
                try:
                    handled = await self.tree.dispatch(interaction)
                    if not handled and not interaction.responded:
                        await interaction.response.send_message("Comando não encontrado.", ephemeral=True)
                except Exception as exc:
                    await self.dispatcher.dispatch("APPLICATION_COMMAND_ERROR", interaction, exc)
                    if not interaction.responded:
                        await interaction.response.send_message("Ocorreu um erro ao executar este comando.", ephemeral=True)
            return
        await self.state.process(event,data)
        if event == "READY": self.user=self.state.user; self._ready.set()
        if event == "MESSAGE_CREATE":
            message=self.state.get_message(data.get("id", ""))
            if message is None:
                from .models import Message
                message=Message.from_payload(data,self.state)
            await self.process_commands(message)
    async def start(self, token: str):
        from .rest import DiscordREST
        from .client import CrystalGatewayClient
        self.rest=DiscordREST(token); await self.rest.__aenter__(); self.state.rest=self.rest
        self.gateway=CrystalGatewayClient(token,self.intents,self._on_gateway_event,shard=self.shard)
        try: await self.gateway.start()
        finally: await self.close()
    async def close(self):
        if self._closed: return
        self._closed=True
        if self.gateway: await self.gateway.close()
        if self.rest: await self.rest.close()
    async def fetch_channel(self, channel_id):
        from .models import Channel
        data=await self.rest.get(f"/channels/{channel_id}"); channel=Channel.from_payload(data,self.state); self.state.channels[channel.id]=channel; return channel

