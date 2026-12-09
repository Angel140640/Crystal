"""Exceções da camada REST do Crystal Gateway."""
from __future__ import annotations
from typing import Any


class DiscordHTTPError(RuntimeError):
    def __init__(self, status: int, message: str, *, code: int | None = None, data: Any = None, headers: Any = None):
        self.status = int(status)
        self.code = code
        self.data = data
        self.headers = headers or {}
        super().__init__(f"Discord API HTTP {self.status} (code={code}): {message}")


class Unauthorized(DiscordHTTPError):
    pass


class Forbidden(DiscordHTTPError):
    pass


class NotFound(DiscordHTTPError):
    pass


class RateLimited(DiscordHTTPError):
    pass


class ServerError(DiscordHTTPError):
    pass


def make_http_error(status: int, payload: Any, text: str, headers: Any = None) -> DiscordHTTPError:
    message = payload.get("message", text) if isinstance(payload, dict) else text
    code = payload.get("code") if isinstance(payload, dict) else None
    cls = {
        401: Unauthorized,
        403: Forbidden,
        404: NotFound,
        429: RateLimited,
    }.get(status, ServerError if status >= 500 else DiscordHTTPError)
    return cls(status, str(message), code=code, data=payload, headers=headers)
