"""Decodificação do fluxo zlib-stream usado pelo Discord Gateway."""
from __future__ import annotations

import json
import zlib
from typing import Any


class ZlibStreamDecoder:
    """Decodifica payloads JSON completos de um fluxo zlib persistente."""

    _FLUSH = b"\x00\x00\xff\xff"

    def __init__(self) -> None:
        self._decoder = zlib.decompressobj()
        self._compressed_tail = b""

    def feed_frame(self, chunk: bytes) -> list[dict[str, Any]]:
        if not isinstance(chunk, (bytes, bytearray)):
            raise TypeError("chunk precisa ser bytes")
        pending = self._compressed_tail + bytes(chunk)
        self._compressed_tail = b""
        payloads: list[dict[str, Any]] = []
        while True:
            end = pending.find(self._FLUSH)
            if end < 0:
                self._compressed_tail = pending
                break
            end += len(self._FLUSH)
            compressed, pending = pending[:end], pending[end:]
            try:
                raw = self._decoder.decompress(compressed)
                value = json.loads(raw.decode("utf-8"))
            except (zlib.error, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Payload zlib-stream inválido") from exc
            if not isinstance(value, dict):
                raise ValueError("Payload Gateway precisa ser um objeto JSON")
            payloads.append(value)
        return payloads
