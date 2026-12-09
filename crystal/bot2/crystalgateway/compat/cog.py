"""Cog e listener compatíveis (a parte de comandos é ligada pela camada de comandos)."""
from __future__ import annotations

import inspect


def listener(name=None):
    def deco(fn):
        if not inspect.iscoroutinefunction(fn): raise TypeError("listener deve ser corrotina")
        fn.__cog_listener__ = True
        fn.__cog_listener_names__ = [name or fn.__name__]
        return fn
    return deco


class _CogMeta(type):
    def __new__(mcs, nome, bases, attrs, **kw):
        cls = super().__new__(mcs, nome, bases, attrs)
        cls.__cog_name__ = kw.get("name", nome)
        cls.__cog_description__ = kw.get("description")
        cls.__cog_group_name__ = kw.get("group_name")
        cls.__cog_group_description__ = kw.get("group_description")
        cls.__cog_group_nsfw__ = kw.get("group_nsfw", False)
        return cls


class Cog(metaclass=_CogMeta):
    __cog_name__: str

    @classmethod
    def listener(cls, name=None): return listener(name)

    @property
    def qualified_name(self): return type(self).__cog_name__
    @property
    def description(self): return type(self).__cog_description__ or ""

    def get_listeners(self):
        r = []
        for nome in dir(type(self)):
            f = getattr(type(self), nome, None)
            if getattr(f, "__cog_listener__", False):
                for ev in f.__cog_listener_names__: r.append((ev, getattr(self, nome)))
        return r

    async def cog_load(self): pass
    async def cog_unload(self): pass
    async def cog_check(self, ctx): return True
    async def interaction_check(self, interaction): return True
    async def cog_command_error(self, ctx, error): pass
    async def cog_app_command_error(self, interaction, error): raise error
    async def cog_before_invoke(self, ctx): pass
    async def cog_after_invoke(self, ctx): pass


class GroupCog(Cog):
    """Cog que também é um grupo de slash commands (/<group_name> <comando>)."""
    __cog_is_app_commands_group__ = True

    async def cog_app_command_error(self, interaction, error): raise error
