"""discord.ui compatível: itens, Views, Modals, Components V2 e DynamicItem.

Só serializa/valida os payloads oficiais (https://discord.com/developers/docs/components/reference) e despacha
interações por custom_id. O envio em si fica com a camada D (Interaction/Context).
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
import traceback
from typing import Any, Callable

from .colour import Colour
from .enums import ButtonStyle, ChannelType, TextStyle

T_ROW, T_BUTTON, T_SELECT, T_INPUT, T_USER, T_ROLE, T_MENT, T_CHANNEL = 1, 2, 3, 4, 5, 6, 7, 8
T_SECTION, T_TEXT, T_THUMB, T_GALLERY, T_FILE, T_SEP, T_CONT = 9, 10, 11, 12, 13, 14, 17
T_LABEL, T_FILEUPLOAD = 18, 19


def _novo_id() -> str:
    return os.urandom(16).hex()


def _emoji(e) -> dict | None:
    if e is None: return None
    if isinstance(e, str):
        return {"id": None, "name": e}
    if isinstance(e, dict): return e
    d = {"id": getattr(e, "id", None), "name": getattr(e, "name", None)}
    if getattr(e, "animated", False): d["animated"] = True
    return d


class SelectOption:
    __slots__ = ("label", "value", "description", "emoji", "default")

    def __init__(self, *, label, value=None, description=None, emoji=None, default=False):
        self.label = label
        self.value = label if value is None else value
        self.description, self.emoji, self.default = description, emoji, default

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"label": self.label, "value": self.value, "default": self.default}
        if self.description: d["description"] = self.description
        if self.emoji: d["emoji"] = _emoji(self.emoji)
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(label=d["label"], value=d["value"], description=d.get("description"),
                   emoji=d.get("emoji"), default=d.get("default", False))


class SeparatorSpacing:
    small, large = 1, 2


class _Spacing:
    small = 1; large = 2


class MediaGalleryItem:
    def __init__(self, media, *, description=None, spoiler=False):
        self.media, self.description, self.spoiler = media, description, spoiler

    def to_dict(self):
        url = self.media if isinstance(self.media, str) else getattr(self.media, "url", str(self.media))
        return {"media": {"url": url}, "spoiler": self.spoiler, **({"description": self.description} if self.description else {})}


# --------------------------------------------------------------------------- itens base
class Item:
    __item_repr_attributes__: tuple = ()

    def __init__(self):
        self._view: Any = None
        self.row: int | None = None
        self.id: int | None = None
        self._parent = None

    @property
    def view(self): return self._view
    @property
    def width(self): return 1
    @property
    def type(self): return self._tipo
    def is_dispatchable(self): return False
    def is_persistent(self): return True
    def to_component_dict(self): raise NotImplementedError
    async def callback(self, interaction): pass
    async def interaction_check(self, interaction): return True


class _Interativo(Item):
    def __init__(self, *, custom_id=None, disabled=False, row=None):
        super().__init__()
        self.custom_id = custom_id if custom_id is not None else _novo_id()
        self._auto_id = custom_id is None
        self.disabled, self.row = disabled, row

    def is_dispatchable(self): return True
    def is_persistent(self): return not self._auto_id and self.custom_id is not None


class Button(_Interativo):
    _tipo = T_BUTTON

    def __init__(self, *, style=ButtonStyle.secondary, label=None, disabled=False, custom_id=None,
                 url=None, emoji=None, row=None, sku_id=None, id=None):
        if url is not None and custom_id is not None:
            raise TypeError("não pode ter url e custom_id ao mesmo tempo")
        if url is not None:
            style = ButtonStyle.link
        super().__init__(custom_id=None if url is not None else custom_id, disabled=disabled, row=row)
        if url is not None:
            self.custom_id, self._auto_id = None, False
        self.style, self.label, self.url, self.emoji, self.sku_id = style, label, url, emoji, sku_id
        self.id = id

    def is_dispatchable(self): return self.url is None

    def to_component_dict(self):
        d: dict[str, Any] = {"type": T_BUTTON, "style": int(self.style.value if hasattr(self.style, "value") else self.style),
                             "disabled": self.disabled}
        if self.label: d["label"] = self.label
        if self.url: d["url"] = self.url
        elif self.custom_id: d["custom_id"] = self.custom_id
        if self.emoji: d["emoji"] = _emoji(self.emoji)
        if self.sku_id: d["sku_id"] = self.sku_id
        if self.id is not None: d["id"] = self.id
        return d


class _Select(_Interativo):
    _tipo = T_SELECT

    def __init__(self, *, custom_id=None, placeholder=None, min_values=1, max_values=1, disabled=False,
                 row=None, required=None, id=None):
        super().__init__(custom_id=custom_id, disabled=disabled, row=row)
        self.placeholder, self.min_values, self.max_values = placeholder, min_values, max_values
        self.required = self._req_padrao if required is None else required
        self.id = id
        self._values: list = []

    _req_padrao = False
    @property
    def width(self): return 5
    @property
    def values(self): return self._values

    def _base(self):
        d = {"type": self._tipo, "custom_id": self.custom_id, "min_values": self.min_values,
             "max_values": self.max_values, "disabled": self.disabled, "required": self.required}
        if self.placeholder: d["placeholder"] = self.placeholder
        return d


class Select(_Select):
    _tipo = T_SELECT
    _req_padrao = True

    def __init__(self, *, custom_id=None, placeholder=None, min_values=1, max_values=1, options=None,
                 disabled=False, row=None, required=None, id=None):
        super().__init__(custom_id=custom_id, placeholder=placeholder, min_values=min_values,
                         max_values=max_values, disabled=disabled, row=row, required=required, id=id)
        self._options: list[SelectOption] = list(options or [])

    @property
    def options(self): return self._options
    @options.setter
    def options(self, v): self._options = list(v)

    def add_option(self, *, label, value=None, description=None, emoji=None, default=False):
        self._options.append(SelectOption(label=label, value=value, description=description, emoji=emoji, default=default))

    def append_option(self, o): self._options.append(o)

    def to_component_dict(self):
        d = self._base(); d["options"] = [o.to_dict() for o in self._options]
        return d


class UserSelect(_Select):
    _tipo = T_USER
    def __init__(self, *, default_values=None, **kw):
        super().__init__(**kw); self.default_values = default_values
    def to_component_dict(self): return self._base()


class RoleSelect(UserSelect): _tipo = T_ROLE
class MentionableSelect(UserSelect): _tipo = T_MENT


class ChannelSelect(_Select):
    _tipo = T_CHANNEL
    def __init__(self, *, channel_types=None, default_values=None, **kw):
        super().__init__(**kw)
        self.channel_types, self.default_values = list(channel_types or []), default_values
    def to_component_dict(self):
        d = self._base()
        if self.channel_types: d["channel_types"] = [int(getattr(c, "value", c)) for c in self.channel_types]
        return d


class TextInput(_Interativo):
    _tipo = T_INPUT

    def __init__(self, *, label=None, style=TextStyle.short, custom_id=None, placeholder=None, default=None,
                 required=True, min_length=None, max_length=None, row=None, id=None):
        super().__init__(custom_id=custom_id, row=row)
        self.label, self.style, self.placeholder, self.default = label, style, placeholder, default
        self.required, self.min_length, self.max_length, self.id = required, min_length, max_length, id
        self._value: str | None = None

    @property
    def value(self): return self._value or ""

    def to_component_dict(self):
        d: dict[str, Any] = {"type": T_INPUT, "style": int(getattr(self.style, "value", self.style)),
                             "label": self.label, "custom_id": self.custom_id, "required": self.required}
        if self.placeholder: d["placeholder"] = self.placeholder
        if self.default is not None: d["value"] = self.default
        if self.min_length is not None: d["min_length"] = self.min_length
        if self.max_length is not None: d["max_length"] = self.max_length
        return d


# ------------------------------------------------------------------ Modais com Components V2
class FileUpload(_Interativo):
    """Seletor de arquivos (tipo 19). Só funciona dentro de um Label num Modal."""
    _tipo = T_FILEUPLOAD

    def __init__(self, *, custom_id=None, required=True, min_values=None, max_values=None, id=None):
        super().__init__(custom_id=custom_id)
        self.required, self.min_values, self.max_values, self.id = required, min_values, max_values, id
        self._values: list = []

    @property
    def values(self): return self._values
    @property
    def width(self): return 5

    def to_component_dict(self):
        d: dict[str, Any] = {"type": T_FILEUPLOAD, "custom_id": self.custom_id, "required": self.required}
        if self.min_values is not None: d["min_values"] = self.min_values
        if self.max_values is not None: d["max_values"] = self.max_values
        if self.id is not None: d["id"] = self.id
        return d


class Label(Item):
    """Rótulo (tipo 18) que envolve um componente de modal: TextInput, Select ou FileUpload."""
    _tipo = T_LABEL

    def __init__(self, *, text, component, description=None, id=None):
        super().__init__()
        self.text, self.description, self.id = str(text), description, id
        self.component = self._registrar(component)

    def _registrar(self, it):
        it._parent = self
        return it

    def _todos(self): return [self.component]

    def to_component_dict(self):
        c = dict(self.component.to_component_dict())
        c.pop("label", None)            # dentro de Label o TextInput não leva "label"
        if isinstance(self.component, _Select): c.pop("disabled", None)
        d: dict[str, Any] = {"type": T_LABEL, "label": self.text[:45], "component": c}
        if self.description: d["description"] = str(self.description)[:100]
        if self.id is not None: d["id"] = self.id
        return d


# ------------------------------------------------------------------ Components V2
class TextDisplay(Item):
    _tipo = T_TEXT
    def __init__(self, content, *, id=None):
        super().__init__(); self.content, self.id = str(content), id
    def to_component_dict(self):
        d = {"type": T_TEXT, "content": self.content}
        if self.id is not None: d["id"] = self.id
        return d


class Separator(Item):
    _tipo = T_SEP
    def __init__(self, *, visible=True, spacing=1, id=None):
        super().__init__(); self.visible, self.spacing, self.id = visible, spacing, id
    def to_component_dict(self):
        d = {"type": T_SEP, "divider": self.visible, "spacing": int(getattr(self.spacing, "value", self.spacing))}
        if self.id is not None: d["id"] = self.id
        return d


class Thumbnail(Item):
    _tipo = T_THUMB
    def __init__(self, media, *, description=None, spoiler=False, id=None):
        super().__init__(); self.media, self.description, self.spoiler, self.id = media, description, spoiler, id
    def to_component_dict(self):
        url = self.media if isinstance(self.media, str) else getattr(self.media, "url", str(self.media))
        d = {"type": T_THUMB, "spoiler": self.spoiler, "media": {"url": url}, "description": self.description}
        if self.id is not None: d["id"] = self.id
        return d


class MediaGallery(Item):
    _tipo = T_GALLERY
    def __init__(self, *items, id=None):
        super().__init__(); self.items, self.id = list(items), id
    def add_item(self, *, media, description=None, spoiler=False):
        self.items.append(MediaGalleryItem(media, description=description, spoiler=spoiler)); return self
    def to_component_dict(self):
        d = {"type": T_GALLERY, "items": [i.to_dict() for i in self.items]}
        if self.id is not None: d["id"] = self.id
        return d


class _Pai(Item):
    """Item que contém outros itens (ActionRow, Section, Container)."""
    def _registrar(self, it):
        it._parent = self
        return it


class ActionRow(_Pai):
    _tipo = T_ROW
    def __init__(self, *children, id=None):
        super().__init__(); self.id = id; self.children: list[Item] = []
        for c in children: self.add_item(c)
    def add_item(self, item):
        if sum(c.width for c in self.children) + item.width > 5:
            raise ValueError("ActionRow cheia (máx. 5 de largura)")
        self.children.append(self._registrar(item)); return self
    def remove_item(self, item):
        self.children.remove(item); return self
    @property
    def width(self): return 5
    def to_component_dict(self):
        d = {"type": T_ROW, "components": [c.to_component_dict() for c in self.children]}
        if self.id is not None: d["id"] = self.id
        return d
    def _todos(self):
        return list(self.children)


class Section(_Pai):
    _tipo = T_SECTION
    def __init__(self, *children, accessory, id=None):
        super().__init__(); self.id, self.accessory = id, self._registrar(accessory)
        self.children = [self._registrar(TextDisplay(c) if isinstance(c, str) else c) for c in children]
    def to_component_dict(self):
        d = {"type": T_SECTION, "components": [c.to_component_dict() for c in self.children],
             "accessory": self.accessory.to_component_dict()}
        if self.id is not None: d["id"] = self.id
        return d
    def _todos(self): return [*self.children, self.accessory]


class Container(_Pai):
    _tipo = T_CONT
    def __init__(self, *children, accent_color=None, accent_colour=None, spoiler=False, id=None):
        super().__init__()
        c = accent_colour if accent_colour is not None else accent_color
        self.accent_colour = Colour(c) if isinstance(c, int) else c
        self.spoiler, self.id = spoiler, id
        self.children: list[Item] = [self._registrar(x) for x in children]
    accent_color = property(lambda s: s.accent_colour)
    def add_item(self, item): self.children.append(self._registrar(item)); return self
    def remove_item(self, item): self.children.remove(item); return self
    def to_component_dict(self):
        d = {"type": T_CONT, "accent_color": self.accent_colour.value if self.accent_colour is not None else None,
             "spoiler": self.spoiler, "components": [c.to_component_dict() for c in self.children]}
        if self.id is not None: d["id"] = self.id
        return d
    def _todos(self): return list(self.children)


def _descer(itens):
    for it in itens:
        yield it
        if hasattr(it, "_todos"):
            yield from _descer(it._todos())


# ----------------------------------------------------------------------- decoradores
def button(*, label=None, custom_id=None, disabled=False, style=ButtonStyle.secondary, emoji=None, row=None, id=None):
    def deco(fn):
        if not asyncio.iscoroutinefunction(fn):
            raise TypeError("callback do botão deve ser uma corrotina")
        fn.__discord_ui_model_type__ = Button
        fn.__discord_ui_model_kwargs__ = dict(label=label, custom_id=custom_id, disabled=disabled, style=style,
                                              emoji=emoji, row=row, id=id)
        return fn
    return deco


def select(*, cls=Select, **kw):
    def deco(fn):
        fn.__discord_ui_model_type__ = cls
        fn.__discord_ui_model_kwargs__ = kw
        return fn
    return deco


# ------------------------------------------------------------------------------ Views
class _Base:
    """Lógica comum de View/LayoutView: timeout, despacho, stop/wait."""

    def __init__(self, *, timeout: float | None = 180.0):
        self.timeout = timeout
        self.id = _novo_id()
        self.children: list[Item] = []
        self._finished = asyncio.Event() if _loop_ativo() else None
        self._stopped_flag = False
        self._expira: float | None = None
        self._tarefa_timeout: asyncio.Task | None = None
        self.message = None
        self._armar_timeout()
        self._itens_da_classe()

    def _itens_da_classe(self):
        itens = []
        for nome in dir(type(self)):
            fn = getattr(type(self), nome, None)
            tipo = getattr(fn, "__discord_ui_model_type__", None)
            if tipo is None: continue
            kw = dict(getattr(fn, "__discord_ui_model_kwargs__"))
            item = tipo(**kw)
            item.callback = _Ligado(self, fn, item)
            itens.append((fn.__code__.co_firstlineno, item))
        for _, it in sorted(itens, key=lambda x: x[0]):
            self.add_item(it)

    # ---- tempo de vida
    def _armar_timeout(self):
        if self.timeout is None or not _loop_ativo():
            return
        self._expira = time.monotonic() + self.timeout
        if self._tarefa_timeout is None or self._tarefa_timeout.done():
            self._tarefa_timeout = asyncio.get_running_loop().create_task(self._vigiar())

    async def _vigiar(self):
        try:
            while not self._stopped_flag and self._expira is not None:
                resto = self._expira - time.monotonic()
                if resto <= 0:
                    self._stopped_flag = True
                    if self._finished: self._finished.set()
                    try: await self.on_timeout()
                    except Exception: traceback.print_exc()
                    return
                await asyncio.sleep(resto)
        except asyncio.CancelledError:
            pass

    async def on_timeout(self): pass

    def stop(self):
        if self._stopped_flag: return
        self._stopped_flag = True
        if self._finished: self._finished.set()
        if self._tarefa_timeout and self._tarefa_timeout is not asyncio.current_task():
            self._tarefa_timeout.cancel()

    def is_finished(self): return self._stopped_flag
    def is_persistent(self):
        return self.timeout is None and all(c.is_persistent() for c in self.walk_children() if c.is_dispatchable())
    async def wait(self):
        if self._finished is None: self._finished = asyncio.Event()
        await self._finished.wait()
        return self._stopped_flag

    # ---- filhos
    def walk_children(self): yield from _descer(self.children)
    def add_item(self, item):
        if len(self.children) >= self._max_filhos:
            raise ValueError("limite de itens da view")
        item._view = self
        for sub in _descer(getattr(item, "_todos", lambda: [])()): sub._view = self
        self.children.append(item); return self
    def remove_item(self, item): self.children.remove(item); item._view = None; return self
    def clear_items(self): self.children.clear(); return self
    def get_item(self, custom_id):
        return next((c for c in self.walk_children() if getattr(c, "custom_id", None) == custom_id), None)
    def find_item(self, id): return next((c for c in self.walk_children() if c.id == id), None)

    # ---- eventos
    async def interaction_check(self, interaction) -> bool: return True

    async def on_error(self, interaction, error, item):
        print(f"Erro ignorado na view {self!r} (item {item!r}):", file=sys.stderr)
        traceback.print_exception(type(error), error, error.__traceback__)

    async def _despachar(self, item: Item, interaction):
        """Chamado pela camada D quando chega um MESSAGE_COMPONENT cujo custom_id é desta view."""
        try:
            if self.timeout is not None: self._armar_timeout(); self._expira = time.monotonic() + self.timeout
            if not await self.interaction_check(interaction): return
            if isinstance(item, Select): item._values = list(interaction.data.get("values", []))
            elif isinstance(item, _Select): item._values = list(interaction.data.get("values", []))
            await item.callback(interaction)
        except Exception as e:  # noqa: BLE001
            await self.on_error(interaction, e, item)

    def __repr__(self): return f"<{type(self).__name__} timeout={self.timeout} children={len(self.children)}>"


def _loop_ativo() -> bool:
    try: asyncio.get_running_loop(); return True
    except RuntimeError: return False


class _Ligado:
    """Faz `item.callback(interaction)` chamar `metodo(self_da_view, interaction, item)` (padrão discord.py)."""
    def __init__(self, view, fn, item): self.view, self.fn, self.item = view, fn, item
    async def __call__(self, interaction): return await self.fn(self.view, interaction, self.item)


class View(_Base):
    _max_filhos = 25

    def __init__(self, *, timeout=180.0):
        super().__init__(timeout=timeout)

    def _linhas(self) -> list[list[Item]]:
        """Distribui itens em até 5 linhas: respeita `row` explícito, senão preenche a 1ª linha com espaço."""
        linhas: list[list[Item]] = [[] for _ in range(5)]
        larg = [0] * 5
        for it in self.children:
            alvo = it.row
            if alvo is None:
                alvo = next((i for i in range(5) if larg[i] + it.width <= 5), None)
                if alvo is None: raise ValueError("itens demais para a view (máx. 5 linhas)")
            elif larg[alvo] + it.width > 5:
                raise ValueError(f"linha {alvo} cheia")
            linhas[alvo].append(it); larg[alvo] += it.width
        return linhas

    def to_components(self) -> list[dict]:
        return [{"type": T_ROW, "components": [c.to_component_dict() for c in l]} for l in self._linhas() if l]

    @classmethod
    def from_message(cls, message, /, *, timeout=180.0):
        v = cls(timeout=timeout); return v


class LayoutView(_Base):
    _max_filhos = 40

    def __init__(self, *, timeout=180.0):
        super().__init__(timeout=timeout)

    def to_components(self) -> list[dict]:
        return [c.to_component_dict() for c in self.children]


class Modal(_Base):
    _max_filhos = 5

    def __init__(self, *, title=None, timeout=None, custom_id=None):
        # `title` pode vir da subclasse: class M(Modal, title="x")
        self.title = title if title is not None else getattr(type(self), "__modal_title__", None)
        self.custom_id = custom_id or _novo_id()
        super().__init__(timeout=timeout)

    def __init_subclass__(cls, *, title=None, **kw):
        super().__init_subclass__(**kw)
        if title is not None: cls.__modal_title__ = title

    def _itens_da_classe(self):
        # TextInputs declarados como atributos de classe (class M(Modal): nome = TextInput(...))
        for nome, v in list(vars(type(self)).items()):
            if isinstance(v, Item):
                import copy
                novo = copy.copy(v); setattr(self, nome, novo); self.add_item(novo)

    async def on_submit(self, interaction): pass

    def to_dict(self):
        comps = []
        for c in self.children:
            if isinstance(c, (Label, TextDisplay)): comps.append(c.to_component_dict())
            else: comps.append({"type": T_ROW, "components": [c.to_component_dict()]})
        return {"custom_id": self.custom_id, "title": self.title, "components": comps}

    @staticmethod
    def _achatar_submit(componentes):
        """Devolve {custom_id: dado} percorrendo ActionRow (1), Label (18) e itens soltos."""
        out = {}
        for c in componentes or []:
            t = c.get("type")
            if t == T_ROW: out.update(Modal._achatar_submit(c.get("components")))
            elif t == T_LABEL: out.update(Modal._achatar_submit([c.get("component") or {}]))
            elif c.get("custom_id") is not None: out[c["custom_id"]] = c
        return out

    async def _despachar_submit(self, interaction):
        try:
            dados = self._achatar_submit(interaction.data.get("components", []))
            anexos = ((interaction.data.get("resolved") or {}).get("attachments")) or {}
            for c in self.walk_children():
                d = dados.get(getattr(c, "custom_id", None))
                if d is None: continue
                if isinstance(c, TextInput): c._value = d.get("value")
                elif isinstance(c, FileUpload):
                    from .models import Attachment
                    c._values = [Attachment(data=anexos[str(i)], state=interaction._state)
                                 for i in d.get("values", []) if str(i) in anexos]
                elif isinstance(c, _Select): c._values = list(d.get("values", []))
            if not await self.interaction_check(interaction): return
            await self.on_submit(interaction)
        except Exception as e:  # noqa: BLE001
            await self.on_error(interaction, e)
        finally:
            self.stop()

    async def on_error(self, interaction, error, item=None):
        print(f"Erro ignorado no modal {self!r}:", file=sys.stderr)
        traceback.print_exception(type(error), error, error.__traceback__)


# ----------------------------------------------------------------------- DynamicItem
class DynamicItem(Item):
    """Item persistente cujo custom_id casa com um regex (``template``); recriado por ``from_custom_id``."""

    def __init__(self, item: Item, *, row=None):
        super().__init__()
        self.item = item
        self.row = row if row is not None else item.row
        item._parent_dyn = self
        self.callback_orig = item.callback
        item.callback = self.callback            # o clique cai em DynamicItem.callback
        for n in ("custom_id",):
            pass

    def __class_getitem__(cls, item): return cls

    def __init_subclass__(cls, *, template, **kw):
        super().__init_subclass__(**kw)
        cls.__discord_ui_compiled_template__ = re.compile(template) if isinstance(template, str) else template

    @property
    def custom_id(self): return self.item.custom_id
    @property
    def width(self): return self.item.width
    @property
    def _tipo(self): return self.item._tipo
    def is_dispatchable(self): return True
    def to_component_dict(self): return self.item.to_component_dict()
    @classmethod
    async def from_custom_id(cls, interaction, item, match, /): raise NotImplementedError
    async def callback(self, interaction): pass
    def __getattr__(self, nome):
        if nome in ("item",): raise AttributeError(nome)
        return getattr(self.item, nome)


class DynamicRegistro:
    """Mapa regex -> classe DynamicItem (bot.add_dynamic_items)."""
    def __init__(self): self._itens: list[type] = []
    def add(self, *classes): self._itens.extend(classes)
    async def resolver(self, interaction):
        cid = interaction.data.get("custom_id", "")
        for cls in self._itens:
            m = cls.__discord_ui_compiled_template__.fullmatch(cid)
            if m:
                tipo = interaction.data.get("component_type")
                base = {2: Button(custom_id=cid)}.get(tipo, Select(custom_id=cid))
                inst = await cls.from_custom_id(interaction, base, m)
                inst.item._values = list(interaction.data.get("values", []))
                return inst
        return None
