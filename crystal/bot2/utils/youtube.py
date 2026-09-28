"""
Helpers pra notificações de vídeo novo do YouTube (/youtube ...).

Não usa a API oficial do YouTube (exigiria API key + cota) — em vez disso lê
o feed RSS público de cada canal (sempre disponível, sem autenticação):
    https://www.youtube.com/feeds/videos.xml?channel_id=UC...

Pra resolver um link/@handle/nome de usuário pro channel_id (UCxxxxxxxx...),
a gente busca a própria página do canal no youtube.com e extrai o
channelId que já vem embutido no HTML (vários formatos possíveis).
"""
import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit, urlunsplit

import aiohttp
import discord

YT_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}

# Dois conjuntos de headers: o feed RSS costuma responder melhor a um UA simples,
# já a página do canal precisa de cara de navegador (+ cookie de consentimento,
# senão o YouTube devolve a tela de cookies, que não traz o channelId).
_HEADERS_SIMPLES = {"User-Agent": "Mozilla/5.0 (compatible; CrystalBot/1.0)"}
_HEADERS_NAVEGADOR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cookie": "CONSENT=YES+1; SOCS=CAI",
}
_TIMEOUT = aiohttp.ClientTimeout(total=10)
_FEED_URL = "https://www.youtube.com/feeds/videos.xml"

log = logging.getLogger("crystal.youtube")

_ID_RE = r"UC[0-9A-Za-z_-]{22}"

DEFAULT_MESSAGE = "📢 **{video-title}** acabou de ser postado no YouTube!\n{video-url}"

DEFAULT_EMBED = {
    "title": "{video-title}",
    "description": "📢 Novo vídeo no canal!",
    "color": "#FF0000",
    "footer": "",
    "thumbnail": "",
    "image": "{video-thumb}",
    "fields": [],
}

MODOS = ("text", "embed", "both")


# ══════════════════════════════════════════════════════════════════
# RESOLUÇÃO DO CANAL
# ══════════════════════════════════════════════════════════════════

def _montar_url_pagina(entrada: str) -> str:
    entrada = entrada.strip()

    if entrada.startswith("http://") or entrada.startswith("https://"):
        # Remove ?si=..., #fragmentos etc. (links compartilhados)
        partes = urlsplit(entrada)
        return urlunsplit((
            partes.scheme,
            partes.netloc,
            partes.path,
            "",
            "",
        ))

    if entrada.startswith("@"):
        return f"https://www.youtube.com/{entrada}"

    if entrada.startswith("youtube.com/") or entrada.startswith("www.youtube.com/"):
        return _montar_url_pagina(f"https://{entrada}")

    return f"https://www.youtube.com/@{entrada}"


def _id_direto(entrada: str) -> str | None:
    """ID informado direto (UC...) ou dentro de uma URL /channel/UC..."""
    entrada = entrada.strip()
    if re.fullmatch(_ID_RE, entrada):
        return entrada
    m = re.search(r"/channel/(" + _ID_RE + ")", entrada)
    return m.group(1) if m else None


_PADROES_HTML = [
    r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']https?://www\.youtube\.com/channel/(' + _ID_RE + r')["\']',
    r'"channelId":"(' + _ID_RE + r')"',
    r'"channelId"\s*:\s*"(' + _ID_RE + r')"',
    r'"externalId":"(' + _ID_RE + r')"',
    r'"browseId":"(' + _ID_RE + r')"',
    r'<meta[^>]+itemprop=["\']channelId["\'][^>]+content=["\'](' + _ID_RE + r')["\']',
]


def _extrair_channel_id_html(html: str) -> str | None:
    for padrao in _PADROES_HTML:
        m = re.search(padrao, html)
        if m:
            return m.group(1)
    return None


def _parse_feed(xml_text: str) -> dict | None:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    title_el = root.find("atom:title", YT_NS)
    channel_name = title_el.text if title_el is not None and title_el.text else None

    video_id = None
    video_title = None
    entries = root.findall("atom:entry", YT_NS)
    if entries:
        primeira = entries[0]
        vid_el = primeira.find("yt:videoId", YT_NS)
        titulo_el = primeira.find("atom:title", YT_NS)
        video_id = vid_el.text if vid_el is not None else None
        video_title = titulo_el.text if titulo_el is not None else None

    return {
        "channel_name": channel_name,
        "last_video_id": video_id,
        "last_video_title": video_title,
    }


async def _get_texto(session, url: str, headers: dict, params: dict | None = None):
    """GET simples. Retorna (texto | None, motivo_da_falha | None)."""
    try:
        async with session.get(url, headers=headers, params=params, timeout=_TIMEOUT) as resp:
            if resp.status != 200:
                return None, f"HTTP {resp.status}"
            return await resp.text(), None
    except asyncio.TimeoutError:
        return None, "tempo esgotado"
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


def _unicos(motivos: list[str]) -> str:
    return " / ".join(dict.fromkeys(m for m in motivos if m)) or "erro desconhecido"


async def _baixar_feed(session, channel_id: str):
    """
    Lê o feed do canal, com fallbacks (o YouTube às vezes devolve 404/403 pro
    feed dependendo dos headers/IP). Retorna (dados | None, motivo | None).
    """
    tentativas = [
        ({"channel_id": channel_id}, _HEADERS_SIMPLES),
        ({"channel_id": channel_id}, _HEADERS_NAVEGADOR),
    ]
    if channel_id.startswith("UC"):
        # Playlist de uploads do canal (UC... -> UU...): mesmo conteúdo, outro endpoint.
        tentativas.append(({"playlist_id": "UU" + channel_id[2:]}, _HEADERS_SIMPLES))

    motivos = []
    for params, headers in tentativas:
        texto, motivo = await _get_texto(session, _FEED_URL, headers, params)
        if texto is None:
            motivos.append(motivo)
            continue
        dados = _parse_feed(texto)
        if dados is None:
            motivos.append("feed inválido")
            continue
        if "playlist_id" in params and dados.get("channel_name"):
            dados["channel_name"] = re.sub(
                r"^(Uploads from|Envios de)\s+", "", dados["channel_name"]
            )
        return dados, None

    motivo = _unicos(motivos)
    log.warning("feed do canal %s falhou: %s", channel_id, motivo)
    return None, f"não consegui ler o feed do canal ({motivo})"


async def resolver_canal_ex(session, entrada: str):
    """
    Resolve link (com ou sem ?si=) / @handle / nome / ID cru.
    Retorna ({"channel_id", "channel_name", "last_video_id"} | None, motivo | None).
    """
    entrada = (entrada or "").strip()
    if not entrada:
        return None, "nada informado"

    channel_id = _id_direto(entrada)

    if not channel_id:
        url_pagina = _montar_url_pagina(entrada)
        motivos = []
        for headers in (_HEADERS_NAVEGADOR, _HEADERS_SIMPLES):
            html, motivo = await _get_texto(session, url_pagina, headers)
            if html is None:
                motivos.append(motivo)
                continue
            channel_id = _extrair_channel_id_html(html)
            if channel_id:
                break
            motivos.append("ID do canal não encontrado na página")

        if not channel_id:
            motivo = _unicos(motivos)
            log.warning("página %s sem channelId: %s", url_pagina, motivo)
            return None, f"não achei o canal em {url_pagina} ({motivo})"

    dados, motivo = await _baixar_feed(session, channel_id)
    if dados is None:
        return None, motivo

    return {
        "channel_id": channel_id,
        "channel_name": dados.get("channel_name") or channel_id,
        "last_video_id": dados.get("last_video_id"),
    }, None


async def resolver_canal(session, entrada: str) -> dict | None:
    dados, _ = await resolver_canal_ex(session, entrada)
    return dados


async def buscar_ultimo_video(session, channel_id: str) -> dict | None:
    """Retorna {"video_id", "title"} do vídeo mais recente do canal, ou None."""
    dados, _ = await _baixar_feed(session, channel_id)
    if not dados or not dados.get("last_video_id"):
        return None
    return {
        "video_id": dados["last_video_id"],
        "title": dados.get("last_video_title") or "Novo vídeo",
    }


# ══════════════════════════════════════════════════════════════════
# MONTAGEM DA MENSAGEM (texto / embed / ambos)
# ══════════════════════════════════════════════════════════════════

def url_video(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def url_thumb(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def aplicar_placeholders(texto: str, video_id: str, video_title: str) -> str:
    return (
        (texto or "")
        .replace("{video-title}", video_title)
        .replace("{video-url}", url_video(video_id))
        .replace("{video-thumb}", url_thumb(video_id))
    )


def _cor(valor: str | None) -> int:
    try:
        return int((valor or "#FF0000").lstrip("#"), 16)
    except ValueError:
        return 0xFF0000


def montar_embed(cfg_embed: dict | None, video_id: str, video_title: str) -> discord.Embed:
    cfg_embed = cfg_embed or DEFAULT_EMBED
    ap = lambda t: aplicar_placeholders(t, video_id, video_title)

    embed = discord.Embed(color=_cor(cfg_embed.get("color")))

    titulo = ap(cfg_embed.get("title") or "")[:256]
    desc = ap(cfg_embed.get("description") or "")[:4000]
    if titulo:
        embed.title = titulo
        embed.url = url_video(video_id)  # título clicável
    if desc:
        embed.description = desc
    if cfg_embed.get("footer"):
        embed.set_footer(text=ap(cfg_embed["footer"])[:2048])

    if cfg_embed.get("thumbnail") == "video_thumb":
        embed.set_thumbnail(url=url_thumb(video_id))

    imagem = ap(cfg_embed.get("image") or "").strip()
    if imagem.startswith("http"):
        embed.set_image(url=imagem)

    for f in (cfg_embed.get("fields") or [])[:25]:
        embed.add_field(
            name=(ap(f.get("name") or "") or "\u200b")[:256],
            value=(ap(f.get("value") or "") or "\u200b")[:1024],
            inline=bool(f.get("inline", False)),
        )

    # Embed sem nenhum conteúdo é rejeitado pelo Discord.
    if not (embed.title or embed.description or embed.fields or embed.image or embed.footer):
        embed.title = video_title[:256]
        embed.url = url_video(video_id)

    return embed


def montar_mensagem(cfg: dict, video_id: str, video_title: str):
    """Retorna (content, embed) conforme o modo salvo: text | embed | both."""
    modo = cfg.get("modo") if cfg.get("modo") in MODOS else "text"

    content = None
    embed = None

    if modo in ("text", "both"):
        content = aplicar_placeholders(cfg.get("mensagem") or DEFAULT_MESSAGE, video_id, video_title)[:2000]
    if modo in ("embed", "both"):
        embed = montar_embed(cfg.get("embed"), video_id, video_title)

    # Modo "both" com texto vazio e sem nada -> garante algo enviável.
    if not content and embed is None:
        content = url_video(video_id)

    return content, embed
