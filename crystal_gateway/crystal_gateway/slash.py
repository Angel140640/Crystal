"""Application command registry and dispatch."""
from __future__ import annotations
import inspect
from dataclasses import dataclass, field
from typing import Any, Callable

class SlashCommandError(RuntimeError): pass
_TYPES={str:3,int:4,bool:5,float:10}
@dataclass
class SlashCommand:
    callback: Callable[...,Any]
    name: str|None=None
    description: str="Comando da Crystal"
    guild_id: str|None=None
    default_member_permissions: str|None=None
    dm_permission: bool|None=None
    nsfw: bool=False
    checks: list=field(default_factory=list)
    def __post_init__(self):
        self.name=self.name or self.callback.__name__; self.signature=inspect.signature(self.callback)
        if not 1<=len(self.name)<=32: raise ValueError("Nome deve ter 1-32 caracteres")
        if not 1<=len(self.description)<=100: raise ValueError("Descrição deve ter 1-100 caracteres")
    def to_payload(self):
        params=list(self.signature.parameters.values())
        if params and params[0].name in {"self","interaction","ctx"}: params=params[1:]
        options=[]
        for p in params:
            typ=p.annotation if p.annotation is not inspect.Parameter.empty else str
            if typ not in _TYPES: raise SlashCommandError(f"Tipo não suportado: {p.name} ({typ})")
            options.append({"type":_TYPES[typ],"name":p.name.replace("_","-"),
                "description":p.name.replace("_"," ")[:100] or "Opção",
                "required":p.default is inspect.Parameter.empty})
        out={"type":1,"name":self.name,"description":self.description,"options":options,"nsfw":self.nsfw}
        if self.default_member_permissions is not None: out["default_member_permissions"]=str(self.default_member_permissions)
        if self.dm_permission is not None: out["dm_permission"]=self.dm_permission
        return out

def app_command(*,name=None,description="Comando da Crystal",guild_id=None,default_member_permissions=None,dm_permission=None,nsfw=False):
    def deco(fn):
        fn.__crystal_slash_command__=SlashCommand(fn,name,description,str(guild_id) if guild_id is not None else None,
            str(default_member_permissions) if default_member_permissions is not None else None,dm_permission,nsfw)
        return fn
    return deco

class SlashCommandTree:
    def __init__(self,bot): self.bot=bot; self.commands={}
    def add_command(self,cmd):
        key=(cmd.guild_id,cmd.name)
        if key in self.commands: raise SlashCommandError(f"Comando duplicado: {cmd.name}")
        self.commands[key]=cmd
    def command(self,**kwargs):
        def deco(fn):
            cmd=SlashCommand(fn,**kwargs); self.add_command(cmd); return cmd
        return deco
    async def sync(self,*,guild_id=None):
        gid=str(guild_id) if guild_id is not None else None
        if not getattr(self.bot,"application_id",None): raise SlashCommandError("application_id indisponível")
        payload=[c.to_payload() for (scope,_),c in self.commands.items() if scope==gid]
        route=f"/applications/{self.bot.application_id}/guilds/{gid}/commands" if gid else f"/applications/{self.bot.application_id}/commands"
        return await self.bot.rest.put(route,json=payload)
    async def dispatch(self,interaction):
        name=interaction.data.get("name")
        cmd=self.commands.get((interaction.guild_id,name)) or self.commands.get((None,name))
        if cmd is None: return False
        vals={o["name"].replace("-","_"):o.get("value") for o in interaction.data.get("options",[])}
        params=list(cmd.signature.parameters.values())
        if params and params[0].name in {"self","interaction","ctx"}: params=params[1:]
        args=[]
        for p in params:
            if p.name in vals: args.append(vals[p.name])
            elif p.default is not inspect.Parameter.empty: args.append(p.default)
            else: raise SlashCommandError(f"Argumento obrigatório ausente: {p.name}")
        for check in cmd.checks:
            result=check(interaction)
            if inspect.isawaitable(result): result=await result
            if not result: raise SlashCommandError("Sem permissão para usar o comando")
        result=cmd.callback(interaction,*args)
        if inspect.isawaitable(result): await result
        return True
