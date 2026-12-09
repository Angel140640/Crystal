"""discord.Intents compatível (mesma tabela de bits do discord.py 2.7.1)."""
from __future__ import annotations

FLAGS = {'guilds': 1, 'members': 2, 'moderation': 4, 'bans': 4, 'emojis': 8, 'emojis_and_stickers': 8, 'expressions': 8,
         'integrations': 16, 'webhooks': 32, 'invites': 64, 'voice_states': 128, 'presences': 256, 'messages': 4608,
         'guild_messages': 512, 'dm_messages': 4096, 'reactions': 9216, 'guild_reactions': 1024, 'dm_reactions': 8192,
         'typing': 18432, 'guild_typing': 2048, 'dm_typing': 16384, 'message_content': 32768,
         'guild_scheduled_events': 65536, 'auto_moderation': 3145728, 'auto_moderation_configuration': 1048576,
         'auto_moderation_execution': 2097152, 'polls': 50331648, 'guild_polls': 16777216, 'dm_polls': 33554432}
_ALIAS = {'bans', 'emojis', 'emojis_and_stickers', 'messages', 'reactions', 'typing', 'auto_moderation', 'polls'}  # sem iterar (igual ao discord.py)
_PADRAO = 53575421          # all() menos os privilegiados (members, presences, message_content)
_TODOS = 53608447


class Intents:
    __slots__ = ("value",)

    def __init__(self, value: int = 0, **kw):
        object.__setattr__(self, "value", value)
        for k, v in kw.items():
            if k not in FLAGS: raise TypeError(f"{k!r} não é um intent válido")
            setattr(self, k, v)

    def __getattr__(self, n):
        if n in FLAGS: return (self.value & FLAGS[n]) == FLAGS[n]
        raise AttributeError(n)

    def __setattr__(self, n, v):
        if n in FLAGS:
            b = FLAGS[n]
            if v is True: object.__setattr__(self, "value", self.value | b)
            elif v is False: object.__setattr__(self, "value", self.value & ~b)
            else: raise TypeError(f"valor deve ser bool, recebido {v.__class__.__name__}")
        else:
            raise AttributeError(n)

    @classmethod
    def all(cls): return cls(_TODOS)
    @classmethod
    def none(cls): return cls(0)
    @classmethod
    def default(cls): return cls(_PADRAO)
    @classmethod
    def _from_value(cls, v): return cls(v)
    def __eq__(self, o): return isinstance(o, Intents) and self.value == o.value
    def __hash__(self): return hash(self.value)
    def __repr__(self): return f"<Intents value={self.value}>"
    def __iter__(self):
        for n in FLAGS:
            if n not in _ALIAS: yield n, getattr(self, n)
