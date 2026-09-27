"""
Helpers pra notificações de vídeo novo do YouTube (/youtube ...).

Não usa a API oficial do YouTube (exigiria API key + cota) — em vez disso lê
o feed RSS público de cada canal (sempre disponível, sem autenticação):
    https://www.youtube.com/feeds/videos.xml?channel_id=UC...

Pra resolver um link/@handle/nome de usuário pro channel_id (UCxxxxxxxx...),
a gente busca a própria página do canal no youtube.com e extrai o
"channelId" que já vem embutido no HTML.
"""
import re
import xml.etree.ElementTree as ET

YT_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CrystalBot/1.0)"}

DEFAULT_MESSAGE = "📢 **{video-title}** acabou de ser postado no YouTube!\n{video-url}"


def _extrair_channel_id_bruto(texto: str) -> str | None:
    m = re.search(r"(UC[0-9A-Za-z_-]{22})", texto)
    return m.group(1) if m else None


def _montar_url_pagina(entrada: str) -> str:
    entrada = entrada.strip()
    if entrada.startswith("http://") or entrada.startswith("https://"):
        return entrada
    if entrada.startswith("@"):
        return f"https://www.youtube.com/{entrada}"
    if entrada.startswith("youtube.com/") or entrada.startswith("www.youtube.com/"):
        return f"https://{entrada}"
    return f"https://www.youtube.com/@{entrada}"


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


async def resolver_canal(session, entrada: str) -> dict | None:
    """
    Resolve link / @handle / nome de usuário / ID cru pro dicionário:
        {"channel_id", "channel_name", "last_video_id"}
    Retorna None se não conseguir encontrar o canal.
    """
    entrada = (entrada or "").strip()
    if not entrada:
        return None

    channel_id = _extrair_channel_id_bruto(entrada) if "UC" in entrada or len(entrada) == 24 else None

    if not channel_id:
        url_pagina = _montar_url_pagina(entrada)
        try:
            async with session.get(url_pagina, headers=_HEADERS, timeout=10) as resp:
                if resp.status != 200:
                    return None
                html = await resp.text()
        except Exception:
            return None

        m = re.search(r'"channelId":"(UC[0-9A-Za-z_-]{22})"', html)
        if not m:
            return None
        channel_id = m.group(1)

    try:
        async with session.get(
            "https://www.youtube.com/feeds/videos.xml",
            params={"channel_id": channel_id},
            headers=_HEADERS,
            timeout=10,
        ) as resp:
            if resp.status != 200:
                return None
            feed_text = await resp.text()
    except Exception:
        return None

    dados = _parse_feed(feed_text)
    if dados is None:
        return None

    return {
        "channel_id": channel_id,
        "channel_name": dados.get("channel_name") or channel_id,
        "last_video_id": dados.get("last_video_id"),
    }


async def buscar_ultimo_video(session, channel_id: str) -> dict | None:
    """Retorna {"video_id", "title"} do vídeo mais recente do canal, ou None."""
    try:
        async with session.get(
            "https://www.youtube.com/feeds/videos.xml",
            params={"channel_id": channel_id},
            headers=_HEADERS,
            timeout=10,
        ) as resp:
            if resp.status != 200:
                return None
            feed_text = await resp.text()
    except Exception:
        return None

    dados = _parse_feed(feed_text)
    if not dados or not dados.get("last_video_id"):
        return None

    return {
        "video_id": dados["last_video_id"],
        "title": dados.get("last_video_title") or "Novo vídeo",
    }


def aplicar_placeholders(texto: str, video_id: str, video_title: str) -> str:
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    video_thumb = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return (
        (texto or DEFAULT_MESSAGE)
        .replace("{video-title}", video_title)
        .replace("{video-url}", video_url)
        .replace("{video-thumb}", video_thumb)
    )
