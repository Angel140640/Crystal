"""AllowedMentions, File, Object, utils."""
from __future__ import annotations

import datetime
import io
import os
from typing import Any


class _Default:
    """Sentinela que se comporta como True (padrão do discord.py), mas distinguível no merge()."""
    def __eq__(self, o): return o is True or o == 1 and isinstance(o, bool)
    def __ne__(self, o): return not self.__eq__(o)
    def __bool__(self): return True
    def __hash__(self): return 1
    def __repr__(self): return "True"
default: Any = _Default()


class AllowedMentions:
    __slots__ = ("everyone", "users", "roles", "replied_user")

    def __init__(self, *, everyone=default, users=default, roles=default, replied_user=default):
        self.everyone, self.users, self.roles, self.replied_user = everyone, users, roles, replied_user

    @classmethod
    def all(cls): return cls(everyone=True, users=True, roles=True, replied_user=True)
    @classmethod
    def none(cls): return cls(everyone=False, users=False, roles=False, replied_user=False)

    def to_dict(self) -> dict[str, Any]:
        parse, data = [], {}
        if self.everyone: parse.append("everyone")
        if self.users == True: parse.append("users")            # noqa: E712 (mesma lógica do discord.py)
        elif self.users != False: data["users"] = [x.id for x in self.users]
        if self.roles == True: parse.append("roles")
        elif self.roles != False: data["roles"] = [x.id for x in self.roles]
        if self.replied_user: data["replied_user"] = True
        data["parse"] = parse
        return data

    def merge(self, o):
        pick = lambda a, b: a if b is default else b
        return AllowedMentions(everyone=pick(self.everyone, o.everyone), users=pick(self.users, o.users),
                               roles=pick(self.roles, o.roles), replied_user=pick(self.replied_user, o.replied_user))


class File:
    def __init__(self, fp, filename=None, *, spoiler=False, description=None):
        if isinstance(fp, (str, bytes, os.PathLike)):
            self.fp = open(fp, "rb"); self._own = True
        else:
            self.fp = fp; self._own = False
        self.filename = filename if filename is not None else getattr(self.fp, "name", None) and os.path.basename(self.fp.name)
        if spoiler and self.filename and not self.filename.startswith("SPOILER_"):
            self.filename = "SPOILER_" + self.filename
        self.description = description

    def read(self) -> bytes:
        self.fp.seek(0)
        return self.fp.read()

    def close(self):
        if self._own: self.fp.close()


class Object:
    def __init__(self, id: int, *, type=None):
        self.id, self.type = int(id), type
    def __eq__(self, o): return getattr(o, "id", None) == self.id
    def __hash__(self): return self.id >> 22
    def __repr__(self): return f"<Object id={self.id}>"
    @property
    def created_at(self):
        return datetime.datetime.fromtimestamp(((self.id >> 22) + 1420070400000) / 1000, datetime.timezone.utc)
    @property
    def mention(self): return f"<@{self.id}>"


EPOCH = 1420070400000


def snowflake_time(i: int) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(((i >> 22) + EPOCH) / 1000, datetime.timezone.utc)


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


_FMT = {"t", "T", "d", "D", "f", "F", "R", "s", "S"}


def format_dt(dt: datetime.datetime, /, style: str | None = None) -> str:
    if dt.tzinfo is None:
        dt = dt.astimezone()
    if style is None:
        return f"<t:{int(dt.timestamp())}>"
    return f"<t:{int(dt.timestamp())}:{style}>"


def get(iterable, /, **attrs):
    for el in iterable:
        for k, v in attrs.items():
            o = el
            for p in k.split("__"):
                o = getattr(o, p, None)
            if o != v:
                break
        else:
            return el
    return None


def find(predicate, iterable, /):
    for e in iterable:
        if predicate(e): return e
    return None


def escape_markdown(text: str, *, as_needed: bool = False, ignore_links: bool = True) -> str:
    import re
    return re.sub(r"([\\`*_~|>#\[\]()-])", r"\\\1", text) if not as_needed else re.sub(r"([\\`*_~|])", r"\\\1", text)


def escape_mentions(text: str) -> str:
    import re
    return re.sub(r"@(everyone|here|[!&]?[0-9]{17,20})", "@​\\1", text)
