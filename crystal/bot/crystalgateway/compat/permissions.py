"""Permissions / PermissionOverwrite compatíveis com o discord.py (tabela de bits oficial)."""
from __future__ import annotations

FLAGS = {'create_instant_invite': 1, 'kick_members': 2, 'ban_members': 4, 'administrator': 8, 'manage_channels': 16,
         'manage_guild': 32, 'add_reactions': 64, 'view_audit_log': 128, 'priority_speaker': 256, 'stream': 512,
         'read_messages': 1024, 'view_channel': 1024, 'send_messages': 2048, 'send_tts_messages': 4096,
         'manage_messages': 8192, 'embed_links': 16384, 'attach_files': 32768, 'read_message_history': 65536,
         'mention_everyone': 131072, 'external_emojis': 262144, 'use_external_emojis': 262144,
         'view_guild_insights': 524288, 'connect': 1048576, 'speak': 2097152, 'mute_members': 4194304,
         'deafen_members': 8388608, 'move_members': 16777216, 'use_voice_activation': 33554432,
         'change_nickname': 67108864, 'manage_nicknames': 134217728, 'manage_roles': 268435456,
         'manage_permissions': 268435456, 'manage_webhooks': 536870912, 'manage_expressions': 1073741824,
         'manage_emojis': 1073741824, 'manage_emojis_and_stickers': 1073741824, 'use_application_commands': 2147483648,
         'request_to_speak': 4294967296, 'manage_events': 8589934592, 'manage_threads': 17179869184,
         'create_public_threads': 34359738368, 'create_private_threads': 68719476736, 'external_stickers': 137438953472,
         'use_external_stickers': 137438953472, 'send_messages_in_threads': 274877906944,
         'use_embedded_activities': 549755813888, 'moderate_members': 1099511627776,
         'view_creator_monetization_analytics': 2199023255552, 'use_soundboard': 4398046511104,
         'create_expressions': 8796093022208, 'create_events': 17592186044416, 'use_external_sounds': 35184372088832,
         'send_voice_messages': 70368744177664, 'set_voice_channel_status': 281474976710656,
         'send_polls': 562949953421312, 'create_polls': 562949953421312, 'use_external_apps': 1125899906842624,
         'pin_messages': 2251799813685248, 'bypass_slowmode': 4503599627370496}
VALID_FLAGS = FLAGS
_vistos: set = set()
CANON = [n for n, b in FLAGS.items() if not (b in _vistos or _vistos.add(b))]   # sem aliases (como o discord.py)
_TODAS = 8866461766385663
_GERAL = 10996995851440
_TEXTO = 8515152769448000
_VOZ = 321607217185536
_MEMBROS = 1099712954375
_AVANCADA = 8
_PALCO = 4294967296
_EVENTOS = 17600775979008
_ELEVADA = 1118570553406


class Permissions:
    __slots__ = ("value",)
    VALID_FLAGS = FLAGS            # como no discord.py: nome -> bit

    def __init__(self, permissions: int = 0, **kw):
        if not isinstance(permissions, int):
            raise TypeError(f"esperado int, recebido {permissions.__class__.__name__}")
        self.value = permissions
        for k, v in kw.items():
            if k not in FLAGS: raise TypeError(f"{k!r} não é uma permissão válida")
            setattr(self, k, v)

    def __getattr__(self, nome):
        if nome in FLAGS: return (self.value & FLAGS[nome]) == FLAGS[nome]
        raise AttributeError(nome)

    def __setattr__(self, nome, v):
        if nome in FLAGS:
            b = FLAGS[nome]
            if v is True: object.__setattr__(self, "value", self.value | b)
            elif v is False: object.__setattr__(self, "value", self.value & ~b)
            else: raise TypeError(f"valor deve ser bool, recebido {v.__class__.__name__}")
        else:
            object.__setattr__(self, nome, v)

    def __eq__(self, o): return isinstance(o, Permissions) and self.value == o.value
    def __ne__(self, o): return not self.__eq__(o)
    def __hash__(self): return hash(self.value)
    def __repr__(self): return f"<Permissions value={self.value}>"
    def __iter__(self):
        for n in CANON: yield n, getattr(self, n)
    def __le__(self, o): return (self.value & ~o.value) == 0
    def __ge__(self, o): return o.__le__(self)
    def __lt__(self, o): return self.__le__(o) and self.value != o.value
    def __gt__(self, o): return self.__ge__(o) and self.value != o.value
    def __or__(self, o): return Permissions(self.value | o.value)
    def __and__(self, o): return Permissions(self.value & o.value)
    def __xor__(self, o): return Permissions(self.value ^ o.value)
    def __invert__(self): return Permissions(~self.value)
    def is_subset(self, o): return self <= o
    def is_superset(self, o): return self >= o
    def is_strict_subset(self, o): return self < o
    def is_strict_superset(self, o): return self > o

    @classmethod
    def none(cls): return cls(0)
    @classmethod
    def all(cls): return cls(_TODAS)
    @classmethod
    def all_channel(cls): return cls(0x1fffffffffff & 0)  # substituída abaixo (precisa da tabela de canal)
    @classmethod
    def general(cls): return cls(_GERAL)
    @classmethod
    def text(cls): return cls(_TEXTO)
    @classmethod
    def voice(cls): return cls(_VOZ)
    @classmethod
    def membership(cls): return cls(_MEMBROS)
    @classmethod
    def advanced(cls): return cls(_AVANCADA)
    @classmethod
    def stage(cls): return cls(_PALCO)
    @classmethod
    def events(cls): return cls(_EVENTOS)
    @classmethod
    def elevated(cls): return cls(_ELEVADA)

    def update(self, **kw):
        for k, v in kw.items():
            if k in FLAGS: setattr(self, k, v)


class PermissionOverwrite:
    __slots__ = ("_values",)

    def __init__(self, **kw):
        object.__setattr__(self, "_values", {})
        for k, v in kw.items():
            if k not in FLAGS: raise ValueError(f"{k!r} não é uma permissão válida")
            if v is not None: self._values[k] = v

    def __getattr__(self, n):
        if n in FLAGS: return self._values.get(n)
        raise AttributeError(n)

    def __setattr__(self, n, v):
        if n not in FLAGS: raise AttributeError(n)
        if v is None: self._values.pop(n, None)
        elif v is True or v is False: self._values[n] = v
        else: raise TypeError("valor deve ser True, False ou None")

    def __eq__(self, o): return isinstance(o, PermissionOverwrite) and self._values == o._values
    def pair(self) -> tuple[Permissions, Permissions]:
        a = Permissions.none(); d = Permissions.none()
        for k, v in self._values.items():
            (a if v else d).__setattr__(k, True)
        return a, d
    @classmethod
    def from_pair(cls, allow: Permissions, deny: Permissions):
        r = cls()
        for k, b in ((k, FLAGS[k]) for k in CANON):
            if allow.value & b: r._values[k] = True
            elif deny.value & b: r._values[k] = False
        return r
    def is_empty(self): return not self._values
    def update(self, **kw):
        for k, v in kw.items(): setattr(self, k, v)
    def __iter__(self):
        for k in CANON: yield k, self._values.get(k)
