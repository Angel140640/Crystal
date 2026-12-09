"""Estado/cache de alto nível alimentado pelos Dispatches do Gateway."""
from __future__ import annotations
from typing import Any
from .events import EventDispatcher
from .models import User, Guild, Member, Role, Channel, Message

class ConnectionState:
    def __init__(self, *, rest: Any = None, dispatcher: EventDispatcher | None = None,
                 message_cache_size: int = 1000) -> None:
        self.rest = rest
        self.dispatcher = dispatcher or EventDispatcher()
        self.user: User | None = None
        self.guilds: dict[str, Guild] = {}
        self.users: dict[str, User] = {}
        self.channels: dict[str, Channel] = {}
        self.messages: dict[str, Message] = {}
        self.message_cache_size = max(0, int(message_cache_size))
        self._message_order: list[str] = []

    async def process(self, event: str, data: dict[str, Any]) -> None:
        handler = getattr(self, f"_on_{event.lower()}", None)
        args = handler(data) if handler else (data,)
        if args is None: return
        if not isinstance(args, tuple): args = (args,)
        await self.dispatcher.dispatch(event, *args)

    def _remember_user(self, payload: dict[str, Any] | None) -> User | None:
        if not payload or not payload.get("id"): return None
        user = User.from_payload(payload)
        self.users[user.id] = user
        return user

    def _on_ready(self, data: dict[str, Any]) -> tuple[dict[str, Any]]:
        self.user = self._remember_user(data.get("user"))
        for item in data.get("guilds", []):
            gid = str(item.get("id"))
            if gid: self.guilds.setdefault(gid, Guild(gid, unavailable=True))
        return (data,)

    def _on_resumed(self, data: dict[str, Any]) -> tuple[dict[str, Any]]: return (data,)

    def _on_guild_create(self, data: dict[str, Any]) -> tuple[Guild]:
        guild = Guild.from_payload(data, self)
        self.guilds[guild.id] = guild
        for channel in guild.channels.values(): self.channels[channel.id] = channel
        for member in guild.members.values(): self.users[member.user.id] = member.user
        return (guild,)

    def _on_guild_update(self, data: dict[str, Any]) -> tuple[Guild]:
        guild = Guild.from_payload(data, self)
        old = self.guilds.get(guild.id)
        if old:
            guild.members = old.members or guild.members
            guild.channels = old.channels or guild.channels
            guild.roles = old.roles or guild.roles
        self.guilds[guild.id] = guild
        return (guild,)

    def _on_guild_delete(self, data: dict[str, Any]) -> tuple[Guild | dict[str, Any]]:
        gid = str(data.get("id")); old = self.guilds.pop(gid, None)
        if data.get("unavailable"):
            if old: old.unavailable = True; self.guilds[gid] = old
        else:
            for cid in list(self.channels):
                if self.channels[cid].guild_id == gid: self.channels.pop(cid, None)
        return (old or data,)

    def _on_channel_create(self, data: dict[str, Any]) -> tuple[Channel]:
        channel = Channel.from_payload(data, self); self.channels[channel.id] = channel
        guild = self.guilds.get(channel.guild_id or "")
        if guild: guild.channels[channel.id] = channel
        return (channel,)

    def _on_channel_update(self, data: dict[str, Any]) -> tuple[Channel]: return self._on_channel_create(data)

    def _on_channel_delete(self, data: dict[str, Any]) -> tuple[Channel | dict[str, Any]]:
        channel = self.channels.pop(str(data.get("id")), None)
        if channel and channel.guild_id in self.guilds: self.guilds[channel.guild_id].channels.pop(channel.id, None)
        return (channel or data,)

    def _on_guild_role_create(self, data: dict[str, Any]) -> tuple[Role | dict[str, Any]]:
        gid = str(data.get("guild_id")); role_data = data.get("role") or {}; guild = self.guilds.get(gid)
        role = Role.from_payload(role_data, gid) if role_data.get("id") else None
        if guild and role: guild.roles[role.id] = role
        return (role or data,)

    def _on_guild_role_update(self, data: dict[str, Any]) -> tuple[Role | dict[str, Any]]: return self._on_guild_role_create(data)

    def _on_guild_role_delete(self, data: dict[str, Any]) -> tuple[Role | dict[str, Any]]:
        gid, rid = str(data.get("guild_id")), str(data.get("role_id")); guild = self.guilds.get(gid)
        role = guild.roles.pop(rid, None) if guild else None
        return (role or data,)

    def _on_guild_member_add(self, data: dict[str, Any]) -> tuple[Member]:
        gid = str(data.get("guild_id")); member = Member.from_payload(data, gid)
        self.users[member.user.id] = member.user
        guild = self.guilds.get(gid)
        if guild: guild.members[member.id] = member; guild.member_count += 1
        return (member,)

    def _on_guild_member_update(self, data: dict[str, Any]) -> tuple[Member | dict[str, Any]]:
        gid = str(data.get("guild_id")); user = self.users.get(str((data.get("user") or {}).get("id")))
        if user is None: user = self._remember_user(data.get("user"))
        guild = self.guilds.get(gid)
        if user:
            member_data = dict(data); member_data["user"] = user.raw
            member = Member.from_payload(member_data, gid)
            if guild: guild.members[member.id] = member
            return (member,)
        return (data,)

    def _on_guild_member_remove(self, data: dict[str, Any]) -> tuple[Member | dict[str, Any]]:
        gid = str(data.get("guild_id")); uid = str((data.get("user") or {}).get("id")); guild = self.guilds.get(gid)
        member = guild.members.pop(uid, None) if guild else None
        if guild and member: guild.member_count = max(0, guild.member_count - 1)
        return (member or data,)

    def _on_message_create(self, data: dict[str, Any]) -> tuple[Message]:
        message = Message.from_payload(data, self)
        if message.author: self.users[message.author.id] = message.author
        if self.message_cache_size:
            self.messages[message.id] = message; self._message_order.append(message.id)
            while len(self._message_order) > self.message_cache_size:
                expired = self._message_order.pop(0); self.messages.pop(expired, None)
        return (message,)

    def _on_message_update(self, data: dict[str, Any]) -> tuple[Message]:
        mid = str(data.get("id")); old = self.messages.get(mid)
        merged = dict(old.raw) if old else {}; merged.update(data)
        if "channel_id" not in merged: merged["channel_id"] = str(data.get("channel_id", ""))
        message = Message.from_payload(merged, self)
        if self.message_cache_size: self.messages[mid] = message
        return (message,)

    def _on_message_delete(self, data: dict[str, Any]) -> tuple[Message | dict[str, Any]]:
        message = self.messages.pop(str(data.get("id")), None)
        return (message or data,)

    def _on_user_update(self, data: dict[str, Any]) -> tuple[User]:
        self.user = self._remember_user(data) or self.user
        return (self.user,) if self.user else (data,)

    def get_guild(self, guild_id: int | str) -> Guild | None: return self.guilds.get(str(guild_id))
    def get_channel(self, channel_id: int | str) -> Channel | None: return self.channels.get(str(channel_id))
    def get_user(self, user_id: int | str) -> User | None: return self.users.get(str(user_id))
    def get_message(self, message_id: int | str) -> Message | None: return self.messages.get(str(message_id))
