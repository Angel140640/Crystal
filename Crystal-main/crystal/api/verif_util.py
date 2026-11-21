"""Helpers da mensagem do painel de verificação (cópia de bot*/cogs/verificacao.py).

Mantidos em sincronia com a cog: validação do JSON do /criar (embed/container)
e montagem do payload REST (com o botão "Verificar"), usado pela dashboard
para enviar/atualizar o painel sem passar pelo bot.
"""
import json
import os

COR = 0x5865F2
VERIFY_URL = os.getenv("VERIFY_URL", "https://api.crystalbot.xyz/verify")

MENSAGEM_PADRAO = {
    "tipo": "embed",
    "embeds": [{
        "title": "✅ Verificação",
        "description": "Clique no botão abaixo para se verificar e liberar o acesso ao servidor.",
        "color": "#5865F2",
    }],
}

def _cor_int(valor, fallback=COR) -> int:
    h = str(valor or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h, 16) if len(h) == 6 else fallback
    except ValueError:
        return fallback


def normalizar_mensagem(dados):
    """Aceita o JSON do /criar embed (`{"embeds":[...]}`), do /criar container
    (`{"containers":[...]}`) ou um embed solto. Retorna (mensagem, erro)."""
    if isinstance(dados, str):
        try:
            dados = json.loads(dados)
        except json.JSONDecodeError as e:
            return None, f"JSON inválido: {e}"
    if not isinstance(dados, dict):
        return None, "O JSON precisa ser um objeto."

    if isinstance(dados.get("containers"), list) and dados["containers"]:
        containers = []
        for c in dados["containers"][:3]:
            if not isinstance(c, dict):
                continue
            blocos = [b for b in (c.get("blocks") or []) if isinstance(b, dict)][:20]
            containers.append({"accent_color": c.get("accent_color", "#5865F2"), "blocks": blocos})
        if not containers:
            return None, "Nenhum container válido no JSON."
        return {"tipo": "container", "containers": containers}, None

    itens = dados.get("embeds") if isinstance(dados.get("embeds"), list) else None
    if itens is None and any(k in dados for k in ("title", "description", "fields", "image")):
        itens = [dados]
    if not itens:
        return None, "Não achei `embeds` nem `containers` nesse JSON."
    embeds = []
    for e in itens[:3]:
        if not isinstance(e, dict):
            continue
        embeds.append({
            "title": str(e.get("title", ""))[:256],
            "description": str(e.get("description", ""))[:4000],
            "color": e.get("color") or "#5865F2",
            "footer": str(e.get("footer", ""))[:2048],
            "footer_icon": str(e.get("footer_icon", "")),
            "thumbnail": str(e.get("thumbnail", "")),
            "image": str(e.get("image", "")),
            "author_name": str(e.get("author_name", ""))[:256],
            "author_icon": str(e.get("author_icon", "")),
            "fields": [f for f in (e.get("fields") or []) if isinstance(f, dict)][:25],
        })
    if not embeds:
        return None, "Nenhum embed válido no JSON."
    return {"tipo": "embed", "embeds": embeds}, None


def _embed_rest(e: dict) -> dict:
    out = {"color": _cor_int(e.get("color"))}
    if e.get("title"):
        out["title"] = e["title"][:256]
    if e.get("description"):
        out["description"] = e["description"][:4096]
    if e.get("footer"):
        out["footer"] = {"text": e["footer"][:2048], **({"icon_url": e["footer_icon"]} if e.get("footer_icon") else {})}
    if e.get("thumbnail"):
        out["thumbnail"] = {"url": e["thumbnail"]}
    if e.get("image"):
        out["image"] = {"url": e["image"]}
    if e.get("author_name"):
        out["author"] = {"name": e["author_name"][:256], **({"icon_url": e["author_icon"]} if e.get("author_icon") else {})}
    campos = []
    for f in (e.get("fields") or [])[:25]:
        campos.append({"name": (f.get("name") or "\u200b")[:256], "value": (f.get("value") or "\u200b")[:1024], "inline": bool(f.get("inline"))})
    if campos:
        out["fields"] = campos
    if len(out) == 1:
        out["description"] = "Clique no botão abaixo para se verificar."
    return out


def _bloco_rest(b: dict):
    t = b.get("tipo")
    if t == "texto" and b.get("conteudo"):
        return {"type": 10, "content": b["conteudo"][:4000]}
    if t == "imagem" and b.get("url"):
        return {"type": 12, "items": [{"media": {"url": b["url"]}}]}
    if t == "separador":
        return {"type": 14, "divider": bool(b.get("divisor", True)), "spacing": 2 if b.get("espaco") == "grande" else 1}
    return None


def _botao_rest(modo: str, guild_id: int) -> dict:
    if modo == "app":
        return {"type": 2, "style": 5, "label": "Verificar com o Discord", "emoji": {"name": "🔗"},
                "url": f"{VERIFY_URL}?guild={guild_id}"}
    return {"type": 2, "style": 3, "label": "Verificar", "emoji": {"name": "✅"}, "custom_id": f"verif:{guild_id}"}


def montar_payload(msg: dict, modo: str, guild_id: int) -> dict:
    """Corpo REST da mensagem do painel (já com o botão de verificação)."""
    linha = {"type": 1, "components": [_botao_rest(modo, guild_id)]}
    if (msg or {}).get("tipo") == "container":
        comps = []
        for i, c in enumerate(msg["containers"][:3]):
            filhos = [x for x in (_bloco_rest(b) for b in c.get("blocks", [])) if x]
            if not filhos:
                filhos = [{"type": 10, "content": "Clique no botão abaixo para se verificar."}]
            if i == 0:
                filhos.append(linha)
            comps.append({"type": 17, "accent_color": _cor_int(c.get("accent_color")), "components": filhos[:39]})
        return {"flags": 1 << 15, "components": comps}
    embeds = [_embed_rest(e) for e in (msg or MENSAGEM_PADRAO).get("embeds", [])[:3]]
    return {"embeds": embeds, "components": [linha]}
