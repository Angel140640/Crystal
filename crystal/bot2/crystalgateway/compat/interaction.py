"""Interaction + InteractionResponse + Webhook de followup (endpoints oficiais de interações)."""
from __future__ import annotations

from typing import Any

from .errors import HTTPException
from .mensagens import FLAG_EFEMERA, _NAO_DADO as _NAO, montar, multipart
from .misc import snowflake_time
from .models import Message, _req

TIPOS = {1: "ping", 2: "application_command", 3: "component", 4: "autocomplete", 5: "modal_submit"}
CB_PONG, CB_MSG, CB_DEFER_MSG, CB_DEFER_UPD, CB_UPDATE, CB_AUTOCOMPLETE, CB_MODAL = 1, 4, 5, 6, 7, 8, 9


class InteractionResponded(HTTPException):
    def __init__(self): super().__init__(status=400, text="Esta interação já foi respondida")


class _Resp:
    """O que algumas cogs leem em `await response.send_message(...)` (status/resource mínimos)."""
    def __init__(self, interaction, msg=None): self.interaction, self.resource = interaction, msg


class InteractionResponse:
    def __init__(self, interaction): self._i = interaction; self._tipo: int | None = None
    def is_done(self) -> bool: return self._tipo is not None
    @property
    def type(self): return self._tipo

    async def _callback(self, tipo, data=None, *, form_arqs=None):
        i = self._i
        corpo = {"type": tipo}
        if data is not None: corpo["data"] = data
        caminho = f"/interactions/{i.id}/{i._token}/callback"
        kw = {"form": multipart(corpo, form_arqs)} if form_arqs else {"json": corpo}
        if tipo == CB_MSG: kw["params"] = {"with_response": "true"}      # devolve a mensagem criada (sem GET extra)
        r = await _req(i._state, "POST", caminho, **kw)
        self._tipo = tipo
        return r

    def _checar(self):
        if self.is_done(): raise InteractionResponded()

    async def send_message(self, content=None, *, embed=_NAO, embeds=_NAO, view=_NAO, tts=False, ephemeral=False,
                           allowed_mentions=None, suppress_embeds=False, silent=False, file=None, files=None,
                           delete_after=None, poll=None):
        self._checar()
        if poll is not None: raise NotImplementedError("poll= ainda não suportado na Crystal Gateway")
        i = self._i
        p, arqs = montar(i._state, content=content if content is not None else _NAO, embed=embed, embeds=embeds,
                         view=view, tts=tts, file=file, files=files, allowed_mentions=allowed_mentions,
                         silent=silent, suppress_embeds=suppress_embeds, ephemeral=ephemeral)
        if arqs: p["attachments"] = [{"id": n, "filename": f.filename} for n, f in enumerate(arqs)]
        r = await self._callback(CB_MSG, p, form_arqs=arqs or None)
        i._respondida_com = "mensagem"
        msg = None
        md = ((r or {}).get("resource") or {}).get("message") if isinstance(r, dict) else None
        if md: msg = Message(state=i._state, channel=i.channel or i._canal_parcial(), data=md)
        if view not in (_NAO, None):
            if not view.is_finished():
                i._state._registrar_view(view, None, interaction=i)
        if delete_after is not None:
            i._state._apagar_depois_interacao(i, delete_after)
        return _Resp(i, msg)

    async def defer(self, *, ephemeral=False, thinking=False):
        self._checar()
        i = self._i
        if i.type_id in (3, 5) and not thinking:
            await self._callback(CB_DEFER_UPD)
        else:
            await self._callback(CB_DEFER_MSG, {"flags": FLAG_EFEMERA} if ephemeral else None)
        i._deferida = True

    async def edit_message(self, *, content=_NAO, embed=_NAO, embeds=_NAO, view=_NAO, attachments=_NAO,
                           allowed_mentions=None, delete_after=None, suppress_embeds=False):
        self._checar()
        i = self._i
        p, arqs = montar(i._state, content=content, embed=embed, embeds=embeds, view=view,
                         attachments=attachments, allowed_mentions=allowed_mentions, suppress_embeds=suppress_embeds)
        await self._callback(CB_UPDATE, p, form_arqs=arqs or None)
        if view not in (_NAO, None) and i.message is not None:
            i._state._registrar_view(view, i.message.id)
        if delete_after is not None:
            i._state._apagar_depois_interacao(i, delete_after)

    async def send_modal(self, modal):
        self._checar()
        await self._callback(CB_MODAL, modal.to_dict())
        self._i._state._registrar_modal(modal)

    async def autocomplete(self, choices):
        self._checar()
        await self._callback(CB_AUTOCOMPLETE, {"choices": [c.to_dict() if hasattr(c, "to_dict") else c for c in choices][:25]})

    async def pong(self): await self._callback(CB_PONG)


class _Followup:
    """interaction.followup — webhook do token da interação."""
    def __init__(self, interaction): self._i = interaction

    @property
    def token(self): return self._i._token
    @property
    def application_id(self): return self._i.application_id

    def _base(self): return f"/webhooks/{self._i.application_id}/{self._i._token}"

    async def send(self, content=None, *, embed=_NAO, embeds=_NAO, view=_NAO, tts=False, ephemeral=False,
                   allowed_mentions=None, file=None, files=None, wait=True, silent=False, suppress_embeds=False,
                   username=None, avatar_url=None, delete_after=None, thread=None, poll=None):
        i = self._i
        if poll is not None: raise NotImplementedError("poll= ainda não suportado")
        p, arqs = montar(i._state, content=content if content is not None else _NAO, embed=embed, embeds=embeds,
                         view=view, tts=tts, file=file, files=files, allowed_mentions=allowed_mentions,
                         silent=silent, suppress_embeds=suppress_embeds, ephemeral=ephemeral)
        if username: p["username"] = username
        if avatar_url: p["avatar_url"] = str(avatar_url)
        kw = {"form": multipart(p, arqs)} if arqs else {"json": p}
        d = await _req(i._state, "POST", self._base(), params={"wait": "true"}, **kw)
        i._respondida_com = i._respondida_com or "followup"
        m = Message(state=i._state, channel=i.channel or i._canal_parcial(), data=d)
        if view not in (_NAO, None): i._state._registrar_view(view, m.id)
        if delete_after is not None: i._state._apagar_depois(m, delete_after, webhook=i)
        return m

    async def edit_message(self, message_id, **kw):
        i = self._i
        p, arqs = montar(i._state, **{k: v for k, v in kw.items() if k in ("content", "embed", "embeds", "view", "attachments", "allowed_mentions", "file", "files")})
        kws = {"form": multipart(p, arqs)} if arqs else {"json": p}
        d = await _req(i._state, "PATCH", f"{self._base()}/messages/{message_id}", **kws)
        return Message(state=i._state, channel=i.channel or i._canal_parcial(), data=d)

    async def delete_message(self, message_id):
        await _req(self._i._state, "DELETE", f"{self._base()}/messages/{message_id}")

    async def fetch_message(self, message_id):
        d = await _req(self._i._state, "GET", f"{self._base()}/messages/{message_id}")
        return Message(state=self._i._state, channel=self._i.channel or self._i._canal_parcial(), data=d)


class Interaction:
    def __init__(self, *, state, data: dict):
        self._state = state; self.client = state
        self.id = int(data["id"]); self._token = data["token"]; self.token = self._token
        self.application_id = int(data["application_id"])
        self.type_id = data["type"]
        from .enums import InteractionType
        self.type = InteractionType(data["type"])
        self.data = data.get("data") or {}
        self.guild_id = int(data["guild_id"]) if data.get("guild_id") else None
        self.channel_id = int(data["channel_id"]) if data.get("channel_id") else int((data.get("channel") or {}).get("id", 0) or 0) or None
        self.locale = data.get("locale"); self.guild_locale = data.get("guild_locale")
        self.version = data.get("version", 1)
        self.app_permissions_raw = int(data.get("app_permissions", 0) or 0)
        self._channel_raw = data.get("channel")
        self.guild = state.get_guild(self.guild_id) if self.guild_id else None
        if self.guild is not None and data.get("member"):
            self.user = self.guild._guardar_membro(data["member"])
            self.permissions_raw = int(data["member"].get("permissions", 0) or 0)
        else:
            self.user = state._user_de_payload(data.get("user") or (data.get("member") or {}).get("user"))
            self.permissions_raw = 0
        self.message = None
        if data.get("message"):
            self.message = Message(state=state, channel=self.channel or self._canal_parcial(), data=data["message"])
        self.response = InteractionResponse(self)
        self._followup = _Followup(self)
        self.command = None; self.namespace = None; self.extras: dict = {}
        self._respondida_com: str | None = None; self._deferida = False
        self.entitlements = []

    @property
    def followup(self): return self._followup            # propriedade de classe: cogs (lang.py) a envolvem como no discord.py

    # ---- derivados
    @property
    def channel(self):
        if self.guild is not None and self.channel_id:
            return self.guild.get_channel(self.channel_id)
        return self._state.get_channel(self.channel_id) if self.channel_id else None

    def _canal_parcial(self):
        from .canais import DMChannel, TextChannel
        if self.guild is not None: return TextChannel(guild=self.guild, data={"id": self.channel_id or 0, "type": 0, "name": "?"})
        return DMChannel(state=self._state, data={"id": self.channel_id or 0})

    @property
    def created_at(self): return snowflake_time(self.id)
    @property
    def permissions(self):
        from .permissions import Permissions
        return Permissions(self.permissions_raw)
    @property
    def app_permissions(self):
        from .permissions import Permissions
        return Permissions(self.app_permissions_raw)
    @property
    def author(self): return self.user
    @property
    def expires_at(self):
        import datetime
        return self.created_at + datetime.timedelta(minutes=15)
    def is_expired(self):
        import datetime
        return datetime.datetime.now(datetime.timezone.utc) >= self.expires_at
    def is_guild_integration(self): return self.guild_id is not None
    def __repr__(self): return f"<Interaction id={self.id} type={self.type.name}>"

    # ---- resposta original
    async def original_response(self):
        d = await _req(self._state, "GET", f"/webhooks/{self.application_id}/{self._token}/messages/@original")
        return Message(state=self._state, channel=self.channel or self._canal_parcial(), data=d)

    async def edit_original_response(self, *, content=_NAO, embed=_NAO, embeds=_NAO, view=_NAO, attachments=_NAO,
                                     allowed_mentions=None, file=None, files=None, delete_after=None, suppress_embeds=False):
        p, arqs = montar(self._state, content=content, embed=embed, embeds=embeds, view=view, attachments=attachments,
                         allowed_mentions=allowed_mentions, file=file, files=files, suppress_embeds=suppress_embeds)
        kw = {"form": multipart(p, arqs)} if arqs else {"json": p}
        d = await _req(self._state, "PATCH", f"/webhooks/{self.application_id}/{self._token}/messages/@original", **kw)
        m = Message(state=self._state, channel=self.channel or self._canal_parcial(), data=d)
        if view not in (_NAO, None): self._state._registrar_view(view, m.id)
        if delete_after is not None: self._state._apagar_depois(m, delete_after, webhook=self)
        return m

    async def delete_original_response(self):
        await _req(self._state, "DELETE", f"/webhooks/{self.application_id}/{self._token}/messages/@original")

    async def translate(self, string, *, locale=None, data=None): return str(string)
