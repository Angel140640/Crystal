"""Guild e canais (enxutos). Membros NÃO ficam em cache: ``get_member`` só devolve o que já foi visto/pedido."""
from __future__ import annotations

from typing import Any

from .enums import ChannelType
from .mensagens import _NAO_DADO as _NAO, montar, multipart
from .misc import Object
from .models import Asset, Member, Message, Role, _Snow, _asset, _dt, _req
from .permissions import FLAGS, PermissionOverwrite, Permissions


def state_membros_compactos(state) -> bool:
    return getattr(state, "membros_modo", "compact") != "off"


_TODAS_CANAL = 8555290110197585   # Permissions.all_channel() do discord.py 2.7.1


class _Mensageavel:
    """send/fetch_message/history/typing/purge para qualquer canal de texto ou DM."""

    async def _destino(self) -> int: return self.id

    async def send(self, content=None, *, tts=False, embed=_NAO, embeds=_NAO, file=None, files=None, view=_NAO,
                   allowed_mentions=None, reference=None, mention_author=None, delete_after=None, silent=False,
                   suppress_embeds=False, **extra):
        if "poll" in extra and extra["poll"] is not None:
            raise NotImplementedError("enquetes (poll=) ainda não suportadas na Crystal Gateway")
        p, arqs = montar(self._state, content=content if content is not None else _NAO, embed=embed, embeds=embeds,
                         view=view, tts=tts, file=file, files=files, allowed_mentions=allowed_mentions,
                         reference=reference, mention_author=mention_author, silent=silent, suppress_embeds=suppress_embeds)
        kw = {"form": multipart(p, arqs)} if arqs else {"json": p}
        d = await _req(self._state, "POST", f"/channels/{await self._destino()}/messages", **kw)
        m = Message(state=self._state, channel=self, data=d)
        if view not in (_NAO, None): self._state._registrar_view(view, m.id)
        if delete_after is not None: self._state._apagar_depois(m, delete_after)
        return m

    async def fetch_message(self, mid):
        d = await _req(self._state, "GET", f"/channels/{self.id}/messages/{mid}")
        return Message(state=self._state, channel=self, data=d)

    def get_partial_message(self, mid):
        return Message(state=self._state, channel=self, data={"id": str(mid), "content": ""})

    async def pins(self):
        d = await _req(self._state, "GET", f"/channels/{self.id}/pins")
        itens = d.get("items", d) if isinstance(d, dict) else d
        return [Message(state=self._state, channel=self, data=i.get("message", i)) for i in itens]

    async def history(self, *, limit=100, before=None, after=None, around=None, oldest_first=None):
        """Async-iterable: ``async for m in channel.history(limit=50)`` (pagina de 100 em 100)."""
        restante = limit
        cursor = {"before": getattr(before, "id", before), "after": getattr(after, "id", after)}
        asc = oldest_first if oldest_first is not None else after is not None
        while restante is None or restante > 0:
            n = 100 if restante is None else min(100, restante)
            params = {"limit": n}
            for k, v in cursor.items():
                if v: params[k] = v
            lote = await _req(self._state, "GET", f"/channels/{self.id}/messages", params=params)
            if not lote: return
            if asc: lote = lote[::-1]
            for d in lote: yield Message(state=self._state, channel=self, data=d)
            if len(lote) < n: return
            ultimo = lote[-1]["id"]
            cursor = {"after": ultimo} if asc else {"before": ultimo}
            if restante is not None: restante -= len(lote)

    async def purge(self, *, limit=100, check=None, before=None, after=None, bulk=True, reason=None):
        import datetime
        corte = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=14)
        alvos = []
        async for m in self.history(limit=limit, before=before, after=after):
            if check is None or check(m): alvos.append(m)
        novos = [m for m in alvos if m.created_at > corte]
        velhos = [m for m in alvos if m.created_at <= corte]
        for i in range(0, len(novos), 100):
            lote = novos[i:i + 100]
            if len(lote) == 1: await lote[0].delete()
            else: await _req(self._state, "POST", f"/channels/{self.id}/messages/bulk-delete",
                             json={"messages": [str(m.id) for m in lote]}, reason=reason)
        for m in velhos: await m.delete()
        return alvos

    async def delete_messages(self, messages, *, reason=None):
        msgs = list(messages)
        if not msgs: return
        if len(msgs) == 1: await msgs[0].delete(); return
        for i in range(0, len(msgs), 100):
            lote = msgs[i:i + 100]
            if len(lote) == 1: await lote[0].delete()
            else: await _req(self._state, "POST", f"/channels/{self.id}/messages/bulk-delete",
                             json={"messages": [str(m.id) for m in lote]}, reason=reason)

    def typing(self): return _Digitando(self)
    async def trigger_typing(self): await _req(self._state, "POST", f"/channels/{self.id}/typing")


class _Digitando:
    def __init__(self, canal): self.canal = canal; self._t = None
    def __await__(self): return self.canal.trigger_typing().__await__()
    async def __aenter__(self):
        import asyncio
        await self.canal.trigger_typing()
        async def loop():
            while True:
                await asyncio.sleep(8)
                try: await self.canal.trigger_typing()
                except Exception: return
        self._t = asyncio.create_task(loop()); return self
    async def __aexit__(self, *a):
        if self._t: self._t.cancel()


class _CanalGuild(_Snow):
    _eq_tipo = "canal"

    def __init__(self, *, guild, data: dict):
        self.guild, self._state = guild, guild._state
        self.id = int(data["id"]); self._atualizar(data)

    def _atualizar(self, d):
        self.name = d.get("name"); self.position = d.get("position", 0)
        self.parent_id = int(d["parent_id"]) if d.get("parent_id") else None
        self.type = ChannelType(d["type"]) if d.get("type") in {e.value for e in ChannelType} else d.get("type")
        self._overwrites = []
        for o in d.get("permission_overwrites", []):
            self._overwrites.append((int(o["id"]), o["type"], Permissions(int(o["allow"])), Permissions(int(o["deny"]))))
        self.topic = d.get("topic"); self.nsfw = d.get("nsfw", False)
        self.slowmode_delay = d.get("rate_limit_per_user", 0)
        self.user_limit = d.get("user_limit", 0); self.bitrate = d.get("bitrate")
        self.last_message_id = d.get("last_message_id")

    @property
    def mention(self): return f"<#{self.id}>"
    @property
    def category(self): return self.guild.get_channel(self.parent_id) if self.parent_id else None
    @property
    def jump_url(self): return f"https://discord.com/channels/{self.guild.id}/{self.id}"
    @property
    def members(self): return [m for m in self.guild.members if self.permissions_for(m).view_channel]
    @property
    def overwrites(self):
        r = {}
        for i, tipo, a, d in self._overwrites:
            alvo = self.guild.get_role(i) if tipo == 0 else self.guild.get_member(i)
            r[alvo or Object(i)] = PermissionOverwrite.from_pair(a, d)
        return r
    def overwrites_for(self, alvo):
        for i, tipo, a, d in self._overwrites:
            if i == alvo.id and tipo == (0 if isinstance(alvo, Role) else 1):
                return PermissionOverwrite.from_pair(a, d)
        return PermissionOverwrite()
    def __str__(self): return self.name or ""
    def __repr__(self): return f"<{type(self).__name__} id={self.id} name={self.name!r}>"

    def permissions_for(self, membro) -> Permissions:
        """Mesma ordem do Discord: base -> @everyone -> cargos -> membro. Admin/dono = tudo."""
        g = self.guild
        if g.owner_id == membro.id: return Permissions.all()
        base = g.default_role.permissions.value
        role_ids = set(getattr(membro, "_role_ids", []))
        for rid in role_ids:
            r = g.get_role(rid)
            if r: base |= r.permissions.value
        if base & FLAGS["administrator"]: return Permissions.all()
        ow = {(i, t): (a.value, d.value) for i, t, a, d in self._overwrites}
        if (g.id, 0) in ow:
            a, d = ow[(g.id, 0)]; base = (base & ~d) | a
        negar = permitir = 0
        for rid in role_ids:
            if (rid, 0) in ow:
                a, d = ow[(rid, 0)]; permitir |= a; negar |= d
        base = (base & ~negar) | permitir
        if (membro.id, 1) in ow:
            a, d = ow[(membro.id, 1)]; base = (base & ~d) | a
        if not base & FLAGS["view_channel"]:
            base &= ~_TODAS_CANAL            # sem ver o canal, perde tudo que é de canal (como o discord.py)
        if getattr(membro, "is_timed_out", lambda: False)():
            base &= FLAGS["view_channel"] | FLAGS["read_message_history"]    # timeout: só ver e ler histórico
        return Permissions(base)

    async def set_permissions(self, alvo, *, overwrite=_NAO, reason=None, **perms):
        if overwrite is _NAO: overwrite = PermissionOverwrite(**perms) if perms else PermissionOverwrite()
        tipo = 0 if isinstance(alvo, Role) else 1
        if overwrite is None or overwrite.is_empty():
            await _req(self._state, "DELETE", f"/channels/{self.id}/permissions/{alvo.id}", reason=reason)
        else:
            a, d = overwrite.pair()
            await _req(self._state, "PUT", f"/channels/{self.id}/permissions/{alvo.id}",
                       json={"allow": str(a.value), "deny": str(d.value), "type": tipo}, reason=reason)

    async def edit(self, *, reason=None, name=None, topic=_NAO, nsfw=None, slowmode_delay=None, user_limit=None,
                   bitrate=None, position=None, category=_NAO, overwrites=None, **_):
        p: dict[str, Any] = {}
        if name is not None: p["name"] = name
        if topic is not _NAO: p["topic"] = topic
        if nsfw is not None: p["nsfw"] = nsfw
        if slowmode_delay is not None: p["rate_limit_per_user"] = slowmode_delay
        if user_limit is not None: p["user_limit"] = user_limit
        if bitrate is not None: p["bitrate"] = bitrate
        if position is not None: p["position"] = position
        if category is not _NAO: p["parent_id"] = None if category is None else category.id
        if overwrites is not None:
            p["permission_overwrites"] = [{"id": str(k.id), "type": 0 if isinstance(k, Role) else 1,
                                           "allow": str(v.pair()[0].value), "deny": str(v.pair()[1].value)}
                                          for k, v in overwrites.items()]
        d = await _req(self._state, "PATCH", f"/channels/{self.id}", json=p, reason=reason)
        self._atualizar(d); return self

    async def delete(self, *, reason=None):
        await _req(self._state, "DELETE", f"/channels/{self.id}", reason=reason)

    async def create_invite(self, *, reason=None, max_age=86400, max_uses=0, temporary=False, unique=True):
        d = await _req(self._state, "POST", f"/channels/{self.id}/invites", reason=reason,
                       json={"max_age": max_age, "max_uses": max_uses, "temporary": temporary, "unique": unique})
        return _Convite(d)


class _Convite:
    def __init__(self, d): self.code = d["code"]; self.url = f"https://discord.gg/{d['code']}"; self._d = d
    def __str__(self): return self.url


class TextChannel(_CanalGuild, _Mensageavel):
    def is_news(self): return self.type == ChannelType.news
    def permissions_for(self, membro) -> Permissions:
        # canal de texto: sem permissões de voz (igual ao discord.py)
        return Permissions(super().permissions_for(membro).value & ~Permissions.voice().value)

    async def create_webhook(self, *, name, avatar=None, reason=None):
        d = await _req(self._state, "POST", f"/channels/{self.id}/webhooks", json={"name": name}, reason=reason)
        return d


class VoiceChannel(_CanalGuild):
    @property
    def voice_states(self): return {}
    @property
    def members(self): return self._state.membros_do_canal_de_voz(self.guild.id, self.id)
    async def send(self, *a, **kw): raise NotImplementedError("chat de voz ainda não suportado")


class StageChannel(VoiceChannel):
    pass


class CategoryChannel(_CanalGuild):
    @property
    def channels(self): return [c for c in self.guild.channels if c.parent_id == self.id]
    @property
    def text_channels(self): return [c for c in self.channels if isinstance(c, TextChannel)]
    @property
    def voice_channels(self): return [c for c in self.channels if isinstance(c, VoiceChannel)]


class ForumChannel(_CanalGuild):
    pass


class Thread(_CanalGuild, _Mensageavel):
    def _atualizar(self, d):
        super()._atualizar(d)
        self.owner_id = int(d["owner_id"]) if d.get("owner_id") else None
        self.parent = self.guild.get_channel(int(d["parent_id"])) if d.get("parent_id") else None
        self.archived = d.get("thread_metadata", {}).get("archived", False)
        self.locked = d.get("thread_metadata", {}).get("locked", False)
    async def join(self): await _req(self._state, "PUT", f"/channels/{self.id}/thread-members/@me")
    async def leave(self): await _req(self._state, "DELETE", f"/channels/{self.id}/thread-members/@me")


class DMChannel(_Snow, _Mensageavel):
    _eq_tipo = "dm"

    def __init__(self, *, state, data: dict):
        self._state = state; self.id = int(data["id"]); self.guild = None
        self.recipient = state._user_de_payload(data["recipients"][0]) if data.get("recipients") else None
        self.type = ChannelType.private
    @property
    def jump_url(self): return f"https://discord.com/channels/@me/{self.id}"
    def __repr__(self): return f"<DMChannel id={self.id}>"
    def permissions_for(self, *_): return Permissions.text()


_CLASSES = {0: TextChannel, 5: TextChannel, 2: VoiceChannel, 13: StageChannel, 4: CategoryChannel,
            15: ForumChannel, 16: ForumChannel, 10: Thread, 11: Thread, 12: Thread}


def novo_canal(guild, data: dict):
    return _CLASSES.get(data.get("type"), TextChannel)(guild=guild, data=data)


class Guild(_Snow):
    _eq_tipo = "servidor"

    def __init__(self, *, state, data: dict, shard_id: int = 0):
        self._state, self.shard_id = state, shard_id
        self.id = int(data["id"])
        self._roles: dict[int, Role] = {}
        self._channels: dict[int, Any] = {}
        self._membros: dict[int, Member] = {}          # objetos já materializados (limitado)
        self._raw: dict[int, dict] = {}                # registro compacto por membro (sem objetos pesados)
        self.unavailable = data.get("unavailable", False)
        self._atualizar(data)

    def _atualizar(self, d):
        if d.get("unavailable"): self.unavailable = True; return
        self.unavailable = False
        self.name = d.get("name"); self.owner_id = int(d["owner_id"]) if d.get("owner_id") else None
        self._icon, self._banner = d.get("icon"), d.get("banner")
        self.member_count = d.get("member_count", getattr(self, "member_count", 0))
        self.features = d.get("features", []); self.description = d.get("description")
        self.premium_tier = d.get("premium_tier", 0)
        self.premium_subscription_count = d.get("premium_subscription_count", 0)
        self._system_channel_id = int(d["system_channel_id"]) if d.get("system_channel_id") else getattr(self, "_system_channel_id", None)
        if "incidents_data" in d: self._incidents = d.get("incidents_data") or {}
        self.preferred_locale = d.get("preferred_locale"); self.large = d.get("large", False)
        from .models import Emoji, GuildSticker
        self.emojis = [Emoji(guild=self, data=e) for e in d.get("emojis", [])]
        self.stickers = [GuildSticker(state=self._state, data=x, guild=self) for x in d.get("stickers", [])]
        if "roles" in d:
            self._roles = {int(r["id"]): Role(guild=self, data=r) for r in d["roles"]}
        if "channels" in d or "threads" in d:
            self._channels = {int(c["id"]): novo_canal(self, c) for c in (*d.get("channels", ()), *d.get("threads", ()))}
        if d.get("members") is not None and state_membros_compactos(self._state):
            for m in d["members"]: self._compactar(m)

    @property
    def icon(self): return _asset(f"icons/{self.id}", self._icon)
    @property
    def banner(self): return _asset(f"banners/{self.id}", self._banner)
    @property
    def default_role(self): return self._roles.get(self.id) or Role(guild=self, data={"id": self.id, "name": "@everyone", "permissions": 0})
    @property
    def roles(self): return sorted(self._roles.values())
    @property
    def channels(self): return list(self._channels.values())
    @property
    def text_channels(self): return sorted((c for c in self._channels.values() if isinstance(c, TextChannel)), key=lambda c: (c.position, c.id))
    @property
    def voice_channels(self): return sorted((c for c in self._channels.values() if isinstance(c, VoiceChannel)), key=lambda c: (c.position, c.id))
    @property
    def categories(self): return sorted((c for c in self._channels.values() if isinstance(c, CategoryChannel)), key=lambda c: (c.position, c.id))
    @property
    def threads(self): return [c for c in self._channels.values() if isinstance(c, Thread)]
    @property
    def members(self): return [m for m in (self.get_member(i) for i in list(self._raw)) if m is not None]
    @property
    def owner(self): return self.get_member(self.owner_id)
    @property
    def me(self):
        u = self._state.user
        return self.get_member(u.id) if u else None
    @property
    def system_channel(self): return self.get_channel(self._system_channel_id) if getattr(self, "_system_channel_id", None) else None
    @property
    def filesize_limit(self): return {2: 50, 3: 100}.get(self.premium_tier, 10) * 1024 * 1024
    @property
    def invites_paused_until(self):
        import datetime
        v = (getattr(self, "_incidents", None) or {}).get("invites_disabled_until")
        if not v: return None
        t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
        return t if t > datetime.datetime.now(datetime.timezone.utc) else None
    @property
    def chunked(self): return False
    def get_channel(self, i): return self._channels.get(int(i)) if i is not None else None
    def get_channel_or_thread(self, i): return self.get_channel(i)
    def get_thread(self, i): c = self.get_channel(i); return c if isinstance(c, Thread) else None
    def get_role(self, i): return self._roles.get(int(i)) if i is not None else None
    def get_member(self, i):
        if i is None: return None
        i = int(i)
        m = self._membros.get(i)
        if m is None and i in self._raw:
            m = Member(guild=self, data=self._raw[i]); self._membros[i] = m
            self._state._limitar_membros(self)
        return m
    def get_emoji(self, i): return next((e for e in self.emojis if e.id == int(i)), None)
    def get_sticker(self, i): return next((s for s in self.stickers if s.id == int(i)), None)
    async def fetch_emoji(self, i):
        from .models import Emoji
        return Emoji(guild=self, data=await _req(self._state, "GET", f"/guilds/{self.id}/emojis/{int(i)}"))
    async def fetch_emojis(self):
        from .models import Emoji
        return [Emoji(guild=self, data=e) for e in await _req(self._state, "GET", f"/guilds/{self.id}/emojis")]
    async def fetch_sticker(self, i):
        from .models import GuildSticker
        return GuildSticker(state=self._state, data=await _req(self._state, "GET", f"/guilds/{self.id}/stickers/{int(i)}"), guild=self)
    async def fetch_stickers(self):
        from .models import GuildSticker
        return [GuildSticker(state=self._state, data=x, guild=self) for x in await _req(self._state, "GET", f"/guilds/{self.id}/stickers")]
    async def create_custom_emoji(self, *, name, image, roles=None, reason=None):
        import base64
        from .models import Emoji
        mime = "image/gif" if image[:3] == b"GIF" else "image/jpeg" if image[:2] == b"\xff\xd8" else "image/png"
        p = {"name": name, "image": f"data:{mime};base64,{base64.b64encode(image).decode()}", "roles": [str(r.id) for r in (roles or [])]}
        return Emoji(guild=self, data=await _req(self._state, "POST", f"/guilds/{self.id}/emojis", json=p, reason=reason))
    async def create_sticker(self, *, name, description, emoji, file, reason=None):
        import aiohttp
        from .models import GuildSticker
        dados = file.read()
        def fab():
            fd = aiohttp.FormData(); fd.add_field("name", name); fd.add_field("description", description or ""); fd.add_field("tags", emoji)
            fd.add_field("file", dados, filename=file.filename, content_type="image/png"); return fd
        return GuildSticker(state=self._state, data=await _req(self._state, "POST", f"/guilds/{self.id}/stickers", form=fab, reason=reason), guild=self)
    def __str__(self): return self.name or ""
    def __repr__(self): return f"<Guild id={self.id} name={self.name!r}>"
    _CAMPOS_USER = ("id", "username", "global_name", "avatar", "bot", "discriminator", "banner", "system", "public_flags")
    _CAMPOS_MEMBRO = ("roles", "nick", "joined_at", "premium_since", "avatar", "communication_disabled_until", "flags", "pending")

    def _compactar(self, data: dict, user: dict | None = None) -> dict:
        """Guarda só o essencial de um membro (descarta deaf/mute, presença, etc.)."""
        u = user or data.get("user")
        r = {k: data[k] for k in self._CAMPOS_MEMBRO if k in data}
        r["user"] = {k: u[k] for k in self._CAMPOS_USER if k in u}
        self._raw[int(u["id"])] = r
        return r

    def _guardar_membro(self, data: dict, user: dict | None = None) -> Member:
        r = self._compactar(data, user)
        m = Member(guild=self, data=r)
        self._membros[m.id] = m
        self._state._limitar_membros(self)
        return m

    def _remover_membro(self, uid: int):
        self._membros.pop(uid, None)
        return self._raw.pop(uid, None)

    # ---- sob demanda (REST + cache TTL do CrystalREST)
    async def fetch_member(self, uid):
        d = await _req(self._state, "GET", f"/guilds/{self.id}/members/{int(uid)}")
        return self._guardar_membro(d)
    async def fetch_members(self, *, limit=1000, after=None):
        """Itera os membros paginando de 1000 em 1000 (limit=None → todos), como o discord.py."""
        restante = None if limit is None else int(limit)
        cursor = getattr(after, "id", after) or 0
        while restante is None or restante > 0:
            params = {"limit": 1000 if restante is None else max(1, min(restante, 1000))}
            if cursor: params["after"] = cursor
            lote = await _req(self._state, "GET", f"/guilds/{self.id}/members", params=params)
            if not lote: break
            for d in lote:
                yield self._guardar_membro(d)
            cursor = int(lote[-1]["user"]["id"])
            if restante is not None: restante -= len(lote)
            if len(lote) < params["limit"]: break
    async def query_members(self, query=None, *, limit=5, user_ids=None, presences=False, cache=True):
        """Busca por prefixo de nome/apelido (REST oficial: /members/search)."""
        if user_ids:
            return [m for m in [await self.fetch_member(i) for i in list(user_ids)[:100]] if m is not None]
        ds = await _req(self._state, "GET", f"/guilds/{self.id}/members/search", params={"query": query or "", "limit": max(1, min(limit, 1000))})
        return [self._guardar_membro(d) for d in ds]

    def audit_logs(self, *, limit=100, before=None, after=None, oldest_first=None, user=None, action=None):
        return _AuditLogs(self, limit=limit, before=before, after=after, oldest_first=oldest_first, user=user, action=action)

    async def fetch_channels(self):
        return [novo_canal(self, c) for c in await _req(self._state, "GET", f"/guilds/{self.id}/channels")]
    async def fetch_roles(self):
        return [Role(guild=self, data=r) for r in await _req(self._state, "GET", f"/guilds/{self.id}/roles")]
    async def fetch_ban(self, user):
        d = await _req(self._state, "GET", f"/guilds/{self.id}/bans/{user.id}")
        return _Ban(self._state._user_de_payload(d["user"]), d.get("reason"))
    async def ban(self, user, *, delete_message_days=None, delete_message_seconds=None, reason=None):
        p = {}
        if delete_message_seconds is not None: p["delete_message_seconds"] = delete_message_seconds
        elif delete_message_days is not None: p["delete_message_seconds"] = delete_message_days * 86400
        await _req(self._state, "PUT", f"/guilds/{self.id}/bans/{user.id}", json=p, reason=reason)
    async def unban(self, user, *, reason=None):
        await _req(self._state, "DELETE", f"/guilds/{self.id}/bans/{user.id}", reason=reason)
    async def kick(self, user, *, reason=None):
        await _req(self._state, "DELETE", f"/guilds/{self.id}/members/{user.id}", reason=reason)

    async def _criar_canal(self, tipo, name, *, category=None, overwrites=None, reason=None, **extra):
        p: dict[str, Any] = {"name": name, "type": tipo, **{k: v for k, v in extra.items() if v is not None}}
        if category is not None: p["parent_id"] = category.id
        if overwrites:
            p["permission_overwrites"] = [{"id": str(k.id), "type": 0 if isinstance(k, Role) else 1,
                                           "allow": str(v.pair()[0].value), "deny": str(v.pair()[1].value)} for k, v in overwrites.items()]
        d = await _req(self._state, "POST", f"/guilds/{self.id}/channels", json=p, reason=reason)
        c = novo_canal(self, d); self._channels[c.id] = c; return c
    async def create_text_channel(self, name, *, category=None, overwrites=None, reason=None, topic=None, slowmode_delay=None, nsfw=None, position=None):
        return await self._criar_canal(0, name, category=category, overwrites=overwrites, reason=reason, topic=topic,
                                       rate_limit_per_user=slowmode_delay, nsfw=nsfw, position=position)
    async def create_voice_channel(self, name, *, category=None, overwrites=None, reason=None, user_limit=None, bitrate=None, position=None):
        return await self._criar_canal(2, name, category=category, overwrites=overwrites, reason=reason, user_limit=user_limit, bitrate=bitrate, position=position)
    async def create_category(self, name, *, overwrites=None, reason=None, position=None):
        return await self._criar_canal(4, name, overwrites=overwrites, reason=reason, position=position)
    create_category_channel = create_category
    async def create_role(self, *, name=None, permissions=None, colour=None, color=None, hoist=False, mentionable=False, reason=None):
        p: dict[str, Any] = {"hoist": hoist, "mentionable": mentionable}
        if name: p["name"] = name
        if permissions is not None: p["permissions"] = str(permissions.value)
        c = colour if colour is not None else color
        if c is not None: p["color"] = getattr(c, "value", c)
        d = await _req(self._state, "POST", f"/guilds/{self.id}/roles", json=p, reason=reason)
        r = Role(guild=self, data=d); self._roles[r.id] = r; return r
    async def edit(self, *, name=None, reason=None, **_):
        p = {"name": name} if name is not None else {}
        d = await _req(self._state, "PATCH", f"/guilds/{self.id}", json=p, reason=reason)
        self._atualizar(d); return self


class _Ban:
    def __init__(self, user, reason): self.user, self.reason = user, reason



class AuditLogEntry:
    def __init__(self, guild, d: dict, usuarios: dict):
        from .misc import Object
        from .models import snowflake_time
        self.guild = guild; self.id = int(d["id"])
        self._raw_action = d.get("action_type")
        self.reason = d.get("reason"); self.extra = d.get("options") or {}
        self.changes = d.get("changes") or []
        uid = int(d["user_id"]) if d.get("user_id") else None
        self.user_id = uid
        self.user = (guild.get_member(uid) if uid else None) or (usuarios.get(uid) if uid else None) or (Object(uid) if uid else None)
        tid = int(d["target_id"]) if d.get("target_id") else None
        self.target_id = tid
        self.target = (usuarios.get(tid) or guild.get_member(tid) or guild.get_channel(tid) or guild.get_role(tid) or Object(tid)) if tid else None
        self.created_at = snowflake_time(self.id)
    @property
    def action(self):
        import discord
        try: return discord.AuditLogAction(self._raw_action)
        except Exception: return self._raw_action
    def __repr__(self): return f"<AuditLogEntry id={self.id} action={self._raw_action}>"


class _AuditLogs:
    """async for entry in guild.audit_logs(limit=..., action=..., user=...)."""
    def __init__(self, guild, *, limit, before, after, oldest_first, user, action):
        self.guild, self.limit, self.before, self.after = guild, limit, before, after
        self.oldest_first, self.user, self.action = oldest_first, user, action

    def __aiter__(self): return self._gerar()

    async def _gerar(self):
        restante = self.limit if self.limit is not None else float("inf")
        antes = getattr(self.before, "id", self.before)
        depois = getattr(self.after, "id", self.after)
        while restante > 0:
            params = {"limit": int(min(100, restante))}
            if self.user is not None: params["user_id"] = getattr(self.user, "id", self.user)
            if self.action is not None: params["action_type"] = getattr(self.action, "value", self.action)
            if antes: params["before"] = antes
            if depois and not antes: params["after"] = depois
            d = await _req(self.guild._state, "GET", f"/guilds/{self.guild.id}/audit-logs", params=params)
            ents = d.get("audit_log_entries", [])
            if not ents: return
            usuarios = {int(u["id"]): self.guild._state._user_de_payload(u) for u in d.get("users", [])}
            for e in ents:
                yield AuditLogEntry(self.guild, e, usuarios); restante -= 1
                if restante <= 0: return
            antes = int(ents[-1]["id"])
            if len(ents) < params["limit"]: return
