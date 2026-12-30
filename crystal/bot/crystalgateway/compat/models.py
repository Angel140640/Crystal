"""Modelos enxutos (User, Member, Role, Guild, canais, Message, Attachment) montados a partir dos payloads.

Filosofia 'zero dados desnecessários': não guardam listas de membros nem mensagens; o que não está em cache é
buscado sob demanda via ``state.rest`` (CrystalREST). ``state`` é o objeto Bot compatível (camada D).
"""
from __future__ import annotations

import datetime
from typing import Any

from .enums import ChannelType
from .errors import de_resterror
from .mensagens import _NAO_DADO as _NAO, montar, multipart
from .misc import EPOCH, Object, snowflake_time
from .permissions import FLAGS, PermissionOverwrite, Permissions
from ..rest import RESTError

CDN = "https://cdn.discordapp.com"


def _dt(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


async def _req(state, metodo, caminho, **kw):
    """request com conversão RESTError -> HTTPException/Forbidden/NotFound (o que as cogs já tratam)."""
    try:
        return await state.rest.request(metodo, caminho, **kw)
    except RESTError as e:
        raise de_resterror(e) from None


class Asset:
    __slots__ = ("_url", "_key", "_animated")

    def __init__(self, url: str, key: str, animated: bool = False):
        self._url, self._key, self._animated = url, key, animated

    @property
    def url(self): return self._url
    @property
    def key(self): return self._key
    def is_animated(self): return self._animated
    def __str__(self): return self._url
    def __eq__(self, o): return isinstance(o, Asset) and self._url == o._url
    def __hash__(self): return hash(self._url)
    def __repr__(self): return f"<Asset url={self._url!r}>"

    def _com(self, **q):
        base = self._url.split("?")[0]
        if "format" in q:
            fmt = q.pop("format")
            base = base.rsplit(".", 1)[0] + "." + fmt
        if "size" in q:
            n = q.pop("size")
            if n < 16 or n > 4096 or n & (n - 1): raise ValueError("size deve ser potência de 2 entre 16 e 4096")
            return Asset(f"{base}?size={n}", self._key, self._animated)
        return Asset(base, self._key, self._animated)

    def with_size(self, size): return self._com(size=size)
    def with_format(self, fmt): return self._com(format=fmt)
    def with_static_format(self, fmt): return self if self._animated else self._com(format=fmt)
    def replace(self, *, size=None, format=None, static_format=None):
        a = self
        if format is not None and (self._animated or static_format is None): a = a._com(format=format)
        elif static_format is not None and not self._animated: a = a._com(format=static_format)
        if size is not None: a = a._com(size=size)
        return a
    @property
    def size(self):
        q = self._url.split("size=")
        return int(q[1]) if len(q) > 1 else 1024
    async def read(self, session) -> bytes:
        async with session.get(self._url) as r: return await r.read()


def _asset(caminho: str, h: str | None, *, fmt_animado="gif") -> Asset | None:
    if not h: return None
    anim = h.startswith("a_")
    return Asset(f"{CDN}/{caminho}/{h}.{fmt_animado if anim else 'png'}?size=1024", h, anim)


class _Snow:
    id: int
    @property
    def created_at(self): return snowflake_time(self.id)
    def __eq__(self, o): return isinstance(o, _Snow) and type(o)._eq_tipo is type(self)._eq_tipo and o.id == self.id
    def __ne__(self, o): return not self.__eq__(o)
    def __hash__(self): return self.id >> 22
    _eq_tipo = object


class User(_Snow):
    _eq_tipo = "usuario"
    __slots__ = ("_state", "id", "name", "global_name", "discriminator", "bot", "system", "_avatar", "_banner",
                 "accent_colour", "_avatar_decoration", "public_flags")

    def __init__(self, *, state, data: dict):
        self._state = state
        self.id = int(data["id"])
        self._atualizar(data)

    def _atualizar(self, d):
        self.name = d.get("username", getattr(self, "name", None))
        self.global_name = d.get("global_name")
        self.discriminator = d.get("discriminator", "0")
        self.bot = bool(d.get("bot", False))
        self.system = bool(d.get("system", False))
        self._avatar, self._banner = d.get("avatar"), d.get("banner")
        self.accent_colour = d.get("accent_color")
        self.public_flags = d.get("public_flags", 0)

    @property
    def avatar(self): return _asset(f"avatars/{self.id}", self._avatar)
    @property
    def banner(self): return _asset(f"banners/{self.id}", self._banner)
    @property
    def default_avatar(self):
        idx = (self.id >> 22) % 6 if self.discriminator in ("0", None) else int(self.discriminator) % 5
        return Asset(f"{CDN}/embed/avatars/{idx}.png", str(idx))
    @property
    def display_avatar(self): return self.avatar or self.default_avatar
    @property
    def display_name(self): return self.global_name or self.name
    @property
    def mention(self): return f"<@{self.id}>"
    @property
    def color(self):
        from .colour import Colour
        return Colour.default()
    colour = color
    def mentioned_in(self, m): return any(u.id == self.id for u in getattr(m, "mentions", []))
    def __str__(self): return self.name if self.discriminator in ("0", None) else f"{self.name}#{self.discriminator}"
    def __repr__(self): return f"<User id={self.id} name={self.name!r} bot={self.bot}>"

    async def create_dm(self):
        from .canais import DMChannel  # import tardio: canais.py importa models.py
        d = await _req(self._state, "POST", "/users/@me/channels", json={"recipient_id": str(self.id)})
        return DMChannel(state=self._state, data=d)

    async def send(self, *a, **kw):
        return await (await self.create_dm()).send(*a, **kw)

    def dm_channel(self): return None


class Role(_Snow):
    _eq_tipo = "cargo"

    def __init__(self, *, guild, data: dict):
        self.guild, self._state = guild, guild._state
        self.id = int(data["id"]); self._atualizar(data)

    def _atualizar(self, d):
        self.name = d.get("name"); self.position = d.get("position", 0)
        self.permissions = Permissions(int(d.get("permissions", 0) or 0))
        self._color = d.get("color", 0); self.hoist = d.get("hoist", False)
        self.managed = d.get("managed", False); self.mentionable = d.get("mentionable", False)
        self._icon = d.get("icon")

    @property
    def colour(self):
        from .colour import Colour
        return Colour(self._color or 0)
    color = colour
    @property
    def mention(self): return "@everyone" if self.id == self.guild.id else f"<@&{self.id}>"
    def is_default(self): return self.id == self.guild.id
    @property
    def members(self): return [m for m in self.guild.members if self in m.roles]
    def __lt__(self, o): return (self.position, -self.id) < (o.position, -o.id)
    def __gt__(self, o): return (self.position, -self.id) > (o.position, -o.id)
    def __le__(self, o): return not self.__gt__(o)
    def __ge__(self, o): return not self.__lt__(o)
    def __repr__(self): return f"<Role id={self.id} name={self.name!r}>"
    def is_assignable(self):
        me = self.guild.me
        return not self.is_default() and not self.managed and (me is None or me.top_role > self)

    async def edit(self, *, name=None, permissions=None, colour=None, color=None, hoist=None, mentionable=None, reason=None, position=None):
        p: dict[str, Any] = {}
        if name is not None: p["name"] = name
        if permissions is not None: p["permissions"] = str(permissions.value)
        c = colour if colour is not None else color
        if c is not None: p["color"] = getattr(c, "value", c)
        if hoist is not None: p["hoist"] = hoist
        if mentionable is not None: p["mentionable"] = mentionable
        d = await _req(self._state, "PATCH", f"/guilds/{self.guild.id}/roles/{self.id}", json=p, reason=reason)
        self._atualizar(d); return self

    async def delete(self, *, reason=None):
        await _req(self._state, "DELETE", f"/guilds/{self.guild.id}/roles/{self.id}", reason=reason)


class Member(_Snow):
    _eq_tipo = "membro"

    def __init__(self, *, guild, data: dict, user: dict | None = None):
        self.guild, self._state = guild, guild._state
        u = user or data["user"]
        self._user = self._state._user_de_payload(u)
        self.id = self._user.id
        self._atualizar(data)

    def _atualizar(self, d):
        self._role_ids = [int(r) for r in d.get("roles", [])]
        self.nick = d.get("nick")
        self.joined_at = _dt(d.get("joined_at"))
        self.premium_since = _dt(d.get("premium_since"))
        self.pending = d.get("pending", False)
        self._timed_out = _dt(d.get("communication_disabled_until"))
        self._avatar = d.get("avatar")
        self.voice = None
        self.flags = d.get("flags", 0)

    # atributos do usuário repassados
    def __getattr__(self, n):
        if n in ("_user",): raise AttributeError(n)
        return getattr(self._user, n)
    @property
    def name(self): return self._user.name
    @property
    def bot(self): return self._user.bot
    @property
    def global_name(self): return self._user.global_name
    @property
    def discriminator(self): return self._user.discriminator
    @property
    def banner(self): return self._user.banner
    @property
    def mention(self): return f"<@{self.id}>"
    @property
    def display_name(self): return self.nick or self._user.display_name
    @property
    def avatar(self): return self._user.avatar
    @property
    def guild_avatar(self): return _asset(f"guilds/{self.guild.id}/users/{self.id}/avatars", self._avatar)
    @property
    def display_avatar(self): return self.guild_avatar or self._user.display_avatar
    @property
    def roles(self):
        r = [self.guild.default_role]
        for i in self._role_ids:
            x = self.guild.get_role(i)
            if x is not None: r.append(x)
        r.sort(); return r
    @property
    def top_role(self): return self.roles[-1]
    @property
    def timed_out_until(self):
        t = self._timed_out
        return t if t and t > datetime.datetime.now(datetime.timezone.utc) else None
    @property
    def colour(self):
        from .colour import Colour
        for r in reversed(self.roles):
            if r._color: return Colour(r._color)
        return Colour(0)
    color = colour
    @property
    def guild_permissions(self):
        if self.guild.owner_id == self.id: return Permissions.all()
        base = self.guild.default_role.permissions.value
        for i in self._role_ids:
            r = self.guild.get_role(i)
            if r is not None: base |= r.permissions.value
        if base & FLAGS["administrator"]: return Permissions.all()
        return Permissions(base)
    @property
    def status(self): return "offline"
    def __str__(self): return str(self._user)
    def __repr__(self): return f"<Member id={self.id} name={self.name!r} guild={self.guild.id}>"
    def mentioned_in(self, m): return self._user.mentioned_in(m)
    def permissions_in(self, canal): return canal.permissions_for(self)
    def get_role(self, rid): return self.guild.get_role(rid) if rid in self._role_ids or rid == self.guild.id else None
    def is_timed_out(self): return self.timed_out_until is not None

    async def send(self, *a, **kw): return await self._user.send(*a, **kw)
    async def create_dm(self): return await self._user.create_dm()

    async def _editar(self, p, reason=None):
        d = await _req(self._state, "PATCH", f"/guilds/{self.guild.id}/members/{self.id}", json=p, reason=reason)
        if d: self._atualizar(d)
        self._state._invalidar_membro(self.guild.id, self.id)

    async def edit(self, *, nick=_NAO, roles=None, mute=None, deafen=None,
                   voice_channel=_NAO, timed_out_until=_NAO, reason=None):
        p: dict[str, Any] = {}
        if nick is not _NAO: p["nick"] = nick
        if roles is not None: p["roles"] = [str(r.id) for r in roles]
        if mute is not None: p["mute"] = mute
        if deafen is not None: p["deaf"] = deafen
        if voice_channel is not _NAO: p["channel_id"] = None if voice_channel is None else str(voice_channel.id)
        if timed_out_until is not _NAO:
            p["communication_disabled_until"] = None if timed_out_until is None else timed_out_until.astimezone(datetime.timezone.utc).isoformat()
        await self._editar(p, reason)

    async def timeout(self, until, *, reason=None):
        if isinstance(until, datetime.timedelta):
            until = datetime.datetime.now(datetime.timezone.utc) + until
        await self.edit(timed_out_until=until, reason=reason)

    async def move_to(self, channel, *, reason=None):
        await self.edit(voice_channel=channel, reason=reason)

    async def add_roles(self, *roles, reason=None, atomic=True):
        for r in roles:
            await _req(self._state, "PUT", f"/guilds/{self.guild.id}/members/{self.id}/roles/{r.id}", reason=reason)
            if r.id not in self._role_ids: self._role_ids.append(r.id)
        self._state._invalidar_membro(self.guild.id, self.id)

    async def remove_roles(self, *roles, reason=None, atomic=True):
        for r in roles:
            await _req(self._state, "DELETE", f"/guilds/{self.guild.id}/members/{self.id}/roles/{r.id}", reason=reason)
            if r.id in self._role_ids: self._role_ids.remove(r.id)
        self._state._invalidar_membro(self.guild.id, self.id)

    async def kick(self, *, reason=None):
        await _req(self._state, "DELETE", f"/guilds/{self.guild.id}/members/{self.id}", reason=reason)

    async def ban(self, *, delete_message_days=None, delete_message_seconds=None, reason=None):
        p = {}
        if delete_message_seconds is not None: p["delete_message_seconds"] = delete_message_seconds
        elif delete_message_days is not None: p["delete_message_seconds"] = delete_message_days * 86400
        await _req(self._state, "PUT", f"/guilds/{self.guild.id}/bans/{self.id}", json=p, reason=reason)



class Attachment(_Snow):
    _eq_tipo = "anexo"

    def __init__(self, *, data: dict, state):
        self._state = state; self.id = int(data["id"]); self.filename = data["filename"]
        self.url, self.proxy_url = data["url"], data.get("proxy_url")
        self.size = data.get("size", 0); self.content_type = data.get("content_type")
        self.width, self.height = data.get("width"), data.get("height")
        self.description = data.get("description"); self.ephemeral = data.get("ephemeral", False)
    def is_spoiler(self): return self.filename.startswith("SPOILER_")
    async def read(self, *, use_cached=False):
        async with self._state._sessao().get(self.url) as r: return await r.read()
    async def save(self, fp, *, seek_begin=True, use_cached=False):
        dados = await self.read()
        if hasattr(fp, "write"): fp.write(dados)
        else:
            with open(fp, "wb") as f: f.write(dados)
        return len(dados)
    async def to_file(self, *, filename=None, description=None, spoiler=False):
        import io
        from .misc import File
        return File(io.BytesIO(await self.read()), filename or self.filename, spoiler=spoiler, description=description)
    def __repr__(self): return f"<Attachment id={self.id} filename={self.filename!r}>"


class MessageReference:
    def __init__(self, *, message_id=None, channel_id=None, guild_id=None, fail_if_not_exists=True):
        self.message_id, self.channel_id, self.guild_id = message_id, channel_id, guild_id
        self.fail_if_not_exists = fail_if_not_exists; self.resolved = None; self.cached_message = None
    @classmethod
    def from_message(cls, m, *, fail_if_not_exists=True):
        return cls(message_id=m.id, channel_id=m.channel.id, guild_id=getattr(m.guild, "id", None), fail_if_not_exists=fail_if_not_exists)
    def to_reference(self):
        d = {"message_id": str(self.message_id), "channel_id": str(self.channel_id), "fail_if_not_exists": self.fail_if_not_exists}
        if self.guild_id: d["guild_id"] = str(self.guild_id)
        return d


class MessageFlags:
    """Flags de mensagem (como no discord.py): .crossposted, .ephemeral, .suppress_embeds ... e .value."""
    VALID_FLAGS = {'crossposted': 1, 'is_crossposted': 2, 'suppress_embeds': 4, 'source_message_deleted': 8, 'urgent': 16, 'has_thread': 32, 'ephemeral': 64, 'loading': 128, 'failed_to_mention_some_roles_in_thread': 256, 'suppress_notifications': 4096, 'silent': 4096, 'voice': 8192, 'forwarded': 16384, 'components_v2': 32768}
    __slots__ = ("value",)

    def __init__(self, value: int = 0, **kw):
        object.__setattr__(self, "value", int(value))
        for k, v in kw.items():
            if k not in self.VALID_FLAGS: raise TypeError(f"{k!r} não é uma flag válida")
            setattr(self, k, v)

    def __getattr__(self, nome):
        if nome in MessageFlags.VALID_FLAGS:
            b = MessageFlags.VALID_FLAGS[nome]; return (self.value & b) == b
        raise AttributeError(nome)

    def __setattr__(self, nome, v):
        if nome in MessageFlags.VALID_FLAGS:
            b = MessageFlags.VALID_FLAGS[nome]
            object.__setattr__(self, "value", (self.value | b) if v else (self.value & ~b)); return
        object.__setattr__(self, nome, v)

    def __int__(self): return self.value
    def __index__(self): return self.value
    def __eq__(self, o): return (isinstance(o, MessageFlags) and o.value == self.value) or (isinstance(o, int) and o == self.value)
    def __hash__(self): return hash(self.value)
    def __iter__(self):
        for n, b in self.VALID_FLAGS.items(): yield n, (self.value & b) == b
    def __repr__(self): return f"<MessageFlags value={self.value}>"


class Message(_Snow):
    _eq_tipo = "mensagem"

    def __init__(self, *, state, channel, data: dict):
        self._state, self.channel = state, channel
        self.id = int(data["id"]); self._atualizar(data)

    def _atualizar(self, d):
        s = self._state
        self.content = d.get("content", getattr(self, "content", ""))
        self.guild = getattr(self.channel, "guild", None)
        if self.guild is None and d.get("guild_id"): self.guild = s.get_guild(int(d["guild_id"]))
        au = d.get("author")
        self.webhook_id = int(d["webhook_id"]) if d.get("webhook_id") else None
        if au is not None:
            if d.get("member") and self.guild is not None and not self.webhook_id:
                self.author = Member(guild=self.guild, data=d["member"], user=au)
            else:
                self.author = s._user_de_payload(au)
        self.attachments = [Attachment(data=a, state=s) for a in d.get("attachments", [])]
        self.embeds = [_embed(e) for e in d.get("embeds", [])]
        self.mentions = [s._user_de_payload(u) for u in d.get("mentions", [])]
        self.role_mentions = ([r for r in (self.guild.get_role(int(i)) for i in d.get("mention_roles", [])) if r] if self.guild else [])
        self.mention_everyone = d.get("mention_everyone", False)
        self.pinned = d.get("pinned", False); self.tts = d.get("tts", False)
        from .enums import MessageType as _MT
        try: self.type = _MT(d.get("type", 0))
        except ValueError: self.type = d.get("type", 0)         # tipo novo ainda desconhecido: mantém o inteiro
        self.flags = MessageFlags(d.get("flags", 0) or 0)
        self.created_at_str = None
        self._ts = _dt(d.get("timestamp")); self.edited_at = _dt(d.get("edited_timestamp"))
        self.components = d.get("components", [])
        ref = d.get("message_reference")
        self.reference = MessageReference(message_id=int(ref["message_id"]) if ref.get("message_id") else None,
                                          channel_id=int(ref["channel_id"]) if ref.get("channel_id") else None,
                                          guild_id=int(ref["guild_id"]) if ref.get("guild_id") else None) if ref else None
        self.reactions = []
        self.stickers = d.get("sticker_items", [])
        self.interaction_metadata = d.get("interaction_metadata")
        self.application_id = d.get("application_id")

    @property
    def created_at(self): return self._ts or snowflake_time(self.id)
    @property
    def clean_content(self): return self.content
    @property
    def channel_mentions(self): return []
    @property
    def jump_url(self): return f"https://discord.com/channels/{getattr(self.guild, 'id', '@me')}/{self.channel.id}/{self.id}"
    @property
    def system_content(self): return self.content
    async def publish(self):
        await self._json("POST", f"/channels/{self.channel.id}/messages/{self.id}/crosspost")
        return self

    def is_system(self):
        from .enums import MessageType as T
        return self.type not in (T.default, T.reply, T.chat_input_command, T.context_menu_command, T.thread_starter_message, T.poll_result)
    def to_reference(self, **kw): return MessageReference.from_message(self, **kw).to_reference()
    def __repr__(self): return f"<Message id={self.id} channel={self.channel.id}>"

    async def _json(self, metodo, caminho, **kw): return await _req(self._state, metodo, caminho, **kw)

    async def edit(self, *, content=_NAO, embed=_NAO, embeds=_NAO, view=_NAO, attachments=_NAO, delete_after=None,
                   allowed_mentions=None, suppress=None, file=None, files=None):
        p, arqs = montar(self._state, content=content, embed=embed, embeds=embeds, view=view, attachments=attachments,
                         allowed_mentions=allowed_mentions, file=file, files=files)
        if suppress is not None: p["flags"] = p.get("flags", 0) | (4 if suppress else 0)
        kw = {"form": multipart(p, arqs)} if arqs else {"json": p}
        d = await self._json("PATCH", f"/channels/{self.channel.id}/messages/{self.id}", **kw)
        self._atualizar(d)
        if view not in (_NAO, None): self._state._registrar_view(view, self.id)
        if delete_after is not None: self._state._apagar_depois(self, delete_after)
        return self

    async def delete(self, *, delay=None):
        if delay is not None:
            self._state._apagar_depois(self, delay); return
        await self._json("DELETE", f"/channels/{self.channel.id}/messages/{self.id}")

    async def reply(self, content=None, **kw):
        return await self.channel.send(content, reference=self, **kw)

    async def add_reaction(self, emoji):
        await self._json("PUT", f"/channels/{self.channel.id}/messages/{self.id}/reactions/{_emoji_url(emoji)}/@me")
    async def remove_reaction(self, emoji, member):
        quem = "@me" if getattr(member, "id", member) == getattr(self._state.user, "id", None) else getattr(member, "id", member)
        await self._json("DELETE", f"/channels/{self.channel.id}/messages/{self.id}/reactions/{_emoji_url(emoji)}/{quem}")
    async def clear_reactions(self):
        await self._json("DELETE", f"/channels/{self.channel.id}/messages/{self.id}/reactions")
    async def pin(self, *, reason=None):
        await self._json("PUT", f"/channels/{self.channel.id}/pins/{self.id}", reason=reason)
    async def unpin(self, *, reason=None):
        await self._json("DELETE", f"/channels/{self.channel.id}/pins/{self.id}", reason=reason)
    async def fetch(self):
        d = await self._json("GET", f"/channels/{self.channel.id}/messages/{self.id}"); self._atualizar(d); return self


def _embed(d):
    from .embed import Embed
    return Embed.from_dict(d)


def _emoji_url(e) -> str:
    """Emoji unicode, '<:nome:id>' / '<a:nome:id>', ou objeto com name/id -> segmento de URL."""
    from urllib.parse import quote
    if isinstance(e, str):
        if e.startswith("<") and e.endswith(">"):
            e = e[1:-1]
            if e.startswith("a:"): e = e[2:]
            e = e.lstrip(":")
        return quote(e, safe=":")
    nome = getattr(e, "name", None)
    return quote(f"{nome}:{e.id}" if getattr(e, "id", None) else nome, safe=":")


class Emoji(_Snow):
    _eq_tipo = "emoji"

    def __init__(self, *, guild, data: dict):
        self.guild, self._state = guild, guild._state
        self.id = int(data["id"]); self.name = data.get("name"); self.animated = data.get("animated", False)
        self.managed = data.get("managed", False); self.available = data.get("available", True)
        self.require_colons = data.get("require_colons", True)
        self._role_ids = [int(r) for r in data.get("roles", [])]
        self.user = self._state._user_de_payload(data["user"]) if data.get("user") else None
    @property
    def url(self): return f"{CDN}/emojis/{self.id}.{'gif' if self.animated else 'png'}"
    @property
    def roles(self): return [r for r in (self.guild.get_role(i) for i in self._role_ids) if r]
    def is_usable(self): return self.available
    def __str__(self): return f"<{'a' if self.animated else ''}:{self.name}:{self.id}>"
    def __repr__(self): return f"<Emoji id={self.id} name={self.name!r} animated={self.animated}>"
    async def read(self):
        async with self._state._sessao().get(self.url) as r: return await r.read()
    async def delete(self, *, reason=None):
        await _req(self._state, "DELETE", f"/guilds/{self.guild.id}/emojis/{self.id}", reason=reason)
    async def edit(self, *, name=None, roles=None, reason=None):
        p = {}
        if name is not None: p["name"] = name
        if roles is not None: p["roles"] = [str(r.id) for r in roles]
        d = await _req(self._state, "PATCH", f"/guilds/{self.guild.id}/emojis/{self.id}", json=p, reason=reason)
        return Emoji(guild=self.guild, data=d)


class GuildSticker(_Snow):
    _eq_tipo = "figurinha"

    def __init__(self, *, state, data: dict, guild=None):
        from .enums import StickerFormatType
        self._state, self.guild = state, guild
        self.id = int(data["id"]); self.name = data.get("name"); self.description = data.get("description")
        self.emoji = data.get("tags"); self.available = data.get("available", True)
        self.format = StickerFormatType(data.get("format_type", 1))
        self.user = state._user_de_payload(data["user"]) if data.get("user") else None
    @property
    def url(self):
        ext = {1: "png", 2: "png", 3: "json", 4: "gif"}.get(self.format.value, "png")
        return f"{CDN}/stickers/{self.id}.{ext}"
    def __repr__(self): return f"<GuildSticker id={self.id} name={self.name!r}>"
    async def delete(self, *, reason=None):
        await _req(self._state, "DELETE", f"/guilds/{self.guild.id}/stickers/{self.id}", reason=reason)
    async def edit(self, *, name=None, description=None, emoji=None, reason=None):
        p = {k: v for k, v in (("name", name), ("description", description), ("tags", emoji)) if v is not None}
        d = await _req(self._state, "PATCH", f"/guilds/{self.guild.id}/stickers/{self.id}", json=p, reason=reason)
        return GuildSticker(state=self._state, data=d, guild=self.guild)


class Poll:
    def __init__(self, *a, **kw): raise NotImplementedError("enquetes (discord.Poll) ainda não suportadas na Crystal Gateway")
