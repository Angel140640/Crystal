"""Tradução dos eventos crus do gateway para os eventos do discord.py (on_message, on_member_update...).

Cache compacto: só guarda o que é necessário para entregar `before` (membros, voz, últimas N mensagens).
"""
from __future__ import annotations

import asyncio
import os
import re
from collections import OrderedDict

from .canais import DMChannel, Guild, Thread, novo_canal
from .interaction import Interaction
from .models import Member, Message, User, _dt
from .misc import Object


class VoiceState:
    __slots__ = ("channel", "mute", "deaf", "self_mute", "self_deaf", "self_stream", "self_video", "suppress", "afk", "session_id")

    def __init__(self, channel=None, d: dict | None = None):
        d = d or {}
        self.channel = channel
        self.mute, self.deaf = d.get("mute", False), d.get("deaf", False)
        self.self_mute, self.self_deaf = d.get("self_mute", False), d.get("self_deaf", False)
        self.self_stream, self.self_video = d.get("self_stream", False), d.get("self_video", False)
        self.suppress, self.afk, self.session_id = d.get("suppress", False), False, d.get("session_id")

    def __repr__(self): return f"<VoiceState channel={getattr(self.channel, 'id', None)}>"


class RawReactionActionEvent:
    def __init__(self, d: dict, tipo: str, state):
        self.message_id = int(d["message_id"]); self.user_id = int(d["user_id"]); self.channel_id = int(d["channel_id"])
        self.guild_id = int(d["guild_id"]) if d.get("guild_id") else None
        self.emoji = _PartialEmoji(d["emoji"]); self.event_type = tipo
        self.member = None; self.burst = d.get("burst", False); self.message_author_id = int(d["message_author_id"]) if d.get("message_author_id") else None
        if d.get("member") and self.guild_id:
            g = state.get_guild(self.guild_id)
            if g is not None: self.member = g._guardar_membro(d["member"], d["member"].get("user"))
        self.type = 0


class _PartialEmoji:
    def __init__(self, d): self.id = int(d["id"]) if d.get("id") else None; self.name = d.get("name"); self.animated = d.get("animated", False)
    def __str__(self):
        if self.id is None: return self.name or ""
        return f"<{'a' if self.animated else ''}:{self.name}:{self.id}>"
    def __eq__(self, o):
        if isinstance(o, str): return str(self) == o or (self.id is None and self.name == o)
        return isinstance(o, _PartialEmoji) and (self.id, self.name) == (o.id, o.name)
    def __hash__(self): return hash((self.id, self.name))
    @classmethod
    def from_str(cls, v):
        m = re.match(r"<?(?:(a?):)?(\w{2,32}):(\d{15,20})>?$", v)
        if m: return cls({"id": m.group(3), "name": m.group(2), "animated": bool(m.group(1))})
        return cls({"id": None, "name": v.strip("<>")})
    @property
    def created_at(self):
        from .misc import snowflake_time
        return snowflake_time(self.id) if self.id else None
    @property
    def url(self): return f"https://cdn.discordapp.com/emojis/{self.id}.{'gif' if self.animated else 'png'}" if self.id else ""
    def is_custom_emoji(self): return self.id is not None
    def is_unicode_emoji(self): return self.id is None
    def __repr__(self): return f"<PartialEmoji name={self.name!r} id={self.id}>"


class Reaction:
    def __init__(self, message, emoji, count=1): self.message, self.emoji, self.count, self.me = message, emoji, count, False


class RawMessageDeleteEvent:
    def __init__(self, d, cached=None):
        self.message_id = int(d["id"]); self.channel_id = int(d["channel_id"])
        self.guild_id = int(d["guild_id"]) if d.get("guild_id") else None; self.cached_message = cached


class RawMessageUpdateEvent:
    def __init__(self, d, cached=None):
        self.message_id = int(d["id"]); self.channel_id = int(d["channel_id"])
        self.guild_id = int(d["guild_id"]) if d.get("guild_id") else None; self.data = d; self.cached_message = cached


class CacheCompacto:
    """Últimas N mensagens (payload enxuto) — suficiente p/ on_message_delete/edit, sem objetos pesados."""
    def __init__(self, maximo: int):
        self.max = maximo; self._d: OrderedDict[int, dict] = OrderedDict()

    def por(self, d: dict) -> dict:
        return {k: d[k] for k in ("id", "channel_id", "guild_id", "content", "author", "member", "attachments", "embeds",
                                  "mentions", "mention_roles", "mention_everyone", "type", "flags", "timestamp",
                                  "edited_timestamp", "message_reference", "webhook_id", "pinned", "tts") if k in d}

    def guardar(self, d: dict):
        if self.max <= 0: return
        self._d[int(d["id"])] = self.por(d); self._d.move_to_end(int(d["id"]))
        while len(self._d) > self.max: self._d.popitem(last=False)

    def get(self, mid: int): return self._d.get(mid)
    def remover(self, mid: int): return self._d.pop(mid, None)
    def __len__(self): return len(self._d)


class Traducao:
    """Mixin do Bot: um método por evento do gateway, registrados em `_mapa`."""

    def _iniciar_traducao(self):
        self._msgs = CacheCompacto(int(os.environ.get("CRYSTAL_MSG_CACHE", "500")))
        self._voz: dict[tuple[int, int], dict] = {}        # (guild, user) -> voice state cru
        self._guilds: dict[int, Guild] = {}
        self._guilds_iniciais: dict[int, set] = {}          # shard -> guilds pendentes do READY
        self._ready_disparado = False
        self._mapa = {n[5:].upper(): getattr(self, n) for n in dir(self) if n.startswith("_gwe_")}

    def eventos_usados(self) -> set[str]:
        return set(self._mapa) | {"MESSAGE_REACTION_REMOVE"}

    async def _tratar_gateway(self, nome: str, d, shard_id: int):
        h = self._mapa.get(nome)
        if h is None: return
        try:
            await h(d, shard_id)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exception(type(e), e, e.__traceback__)

    # ------------------------------------------------------------ gateway -> eventos
    async def _gwe_ready(self, d, sid):
        self.user = User(state=self, data=d["user"]); self.application_id = int(d.get("application", {}).get("id", 0) or 0)
        self._guilds_iniciais[sid] = {int(g["id"]) for g in d.get("guilds", ())}
        self._ready_tarefa = asyncio.create_task(self._esperar_ready(sid))

    async def _esperar_ready(self, sid):
        # como o discord.py: espera as guilds do READY chegarem (ou 2 s sem novidades)
        for _ in range(100):
            if not self._guilds_iniciais.get(sid): break
            await asyncio.sleep(0.05)
        if all(not v for v in self._guilds_iniciais.values()) or True:
            if not self._ready_disparado:
                self._ready_disparado = True; self._ready_ev.set()
            self.dispatch("ready")

    async def _gwe_resumed(self, d, sid): self.dispatch("resumed")

    async def _gwe_guild_create(self, d, sid):
        g = Guild(state=self, data=d, shard_id=sid)
        novo = self._guilds_iniciais.get(sid) is None or int(d["id"]) not in self._guilds_iniciais.get(sid, set()) and int(d["id"]) not in self._guilds
        self._guilds[g.id] = g
        for ch in d.get("channels", ()) : pass
        for vs in d.get("voice_states", ()): self._voz[(g.id, int(vs["user_id"]))] = vs
        self._guilds_iniciais.get(sid, set()).discard(g.id)
        if novo and self._ready_disparado: self.dispatch("guild_join", g)
        elif not self._ready_disparado: self.dispatch("guild_available", g)

    async def _gwe_guild_update(self, d, sid):
        g = self._guilds.get(int(d["id"]))
        if g is None: return
        antes = None
        g._atualizar(d); self.dispatch("guild_update", antes, g)

    async def _gwe_guild_delete(self, d, sid):
        g = self._guilds.pop(int(d["id"]), None)
        if g is not None and not d.get("unavailable"): self.dispatch("guild_remove", g)

    async def _gwe_channel_create(self, d, sid):
        g = self._guilds.get(int(d.get("guild_id", 0) or 0))
        if g is None: return
        c = novo_canal(g, d); g._channels[c.id] = c; self.dispatch("guild_channel_create", c)

    async def _gwe_channel_update(self, d, sid):
        g = self._guilds.get(int(d.get("guild_id", 0) or 0))
        if g is None: return
        antigo = g._channels.get(int(d["id"]))
        if antigo is None: return
        novo = novo_canal(g, d); g._channels[novo.id] = novo; self.dispatch("guild_channel_update", antigo, novo)

    async def _gwe_channel_delete(self, d, sid):
        g = self._guilds.get(int(d.get("guild_id", 0) or 0))
        if g is None: return
        c = g._channels.pop(int(d["id"]), None) or novo_canal(g, d); self.dispatch("guild_channel_delete", c)

    async def _gwe_thread_create(self, d, sid):
        g = self._guilds.get(int(d.get("guild_id", 0) or 0))
        if g is None: return
        t = novo_canal(g, d); g._channels[t.id] = t; self.dispatch("thread_create", t)

    async def _gwe_thread_delete(self, d, sid):
        g = self._guilds.get(int(d.get("guild_id", 0) or 0))
        if g is None: return
        t = g._channels.pop(int(d["id"]), None)
        if t is not None: self.dispatch("thread_delete", t)

    async def _gwe_guild_role_create(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        if g is None: return
        from .models import Role
        r = Role(guild=g, data=d["role"]); g._roles[r.id] = r; self.dispatch("guild_role_create", r)

    async def _gwe_guild_role_update(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        if g is None: return
        from .models import Role
        antigo = g._roles.get(int(d["role"]["id"]))
        r = Role(guild=g, data=d["role"]); g._roles[r.id] = r; self.dispatch("guild_role_update", antigo or r, r)

    async def _gwe_guild_role_delete(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        if g is None: return
        r = g._roles.pop(int(d["role_id"]), None)
        if r is not None: self.dispatch("guild_role_delete", r)

    # --- membros
    async def _gwe_guild_member_add(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        if g is None: return
        m = g._guardar_membro(d); g.member_count = (g.member_count or 0) + 1; self.dispatch("member_join", m)

    async def _gwe_guild_member_remove(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        if g is None: return
        uid = int(d["user"]["id"]); raw = g._raw.get(uid)
        m = g.get_member(uid)
        if m is None:
            m = Member(guild=g, data={"roles": [], "user": d["user"]}, user=d["user"])
        g._remover_membro(uid); g.member_count = max(0, (g.member_count or 1) - 1)
        self.dispatch("member_remove", m)

    async def _gwe_guild_member_update(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        if g is None: return
        uid = int(d["user"]["id"])
        antes = g.get_member(uid)
        user_antes = (antes._user if antes is not None else None)
        dados = dict(d); dados.pop("guild_id", None)
        if antes is None:
            m = g._guardar_membro(dados); self.dispatch("member_update", m, m); return
        snap = Member(guild=g, data=g._raw[uid]) if uid in g._raw else antes      # cópia do estado anterior
        depois = g._guardar_membro(dados)
        if user_antes is not None:
            novo_u = User(state=self, data=d["user"])
            if (user_antes.name, user_antes.global_name, user_antes._avatar) != (novo_u.name, novo_u.global_name, novo_u._avatar):
                self._users_cache_set(novo_u); self.dispatch("user_update", user_antes, novo_u)
        self.dispatch("member_update", snap, depois)

    async def _gwe_guild_ban_add(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        u = self._user_de_payload(d["user"]); self.dispatch("member_ban", g or Object(int(d["guild_id"])), u)

    async def _gwe_guild_ban_remove(self, d, sid):
        g = self._guilds.get(int(d["guild_id"]))
        u = self._user_de_payload(d["user"]); self.dispatch("member_unban", g or Object(int(d["guild_id"])), u)

    async def _gwe_user_update(self, d, sid):
        antes = self.user; self.user = User(state=self, data=d); self.dispatch("user_update", antes, self.user)

    # --- mensagens
    def _canal_de(self, d: dict):
        gid = d.get("guild_id")
        if gid:
            g = self._guilds.get(int(gid))
            c = g.get_channel(int(d["channel_id"])) if g else None
            if c is None and g is not None:
                from .canais import TextChannel
                c = TextChannel(guild=g, data={"id": d["channel_id"], "type": 0, "name": "?"})
            return c
        return DMChannel(state=self, data={"id": d["channel_id"], "recipients": [d["author"]] if d.get("author") else []})

    async def _gwe_message_create(self, d, sid):
        canal = self._canal_de(d)
        if canal is None: return
        self._msgs.guardar(d)
        m = Message(state=self, channel=canal, data=d)
        self.dispatch("message", m)

    async def _gwe_message_update(self, d, sid):
        antigo = self._msgs.get(int(d["id"]))
        canal = self._canal_de({**(antigo or {}), **d})
        self.dispatch("raw_message_edit", RawMessageUpdateEvent(d, antigo))
        if antigo is None or canal is None or "content" not in d and "embeds" not in d: return
        novo = {**antigo, **d}; self._msgs.guardar(novo)
        self.dispatch("message_edit", Message(state=self, channel=canal, data=antigo), Message(state=self, channel=canal, data=novo))

    async def _gwe_message_delete(self, d, sid):
        antigo = self._msgs.remover(int(d["id"]))
        self.dispatch("raw_message_delete", RawMessageDeleteEvent(d, antigo))
        if antigo is None: return
        canal = self._canal_de({**antigo, "guild_id": d.get("guild_id") or antigo.get("guild_id"), "channel_id": d["channel_id"]})
        if canal is not None: self.dispatch("message_delete", Message(state=self, channel=canal, data=antigo))

    async def _gwe_message_delete_bulk(self, d, sid):
        for i in d["ids"]:
            await self._gwe_message_delete({"id": i, "channel_id": d["channel_id"], "guild_id": d.get("guild_id")}, sid)

    async def _gwe_invite_create(self, d, sid): self.dispatch("invite_create", Invite(self, d))

    async def _gwe_invite_delete(self, d, sid): self.dispatch("invite_delete", Invite(self, d))

    async def _gwe_message_reaction_add(self, d, sid):
        p = RawReactionActionEvent(d, "REACTION_ADD", self); self.dispatch("raw_reaction_add", p)
        c = self._msgs.get(p.message_id)
        if c is not None:
            canal = self._canal_de({**c, "channel_id": d["channel_id"]})
            msg = Message(state=self, channel=canal, data=c)
            user = p.member or self._users_cache_get(p.user_id) or Object(p.user_id)
            self.dispatch("reaction_add", Reaction(msg, p.emoji), user)

    async def _gwe_message_reaction_remove(self, d, sid):
        self.dispatch("raw_reaction_remove", RawReactionActionEvent(d, "REACTION_REMOVE", self))

    # --- voz
    async def _gwe_voice_state_update(self, d, sid):
        g = self._guilds.get(int(d.get("guild_id", 0) or 0))
        if g is None: return
        uid = int(d["user_id"]); antes_raw = self._voz.get((g.id, uid))
        if d.get("channel_id"): self._voz[(g.id, uid)] = d
        else: self._voz.pop((g.id, uid), None)
        m = g._guardar_membro(d["member"]) if d.get("member") else g.get_member(uid)
        if m is None: return
        ch = lambda raw: g.get_channel(int(raw["channel_id"])) if raw and raw.get("channel_id") else None
        self.dispatch("voice_state_update", m, VoiceState(ch(antes_raw), antes_raw), VoiceState(ch(d), d))

    def membros_do_canal_de_voz(self, guild_id: int, channel_id: int) -> list:
        g = self._guilds.get(guild_id)
        if g is None: return []
        return [m for (gid, uid), vs in self._voz.items() if gid == guild_id and int(vs.get("channel_id") or 0) == channel_id
                for m in [g.get_member(uid)] if m is not None]

    # --- interações
    async def _gwe_interaction_create(self, d, sid):
        i = Interaction(state=self, data=d)
        self.dispatch("interaction", i)
        await self._rotear_interacao(i)


class Invite:
    """Convite (INVITE_CREATE/INVITE_DELETE). Campos principais do discord.py."""
    def __init__(self, state, d: dict):
        self._state = state
        self.code = d["code"]; self.id = self.code
        self.guild_id = int(d["guild_id"]) if d.get("guild_id") else None
        self.channel_id = int(d["channel_id"]) if d.get("channel_id") else None
        self.guild = state.get_guild(self.guild_id) if self.guild_id else None
        self.channel = (self.guild.get_channel(self.channel_id) if self.guild is not None else None) or state.get_channel(self.channel_id)
        self.inviter = state._user_de_payload(d["inviter"]) if d.get("inviter") else None
        self.max_age = d.get("max_age"); self.max_uses = d.get("max_uses"); self.uses = d.get("uses", 0)
        self.temporary = d.get("temporary", False)
        self.created_at = _dt(d.get("created_at"))
    @property
    def url(self): return f"https://discord.gg/{self.code}"
    def __str__(self): return self.url
    def __repr__(self): return f"<Invite code={self.code!r}>"
    def __eq__(self, o): return isinstance(o, Invite) and o.code == self.code
    def __hash__(self): return hash(self.code)
