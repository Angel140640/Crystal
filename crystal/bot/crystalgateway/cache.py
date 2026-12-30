"""
Cache TTL pequeno e limitado (filosofia "Zero Unnecessary Data").

· TTL por entrada, expiração preguiçosa + `purge()` periódico.
· Limite de entradas (descarta as mais antigas primeiro).
· Cache negativo (guarda "não existe") com TTL curto.
· Contadores de hit/miss pro painel de métricas.
"""
import time
from collections import OrderedDict

_AUSENTE = object()


class TTLCache:
    __slots__ = ("nome", "max_entries", "default_ttl", "_d", "hits", "misses")

    def __init__(self, nome: str, *, max_entries: int = 500, default_ttl: float = 60.0):
        self.nome = nome
        self.max_entries = max_entries
        self.default_ttl = default_ttl
        self._d: "OrderedDict" = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, key, default=None):
        e = self._d.get(key)
        if e is None:
            self.misses += 1
            return default
        if e[0] <= time.monotonic():
            self._d.pop(key, None)
            self.misses += 1
            return default
        self.hits += 1
        return e[1]

    def has(self, key) -> bool:
        return self.get(key, _AUSENTE) is not _AUSENTE

    def set(self, key, value, ttl: float | None = None) -> None:
        if key in self._d:
            self._d.pop(key)
        elif len(self._d) >= self.max_entries:
            self.purge()
            while len(self._d) >= self.max_entries:
                self._d.popitem(last=False)
        self._d[key] = (time.monotonic() + (self.default_ttl if ttl is None else ttl), value)

    def pop(self, key) -> None:
        self._d.pop(key, None)

    def clear(self) -> None:
        self._d.clear()

    def purge(self) -> int:
        agora = time.monotonic()
        mortos = [k for k, v in self._d.items() if v[0] <= agora]
        for k in mortos:
            del self._d[k]
        return len(mortos)

    def __len__(self) -> int:
        return len(self._d)

    def stats(self) -> dict:
        return {"entradas": len(self._d), "hits": self.hits, "misses": self.misses}
