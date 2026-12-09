"""Modelos de dados Discord independentes de discord.py.

Os modelos representam snapshots da API; campos desconhecidos são preservados em
``raw`` para evitar perda de dados quando a API adiciona propriedades.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .state import ConnectionState


def _str_id(value: Any) -> str | None:
    return str(value) if value is not None else None


@dataclass(slots=True)
class User:
    id: str
    username: str = ""
    discriminator: str = "0"
    global_name: str | None = None
    avatar: str | None = None
    bot: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "User":
        return cls(id=str(data["id"]), username=data.get("username", ""),
                   discriminator=str(data.get("discriminator", "0")),
                   global_name=data.get("global_name"), avatar=data.get("avatar"),
                   bot=bool(data.get("bot", False)), raw=dict(data))

    @property
    def display_name(self) -> str:
        return self.global_name or self.username

    @property
    def mention(self) -> str:
        return f"<@{self.id}>"


@dataclass(slots=True)
class Role:
    id: str
    guild_id: str
    name: str = ""
    color: int = 0
    hoist: bool = False
    position: int = 0
    permissions: int = 0
    managed: bool = False
    mentionable: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any], guild_id: str) -> "Role":
        return cls(str(data["id"]), str(guild_id), data.get("name", ""),
                   int(data.get("color", 0)), bool(data.get("hoist", False)),
                   int(data.get("position", 0)), int(data.get("permissions", 0)),
                   bool(data.get("managed", False)), bool(data.get("mentionable", False)), dict(data))

    @property
    def mention(self) -> str:
        return f"<@&{self.id}>"


@dataclass(slots=True)
class Channel:
    id: str
    type: int
    name: str | None = None
    guild_id: str | None = None
    parent_id: str | None = None
    topic: str | None = None
    position: int = 0
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    _state: "ConnectionState | None" = field(default=None, repr=False, compare=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any], state: "ConnectionState | None" = None) -> "Channel":
        return cls(str(data["id"]), int(data.get("type", 0)), data.get("name"),
                   _str_id(data.get("guild_id")), _str_id(data.get("parent_id")),
                   data.get("topic"), int(data.get("position", 0)), dict(data), state)

    @property
    def mention(self) -> str:
        return f"<#{self.id}>"

    async def send(self, content: str | None = None, *, embeds: list[dict[str, Any]] | None = None,
                   components: list[dict[str, Any]] | None = None, **kwargs: Any) -> "Message":
        if self._state is None or self._state.rest is None:
            raise RuntimeError("Channel não está ligado a um cliente REST")
        payload = dict(kwargs)
        if content is not None: payload["content"] = content
        if embeds is not None: payload["embeds"] = embeds
        if components is not None: payload["components"] = components
        data = await self._state.rest.post(f"/channels/{self.id}/messages", json=payload)
        return Message.from_payload(data, self._state)


@dataclass(slots=True)
class Attachment:
    id: str
    filename: str
    url: str
    proxy_url: str | None = None
    size: int = 0
    content_type: str | None = None
    width: int | None = None
    height: int | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "Attachment":
        return cls(str(data["id"]), data.get("filename", ""), data.get("url", ""),
                   data.get("proxy_url"), int(data.get("size", 0)), data.get("content_type"),
                   data.get("width"), data.get("height"), dict(data))


@dataclass(slots=True)
class Message:
    id: str
    channel_id: str
    content: str = ""
    author: User | None = None
    guild_id: str | None = None
    timestamp: str | None = None
    edited_timestamp: str | None = None
    attachments: list[Attachment] = field(default_factory=list)
    embeds: list[dict[str, Any]] = field(default_factory=list)
    pinned: bool = False
    tts: bool = False
    type: int = 0
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    _state: "ConnectionState | None" = field(default=None, repr=False, compare=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any], state: "ConnectionState | None" = None) -> "Message":
        author_data = data.get("author") or {}
        author = User.from_payload(author_data) if author_data.get("id") else None
        return cls(str(data["id"]), str(data["channel_id"]), data.get("content", ""), author,
                   _str_id(data.get("guild_id")), data.get("timestamp"), data.get("edited_timestamp"),
                   [Attachment.from_payload(x) for x in data.get("attachments", [])],
                   list(data.get("embeds", [])), bool(data.get("pinned", False)),
                   bool(data.get("tts", False)), int(data.get("type", 0)), dict(data), state)

    async def edit(self, *, content: str | None = None, **kwargs: Any) -> "Message":
        if self._state is None or self._state.rest is None: raise RuntimeError("Message sem cliente REST")
        payload = dict(kwargs)
        if content is not None: payload["content"] = content
        data = await self._state.rest.patch(f"/channels/{self.channel_id}/messages/{self.id}", json=payload)
        return Message.from_payload(data, self._state)

    async def delete(self, *, reason: str | None = None) -> None:
        if self._state is None or self._state.rest is None: raise RuntimeError("Message sem cliente REST")
        await self._state.rest.delete(f"/channels/{self.channel_id}/messages/{self.id}", reason=reason)

    async def reply(self, content: str, **kwargs: Any) -> "Message":
        allowed = kwargs.pop("allowed_mentions", None)
        payload = {"content": content, "message_reference": {"message_id": self.id}}
        payload.update(kwargs)
        if allowed is not None: payload["allowed_mentions"] = allowed
        if self._state is None or self._state.rest is None: raise RuntimeError("Message sem cliente REST")
        data = await self._state.rest.post(f"/channels/{self.channel_id}/messages", json=payload)
        return Message.from_payload(data, self._state)


@dataclass(slots=True)
class Member:
    user: User
    guild_id: str
    nick: str | None = None
    roles: list[str] = field(default_factory=list)
    joined_at: str | None = None
    deaf: bool = False
    mute: bool = False
    pending: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any], guild_id: str) -> "Member":
        user_data = data.get("user") or {}
        return cls(User.from_payload(user_data), str(guild_id), data.get("nick"),
                   [str(x) for x in data.get("roles", [])], data.get("joined_at"),
                   bool(data.get("deaf", False)), bool(data.get("mute", False)),
                   bool(data.get("pending", False)), dict(data))

    @property
    def id(self) -> str: return self.user.id
    @property
    def mention(self) -> str: return self.user.mention
    @property
    def display_name(self) -> str: return self.nick or self.user.display_name


@dataclass(slots=True)
class Guild:
    id: str
    name: str = ""
    owner_id: str | None = None
    member_count: int = 0
    unavailable: bool = False
    roles: dict[str, Role] = field(default_factory=dict)
    channels: dict[str, Channel] = field(default_factory=dict)
    members: dict[str, Member] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_payload(cls, data: dict[str, Any], state: "ConnectionState | None" = None) -> "Guild":
        gid = str(data["id"])
        guild = cls(gid, data.get("name", ""), _str_id(data.get("owner_id")),
                    int(data.get("member_count", 0)), bool(data.get("unavailable", False)), raw=dict(data))
        guild.roles = {str(x["id"]): Role.from_payload(x, gid) for x in data.get("roles", []) if x.get("id")}
        guild.channels = {str(x["id"]): Channel.from_payload(x, state) for x in data.get("channels", []) if x.get("id")}
        guild.members = {str((x.get("user") or {}).get("id")): Member.from_payload(x, gid)
                         for x in data.get("members", []) if (x.get("user") or {}).get("id")}
        return guild

    @property
    def member_cache_count(self) -> int: return len(self.members)
