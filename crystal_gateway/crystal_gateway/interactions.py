"""Discord interactions and response lifecycle."""
from __future__ import annotations
import time
from typing import Any

class InteractionError(RuntimeError): pass
class InteractionExpired(InteractionError): pass
class InteractionAlreadyResponded(InteractionError): pass

class InteractionResponse:
    def __init__(self, interaction): self.interaction, self._done = interaction, False
    @property
    def is_done(self): return self._done
    def _check(self):
        if self._done or self.interaction.responded: raise InteractionAlreadyResponded("Interaction já respondida")
        self.interaction._ensure_token()
    async def send_message(self, content=None, *, ephemeral=False, embeds=None, components=None, view=None):
        self._check(); data={"flags":64 if ephemeral else 0}
        if view is not None:
            components = view.to_components()
        if content is not None: data["content"]=content
        if embeds is not None: data["embeds"]=embeds
        if components is not None: data["components"]=components
        await self.interaction._callback(4,data); self._done=True; self.interaction._responded=True
    async def defer(self, *, ephemeral=False, thinking=True):
        self._check(); kind=5 if thinking else 6
        await self.interaction._callback(kind, {"flags":64} if ephemeral and kind==5 else {})
        self._done=True; self.interaction._responded=True; self.interaction._deferred=kind
    async def edit_message(self, *, content=None, embeds=None, components=None, view=None):
        self._check(); data={}
        if view is not None:
            components = view.to_components()
        if content is not None: data["content"]=content
        if embeds is not None: data["embeds"]=embeds
        if components is not None: data["components"]=components
        await self.interaction._callback(7,data); self._done=True; self.interaction._responded=True

    async def send_modal(self, modal):
        self._check()
        await self.interaction._callback(9, modal.to_payload())
        self._done=True; self.interaction._responded=True

class InteractionFollowup:
    def __init__(self, interaction): self.interaction=interaction
    async def send(self, content=None, *, ephemeral=False, embeds=None, components=None):
        i=self.interaction; i._ensure_token(); data={"flags":64 if ephemeral else 0}
        if content is not None: data["content"]=content
        if embeds is not None: data["embeds"]=embeds
        if components is not None: data["components"]=components
        return await i.rest.post(f"/webhooks/{i.application_id}/{i.token}",json=data)

class Interaction:
    def __init__(self,payload:dict[str,Any],rest,*,created_at=None):
        self.raw=dict(payload); self.id=str(payload["id"]); self.application_id=str(payload.get("application_id") or "")
        self.type=int(payload.get("type",0)); self.token=payload.get("token",""); self.version=int(payload.get("version",1))
        self.data=payload.get("data") or {}; self.guild_id=str(payload["guild_id"]) if payload.get("guild_id") else None
        self.channel_id=str(payload["channel_id"]) if payload.get("channel_id") else None
        self.member=payload.get("member"); self.user=(self.member or {}).get("user") or payload.get("user")
        self.locale=payload.get("locale"); self.guild_locale=payload.get("guild_locale"); self.rest=rest
        self.created_at=created_at or time.time(); self._responded=False; self._deferred=None
        self.response=InteractionResponse(self); self.followup=InteractionFollowup(self)
    @property
    def responded(self): return self._responded
    def _ensure_token(self):
        if time.time()-self.created_at>900: raise InteractionExpired("Interaction expirada")
        if not self.token or not self.application_id: raise InteractionError("application_id/token ausente")
    async def _callback(self,kind,data):
        self._ensure_token()
        await self.rest.post(f"/interactions/{self.id}/{self.token}/callback",json={"type":kind,"data":data})
    async def edit_original_response(self,*,content=None,embeds=None,components=None,view=None):
        self._ensure_token(); data={}
        if view is not None:
            components = view.to_components()
        if content is not None: data["content"]=content
        if embeds is not None: data["embeds"]=embeds
        if components is not None: data["components"]=components
        return await self.rest.patch(f"/webhooks/{self.application_id}/{self.token}/messages/@original",json=data)
    async def original_response(self):
        self._ensure_token(); return await self.rest.get(f"/webhooks/{self.application_id}/{self.token}/messages/@original")
    async def delete_original_response(self):
        self._ensure_token(); return await self.rest.delete(f"/webhooks/{self.application_id}/{self.token}/messages/@original")
