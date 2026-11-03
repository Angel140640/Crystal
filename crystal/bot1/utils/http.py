"""
Conector aiohttp compartilhado. Abrir um `aiohttp.ClientSession()` novo a cada
chamada cria um pool/conexão/handshake TLS do zero; aqui todas as sessões
reaproveitam o MESMO conector (keep-alive + cache de DNS) e só a sessão em si
(barata) é criada/fechada por chamada. Troca direta: `aiohttp.ClientSession()`
→ `sessao_http()` (continua funcionando com `async with`).
"""
import asyncio
import aiohttp

_conector: aiohttp.TCPConnector | None = None
_loop = None


def sessao_http(**kwargs) -> aiohttp.ClientSession:
    global _conector, _loop
    loop = asyncio.get_running_loop()
    if _conector is None or _conector.closed or _loop is not loop:
        _conector = aiohttp.TCPConnector(limit=100, limit_per_host=20, ttl_dns_cache=300, keepalive_timeout=30)
        _loop = loop
    return aiohttp.ClientSession(connector=_conector, connector_owner=False, **kwargs)
