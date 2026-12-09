"""discord.Embed compatível (to_dict idêntico ao discord.py 2.7.1)."""
from __future__ import annotations

import datetime
from typing import Any

from .colour import Colour

EMBED_VAZIO = object()


def _ts(dt: datetime.datetime) -> str:
    if dt.tzinfo is None:             # igual ao discord.py: datetime ingênuo é tratado como UTC
        return dt.replace(tzinfo=datetime.timezone.utc).isoformat()
    return dt.astimezone(datetime.timezone.utc).isoformat()


class Embed:
    __slots__ = ("title", "type", "_timestamp", "_colour", "_footer", "_image", "_thumbnail", "_video",
                 "_provider", "_author", "_fields", "description", "url")

    def __init__(self, *, colour=None, color=None, title=None, type: str = "rich", url=None,
                 description=None, timestamp: datetime.datetime | None = None):
        self.colour = colour if colour is not None else color
        self.title, self.type, self.url, self.description = title, type, url, description
        if self.title is not None: self.title = str(self.title)
        if self.description is not None: self.description = str(self.description)
        if self.url is not None: self.url = str(self.url)
        self._timestamp = None
        self._footer = self._image = self._thumbnail = self._video = self._provider = self._author = None
        self._fields: list = []
        if timestamp is not None:
            self.timestamp = timestamp

    # ---- cor / data
    @property
    def colour(self): return getattr(self, "_colour", None)
    @colour.setter
    def colour(self, v):
        if v is None: self._colour = None
        elif isinstance(v, Colour): self._colour = v
        elif isinstance(v, int): self._colour = Colour(v)
        else: raise TypeError(f"esperado Colour ou int, recebido {v.__class__.__name__}")
    color = colour

    @property
    def timestamp(self): return self._timestamp
    @timestamp.setter
    def timestamp(self, v):
        if v is None or isinstance(v, datetime.datetime):
            self._timestamp = v
        else:
            raise TypeError(f"esperado datetime, recebido {v.__class__.__name__}")

    # ---- construtores
    @classmethod
    def from_dict(cls, data: dict):
        self = cls.__new__(cls)
        self._fields = []
        self._footer = self._image = self._thumbnail = self._video = self._provider = self._author = None
        self._timestamp = None
        self._colour = None
        self.type = data.get("type", "rich")
        self.title, self.description, self.url = data.get("title"), data.get("description"), data.get("url")
        if (c := data.get("color")) is not None: self._colour = Colour(c)
        if (t := data.get("timestamp")) is not None:
            self._timestamp = datetime.datetime.fromisoformat(t.replace("Z", "+00:00"))
        for k in ("footer", "image", "thumbnail", "video", "provider", "author"):
            if k in data: setattr(self, "_" + k, dict(data[k]))
        self._fields = [dict(f) for f in data.get("fields", [])]
        return self

    def copy(self): return self.__class__.from_dict(self.to_dict())

    def __len__(self):
        n = len(self.title or "") + len(self.description or "")
        if self._footer: n += len(self._footer.get("text", ""))
        if self._author: n += len(self._author.get("name", ""))
        for f in self._fields: n += len(f["name"]) + len(f["value"])
        return n

    def __bool__(self):
        return any((self.title, self.url, self.description, self.colour, self._fields, self._timestamp,
                    self._author, self._thumbnail, self._footer, self._image, self._provider, self._video))

    # ---- partes
    def set_footer(self, *, text=None, icon_url=None):
        self._footer = {}
        if text is not None: self._footer["text"] = str(text)
        if icon_url is not None: self._footer["icon_url"] = str(icon_url)
        return self

    def remove_footer(self): self._footer = None; return self

    def set_image(self, *, url):
        self._image = None if url is None else {"url": str(url)}
        return self

    def set_thumbnail(self, *, url):
        self._thumbnail = None if url is None else {"url": str(url)}
        return self

    def set_author(self, *, name, url=None, icon_url=None):
        self._author = {"name": str(name)}
        if url is not None: self._author["url"] = str(url)
        if icon_url is not None: self._author["icon_url"] = str(icon_url)
        return self

    def remove_author(self): self._author = None; return self

    @property
    def fields(self):
        return [_Campo(**f) for f in self._fields]

    @property
    def footer(self): return _Parte(self._footer) if self._footer else None
    @property
    def image(self): return _Parte(self._image) if self._image else None
    @property
    def thumbnail(self): return _Parte(self._thumbnail) if self._thumbnail else None
    @property
    def author(self): return _Parte(self._author) if self._author else None

    def add_field(self, *, name, value, inline: bool = True):
        self._fields.append({"inline": inline, "name": str(name), "value": str(value)})
        return self

    def insert_field_at(self, index, *, name, value, inline=True):
        self._fields.insert(index, {"inline": inline, "name": str(name), "value": str(value)})
        return self

    def set_field_at(self, index, *, name, value, inline=True):
        self._fields[index] = {"inline": inline, "name": str(name), "value": str(value)}   # IndexError como no original
        return self

    def clear_fields(self): self._fields = []; return self

    def remove_field(self, index):
        try: del self._fields[index]
        except IndexError: pass

    def to_dict(self) -> dict[str, Any]:
        r: dict[str, Any] = {"flags": 0}
        for k in ("footer", "image", "thumbnail", "video", "provider", "author"):
            v = getattr(self, "_" + k)
            if v: r[k] = dict(v)
        if self._fields: r["fields"] = [dict(f) for f in self._fields]
        if self._colour is not None: r["color"] = self._colour.value
        if self._timestamp is not None: r["timestamp"] = _ts(self._timestamp)
        if self.type: r["type"] = self.type
        if self.description: r["description"] = self.description
        if self.url: r["url"] = self.url
        if self.title: r["title"] = self.title
        return r


class _Parte:
    def __init__(self, d): self.__dict__.update(d)
    def __getattr__(self, k): return None


class _Campo:
    def __init__(self, name, value, inline=True): self.name, self.value, self.inline = name, value, inline
