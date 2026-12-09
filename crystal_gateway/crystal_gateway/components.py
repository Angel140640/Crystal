"""Discord message components: views, buttons, selects and modals.

This module models Discord API component payloads and dispatches callbacks. It
intentionally does not emulate every discord.py UI convenience API yet.
"""
from __future__ import annotations
import asyncio
import inspect
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

class ComponentError(RuntimeError): pass
class ComponentNotFound(ComponentError): pass
class ViewExpired(ComponentError): pass


def _id(value: str | None) -> str:
    result = value or f"crystal:{uuid.uuid4().hex[:20]}"
    if not 1 <= len(result) <= 100: raise ValueError("custom_id deve ter entre 1 e 100 caracteres")
    return result

@dataclass
class SelectOption:
    label: str
    value: str
    description: str | None = None
    default: bool = False
    emoji: str | dict | None = None

    def to_payload(self):
        if not 1 <= len(self.label) <= 100 or not 1 <= len(self.value) <= 100:
            raise ValueError("label/value da opção devem ter 1-100 caracteres")
        out={"label":self.label,"value":self.value,"default":self.default}
        if self.description is not None: out["description"]=self.description
        if self.emoji is not None: out["emoji"]={"name":self.emoji} if isinstance(self.emoji,str) else self.emoji
        return out

class Item:
    component_type: int
    def __init__(self, *, custom_id=None, row=None, disabled=False):
        self.custom_id=_id(custom_id); self.row=row; self.disabled=bool(disabled); self.view=None; self.callback=None
        if row is not None and not 0 <= row <= 4: raise ValueError("row deve estar entre 0 e 4")
    async def dispatch(self, interaction):
        if self.disabled: return False
        if self.callback:
            result=self.callback(interaction,self)
            if inspect.isawaitable(result): await result
        return True
    def to_payload(self): raise NotImplementedError

class Button(Item):
    component_type=2
    def __init__(self, *, label=None, custom_id=None, style=1, url=None, emoji=None, row=None, disabled=False):
        super().__init__(custom_id=custom_id,row=row,disabled=disabled)
        if style not in range(1,6): raise ValueError("style de botão inválido")
        if style==5:
            if not url: raise ValueError("botão link exige url")
            self.custom_id=None
        elif not label and not emoji: raise ValueError("botão exige label ou emoji")
        self.label,self.style,self.url,self.emoji=label,int(style),url,emoji
    def to_payload(self):
        out={"type":2,"style":self.style,"disabled":self.disabled}
        if self.custom_id is not None: out["custom_id"]=self.custom_id
        if self.label is not None: out["label"]=self.label
        if self.url is not None: out["url"]=self.url
        if self.emoji is not None: out["emoji"]={"name":self.emoji} if isinstance(self.emoji,str) else self.emoji
        return out

class Select(Item):
    component_type=3
    def __init__(self, *, options, custom_id=None, placeholder=None, min_values=1, max_values=1, row=None, disabled=False):
        super().__init__(custom_id=custom_id,row=row,disabled=disabled)
        self.options=[o if isinstance(o,SelectOption) else SelectOption(**o) for o in options]
        if not 1 <= len(self.options) <= 25: raise ValueError("Select exige 1-25 opções")
        if not 0 <= min_values <= max_values <= 25: raise ValueError("min/max values inválidos")
        self.placeholder,self.min_values,self.max_values=placeholder,int(min_values),int(max_values)
    def to_payload(self):
        out={"type":3,"custom_id":self.custom_id,"options":[o.to_payload() for o in self.options],"min_values":self.min_values,"max_values":self.max_values,"disabled":self.disabled}
        if self.placeholder is not None: out["placeholder"]=self.placeholder
        return out

class View:
    def __init__(self, *, timeout: float | None=180.0):
        if timeout is not None and timeout < 0: raise ValueError("timeout não pode ser negativo")
        self.timeout=timeout; self.children:list[Item]=[]; self.created_at=time.monotonic(); self._stopped=asyncio.Event()
    @property
    def is_finished(self): return self._stopped.is_set() or self.is_expired()
    def is_expired(self): return self.timeout is not None and time.monotonic()-self.created_at >= self.timeout
    def add_item(self,item:Item):
        if not isinstance(item,Item): raise TypeError("item deve ser Button ou Select")
        if len(self.children)>=25: raise ValueError("View aceita no máximo 25 componentes")
        if item.view is not None: raise ComponentError("Componente já pertence a uma View")
        item.view=self; self.children.append(item); return self
    def remove_item(self,item):
        self.children.remove(item); item.view=None; return self
    def clear_items(self):
        for item in self.children: item.view=None
        self.children.clear()
    def to_components(self):
        rows:dict[int,list[dict]]={}
        next_row=0
        for item in self.children:
            row=item.row
            if row is None:
                while next_row in rows and len(rows[next_row])>=5: next_row+=1
                row=next_row
            rows.setdefault(row,[]).append(item.to_payload())
            if len(rows[row])>5: raise ValueError("Cada Action Row aceita no máximo 5 componentes")
        if any(any(x["type"]==3 for x in items) and len(items)>1 for items in rows.values()):
            raise ValueError("Select deve ocupar sua própria Action Row")
        return [{"type":1,"components":items} for _,items in sorted(rows.items())]
    async def dispatch(self,interaction):
        if self.is_finished: raise ViewExpired("View expirada ou encerrada")
        custom_id=(interaction.data or {}).get("custom_id")
        for item in self.children:
            if item.custom_id==custom_id: return await item.dispatch(interaction)
        raise ComponentNotFound(f"Componente não encontrado: {custom_id}")
    def stop(self): self._stopped.set()
    async def wait(self):
        if self.timeout is None: await self._stopped.wait(); return False
        try: await asyncio.wait_for(self._stopped.wait(),timeout=max(0,self.timeout-(time.monotonic()-self.created_at)))
        except asyncio.TimeoutError: return True
        return False

class TextInput:
    def __init__(self, *, label, custom_id=None, style=1, placeholder=None, value=None, required=True, min_length=None, max_length=4000):
        self.label=label; self.custom_id=_id(custom_id); self.style=int(style); self.placeholder=placeholder; self.value=value
        self.required=bool(required); self.min_length=min_length; self.max_length=int(max_length)
        if not 1<=len(label)<=45: raise ValueError("label do TextInput deve ter 1-45 caracteres")
        if self.style not in (1,2): raise ValueError("style deve ser 1 (short) ou 2 (paragraph)")
        if not 1<=self.max_length<=4000: raise ValueError("max_length deve ser 1-4000")
        if min_length is not None and not 0<=min_length<=self.max_length: raise ValueError("min_length inválido")
    def to_payload(self):
        out={"type":4,"custom_id":self.custom_id,"style":self.style,"label":self.label,"required":self.required,"max_length":self.max_length}
        for key,value in (("placeholder",self.placeholder),("value",self.value),("min_length",self.min_length)):
            if value is not None: out[key]=value
        return out

class Modal:
    def __init__(self, *, title, custom_id=None, timeout=300.0):
        if not 1<=len(title)<=45: raise ValueError("title deve ter 1-45 caracteres")
        self.title=title; self.custom_id=_id(custom_id); self.timeout=timeout; self.created_at=time.monotonic(); self.children:list[TextInput]=[]
    def add_item(self,item:TextInput):
        if not isinstance(item,TextInput): raise TypeError("Modal aceita TextInput")
        if len(self.children)>=5: raise ValueError("Modal aceita no máximo 5 TextInputs")
        if any(x.custom_id==item.custom_id for x in self.children): raise ValueError("custom_id duplicado no Modal")
        self.children.append(item); return self
    def to_payload(self):
        if not self.children: raise ValueError("Modal precisa de ao menos um TextInput")
        return {"title":self.title,"custom_id":self.custom_id,"components":[{"type":1,"components":[x.to_payload()]} for x in self.children]}
    async def dispatch(self,interaction):
        if self.timeout is not None and time.monotonic()-self.created_at>=self.timeout: raise ViewExpired("Modal expirado")
        values={}
        def walk(rows):
            for row in rows or []:
                for comp in row.get("components",[]):
                    if "custom_id" in comp: values[comp["custom_id"]]=comp.get("value")
                    walk(comp.get("components"))
        walk((interaction.data or {}).get("components"))
        interaction.text_values=values
        callback=getattr(self,"on_submit",None)
        if callback:
            result=callback(interaction)
            if inspect.isawaitable(result): await result
        return values
    async def on_submit(self,interaction): pass
