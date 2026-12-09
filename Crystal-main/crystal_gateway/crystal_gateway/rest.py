"""Cliente REST assíncrono para a API HTTP v10 do Discord.

O cliente gerencia buckets, limites globais, 429 e erros HTTP. Não implementa
endpoints de alto nível: eles serão construídos sobre ``request`` nas próximas fases.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import aiohttp

from .errors import make_http_error

log = logging.getLogger("crystal_gateway.rest")
API_BASE = "https://discord.com/api/v10"


class DiscordREST:
    def __init__(
        self,
        token: str,
        *,
        session: aiohttp.ClientSession | None = None,
        base_url: str = API_BASE,
        max_retries: int = 5,
        request_timeout: float = 30.0,
        user_agent: str = "CrystalGateway (https://github.com/Angel140640/Crystal, 0.2.0)",
    ) -> None:
        if not token:
            raise ValueError("token não pode ser vazio")
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.max_retries = max(0, int(max_retries))
        self.request_timeout = float(request_timeout)
        self.user_agent = user_agent
        self.session = session
        self._owns_session = session is None
        self._global_until = 0.0
        self._global_lock = asyncio.Lock()
        self._route_locks: dict[str, asyncio.Lock] = {}
        self._bucket_for_route: dict[str, str] = {}
        self._bucket_until: dict[str, float] = {}
        self._closed = False

    async def __aenter__(self) -> "DiscordREST":
        await self._ensure_session()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._closed:
            raise RuntimeError("DiscordREST já foi fechado")
        if self.session is None:
            timeout = aiohttp.ClientTimeout(total=self.request_timeout)
            self.session = aiohttp.ClientSession(timeout=timeout)
        return self.session

    async def close(self) -> None:
        self._closed = True
        if self._owns_session and self.session is not None and not self.session.closed:
            await self.session.close()
        self.session = None if self._owns_session else self.session

    @staticmethod
    def _route_key(method: str, path: str) -> str:
        """Normaliza IDs não-major; preserva guild/channel/webhook major params."""
        clean = "/" + path.split("?", 1)[0].strip("/")
        parts = [p for p in clean.split("/") if p]
        major_names = {"channels", "guilds", "webhooks"}
        normalized: list[str] = []
        previous = ""
        for part in parts:
            if previous in major_names:
                normalized.append(part)
            elif part.isdigit():
                normalized.append(":id")
            else:
                normalized.append(part)
            previous = part
        return f"{method.upper()} /" + "/".join(normalized)

    @staticmethod
    def _retry_after(payload: Any, headers: Mapping[str, str]) -> float:
        value: Any = payload.get("retry_after") if isinstance(payload, dict) else None
        if value is None:
            value = headers.get("Retry-After", headers.get("retry-after", 1))
        try:
            return max(0.05, float(value))
        except (TypeError, ValueError):
            return 1.0

    async def _wait_global(self) -> None:
        async with self._global_lock:
            delay = self._global_until - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        data: Any = None,
        headers: Mapping[str, str] | None = None,
        reason: str | None = None,
        auth: bool = True,
    ) -> Any:
        session = await self._ensure_session()
        method = method.upper()
        if not path.startswith("/"):
            path = "/" + path
        route = self._route_key(method, path)
        lock = self._route_locks.setdefault(route, asyncio.Lock())
        request_headers = {"User-Agent": self.user_agent}
        if auth:
            request_headers["Authorization"] = f"Bot {self.token}"
        if reason:
            request_headers["X-Audit-Log-Reason"] = quote(reason, safe=" /")
        if headers:
            request_headers.update(headers)
        url = self.base_url + path

        for attempt in range(self.max_retries + 1):
            await self._wait_global()
            bucket = self._bucket_for_route.get(route, route)
            async with lock:
                bucket_delay = self._bucket_until.get(bucket, 0.0) - time.monotonic()
                if bucket_delay > 0:
                    await asyncio.sleep(bucket_delay)
                try:
                    async with session.request(
                        method, url, json=json, params=params, data=data,
                        headers=request_headers,
                    ) as response:
                        response_headers = response.headers
                        if response.status == 204:
                            payload: Any = None
                            body_text = ""
                        else:
                            body_text = await response.text()
                            try:
                                payload = await response.json(content_type=None)
                            except (aiohttp.ContentTypeError, ValueError):
                                payload = None

                        bucket_hash = response_headers.get("X-RateLimit-Bucket")
                        if bucket_hash:
                            major = self._major_parameters(path)
                            self._bucket_for_route[route] = f"{bucket_hash}:{major}"
                            bucket = self._bucket_for_route[route]
                        remaining = response_headers.get("X-RateLimit-Remaining")
                        reset_after = response_headers.get("X-RateLimit-Reset-After")
                        if remaining == "0" and reset_after is not None:
                            try:
                                self._bucket_until[bucket] = time.monotonic() + max(0.0, float(reset_after))
                            except ValueError:
                                pass

                        if response.status == 429:
                            delay = self._retry_after(payload, response_headers)
                            is_global = bool(payload.get("global")) if isinstance(payload, dict) else response_headers.get("X-RateLimit-Global", "false").lower() == "true"
                            if is_global:
                                async with self._global_lock:
                                    self._global_until = max(self._global_until, time.monotonic() + delay)
                            else:
                                self._bucket_until[bucket] = max(self._bucket_until.get(bucket, 0.0), time.monotonic() + delay)
                            if attempt < self.max_retries:
                                log.warning("Discord REST rate limit: %s %s; aguardando %.2fs", method, path, delay)
                                continue
                            raise make_http_error(429, payload, body_text, response_headers)

                        if response.status >= 400:
                            raise make_http_error(response.status, payload, body_text, response_headers)
                        return payload
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    if attempt >= self.max_retries:
                        raise
                    await asyncio.sleep(min(2 ** attempt, 10))
        raise RuntimeError("REST request terminou sem resposta")

    @staticmethod
    def _major_parameters(path: str) -> str:
        parts = [p for p in path.split("?", 1)[0].split("/") if p]
        values: list[str] = []
        for index, part in enumerate(parts[:-1]):
            if part in {"channels", "guilds", "webhooks"}:
                values.append(f"{part}:{parts[index + 1]}")
        return ":".join(values) or "global"

    # Helpers básicos; métodos de domínio serão adicionados junto aos modelos.
    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        return await self.request("POST", path, **kwargs)

    async def put(self, path: str, **kwargs: Any) -> Any:
        return await self.request("PUT", path, **kwargs)

    async def patch(self, path: str, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)
