"""
Cache em memória (TTL) para consultas ao Mongo que acontecem a CADA mensagem
(prefixo, configs de XP/IA/parcerias, AFK...). Sem isso cada mensagem de cada
servidor gerava vários `find_one` — o principal consumidor de tempo do loop de
eventos (e, por tabela, do ping do gateway).

Uso:
    doc = await cached_find_one(prefixes, {"guild_id": gid}, ttl=30)
    ...ao alterar o doc neste processo:
    invalidate(prefixes, {"guild_id": gid})

Alterações feitas por OUTRO processo (dashboard/API, outro bot) aparecem em até
`ttl` segundos. O cache é limitado (MAX_ENTRADAS) e guarda também "não existe"
(None), que é o caso mais comum.
"""
import time

MAX_ENTRADAS = 20000
_dados: dict = {}


def _chave(col, filtro: dict):
    return (col.name, tuple(sorted(filtro.items())))


async def cached_find_one(col, filtro: dict, ttl: float = 20.0):
    k = _chave(col, filtro)
    agora = time.monotonic()
    e = _dados.get(k)
    if e is not None and e[0] > agora:
        return e[1]
    doc = await col.find_one(filtro)
    if len(_dados) >= MAX_ENTRADAS:
        _limpar(agora)
    _dados[k] = (agora + ttl, doc)
    return doc


def invalidate(col, filtro: dict) -> None:
    _dados.pop(_chave(col, filtro), None)


def invalidate_col(col) -> None:
    for k in [k for k in _dados if k[0] == col.name]:
        _dados.pop(k, None)


def _limpar(agora: float) -> None:
    for k in [k for k, v in _dados.items() if v[0] <= agora]:
        _dados.pop(k, None)
    if len(_dados) >= MAX_ENTRADAS:   # ainda cheio: descarta a metade mais antiga
        for k in list(_dados)[: MAX_ENTRADAS // 2]:
            _dados.pop(k, None)
