"""
Crystal — serviço API
Flask "headless": nao renderiza HTML, so JSON. Fala com o MongoDB e com a API
REST do Discord (usando o token do bot). Não abre conexão de gateway —
por isso não depende do processo `bot` estar rodando para responder.
O processo `bot` publica seu estado (guilds/commands) no Mongo (bot_status),
e essa API lê de lá.
"""
import os
import json
import re
import time
import random
import hashlib
import secrets
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

import requests as http_requests
from flask import Flask, request, jsonify, make_response, redirect
from dotenv import load_dotenv

from db import (
    prefixes, mod_config, welcome_db, leave_db, ticket_config, xp_config,
    economy, bot_status, parcerias_col, ia_mod_config, ia_mod_traps,
    custom_commands, shards, crystal_keys, xp_users, xp_level_roles, logs_parcerias_col,
    starboard_config, server_backups_col, dashboard_jobs, mensagens_auto, config_servidores,
    # NOVO: usados pelo sistema de Premium (pessoal + servidor). `users` e
    # `config_servidores` já existem no Mongo (usados pelo bot em
    # utils/db.py) — se o db.py deste serviço `api` ainda não os exporta,
    # basta adicionar `users = db["users"]` e
    # `config_servidores = db["config_servidores"]` lá, do mesmo jeito
    # que as outras coleções acima.
    users, config_servidores,
    # NOVO: tokens e arquivos .cc da linguagem Crystal Codes (por servidor).
    crystal_codes_tokens, crystal_codes_files, crystal_codes_globals, crystal_codes_console,
    crystal_flow_projects, crystal_flow_vars, crystal_flow_console,
    marketplace_templates, marketplace_installs,
    # NOVO: usados pelo painel admin.crystalbot.xyz (bans, devs, logs e o
    # cache de usuários conhecidos gravado pelo bot em cogs/logs.py).
    banned_users, banned_servers, devs, logs, known_users,
    # NOVO: notificações de vídeo novo do YouTube (dashboard + /youtube no bot).
    youtube_config,
    # NOVO: sistema de verificação.
    verificacao,
)
import hmac
import html as _html
import urllib.parse
from verif_util import normalizar_mensagem, montar_payload, MENSAGEM_PADRAO as VERIF_MSG_PADRAO
from verif_util import _bloco_rest as _verif_bloco_rest, _cor_int as _verif_cor_int

load_dotenv()

app = Flask(__name__)

DISCORD_API = "https://discord.com/api/v10"
BOT_TOKEN = os.getenv("TOKEN")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")
if not INTERNAL_API_KEY:
    raise SystemExit("INTERNAL_API_KEY não definida no .env da api — recusando subir sem autenticação interna.")
TURNSTILE_SECRET = os.getenv("TURNSTILE_SECRET", "")


def _bot_headers():
    """Headers de autenticação com o token do BOT (não confundir com o Bearer do usuário)."""
    return {"Authorization": f"Bot {BOT_TOKEN}"}


def require_internal_key(f):
    """Protege a API contra acesso público direto — só o serviço `site` deve chamá-la."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if INTERNAL_API_KEY:
            if request.headers.get("X-Internal-Key") != INTERNAL_API_KEY:
                return jsonify({"ok": False, "error": "unauthorized"}), 401
        return f(*args, **kwargs)
    return decorated

# ─── BAN (usuário/servidor banido não usa a dashboard) ────────────────────────
# Equivalente ao @not_banned() do bot (utils/ban_decorator.py), só que aqui na
# API — que é quem fala com o Mongo e a única camada que o site não consegue
# burlar. O `site` manda o ID de quem está logado no header X-Viewer-Id.

_BAN_GATED_PREFIXES = (
    "/internal/guilds",
    "/internal/guild/",
    "/internal/daily",
    "/internal/user/",
    "/internal/keys",
)


def _ban_reason(user_id=None, guild_id=None):
    """'banned_user' / 'banned_server' se estiver banido; None caso contrário."""
    try:
        if user_id is not None and banned_users.find_one({"user_id": int(user_id)}):
            return "banned_user"
        if guild_id is not None and banned_servers.find_one({"server_id": int(guild_id)}):
            return "banned_server"
    except (TypeError, ValueError):
        return None
    return None


@app.before_request
def _gate_banidos():
    if not request.path.startswith(_BAN_GATED_PREFIXES):
        return None
    motivo = _ban_reason(
        user_id=request.headers.get("X-Viewer-Id"),
        guild_id=(request.view_args or {}).get("guild_id"),
    )
    if motivo:
        return jsonify({"ok": False, "error": motivo}), 403
    return None


def _get_bot_status():
    status_docs = list(
        bot_status.find({
            "_id": {"$regex": "^status:"}
        })
    )

    guild_ids = set()
    guilds = []
    guilds_seen = set()

    commands = []
    categories = {}

    total_users = 0
    servers = 0

    for doc in status_docs:
        total_users += doc.get("users", 0)
        servers += doc.get("servers", 0)

        guild_ids.update(doc.get("guild_ids", []))

        for guild in doc.get("guilds", []):
            if guild["id"] not in guilds_seen:
                guilds_seen.add(guild["id"])
                guilds.append(guild)

        if not commands:
            commands = doc.get("commands", [])

        if not categories:
            categories = doc.get("categorias_visiveis", {})

    return {
        "ready": any(d.get("ready", False) for d in status_docs),
        "users": total_users,
        "servers": servers,
        "guild_ids": list(guild_ids),
        "guilds": guilds,
        "commands": commands,
        "commands_count": len(commands),
        "categorias_visiveis": categories,
    }

# ─── HOME / STATUS ────────────────────────────────────────────────────────────

@app.route("/internal/home-stats")
@require_internal_key
def home_stats():
    st = _get_bot_status()
    if not st:
        return jsonify({"ready": False}), 200
    return jsonify({
        "ready": st.get("ready", False),
        "users": st.get("users", 0),
        "servers": st.get("servers", 0),
        "commands": st.get("commands_count", 0),
    })


# ─── PERFIS PÚBLICOS (bot + desenvolvedor) ────────────────────────────────────
# Usado pelo site (home → exemplos de comandos) para mostrar nome/avatar reais.
# Resultado fica em cache por 10 min para não bater no Discord a cada visita.
# O desenvolvedor é DEV_ID_PADRAO (ou DEV_ID do .env, se definido); se vazio,
# cai no dono da aplicação (GET /oauth2/applications/@me).

_PERFIS_CACHE = {"ts": 0.0, "data": None}
_PERFIS_TTL = 600
DEV_ID_PADRAO = "1415163300546875492"  # arc4NG3Lane (pode ser sobrescrito por DEV_ID no .env)


def _avatar_url(user: dict, size: int = 128) -> str:
    uid = str(user.get("id", "0"))
    h = user.get("avatar")
    if h:
        ext = "gif" if h.startswith("a_") else "png"
        return f"https://cdn.discordapp.com/avatars/{uid}/{h}.{ext}?size={size}"
    try:
        idx = (int(uid) >> 22) % 6
    except ValueError:
        idx = 0
    return f"https://cdn.discordapp.com/embed/avatars/{idx}.png"


def _perfil(user: dict) -> dict:
    return {
        "id": str(user.get("id", "")),
        "name": user.get("global_name") or user.get("username") or "",
        "username": user.get("username") or "",
        "avatar": _avatar_url(user),
    }


@app.route("/internal/perfis")
@require_internal_key
def perfis_publicos():
    agora = time.time()
    if _PERFIS_CACHE["data"] and agora - _PERFIS_CACHE["ts"] < _PERFIS_TTL:
        return jsonify(_PERFIS_CACHE["data"])

    try:
        r_bot = http_requests.get(f"{DISCORD_API}/users/@me", headers=_bot_headers(), timeout=8)
        if r_bot.status_code != 200:
            return jsonify({"ok": False, "error": "discord_bot"}), 502
        bot_user = r_bot.json()

        dev_id = os.getenv("DEV_ID") or DEV_ID_PADRAO
        dev_user = None
        if not dev_id:
            r_app = http_requests.get(f"{DISCORD_API}/oauth2/applications/@me", headers=_bot_headers(), timeout=8)
            if r_app.status_code == 200:
                info = r_app.json()
                owner = info.get("owner") or {}
                team = info.get("team") or {}
                dev_id = team.get("owner_user_id") or owner.get("id")
                dev_user = owner if owner.get("id") == dev_id else None
        if dev_id and not dev_user:
            r_dev = http_requests.get(f"{DISCORD_API}/users/{dev_id}", headers=_bot_headers(), timeout=8)
            if r_dev.status_code == 200:
                dev_user = r_dev.json()
    except http_requests.RequestException:
        return jsonify({"ok": False, "error": "discord_unreachable"}), 502

    data = {"ok": True, "bot": _perfil(bot_user), "dev": _perfil(dev_user) if dev_user else None}
    _PERFIS_CACHE.update(ts=agora, data=data)
    return jsonify(data)


@app.route("/internal/commands")
@require_internal_key
def commands_list():
    st = _get_bot_status()
    return jsonify({
        "ready": st.get("ready", False),
        "commands": st.get("commands", []),
        "categorias_visiveis": st.get("categorias_visiveis", {}),
    })


# ─── OAUTH2 ───────────────────────────────────────────────────────────────────

@app.route("/internal/oauth/exchange", methods=["POST"])
@require_internal_key
def oauth_exchange():
    data = request.get_json(force=True)
    code = data.get("code")
    redirect_uri = data.get("redirect_uri")
    if not code or not redirect_uri:
        return jsonify({"ok": False, "error": "code/redirect_uri ausentes"}), 400

    r = http_requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        timeout=8,
    )
    if r.status_code != 200:
        return jsonify({"ok": False, "error": "Falha na autenticação com o Discord."}), 400

    token_data = r.json()
    access_token = token_data.get("access_token")
    if not access_token:
        return jsonify({"ok": False, "error": "Token inválido."}), 400

    user_r = http_requests.get(
        f"{DISCORD_API}/users/@me",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=8,
    )
    if user_r.status_code != 200:
        return jsonify({"ok": False, "error": "Falha ao buscar dados do usuário."}), 400

    user_data = user_r.json()
    if _ban_reason(user_id=user_data.get("id")) == "banned_user":
        return jsonify({"ok": False, "error": "banned_user"}), 403
    return jsonify({
        "ok": True,
        "access_token": access_token,
        "user": {
            "id": user_data["id"],
            "username": user_data["username"],
            "discriminator": user_data.get("discriminator", "0"),
            "avatar": user_data.get("avatar"),
        },
    })


@app.route("/internal/guilds")
@require_internal_key
def user_guilds():
    access_token = request.args.get("access_token", "")
    r = http_requests.get(
        f"{DISCORD_API}/users/@me/guilds",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=8,
    )
    if r.status_code != 200:
        return jsonify({"ok": True, "guilds": []})

    st = _get_bot_status()
    bot_guild_ids = set(st.get("guild_ids", []))
    result = []
    for g in r.json():
        perms = int(g.get("permissions", 0))
        if (perms & 0x8) and g["id"] in bot_guild_ids:
            icon = g.get("icon")
            g["icon_url"] = (
                f"https://cdn.discordapp.com/icons/{g['id']}/{icon}.png" if icon else None
            )
            result.append(g)
    return jsonify({"ok": True, "guilds": result})


# ─── PREMIUM (pessoal + servidor) ─────────────────────────────────────────────
# Espelha a lógica de utils/vip_decorator.py do bot, só que em Mongo síncrono
# (pymongo), já que este serviço é Flask, não asyncio.

MAX_SERVIDORES_PREMIUM_POR_USUARIO = 3


def _is_user_premium(user_id: int) -> bool:
    u = users.find_one({"user_id": user_id})
    return bool(u and u.get("premium_until", 0) > int(time.time()))


def _is_guild_premium(guild_id: int) -> bool:
    cfg = config_servidores.find_one({"guild_id": guild_id})
    if cfg and cfg.get("premium_ate", 0) > int(time.time()):
        return True      # concedido direto ao servidor (sem depender de usuário)
    if not cfg or not cfg.get("premium_ativo"):
        return False
    ativado_por = cfg.get("premium_ativado_por")
    if not ativado_por or not _is_user_premium(ativado_por):
        # plano de quem ativou expirou (ou nunca existiu) — desativa
        config_servidores.update_one(
            {"guild_id": guild_id},
            {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
        )
        return False
    return True


def _user_can_manage(guild_id: str, access_token: str) -> bool:
    r = http_requests.get(
        f"{DISCORD_API}/users/@me/guilds",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=8,
    )
    if r.status_code != 200:
        return False
    for g in r.json():
        if g["id"] == str(guild_id) and (int(g.get("permissions", 0)) & 0x8):
            return True
    return False


# ─── GUILD INFO (canais / cargos ao vivo via REST do Discord) ────────────────

@app.route("/internal/guild/<int:guild_id>")
@require_internal_key
def guild_info(guild_id):
    access_token = request.args.get("access_token", "")
    if not _user_can_manage(guild_id, access_token):
        return jsonify({"ok": False, "error": "forbidden"}), 403

    st = _get_bot_status()
    if str(guild_id) not in set(st.get("guild_ids", [])):
        return jsonify({"ok": False, "error": "bot não está neste servidor"}), 404

    g = http_requests.get(f"{DISCORD_API}/guilds/{guild_id}?with_counts=true", headers=_bot_headers(), timeout=8)
    if g.status_code != 200:
        return jsonify({"ok": False, "error": "não foi possível ler o servidor"}), 502
    gdata = g.json()

    ch = http_requests.get(f"{DISCORD_API}/guilds/{guild_id}/channels", headers=_bot_headers(), timeout=8)
    channels = [
        {"id": c["id"], "name": c["name"]}
        for c in sorted(ch.json(), key=lambda c: c.get("position", 0))
        if c.get("type") == 0
    ] if ch.status_code == 200 else []

    rr = http_requests.get(f"{DISCORD_API}/guilds/{guild_id}/roles", headers=_bot_headers(), timeout=8)
    roles = [
        {"id": r["id"], "name": r["name"]}
        for r in sorted(rr.json(), key=lambda r: -r.get("position", 0))
        if r["name"] != "@everyone" and not r.get("managed")
    ] if rr.status_code == 200 else []

    icon = gdata.get("icon")
    guild_payload = {
        "id": str(guild_id),
        "name": gdata.get("name"),
        "icon_url": f"https://cdn.discordapp.com/icons/{guild_id}/{icon}.png" if icon else None,
        "member_count": gdata.get("approximate_member_count", 0),
    }
    return jsonify({"ok": True, "guild": guild_payload, "channels": channels, "roles": roles})


# ─── CONFIG DA GUILD ──────────────────────────────────────────────────────────

_DEF_EMBED = {"title": "", "description": "", "color": "#5865F2", "footer": "", "thumbnail": "", "image": ""}
_DEF_LEAVE_EMBED = {"title": "", "description": "", "color": "#f87171", "footer": "", "thumbnail": "", "image": ""}
_DEF_XP_EMBED = {"title": "", "description": "", "color": "#f59e0b", "footer": "", "thumbnail": "", "image": ""}

# Limite de painéis de ticket por servidor — espelha ticket.py (utils/cogs).
MAX_PAINEIS_FREE = 3
MAX_PAINEIS_PREMIUM = 7


def _emoji_payload(emoji_str):
    """Converte um emoji (unicode ou <:nome:id>) no formato aceito pela API REST do Discord."""
    if not emoji_str:
        return None
    m = re.match(r"^<a?:(\w+):(\d+)>$", emoji_str.strip())
    if m:
        return {"name": m.group(1), "id": m.group(2)}
    return {"name": emoji_str}


def _ticket_panel_embed_payload(panel: dict) -> dict:
    """Monta o JSON de embed (formato REST) a partir de um `panel` doc (mesmo formato usado por PanelState)."""
    color_str = (panel.get("color") or "#5865F2").lstrip("#")
    try:
        color = int(color_str, 16)
    except ValueError:
        color = 0x5865F2
    embed = {
        "title": panel.get("title") or "",
        "description": panel.get("description") or "",
        "color": color,
    }
    if panel.get("footer"):
        embed["footer"] = {"text": panel["footer"]}
    if panel.get("thumbnail"):
        embed["thumbnail"] = {"url": panel["thumbnail"]}
    if panel.get("image"):
        embed["image"] = {"url": panel["image"]}
    return embed


def _ticket_panel_components_payload(panel: dict, guild_id: int, panel_id: str) -> list:
    """Monta os `components` (action rows) — os custom_id seguem exatamente o esquema
    usado em `_build_panel_view` / `_TicketPanelSelect` (ticket.py), para que o bot
    (que já tem uma persistent view registrada com esses custom_id) continue
    respondendo aos cliques mesmo que a mensagem tenha sido editada por aqui."""
    panel_type = panel.get("panel_type", "buttons")
    if panel_type == "select":
        opts = (panel.get("select_options") or [])[:25]
        if not opts:
            return []
        options = []
        for o in opts:
            label = (o.get("label") or "")[:100]
            opt = {"label": label, "value": label}
            if o.get("description"):
                opt["description"] = o["description"][:100]
            emo = _emoji_payload(o.get("emoji") or "🎫")
            if emo:
                opt["emoji"] = emo
            options.append(opt)
        return [{
            "type": 1,
            "components": [{
                "type": 3,
                "custom_id": f"ticket_select_{guild_id}_{panel_id}",
                "placeholder": "Selecione o tipo de suporte...",
                "options": options,
            }],
        }]
    else:
        btns = (panel.get("buttons") or [])[:25]
        rows = []
        for i in range(0, len(btns), 5):
            comps = []
            for b in btns[i:i + 5]:
                label = (b.get("label") or "")[:80]
                comp = {
                    "type": 2,
                    "style": 1,
                    "label": label,
                    "custom_id": f"ticket_btn_{guild_id}_{panel_id}_{label[:20]}",
                }
                emo = _emoji_payload(b.get("emoji"))
                if emo:
                    comp["emoji"] = emo
                comps.append(comp)
            rows.append({"type": 1, "components": comps})
        return rows


_MODAL_TIPOS = ("short", "paragraph", "select", "file")


def _sanitizar_perguntas_modal(brutas, com_intro: bool = False) -> list:
    """Perguntas do modal de ticket (Components V2): valida tipos e limites do Discord.
    Máx. 5 componentes no modal (a introdução em texto conta como 1)."""
    limite = 5 - (1 if com_intro else 0)
    out = []
    for q in (brutas if isinstance(brutas, list) else []):
        if not isinstance(q, dict) or q.get("type") not in _MODAL_TIPOS:
            continue
        rot = str(q.get("label") or "").strip()[:45]
        if not rot:
            continue
        item = {
            "id": (str(q.get("id") or "")[:40] or secrets.token_hex(3)),
            "type": q["type"], "label": rot,
            "description": str(q.get("description") or "").strip()[:100],
            "required": bool(q.get("required", True)),
            "placeholder": str(q.get("placeholder") or "").strip()[:100],
        }
        if q["type"] in ("short", "paragraph"):
            try:
                mx = int(q.get("max_length") or (100 if q["type"] == "short" else 1000))
            except (TypeError, ValueError):
                mx = 100 if q["type"] == "short" else 1000
            item["max_length"] = max(1, min(mx, 400 if q["type"] == "short" else 4000))
        elif q["type"] == "select":
            ops = []
            for o in (q.get("options") or [])[:25]:
                lab = str((o.get("label") if isinstance(o, dict) else o) or "").strip()[:100]
                if lab:
                    ops.append({"label": lab, "value": lab})
            if not ops:
                continue
            item["options"] = ops
        else:
            try:
                mx = int(q.get("max_files") or 1)
            except (TypeError, ValueError):
                mx = 1
            item["max_files"] = max(1, min(mx, 5))
        out.append(item)
        if len(out) >= limite:
            break
    return out


def _sanitizar_item_painel(it) -> dict:
    """Botão/opção do painel + o formulário (modal) PRÓPRIO desse item."""
    if not isinstance(it, dict):
        return {}
    out = {k: v for k, v in it.items() if not str(k).startswith("modal_")}
    intro = str(it.get("modal_intro") or "").strip()[:1500]
    perguntas = _sanitizar_perguntas_modal(it.get("modal_questions"), com_intro=bool(intro))
    if perguntas:
        out["modal_questions"] = perguntas
        out["modal_title"] = str(it.get("modal_title") or "").strip()[:45]
        if intro:
            out["modal_intro"] = intro
    return out


class _PainelErro(ValueError):
    pass


def _ticket_panel_doc_from_payload(data: dict) -> dict:
    panel_embed = data.get("panel_embed") or {}
    panel_type = data.get("panel_type", "buttons")
    modo = "embed"
    mensagem = None
    bruto = data.get("panel_json")
    if data.get("use_json") and bruto:
        msg, erro = normalizar_mensagem(bruto)
        if erro:
            raise _PainelErro(erro)
        if msg["tipo"] == "container":
            modo, mensagem = "container", msg
        else:  # embed vindo do JSON: usa a 1ª no editor normal
            e = msg["embeds"][0]
            panel_embed = {"title": e.get("title"), "description": e.get("description"), "color": e.get("color"),
                           "footer": e.get("footer"), "thumbnail": e.get("thumbnail"), "image": e.get("image")}
    doc = {
        "title": panel_embed.get("title", "🎫 Suporte"),
        "description": panel_embed.get("description", "Clique abaixo para abrir um ticket."),
        "color": panel_embed.get("color", "#5865F2"),
        "footer": panel_embed.get("footer", "Crystal Tickets"),
        "thumbnail": panel_embed.get("thumbnail", ""),
        "image": panel_embed.get("image", ""),
        "panel_type": panel_type,
        "buttons": [_sanitizar_item_painel(b) for b in (data.get("buttons") or [])[:25]],
        "select_options": [_sanitizar_item_painel(o) for o in (data.get("select_options") or [])[:25]],
    }
    doc["modo"] = modo
    if mensagem:
        doc["mensagem"] = mensagem
    return doc


def _ticket_panel_payload(panel: dict, guild_id: int, panel_id: str) -> dict:
    """Corpo REST do painel: embed (padrão) ou container (Components V2)."""
    rows = _ticket_panel_components_payload(panel, guild_id, panel_id)
    msg = panel.get("mensagem")
    if panel.get("modo") != "container" or not msg:
        return {"embeds": [_ticket_panel_embed_payload(panel)], "components": rows}
    # limite do Discord: 40 componentes no total (contando os aninhados)
    custo_rows = sum(1 + len(r["components"]) for r in rows)
    containers = msg["containers"][:3]
    orcamento = 40 - custo_rows - len(containers)
    comps = []
    for i, c in enumerate(containers):
        filhos = [x for x in (_verif_bloco_rest(b) for b in c.get("blocks", [])) if x]
        if not filhos:
            filhos = [{"type": 10, "content": "Clique abaixo para abrir um ticket."}]
        filhos = filhos[:max(1, orcamento)]
        orcamento -= len(filhos)
        if i == 0:
            filhos = filhos + rows
        comps.append({"type": 17, "accent_color": _verif_cor_int(c.get("accent_color")), "components": filhos})
    return {"flags": 1 << 15, "components": comps}


# ─── YOUTUBE — resolução de canal via feed RSS público (sem API key) ─────────

_YT_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}
_YT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cookie": "CONSENT=YES+1; SOCS=CAI",
}
_YT_ID = r"UC[0-9A-Za-z_-]{22}"
_YT_PADROES_HTML = [
    r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']https?://www\.youtube\.com/channel/(' + _YT_ID + r')["\']',
    r'"channelId":"(' + _YT_ID + r')"',
    r'"channelId"\s*:\s*"(' + _YT_ID + r')"',
    r'"externalId":"(' + _YT_ID + r')"',
    r'"browseId":"(' + _YT_ID + r')"',
    r'<meta[^>]+itemprop=["\']channelId["\'][^>]+content=["\'](' + _YT_ID + r')["\']',
]
DEFAULT_YT_MESSAGE = "📢 **{video-title}** acabou de ser postado no YouTube!\n{video-url}"
_DEF_YT_EMBED = {
    "title": "{video-title}", "description": "📢 Novo vídeo no canal!", "color": "#FF0000",
    "footer": "", "thumbnail": "", "image": "{video-thumb}", "fields": [],
}


def _yt_montar_url_pagina(entrada: str) -> str:
    from urllib.parse import urlsplit, urlunsplit
    entrada = entrada.strip()
    if entrada.startswith("http://") or entrada.startswith("https://"):
        p = urlsplit(entrada)  # remove ?si=... e fragmentos
        return urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    if entrada.startswith("@"):
        return f"https://www.youtube.com/{entrada}"
    if entrada.startswith("youtube.com/") or entrada.startswith("www.youtube.com/"):
        return _yt_montar_url_pagina(f"https://{entrada}")
    return f"https://www.youtube.com/@{entrada}"


_YT_HEADERS_SIMPLES = {"User-Agent": "Mozilla/5.0 (compatible; CrystalBot/1.0)"}


def _yt_get(url, headers, params=None):
    """GET com falha explícita. Retorna (texto | None, motivo | None)."""
    try:
        resp = http_requests.get(url, headers=headers, params=params, timeout=10)
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    if resp.status_code != 200:
        return None, f"HTTP {resp.status_code}"
    return resp.text, None


def _yt_feed(channel_id: str):
    """Lê o feed do canal com fallbacks. Retorna (dados | None, motivo | None)."""
    tentativas = [
        ({"channel_id": channel_id}, _YT_HEADERS_SIMPLES),
        ({"channel_id": channel_id}, _YT_HEADERS),
        ({"playlist_id": "UU" + channel_id[2:]}, _YT_HEADERS_SIMPLES),
    ]
    motivos = []
    for params, headers in tentativas:
        texto, motivo = _yt_get("https://www.youtube.com/feeds/videos.xml", headers, params)
        if texto is None:
            motivos.append(motivo)
            continue
        try:
            root = ET.fromstring(texto)
        except ET.ParseError:
            motivos.append("feed inválido")
            continue

        title_el = root.find("atom:title", _YT_NS)
        nome = title_el.text if title_el is not None and title_el.text else channel_id
        if "playlist_id" in params:
            nome = re.sub(r"^(Uploads from|Envios de)\s+", "", nome)

        last_video_id = None
        entries = root.findall("atom:entry", _YT_NS)
        if entries:
            vid_el = entries[0].find("yt:videoId", _YT_NS)
            last_video_id = vid_el.text if vid_el is not None else None
        return {"channel_name": nome, "last_video_id": last_video_id}, None

    return None, "não consegui ler o feed do canal (" + " / ".join(dict.fromkeys(motivos)) + ")"


def _resolve_youtube_channel(raw: str):
    """
    Resolve link (com/sem ?si=) / @handle / ID.
    Retorna ({"channel_id","channel_name","last_video_id"} | None, motivo | None).
    """
    raw = (raw or "").strip()
    if not raw:
        return None, "nada informado"

    channel_id = None
    if re.fullmatch(_YT_ID, raw):
        channel_id = raw
    else:
        m = re.search(r"/channel/(" + _YT_ID + ")", raw)
        if m:
            channel_id = m.group(1)

    if not channel_id:
        url = _yt_montar_url_pagina(raw)
        motivos = []
        for headers in (_YT_HEADERS, _YT_HEADERS_SIMPLES):
            html, motivo = _yt_get(url, headers)
            if html is None:
                motivos.append(motivo)
                continue
            for padrao in _YT_PADROES_HTML:
                m2 = re.search(padrao, html)
                if m2:
                    channel_id = m2.group(1)
                    break
            if channel_id:
                break
            motivos.append("ID do canal não encontrado na página")
        if not channel_id:
            return None, f"não achei o canal em {url} (" + " / ".join(dict.fromkeys(motivos)) + ")"

    dados, motivo = _yt_feed(channel_id)
    if dados is None:
        return None, motivo
    return {
        "channel_id": channel_id,
        "channel_name": dados["channel_name"],
        "last_video_id": dados["last_video_id"],
    }, None


# ─── VERIFICAÇÃO (dashboard + OAuth /verify) ──────────────────────────────────
# Mesma doc `verificacao` usada pela cog do bot (bot*/cogs/verificacao.py).

VERIFY_REDIRECT_URI = os.getenv("VERIFY_REDIRECT_URI", "https://api.crystalbot.xyz/verify/callback")


def _verif_cfg_dashboard(guild_id: int) -> dict:
    v = verificacao.find_one({"guild_id": guild_id}) or {}
    msg = v.get("mensagem") or VERIF_MSG_PADRAO
    tipo = msg.get("tipo", "embed")
    e = (msg.get("embeds") or [{}])[0] if tipo == "embed" else {}
    painel = v.get("painel") or {}
    return {
        "verif_ativo": bool(v.get("ativo")),
        "verif_modo": v.get("modo", "botao"),
        "verif_canal": str(v["canal_id"]) if v.get("canal_id") else "",
        "verif_cargo": str(v["cargo_id"]) if v.get("cargo_id") else "",
        "verif_cargo_remover": str(v["cargo_remover_id"]) if v.get("cargo_remover_id") else "",
        "verif_tipo": tipo,
        "verif_embed": {
            "title": e.get("title", ""), "description": e.get("description", ""),
            "color": e.get("color") or "#5865F2", "footer": e.get("footer", ""), "image": e.get("image", ""),
        },
        "verif_json": json.dumps({"containers": msg["containers"]} if tipo == "container" else {"embeds": msg.get("embeds", [])}, ensure_ascii=False, indent=2),
        "verif_painel": bool(painel.get("message_id")),
        "verif_total": int(v.get("total_verificados") or 0),
    }


@app.route("/internal/guild/<int:guild_id>/config")
@require_internal_key
def guild_config(guild_id):
    pref = prefixes.find_one({"guild_id": guild_id}) or {}
    mod = mod_config.find_one({"guild_id": guild_id}) or {}
    welc = welcome_db.find_one({"guild_id": guild_id}) or {}
    leave = leave_db.find_one({"guild_id": guild_id}) or {}
    tick = ticket_config.find_one({"guild_id": guild_id}) or {}
    xp = xp_config.find_one({"guild_id": guild_id}) or {}
    parceria = parcerias_col.find_one({"guild_id": guild_id}) or {}
    parc_logs = logs_parcerias_col.find_one({"guild_id": guild_id}) or {}
    srv_cfg = config_servidores.find_one({"guild_id": guild_id}) or {}
    star = starboard_config.find_one({"_id": guild_id}) or {}
    niveis = sorted(xp_level_roles.find({"guild_id": guild_id}), key=lambda d: d.get("level", 0))
    yt = youtube_config.find_one({"guild_id": guild_id}) or {}
    iamod = ia_mod_config.find_one({"guild_id": guild_id}) or {}
    traps = list(ia_mod_traps.find({"guild_id": guild_id}))
    ccmds = list(custom_commands.find({"guild_id": guild_id}))

    staff_role_ids = [str(i) for i in (tick.get("staff_roles") or [])]

    # O painel de tickets (embed + itens) mora em `ticket_config.panel`, o
    # mesmo lugar que o construtor `/ticket painel` do Discord usa — assim os
    # dois ficam sincronizados e sobrevivem a um restart do bot.
    panel = tick.get("panel") or {}
    _def_panel_embed = {
        "title": panel.get("title", "🎫 Suporte"),
        "description": panel.get("description", "Clique abaixo para abrir um ticket."),
        "color": panel.get("color", "#5865F2"),
        "footer": panel.get("footer", "Crystal Tickets"),
        "thumbnail": panel.get("thumbnail", ""),
        "image": panel.get("image", ""),
    }

    # Lista de painéis já enviados neste servidor (multi-painel — mesma fonte
    # de dados usada por `/ticket painel` no Discord: `ticket_config.paineis`).
    paineis_raw = list(tick.get("paineis", []))
    if not paineis_raw and tick.get("panel"):
        paineis_raw = [{
            "id": "legacy",
            "channel_id": tick.get("panel_channel_id"),
            "message_id": tick.get("panel_message_id"),
            "panel": tick.get("panel"),
            "criado_em": None,
        }]
    ticket_paineis = []
    for p in paineis_raw:
        pdata = p.get("panel") or {}
        ticket_paineis.append({
            "id": p.get("id"),
            "channel_id": str(p.get("channel_id") or ""),
            "message_id": str(p.get("message_id") or ""),
            "criado_em": p.get("criado_em"),
            "title": pdata.get("title", "🎫 Suporte"),
            "description": pdata.get("description", "Clique abaixo para abrir um ticket."),
            "color": pdata.get("color", "#5865F2"),
            "footer": pdata.get("footer", "Crystal Tickets"),
            "thumbnail": pdata.get("thumbnail", ""),
            "image": pdata.get("image", ""),
            "panel_type": pdata.get("panel_type", "buttons"),
            "buttons": pdata.get("buttons", []),
            "select_options": pdata.get("select_options", []),
            "modo": pdata.get("modo", "embed"),
            "mensagem_json": (json.dumps(pdata["mensagem"], ensure_ascii=False, indent=2)
                              if pdata.get("modo") == "container" and pdata.get("mensagem") else ""),
        })
    ticket_paineis_limite = MAX_PAINEIS_PREMIUM if _is_guild_premium(guild_id) else MAX_PAINEIS_FREE

    punicoes = iamod.get("punicoes", {})
    criacao_conta = iamod.get("criacao_conta", {})

    cfg = {
        "server_premium_ativo": _is_guild_premium(guild_id),
        "prefix": pref.get("prefix", "*"),
        "log_channel": str(mod.get("log_channel") or ""),
        "logs_tipos": [{"key": k, "nome": v[0], "descricao": v[1]} for k, v in LOG_TIPOS.items()],
        "logs_ativos": list(mod.get("logs_ativos", [])),
        "autorole_id": str(srv_cfg.get("auto_role_id") or ""),
        "eventos_ativo": srv_cfg.get("eventos_ativo", True) is not False,
        "starboard_channel": str(star.get("channel_id") or ""),
        "starboard_emoji": star.get("emoji", "⭐"),
        "starboard_enabled": bool(star.get("enabled", False)),
        "starboard_min": int(star.get("min") or 5),
        "welcome_enabled": welc.get("enabled", False),
        "welcome_channel": str(welc.get("channel_id") or ""),
        "welcome_mode": welc.get("mode", "text"),
        "welcome_message": welc.get("message", "Bem-vindo ao **{guild}**, {user}! 🎉"),
        "welcome_embed": welc.get("embed") or _DEF_EMBED,
        "welcome_dm": welc.get("dm_enabled", False),
        "welcome_dm_mode": welc.get("dm_mode", "text"),
        "welcome_dm_msg": welc.get("dm_message", ""),
        "welcome_dm_embed": welc.get("dm_embed") or _DEF_EMBED,
        "leave_enabled": leave.get("enabled", False),
        "leave_channel": str(leave.get("channel_id") or ""),
        "leave_mode": leave.get("mode", "text"),
        "leave_message": leave.get("message", "**{user.name}** saiu do servidor."),
        "leave_embed": leave.get("embed") or _DEF_LEAVE_EMBED,
        "ticket_log": str(tick.get("log_channel") or ""),
        "ticket_category": tick.get("category_name", "Tickets"),
        "ticket_staff_roles": staff_role_ids,
        "ticket_panel_type": panel.get("panel_type") or tick.get("panel_type", "buttons"),
        "ticket_select_options": panel.get("select_options") or tick.get("select_options") or [],
        "ticket_buttons": panel.get("buttons") or [],
        "ticket_panel_embed": _def_panel_embed,
        "ticket_paineis": ticket_paineis,
        "ticket_paineis_limite": ticket_paineis_limite,
        "xp_channel": str(xp.get("levelup_channel_id") or ""),
        "xp_mode": xp.get("mode", "text"),
        "xp_message": xp.get("levelup_message", "🎉 {user} subiu para o **Nível {level}**!"),
        "xp_embed": xp.get("embed") or _DEF_XP_EMBED,
        "xp_levelup_enabled": xp.get("levelup_enabled", True),
        "xp_system_enabled": xp.get("system_enabled", True),
        "xp_level_roles": [{"level": int(d.get("level", 0)), "role_id": str(d.get("role_id") or "")} for d in niveis],
        # ── Parcerias ──
        "parceria_channel": str(parceria.get("canal_id") or ""),
        "parceria_status": parceria.get("status", False),
        "parceria_logs_channel": str(parc_logs.get("canal_logs_id") or ""),
        "parceria_titulo": parceria.get("titulo", ""),
        "parceria_descricao": parceria.get("descricao", "{texto}"),
        "parceria_footer": parceria.get("footer", ""),
        "parceria_cor": parceria.get("cor", "#00ff00"),
        "parceria_thumbnail": parceria.get("thumbnail", ""),
        "parceria_banner": parceria.get("banner", ""),
        "parceria_invite": parceria.get("invite", ""),
        # ── YouTube ──
        "youtube_enabled": yt.get("ativo", False),
        "youtube_channel": str(yt.get("canal_id") or ""),
        "youtube_yt_input": yt.get("yt_channel_raw", ""),
        "youtube_yt_name": yt.get("yt_channel_name", ""),
        "youtube_mode": yt.get("modo", "text"),
        "youtube_message": yt.get("mensagem", DEFAULT_YT_MESSAGE),
        "youtube_embed": yt.get("embed") or _DEF_YT_EMBED,
        "youtube_configured": bool(yt.get("yt_channel_id")),
        # ── IA Moderação ──
        "iamod_ativo": iamod.get("ativo", False),
        "antilink": bool(iamod.get("bloqueador_links", False)),
        "protecoes": _protecoes_cfg(iamod),
        "guild_premium": _is_guild_premium(guild_id),
        "iamod_prompt": iamod.get("prompt_personalizado", ""),
        "iamod_mute_duracao": iamod.get("mute_duracao", 60),
        "iamod_warn1": punicoes.get("warn_1", "mute"),
        "iamod_limite": punicoes.get("limite", 3),
        "iamod_punicao_limite": punicoes.get("punicao_limite", "ban"),
        "iamod_cc_ativo": criacao_conta.get("ativo", False),
        "iamod_cc_dias": criacao_conta.get("dias", 7),
        "iamod_cc_punicao": criacao_conta.get("punicao", "kick"),
        "iamod_traps": [
            {
                "channel_id": str(t.get("channel_id")),
                "punicao": t.get("punicao", "ban"),
                "mute_minutos": t.get("mute_minutos", 1440),
                "motivo": t.get("motivo", ""),
                "prompt_extra": t.get("prompt_extra", ""),
            }
            for t in traps
        ],
        # ── Verificação ──
        **_verif_cfg_dashboard(guild_id),
        # ── Comandos personalizados ──
        "custom_commands": [
            {
                "name": c.get("name"),
                "type": c.get("type", "text"),
                "text": c.get("text", ""),
                "embed": c.get("embed") or _DEF_EMBED,
                "buttons": c.get("buttons") or [],
            }
            for c in ccmds
        ],
    }
    return jsonify({"ok": True, "cfg": cfg})


@app.route("/internal/guild/<int:guild_id>/config/save", methods=["POST"])
@require_internal_key
def guild_config_save(guild_id):
    data = request.get_json(force=True)
    section = data.get("section")

    try:
        if section == "geral":
            prefix = (data.get("prefix") or "*")[:5]
            prefixes.update_one({"guild_id": guild_id}, {"$set": {"prefix": prefix}}, upsert=True)

        elif section == "logs":
            ch = int(data["channel"]) if data.get("channel") else None
            upd = {"log_channel": ch}
            if isinstance(data.get("tipos"), list):
                upd["logs_ativos"] = [t for t in data["tipos"] if t in LOG_TIPOS]
            mod_config.update_one({"guild_id": guild_id}, {"$set": upd}, upsert=True)

        elif section == "autorole":
            rid = int(data["role_id"]) if data.get("role_id") else None
            config_servidores.update_one({"guild_id": guild_id}, {"$set": {"auto_role_id": rid}}, upsert=True)

        elif section == "starboard":
            ch = int(data["channel"]) if data.get("channel") else None
            minimo = max(1, min(int(data.get("min") or 5), 100))
            upd = {"emoji": _parse_emoji_starboard(data.get("emoji")), "enabled": bool(data.get("enabled")) and bool(ch), "min": minimo}
            if ch:
                upd["channel_id"] = ch
            starboard_config.update_one({"_id": guild_id}, {"$set": upd}, upsert=True)

        elif section == "servidor":
            config_servidores.update_one(
                {"guild_id": guild_id}, {"$set": {"eventos_ativo": bool(data.get("eventos_ativo", True))}}, upsert=True)

        elif section == "welcome":
            ch = int(data["channel"]) if data.get("channel") else None
            raw_embed = data.get("embed") or {}
            raw_dm_embed = data.get("dm_embed") or {}
            welcome_db.update_one(
                {"guild_id": guild_id},
                {"$set": {
                    "enabled": bool(data.get("enabled")),
                    "channel_id": ch,
                    "mode": data.get("mode", "text"),
                    "message": data.get("message", ""),
                    "embed": raw_embed,
                    "dm_enabled": bool(data.get("dm_enabled")),
                    "dm_mode": data.get("dm_mode", "text"),
                    "dm_message": data.get("dm_message", ""),
                    "dm_embed": raw_dm_embed,
                }},
                upsert=True,
            )

        elif section == "leave":
            ch = int(data["channel"]) if data.get("channel") else None
            raw_embed = data.get("embed") or {}
            leave_db.update_one(
                {"guild_id": guild_id},
                {"$set": {
                    "enabled": bool(data.get("enabled")),
                    "channel_id": ch,
                    "mode": data.get("mode", "text"),
                    "message": data.get("message", ""),
                    "embed": raw_embed,
                }},
                upsert=True,
            )

        elif section == "tickets":
            # Configurações básicas do sistema de tickets. Os painéis (embed +
            # itens) NÃO são salvos por aqui — cada painel tem seu próprio
            # endpoint (/internal/guild/<id>/tickets/paineis[/<id>]), já que
            # um servidor pode ter vários painéis em canais diferentes.
            log_ch = int(data["log_channel"]) if data.get("log_channel") else None
            staff = [int(r) for r in (data.get("staff_roles") or [])]
            ticket_config.update_one(
                {"guild_id": guild_id},
                {"$set": {
                    "log_channel": log_ch,
                    "category_name": data.get("category_name", "Tickets"),
                    "staff_roles": staff,
                }},
                upsert=True,
            )

        elif section == "xp":
            ch = int(data["channel"]) if data.get("channel") else None
            raw_embed = data.get("embed") or {}
            xp_config.update_one(
                {"guild_id": guild_id},
                {"$set": {
                    "levelup_channel_id": ch,
                    "mode": data.get("mode", "text"),
                    "levelup_message": data.get("message", ""),
                    "embed": raw_embed,
                    "levelup_enabled": bool(data.get("levelup_enabled", True)),
                    "system_enabled": bool(data.get("system_enabled", True)),
                }},
                upsert=True,
            )
            if isinstance(data.get("level_roles"), list):
                novos = {}
                for item in data["level_roles"][:100]:
                    try:
                        lvl, rid = int(item.get("level")), int(item.get("role_id"))
                    except (TypeError, ValueError, AttributeError):
                        continue
                    if lvl >= 1 and rid:
                        novos[lvl] = rid
                xp_level_roles.delete_many({"guild_id": guild_id})
                for lvl, rid in novos.items():
                    xp_level_roles.insert_one({"guild_id": guild_id, "level": lvl, "role_id": rid})

        elif section == "parcerias":
            ch = int(data["channel"]) if data.get("channel") else None
            cor = data.get("cor") or "#00ff00"
            if cor and not cor.startswith("#"):
                cor = f"#{cor}"
            parcerias_col.update_one(
                {"guild_id": guild_id},
                {"$set": {
                    "canal_id": ch,
                    "status": bool(data.get("status")),
                    "titulo": data.get("titulo", ""),
                    "descricao": data.get("descricao") or "{texto}",
                    "footer": data.get("footer", ""),
                    "cor": cor,
                    "thumbnail": data.get("thumbnail", ""),
                    "banner": data.get("banner", ""),
                    "invite": data.get("invite", ""),
                }},
                upsert=True,
            )
            if "logs_channel" in data:
                logs_ch = int(data["logs_channel"]) if data.get("logs_channel") else None
                logs_parcerias_col.update_one(
                    {"guild_id": guild_id}, {"$set": {"canal_logs_id": logs_ch}}, upsert=True)

        elif section == "verificacao":
            modo = data.get("modo") if data.get("modo") in ("botao", "palavra", "app") else "botao"
            ch = int(data["channel"]) if data.get("channel") else None
            cargo = int(data["role"]) if data.get("role") else None
            cargo_rem = int(data["remove_role"]) if data.get("remove_role") else None
            ativo = bool(data.get("enabled"))
            if ativo and not cargo:
                return jsonify({"ok": False, "error": "Escolha o cargo dado ao se verificar antes de ativar."}), 400
            if cargo and cargo == cargo_rem:
                return jsonify({"ok": False, "error": "O cargo dado e o cargo removido não podem ser o mesmo."}), 400
            texto_json = (data.get("json") or "").strip()
            if data.get("use_json") and texto_json:
                msg, erro = normalizar_mensagem(texto_json)
                if erro:
                    return jsonify({"ok": False, "error": erro}), 400
            else:
                emb = data.get("embed") or {}
                msg, _ = normalizar_mensagem({"embeds": [{
                    "title": str(emb.get("title", ""))[:256], "description": str(emb.get("description", ""))[:4000],
                    "color": emb.get("color") or "#5865F2", "footer": str(emb.get("footer", ""))[:2048],
                    "image": str(emb.get("image", ""))[:500],
                }]})
            doc = {"ativo": ativo, "modo": modo, "canal_id": ch, "cargo_id": cargo, "mensagem": msg}
            unset = {} if cargo_rem else {"cargo_remover_id": ""}
            if cargo_rem:
                doc["cargo_remover_id"] = cargo_rem
            upd = {"$set": doc}
            if unset:
                upd["$unset"] = unset
            verificacao.update_one({"guild_id": guild_id}, upd, upsert=True)

        elif section == "youtube":
            ch = int(data["channel"]) if data.get("channel") else None
            raw_input = (data.get("yt_channel_raw") or "").strip()
            enabled = bool(data.get("enabled"))
            message = data.get("message") or DEFAULT_YT_MESSAGE
            mode = data.get("mode") if data.get("mode") in ("text", "embed", "both") else "text"
            raw_embed = data.get("embed") or {}
            embed_doc = {
                "title": str(raw_embed.get("title", ""))[:256],
                "description": str(raw_embed.get("description", ""))[:4000],
                "color": raw_embed.get("color") or "#FF0000",
                "footer": str(raw_embed.get("footer", ""))[:2048],
                "thumbnail": "video_thumb" if raw_embed.get("thumbnail") == "video_thumb" else "",
                "image": str(raw_embed.get("image", ""))[:300],
                "fields": [
                    {"name": str(f.get("name", ""))[:256], "value": str(f.get("value", ""))[:1024], "inline": bool(f.get("inline"))}
                    for f in (raw_embed.get("fields") or [])[:25] if isinstance(f, dict)
                ],
            }

            existing = youtube_config.find_one({"guild_id": guild_id}) or {}

            if enabled and not ch:
                return jsonify({"ok": False, "error": "Selecione um canal para enviar as notificações."}), 400
            if enabled and not raw_input and not existing.get("yt_channel_id"):
                return jsonify({"ok": False, "error": "Informe o canal do YouTube."}), 400

            doc = {
                "canal_id": ch,
                "modo": mode,
                "mensagem": message,
                "embed": embed_doc,
                "ativo": enabled,
            }

            if raw_input and raw_input != existing.get("yt_channel_raw"):
                resolved, motivo = _resolve_youtube_channel(raw_input)
                if not resolved:
                    return jsonify({"ok": False, "error": f"Não consegui usar esse canal do YouTube: {motivo}"}), 400
                doc["yt_channel_raw"] = raw_input
                doc["yt_channel_id"] = resolved["channel_id"]
                doc["yt_channel_name"] = resolved["channel_name"]
                doc["last_video_id"] = resolved["last_video_id"]
            elif raw_input:
                doc["yt_channel_raw"] = raw_input

            youtube_config.update_one(
                {"guild_id": guild_id},
                {"$set": doc, "$setOnInsert": {"guild_id": guild_id}},
                upsert=True,
            )

        elif section == "iamod":
            iamod_doc = {
                "ativo": bool(data.get("ativo")),
                "prompt_personalizado": data.get("prompt", ""),
                "mute_duracao": int(data.get("mute_duracao") or 60),
                "punicoes": {
                    "warn_1": data.get("warn1", "mute"),
                    "limite": int(data.get("limite") or 3),
                    "punicao_limite": data.get("punicao_limite", "ban"),
                },
                "criacao_conta": {
                    "ativo": bool(data.get("cc_ativo")),
                    "dias": int(data.get("cc_dias") or 7),
                    "punicao": data.get("cc_punicao", "kick"),
                },
            }
            ia_mod_config.update_one({"guild_id": guild_id}, {"$set": iamod_doc}, upsert=True)

        elif section == "antilink":
            ia_mod_config.update_one({"guild_id": guild_id}, {"$set": {"bloqueador_links": bool(data.get("ativo"))}}, upsert=True)

        elif section in ("protecao_antinuke", "protecao_antispam", "protecao_antiraid"):
            modulo = section.split("_", 1)[1]
            novo, erro = _protecao_validar(modulo, data, _is_guild_premium(guild_id))
            if erro:
                return jsonify({"ok": False, "error": erro}), 400
            if novo:
                ia_mod_config.update_one(
                    {"guild_id": guild_id},
                    {"$set": {f"{modulo}.{k}": v for k, v in novo.items()}}, upsert=True)
                if modulo == "antiraid" and novo.get("ativo") is False:
                    ia_mod_config.update_one({"guild_id": guild_id}, {"$set": {"antiraid.lockdown_ate": 0}})

        elif section == "iamod_traps":
            traps = data.get("traps") or []
            ia_mod_traps.delete_many({"guild_id": guild_id})
            for t in traps:
                ch_id = t.get("channel_id")
                if not ch_id:
                    continue
                ia_mod_traps.update_one(
                    {"guild_id": guild_id, "channel_id": int(ch_id)},
                    {"$set": {
                        "guild_id": guild_id,
                        "channel_id": int(ch_id),
                        "punicao": t.get("punicao", "ban"),
                        "mute_minutos": int(t.get("mute_minutos") or 1440),
                        "motivo": t.get("motivo", "Mensagem em canal armadilha."),
                        "prompt_extra": t.get("prompt_extra", ""),
                        "ativo": True,
                    }},
                    upsert=True,
                )

        else:
            return jsonify({"ok": False, "error": f"seção desconhecida: {section}"}), 400

        uid, uname = _dash_user(data)
        registrar_log_dashboard(f"config:{section}", uname, uid, f"salvou a seção '{section}'", guild_id)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ─── XP — reset do servidor ──────────────────────────────────────────────────
# Apaga o total_xp de todos os membros do servidor (usado pelo botão "Resetar
# XP do servidor" na aba de XP da dashboard). Ação irreversível.

@app.route("/internal/guild/<int:guild_id>/xp/reset", methods=["POST"])
@require_internal_key
def guild_xp_reset(guild_id):
    data = request.get_json(force=True)

    result = xp_users.delete_many({"guild_id": guild_id})

    uid, uname = _dash_user(data)
    registrar_log_dashboard(
        "xp_reset", uname, uid,
        f"resetou o XP de {result.deleted_count} membro(s) do servidor", guild_id,
    )
    return jsonify({"ok": True, "apagados": result.deleted_count})


# ─── COMANDOS PERSONALIZADOS (criados pela dashboard, rodados pelo bot) ──────

# ─── LOGS DE AUDITORIA DA DASHBOARD ─────────────────────────────────────────
# `registrar_log_dashboard` existia no arquivo mas nunca era chamada por
# nenhum endpoint — o site injeta `_user_id`/`_user_name` no corpo (ou
# querystring, no caso de DELETE) de cada chamada mutável, e cada endpoint
# abaixo usa `_dash_user()` pra puxar isso e logar a ação no bot.

def _dash_user(data: dict) -> tuple:
    """Extrai (user_id, user_name) do payload/querystring enviado pelo site."""
    uid = data.get("_user_id") or request.args.get("_user_id")
    uname = data.get("_user_name") or request.args.get("_user_name")
    return uid, uname


# ─── Proteções (antispam / antiraid / antinuke) — espelham iamod.MODULOS no bot ───
ACOES_NUKE_API = {
    "canais_apagar": "🗑️ Apagar canais", "canais_criar": "📁 Criar canais em massa",
    "cargos_apagar": "🏷️ Apagar cargos", "cargos_criar": "🎭 Criar cargos em massa",
    "bans": "🔨 Banir membros", "kicks": "👢 Expulsar membros",
}
PROTECOES = {
    "antinuke": {
        "padrao": {"ativo": False, "limite": 3, "janela": 10, "punicao": "ban",
                   "monitorar": list(ACOES_NUKE_API), "ia": True, "whitelist": []},
        "ints": {"limite": (2, 30), "janela": (3, 120)},
        "choices": {"punicao": ("ban", "kick", "remover_cargos")},
        "bools": ("ativo", "ia"),
    },
    "antispam": {
        "padrao": {"ativo": False, "msgs": 6, "janela": 5, "duplicadas": 4, "mencoes": 6,
                   "punicao": "mute", "mute_min": 10, "apagar": True, "ia": True},
        "ints": {"msgs": (2, 30), "janela": (2, 60), "duplicadas": (2, 15), "mencoes": (2, 50), "mute_min": (1, 40320)},
        "choices": {"punicao": ("mute", "kick", "ban", "nenhum")},
        "bools": ("ativo", "ia", "apagar"),
    },
    "antiraid": {
        "padrao": {"ativo": False, "joins": 6, "janela": 10, "punicao": "kick", "mute_min": 60,
                   "lockdown_min": 10, "travar_convites": True, "ia": True},
        "ints": {"joins": (3, 50), "janela": (3, 120), "mute_min": (1, 40320), "lockdown_min": (1, 1440)},
        "choices": {"punicao": ("kick", "ban", "mute")},
        "bools": ("ativo", "ia", "travar_convites"),
    },
}


def _protecoes_cfg(doc: dict) -> dict:
    out = {}
    for mod, sp in PROTECOES.items():
        c = {**sp["padrao"], **((doc or {}).get(mod) or {})}
        if "whitelist" in c:
            c["whitelist"] = [str(i) for i in (c.get("whitelist") or [])]
        out[mod] = c
    out["antiraid"]["lockdown_ate"] = int(((doc or {}).get("antiraid") or {}).get("lockdown_ate") or 0)
    return out


def _protecao_validar(modulo: str, data: dict, premium: bool):
    """Devolve (dict_para_$set, erro)."""
    sp = PROTECOES[modulo]
    novo = {}
    for k in sp["bools"]:
        if k in data:
            if k == "ia" and not premium:
                continue        # a análise por IA é exclusiva do Premium de Servidor
            novo[k] = bool(data[k])
    for k, (lo, hi) in sp["ints"].items():
        if k in data:
            try:
                n = int(data[k])
            except (TypeError, ValueError):
                return None, f"Valor inválido em '{k}'."
            if not lo <= n <= hi:
                return None, f"'{k}' precisa estar entre {lo} e {hi}."
            novo[k] = n
    for k, ops in sp["choices"].items():
        if k in data:
            if data[k] not in ops:
                return None, f"Opção inválida em '{k}'."
            novo[k] = data[k]
    if modulo == "antinuke":
        if "monitorar" in data:
            novo["monitorar"] = [a for a in (data["monitorar"] or []) if a in ACOES_NUKE_API]
        if "whitelist" in data:
            ids = []
            for t in re.findall(r"\d{15,20}", " ".join(str(x) for x in (data["whitelist"] or []))):
                if int(t) not in ids:
                    ids.append(int(t))
            if len(ids) > 25:
                return None, "Máximo de 25 IDs na lista de confiança."
            novo["whitelist"] = ids
    return novo, None


LOG_TIPOS = {
    "moderacao":         ("🔨 Ações de Moderação", "ban, kick, mute, warn, clear, lock..."),
    "mensagem_editada":  ("📝 Mensagem Editada", "quando alguém edita uma mensagem"),
    "mensagem_excluida": ("🗑️ Mensagem Excluída", "quando uma mensagem é apagada"),
    "avatar_alterado":   ("🖼️ Trocou de Foto de Perfil", "avatar global do usuário mudou"),
    "username_alterado": ("🔤 Trocou de Nome de Usuário", "username/nome global do Discord mudou"),
    "nickname_alterado": ("✏️ Trocou de Apelido no Servidor", "apelido local do servidor mudou"),
    "cargo_alterado":    ("🎭 Cargos Alterados", "um cargo foi adicionado ou removido de alguém"),
    "membro_entrou":     ("📥 Membro Entrou", "alguém entrou no servidor"),
    "membro_saiu":       ("📤 Membro Saiu", "alguém saiu do servidor"),
    "canal_criado":      ("➕ Canal Criado", "um canal novo foi criado"),
    "canal_excluido":    ("➖ Canal Excluído", "um canal foi apagado"),
}
MAX_AUTOMSG_FREE = 5
MAX_AUTOMSG_PREMIUM = 15
MAX_BACKUPS_FREE = 1
MAX_BACKUPS_PREMIUM = 3


def _parse_emoji_starboard(raw: str) -> str:
    """Id (custom) como string ou o unicode sem variation selector."""
    raw = (raw or "").strip()
    m = re.fullmatch(r"<a?:\w+:(\d+)>", raw)
    if m:
        return m.group(1)
    if raw.isdigit():
        return raw
    return raw.replace("\ufe0f", "")[:16] or "⭐"


MAX_CUSTOM_COMMANDS_PER_GUILD_FREE = 20
MAX_CUSTOM_COMMANDS_PER_GUILD_PREMIUM = 30
# Comandos personalizados agora são comandos de PREFIXO (não slash) — usado
# só pra mensagens/log da dashboard; o prefixo real de cada servidor é
# resolvido pelo bot em tempo de execução (collection `prefixes`).
DEFAULT_PREFIX = "*"


@app.route("/internal/guild/<int:guild_id>/custom-commands", methods=["POST"])
@require_internal_key
def custom_command_save(guild_id):
    data = request.get_json(force=True)
    name = (data.get("name") or "").strip().lower()
    original_name = (data.get("original_name") or "").strip().lower()

    if not name or not (1 <= len(name) <= 32) or not name.replace("_", "").replace("-", "").isalnum():
        return jsonify({"ok": False, "error": "Nome inválido. Use letras, números, - ou _ (1-32 caracteres)."}), 400

    cmd_type = data.get("type", "text")
    if cmd_type not in ("text", "embed", "both"):
        return jsonify({"ok": False, "error": "Tipo inválido."}), 400

    buttons = (data.get("buttons") or [])[:5]
    for b in buttons:
        if not b.get("label") or not (b.get("url") or "").startswith("http"):
            return jsonify({"ok": False, "error": "Todo botão precisa de label e uma URL válida (http/https)."}), 400

    existing = custom_commands.find_one({"guild_id": guild_id, "name": name})
    if existing and (not original_name or original_name != name):
        return jsonify({"ok": False, "error": f"Já existe um comando chamado {DEFAULT_PREFIX}{name}."}), 400

    limite = MAX_CUSTOM_COMMANDS_PER_GUILD_PREMIUM if _is_guild_premium(guild_id) else MAX_CUSTOM_COMMANDS_PER_GUILD_FREE
    if not existing and custom_commands.count_documents({"guild_id": guild_id}) >= limite:
        return jsonify({"ok": False, "error": f"Limite de {limite} comandos personalizados atingido."}), 400

    doc = {
        "guild_id": guild_id,
        "name": name,
        "type": cmd_type,
        "text": data.get("text", ""),
        "embed": data.get("embed") or {},
        "buttons": buttons,
    }

    if original_name and original_name != name:
        custom_commands.delete_one({"guild_id": guild_id, "name": original_name})

    custom_commands.update_one(
        {"guild_id": guild_id, "name": name},
        {"$set": doc},
        upsert=True,
    )
    uid, uname = _dash_user(data)
    acao = "criou" if not existing else "editou"
    registrar_log_dashboard("custom_command", uname, uid, f"{acao} o comando {DEFAULT_PREFIX}{name}", guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/tickets/paineis", methods=["POST"])
@require_internal_key
def ticket_painel_create(guild_id):
    """Cria e ENVIA um novo painel de ticket num canal escolhido pela dashboard."""
    data = request.get_json(force=True)
    channel_id = data.get("channel_id")
    if not channel_id:
        return jsonify({"ok": False, "error": "Selecione um canal para enviar o painel."}), 400
    try:
        channel_id = int(channel_id)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Canal inválido."}), 400

    try:
        panel_doc = _ticket_panel_doc_from_payload(data)
    except _PainelErro as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    items = panel_doc["select_options"] if panel_doc["panel_type"] == "select" else panel_doc["buttons"]
    if not items:
        return jsonify({"ok": False, "error": "Adicione pelo menos 1 item ao painel."}), 400

    cfg = ticket_config.find_one({"guild_id": guild_id}) or {}
    paineis_atuais = cfg.get("paineis", [])
    if not paineis_atuais and cfg.get("panel"):
        paineis_atuais = [{"id": "legacy"}]
    limite = MAX_PAINEIS_PREMIUM if _is_guild_premium(guild_id) else MAX_PAINEIS_FREE
    if len(paineis_atuais) >= limite:
        return jsonify({"ok": False, "error": f"Este servidor já atingiu o limite de {limite} painéis de ticket."}), 400

    panel_id = secrets.token_hex(4)
    payload = _ticket_panel_payload(panel_doc, guild_id, panel_id)
    r = http_requests.post(
        f"{DISCORD_API}/channels/{channel_id}/messages", headers=_bot_headers(), json=payload, timeout=8,
    )
    if r.status_code not in (200, 201):
        return jsonify({"ok": False, "error": f"Discord recusou o envio do painel: {r.text[:200]}"}), 400
    msg = r.json()

    ticket_config.update_one(
        {"guild_id": guild_id},
        {"$push": {"paineis": {
            "id": panel_id,
            "panel": panel_doc,
            "channel_id": int(channel_id),
            "message_id": int(msg["id"]),
            "criado_em": int(time.time()),
        }}},
        upsert=True,
    )
    _ticket_reload(guild_id)
    uid, uname = _dash_user(data)
    registrar_log_dashboard("ticket_painel", uname, uid, f"criou o painel de ticket {panel_id} em #{channel_id}", guild_id)
    return jsonify({"ok": True, "id": panel_id})


@app.route("/internal/guild/<int:guild_id>/tickets/paineis/<panel_id>", methods=["PUT"])
@require_internal_key
def ticket_painel_edit(guild_id, panel_id):
    """Edita um painel já enviado — atualiza a mensagem no Discord automaticamente (sync dashboard -> painel)."""
    data = request.get_json(force=True)
    cfg = ticket_config.find_one({"guild_id": guild_id}) or {}
    paineis = cfg.get("paineis", [])
    alvo = next((p for p in paineis if p.get("id") == panel_id), None)
    if not alvo:
        return jsonify({"ok": False, "error": "Painel não encontrado."}), 404

    try:
        panel_doc = _ticket_panel_doc_from_payload(data)
    except _PainelErro as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    items = panel_doc["select_options"] if panel_doc["panel_type"] == "select" else panel_doc["buttons"]
    if not items:
        return jsonify({"ok": False, "error": "Adicione pelo menos 1 item ao painel."}), 400

    channel_id = alvo.get("channel_id")
    message_id = alvo.get("message_id")
    novo_message_id = None
    if channel_id and message_id:
        payload = _ticket_panel_payload(panel_doc, guild_id, panel_id)
        modo_antigo = (alvo.get("panel") or {}).get("modo", "embed")
        if modo_antigo != panel_doc["modo"]:
            # Discord não deixa trocar embed <-> Components V2 editando: reenvia e apaga a antiga
            r = http_requests.post(f"{DISCORD_API}/channels/{channel_id}/messages",
                                   headers=_bot_headers(), json=payload, timeout=8)
            if r.status_code not in (200, 201):
                return jsonify({"ok": False, "error": f"Não foi possível reenviar o painel: {r.text[:200]}"}), 400
            novo_message_id = int(r.json()["id"])
            http_requests.delete(f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}",
                                 headers=_bot_headers(), timeout=8)
        else:
            r = http_requests.patch(
                f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}",
                headers=_bot_headers(), json=payload, timeout=8,
            )
            if r.status_code not in (200, 201):
                return jsonify({"ok": False, "error": f"Não foi possível atualizar a mensagem no Discord: {r.text[:200]}"}), 400

    upd = {"paineis.$.panel": panel_doc}
    if novo_message_id:
        upd["paineis.$.message_id"] = novo_message_id
    ticket_config.update_one({"guild_id": guild_id, "paineis.id": panel_id}, {"$set": upd})
    _ticket_reload(guild_id)
    uid, uname = _dash_user(data)
    registrar_log_dashboard("ticket_painel", uname, uid, f"editou o painel de ticket {panel_id}", guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/tickets/paineis/<panel_id>", methods=["DELETE"])
@require_internal_key
def ticket_painel_delete(guild_id, panel_id):
    cfg = ticket_config.find_one({"guild_id": guild_id}) or {}
    paineis = cfg.get("paineis", [])
    alvo = next((p for p in paineis if p.get("id") == panel_id), None)

    channel_id = None
    message_id = None
    if alvo:
        channel_id = alvo.get("channel_id")
        message_id = alvo.get("message_id")
    elif panel_id == "legacy":
        # Painel legado de antes do sistema de múltiplos painéis — se os
        # campos existirem (dependendo de quando foi criado), tenta apagar
        # a mensagem também em vez de só limpar o banco.
        channel_id = cfg.get("panel_channel_id")
        message_id = cfg.get("panel_message_id")

    if channel_id and message_id:
        try:
            http_requests.delete(
                f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}",
                headers=_bot_headers(), timeout=8,
            )
        except Exception:
            pass

    if panel_id == "legacy":
        ticket_config.update_one(
            {"guild_id": guild_id},
            {"$unset": {"panel": "", "panel_message_id": "", "panel_channel_id": ""}},
        )
    else:
        ticket_config.update_one({"guild_id": guild_id}, {"$pull": {"paineis": {"id": panel_id}}})
    uid, uname = _dash_user(request.get_json(silent=True) or {})
    registrar_log_dashboard("ticket_painel", uname, uid, f"apagou o painel de ticket {panel_id}", guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/custom-commands/<name>", methods=["DELETE"])
@require_internal_key
def custom_command_delete(guild_id, name):
    custom_commands.delete_one({"guild_id": guild_id, "name": name.strip().lower()})
    uid, uname = _dash_user({})
    registrar_log_dashboard("custom_command", uname, uid, f"apagou o comando {DEFAULT_PREFIX}{name.strip().lower()}", guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/verificacao/enviar", methods=["POST"])
@require_internal_key
def verificacao_enviar(guild_id):
    """Envia (ou atualiza) a mensagem do painel de verificação no canal configurado."""
    data = request.get_json(force=True) or {}
    cfg = verificacao.find_one({"guild_id": guild_id}) or {}
    canal = cfg.get("canal_id")
    if not canal:
        return jsonify({"ok": False, "error": "Escolha o canal do painel e salve antes de enviar."}), 400
    payload = montar_payload(cfg.get("mensagem") or VERIF_MSG_PADRAO, cfg.get("modo", "botao"), guild_id)
    antigo = cfg.get("painel") or {}
    resp = None
    if antigo.get("message_id") and antigo.get("channel_id") == canal:
        corpo = dict(payload)
        if "embeds" in corpo:
            corpo["content"] = None
        resp = http_requests.patch(f"{DISCORD_API}/channels/{canal}/messages/{antigo['message_id']}",
                                   headers=_bot_headers(), json=corpo, timeout=8)
        if resp.status_code not in (200, 201):
            resp = None
    if resp is None:
        resp = http_requests.post(f"{DISCORD_API}/channels/{canal}/messages", headers=_bot_headers(), json=payload, timeout=8)
        if resp.status_code not in (200, 201):
            return jsonify({"ok": False, "error": f"Discord recusou o envio: {resp.text[:200]}"}), 400
        if antigo.get("message_id") and antigo.get("channel_id"):
            http_requests.delete(f"{DISCORD_API}/channels/{antigo['channel_id']}/messages/{antigo['message_id']}",
                                 headers=_bot_headers(), timeout=8)
    msg = resp.json()
    verificacao.update_one({"guild_id": guild_id},
                           {"$set": {"painel": {"channel_id": int(canal), "message_id": int(msg["id"])}}}, upsert=True)
    uid, uname = _dash_user(data)
    registrar_log_dashboard("verificacao", uname, uid, f"enviou/atualizou o painel de verificação em #{canal}", guild_id)
    return jsonify({"ok": True})


# ─── VERIFICAÇÃO POR APP (OAuth2) — rotas PÚBLICAS ───────────────────────────
# /verify?guild=<id> → autoriza o app (scope identify) → /verify/callback dá o
# cargo via API do Discord. Registre VERIFY_REDIRECT_URI nos Redirects do app.

def _verif_chave() -> bytes:
    return (CLIENT_SECRET or INTERNAL_API_KEY or "crystal").encode()


def _verif_assinar(txt: str) -> str:
    return hmac.new(_verif_chave(), txt.encode(), hashlib.sha256).hexdigest()[:32]


def _verif_pagina(titulo: str, texto: str, ok: bool, status: int = 200):
    cor = "#22c55e" if ok else "#ef4444"
    icone = "✅" if ok else "❌"
    corpo = f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{_html.escape(titulo)} • Crystal</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0f0f17;color:#e5e7eb;font-family:system-ui,sans-serif;padding:16px}}
.c{{max-width:440px;width:100%;background:#17172a;border:1px solid #2a2a45;border-radius:20px;padding:36px 28px;text-align:center}}
.i{{font-size:3rem}} h1{{margin:12px 0 8px;font-size:1.4rem;color:{cor}}} p{{color:#9ca3af;line-height:1.6;margin:0}}</style></head>
<body><div class="c"><div class="i">{icone}</div><h1>{_html.escape(titulo)}</h1><p>{_html.escape(texto)}</p>
<p style="margin-top:18px;font-size:.85rem">Você já pode fechar esta aba e voltar ao Discord.</p></div></body></html>"""
    r = make_response(corpo, status)
    r.headers["Content-Type"] = "text/html; charset=utf-8"
    r.headers["Cache-Control"] = "no-store"
    return r


@app.route("/verify")
def verify_start():
    gid = request.args.get("guild", "")
    if not gid.isdigit():
        return _verif_pagina("Link inválido", "Use o botão do painel de verificação do servidor.", False, 400)
    cfg = verificacao.find_one({"guild_id": int(gid)}) or {}
    if not cfg.get("ativo") or cfg.get("modo") != "app":
        return _verif_pagina("Verificação indisponível", "A verificação por aplicativo não está ativada neste servidor.", False, 400)
    base = f"{gid}.{int(time.time())}.{secrets.token_hex(8)}"
    state = f"{base}.{_verif_assinar(base)}"
    url = "https://discord.com/oauth2/authorize?" + urllib.parse.urlencode({
        "client_id": CLIENT_ID, "response_type": "code", "scope": "identify",
        "redirect_uri": VERIFY_REDIRECT_URI, "state": state, "prompt": "none",
    })
    r = redirect(url)
    r.set_cookie("verif_state", state, max_age=600, httponly=True, secure=True, samesite="Lax")
    return r


@app.route("/verify/callback")
def verify_callback():
    state = request.args.get("state", "")
    code = request.args.get("code")
    if request.args.get("error") or not code:
        return _verif_pagina("Autorização cancelada", "Você não autorizou o aplicativo, então não foi verificado.", False, 400)
    partes = state.split(".")
    if len(partes) != 4 or not hmac.compare_digest(_verif_assinar(".".join(partes[:3])), partes[3]) \
            or request.cookies.get("verif_state") != state:
        return _verif_pagina("Sessão inválida", "Volte ao Discord e clique no botão de verificação de novo.", False, 400)
    try:
        if time.time() - int(partes[1]) > 600:
            return _verif_pagina("Link expirado", "Volte ao Discord e clique no botão de verificação de novo.", False, 400)
        gid = int(partes[0])
    except ValueError:
        return _verif_pagina("Sessão inválida", "Tente novamente.", False, 400)

    tk = http_requests.post(f"{DISCORD_API}/oauth2/token", data={
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "grant_type": "authorization_code",
        "code": code, "redirect_uri": VERIFY_REDIRECT_URI}, timeout=8)
    if tk.status_code != 200:
        return _verif_pagina("Falha na autorização", "O Discord recusou o código. Tente novamente.", False, 400)
    me = http_requests.get(f"{DISCORD_API}/users/@me", headers={"Authorization": f"Bearer {tk.json().get('access_token')}"}, timeout=8)
    if me.status_code != 200:
        return _verif_pagina("Falha na autorização", "Não consegui ler o seu perfil.", False, 400)
    uid = int(me.json()["id"])
    if _ban_reason(user_id=uid, guild_id=gid):
        return _verif_pagina("Acesso negado", "Esta conta não pode usar a Crystal.", False, 403)

    cfg = verificacao.find_one({"guild_id": gid}) or {}
    if not cfg.get("ativo") or cfg.get("modo") != "app" or not cfg.get("cargo_id"):
        return _verif_pagina("Verificação indisponível", "A verificação por aplicativo não está ativa neste servidor.", False, 400)

    hdr = dict(_bot_headers())
    hdr["X-Audit-Log-Reason"] = urllib.parse.quote("Crystal • verificação por app")
    mb = http_requests.get(f"{DISCORD_API}/guilds/{gid}/members/{uid}", headers=_bot_headers(), timeout=8)
    if mb.status_code == 404:
        return _verif_pagina("Entre no servidor primeiro", "Você precisa estar no servidor para se verificar.", False, 400)
    if mb.status_code == 200 and str(cfg["cargo_id"]) in (mb.json().get("roles") or []):
        return _verif_pagina("Você já está verificado", "Nada a fazer — o cargo já é seu.", True)
    r = http_requests.put(f"{DISCORD_API}/guilds/{gid}/members/{uid}/roles/{cfg['cargo_id']}", headers=hdr, timeout=8)
    if r.status_code not in (200, 204):
        return _verif_pagina("Não consegui te verificar", "Não consegui dar o cargo (hierarquia/permissão). Avise a staff do servidor.", False, 500)
    if cfg.get("cargo_remover_id"):
        http_requests.delete(f"{DISCORD_API}/guilds/{gid}/members/{uid}/roles/{cfg['cargo_remover_id']}", headers=hdr, timeout=8)
    verificacao.update_one({"guild_id": gid}, {"$inc": {"total_verificados": 1}})
    resp = _verif_pagina("Verificação concluída!", "Pronto! O cargo de verificado já foi liberado para você.", True)
    resp.delete_cookie("verif_state")
    return resp


@app.route("/internal/guild/<int:guild_id>/youtube", methods=["DELETE"])
@require_internal_key
def youtube_config_delete(guild_id):
    youtube_config.delete_one({"guild_id": guild_id})
    uid, uname = _dash_user({})
    registrar_log_dashboard("youtube", uname, uid, "removeu a configuração de notificações do YouTube", guild_id)
    return jsonify({"ok": True})

# ─── PREMIUM (pessoal + de servidor) ──────────────────────────────────────────
# Usado pela aba "Premium" da dashboard. A ativação/desativação em si é a
# mesma lógica do comando /vip servidor do bot — aqui só expomos por HTTP
# pra dar pra fazer pelo site também.

@app.route("/internal/user/<int:user_id>/premium")
@require_internal_key
def user_premium_status(user_id):
    u = users.find_one({"user_id": user_id}) or {}
    premium_until = u.get("premium_until", 0)
    premium_ativo = premium_until > int(time.time())

    servidores = list(config_servidores.find({
        "premium_ativo": True,
        "premium_ativado_por": user_id,
    }))

    return jsonify({
        "ok": True,
        "premium_ativo": premium_ativo,
        "premium_until": premium_until,
        "servidores_premium": [str(s["guild_id"]) for s in servidores],
        "max_servidores": MAX_SERVIDORES_PREMIUM_POR_USUARIO,
    })


@app.route("/internal/guild/<int:guild_id>/premium/activate", methods=["POST"])
@require_internal_key
def guild_premium_activate(guild_id):
    data = request.get_json(force=True)
    access_token = data.get("access_token", "")
    user_id = data.get("user_id")

    if not user_id:
        return jsonify({"ok": False, "error": "user_id ausente"}), 400
    user_id = int(user_id)

    if not _user_can_manage(guild_id, access_token):
        return jsonify({"ok": False, "error": "forbidden"}), 403

    if not _is_user_premium(user_id):
        return jsonify({"ok": False, "error": "Você precisa ter um plano Premium pessoal ativo para ativar o Premium de servidor."}), 400

    cfg = config_servidores.find_one({"guild_id": guild_id})
    if cfg and cfg.get("premium_ativo"):
        if cfg.get("premium_ativado_por") == user_id:
            return jsonify({"ok": True, "already_active": True})
        return jsonify({"ok": False, "error": "Este servidor já tem o Premium ativado por outro usuário."}), 400

    qtd_atual = config_servidores.count_documents({"premium_ativo": True, "premium_ativado_por": user_id})
    if qtd_atual >= MAX_SERVIDORES_PREMIUM_POR_USUARIO:
        return jsonify({
            "ok": False,
            "error": f"Você já atingiu o limite de {MAX_SERVIDORES_PREMIUM_POR_USUARIO} servidores com Premium ativo. "
                     f"Remova o Premium de outro servidor antes de ativar aqui.",
        }), 400

    config_servidores.update_one(
        {"guild_id": guild_id},
        {"$set": {
            "premium_ativo": True,
            "premium_ativado_por": user_id,
            "premium_ativado_em": int(time.time()),
        }},
        upsert=True,
    )
    registrar_log_dashboard("premium_activate", data.get("_user_name"), user_id, "ativou o Premium de servidor", guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/premium/deactivate", methods=["POST"])
@require_internal_key
def guild_premium_deactivate(guild_id):
    data = request.get_json(force=True)
    access_token = data.get("access_token", "")
    user_id = data.get("user_id")

    if not user_id:
        return jsonify({"ok": False, "error": "user_id ausente"}), 400
    user_id = int(user_id)

    if not _user_can_manage(guild_id, access_token):
        return jsonify({"ok": False, "error": "forbidden"}), 403

    cfg = config_servidores.find_one({"guild_id": guild_id})
    if not cfg or not cfg.get("premium_ativo"):
        return jsonify({"ok": False, "error": "Este servidor não tem Premium ativo."}), 400

    config_servidores.update_one(
        {"guild_id": guild_id},
        {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
    )
    registrar_log_dashboard("premium_deactivate", data.get("_user_name"), user_id, "desativou o Premium de servidor", guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/premium/status")
@require_internal_key
def guild_premium_status(guild_id):
    return jsonify({"ok": True, "premium_ativo": _is_guild_premium(guild_id)})


# ─── DAILY (economia web) ─────────────────────────────────────────────────────

@app.route("/internal/daily/<int:user_id>")
@require_internal_key
def daily_get(user_id):
    u = economy.find_one({"user_id": user_id})
    if not u:
        u = {"user_id": user_id, "wallet": 0, "bank": 0, "last_daily": 0, "streak": 0}
        economy.insert_one(u)

    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    last_daily_ts = u.get("last_daily", 0)
    last_daily = datetime.fromtimestamp(last_daily_ts, ZoneInfo("America/Sao_Paulo")) if last_daily_ts else None
    meia_noite = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    can_claim = (last_daily is None) or (last_daily < meia_noite)

    return jsonify({
        "ok": True,
        "streak": u.get("streak", 0),
        "can_claim": can_claim,
        "last_daily": last_daily.strftime("%d/%m/%Y %H:%M") if last_daily_ts else "Nunca",
    })


@app.route("/internal/daily/claim", methods=["POST"])
@require_internal_key
def daily_claim():
    data = request.get_json(force=True)
    user_id = int(data["user_id"])
    captcha_token = data.get("captcha_token")
    user_ip = data.get("ip", "")

    if not captcha_token:
        return jsonify({"ok": False, "error": "Verificação do captcha necessária."}), 400

    try:
        verify_r = http_requests.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={"secret": TURNSTILE_SECRET, "response": captcha_token, "remoteip": user_ip},
            timeout=8,
        )
        verify_ok = verify_r.json().get("success")
    except Exception:
        verify_ok = False
    if not verify_ok:
        return jsonify({"ok": False, "error": "Falha na verificação do captcha. Tente novamente."}), 400

    u = economy.find_one({"user_id": user_id})
    if not u:
        return jsonify({"ok": False, "error": "Usuário não encontrado."}), 404

    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    last_daily_ts = u.get("last_daily", 0)
    last_daily = datetime.fromtimestamp(last_daily_ts, ZoneInfo("America/Sao_Paulo"))
    meia_noite = agora.replace(hour=0, minute=0, second=0, microsecond=0)

    if last_daily >= meia_noite:
        return jsonify({"ok": False, "error": "Você já resgatou seu daily hoje!"}), 400

    ontem_meia_noite = meia_noite - timedelta(days=1)
    streak = u.get("streak", 0)
    streak = streak + 1 if last_daily >= ontem_meia_noite else 1

    base_reward = random.randint(1000, 5000)
    bonus_percent = min(streak * 0.05, 0.50)
    total_reward = int(base_reward * (1 + bonus_percent))

    # Mesmo multiplicador Premium usado pelo bot (utils/multiplicador.py)
    if _is_user_premium(user_id):
        total_reward = int(total_reward * 1.5)

    economy.update_one(
        {"user_id": user_id},
        {
            "$inc": {"wallet": total_reward},
            "$set": {"last_daily": int(time.time()), "streak": streak},
            "$push": {"logs_ip": {"ip": user_ip, "at": int(time.time())}},
        },
    )
    try:   # aparece em admin → Logs (tipo "daily") e Daily
        logs.insert_one({
            "tipo": "daily", "timestamp": time.time(), "user_id": user_id,
            "reward": total_reward, "streak": streak, "origem": "site",
        })
    except Exception as e:
        print(f"[daily] não consegui gravar o log: {e}")
    return jsonify({"ok": True, "reward": total_reward, "streak": streak})


# ─── CRYSTAL KEYS (gerenciamento — chamado só pelo serviço `docs`) ────────────
# As chaves nunca são guardadas em texto puro: só o hash SHA-256 fica no Mongo.
# A chave crua só existe uma vez, no momento da criação, e é devolvida direto
# pro usuário — igual a como GitHub/Stripe tratam tokens de API.

MAX_KEYS_PER_USER = 5


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def _generate_raw_key() -> str:
    return f"cryst_{secrets.token_urlsafe(32)}"


@app.route("/internal/keys", methods=["GET"])
@require_internal_key
def keys_list():
    user_id = request.args.get("user_id", "")
    docs = list(crystal_keys.find({"user_id": user_id, "revoked": {"$ne": True}}))
    return jsonify({"ok": True, "keys": [
        {
            "id": str(d["_id"]),
            "name": d.get("name", "Minha Key"),
            "prefix": d.get("prefix", ""),
            "created_at": d.get("created_at"),
            "last_used_at": d.get("last_used_at"),
            "requests_count": d.get("requests_count", 0),
        }
        for d in docs
    ]})


@app.route("/internal/keys", methods=["POST"])
@require_internal_key
def keys_create():
    data = request.get_json(force=True)
    user_id = data.get("user_id", "")
    name = (data.get("name") or "Minha Key")[:60]

    if not user_id:
        return jsonify({"ok": False, "error": "user_id ausente"}), 400

    active_count = crystal_keys.count_documents({"user_id": user_id, "revoked": {"$ne": True}})
    if active_count >= MAX_KEYS_PER_USER:
        return jsonify({"ok": False, "error": f"Limite de {MAX_KEYS_PER_USER} keys ativas atingido."}), 400

    raw_key = _generate_raw_key()
    doc = {
        "user_id": user_id,
        "name": name,
        "key_hash": _hash_key(raw_key),
        "prefix": raw_key[:12] + "…",
        "created_at": int(time.time()),
        "last_used_at": None,
        "requests_count": 0,
        "revoked": False,
    }
    result = crystal_keys.insert_one(doc)
    return jsonify({
        "ok": True,
        "id": str(result.inserted_id),
        "key": raw_key,  # única vez que a chave crua é exposta
        "name": name,
    })


@app.route("/internal/keys/<key_id>", methods=["DELETE"])
@require_internal_key
def keys_revoke(key_id):
    from bson import ObjectId
    user_id = request.args.get("user_id", "")
    try:
        oid = ObjectId(key_id)
    except Exception:
        return jsonify({"ok": False, "error": "id inválido"}), 400

    res = crystal_keys.update_one(
        {"_id": oid, "user_id": user_id},
        {"$set": {"revoked": True}},
    )
    if res.matched_count == 0:
        return jsonify({"ok": False, "error": "key não encontrada"}), 404
    return jsonify({"ok": True})


# ─── CRYSTAL CODES — tokens e arquivos .cc por servidor ─────────────────────
# Sistema separado das Crystal Keys acima: aqui os tokens autorizam a
# EXECUÇÃO de scripts Crystal Codes (a linguagem doc'd em /docs/crystal-codes)
# dentro de UM servidor específico — não dão acesso à API pública /v1.

MAX_CRYSTAL_CODES_TOKENS_PER_GUILD = 5
MAX_CRYSTAL_CODES_FILES_PER_GUILD = 25
MAX_CRYSTAL_CODES_FILE_SIZE = 60_000  # ~60kb, de sobra pra um script .cc


def _generate_crystal_codes_token() -> str:
    return f"cc_{secrets.token_urlsafe(32)}"


def _cc_valid_filename(name: str) -> bool:
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        return False
    if not name.lower().endswith(".cc"):
        return False
    return len(name) <= 80


@app.route("/internal/guild/<int:guild_id>/crystal-codes/status", methods=["GET"])
@require_internal_key
def crystal_codes_status_get(guild_id):
    cfg = config_servidores.find_one({"guild_id": guild_id}) or {}
    return jsonify({"ok": True, "enabled": bool(cfg.get("crystal_codes_enabled", False))})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/status", methods=["POST"])
@require_internal_key
def crystal_codes_status_set(guild_id):
    data = request.get_json(force=True)
    enabled = bool(data.get("enabled"))
    config_servidores.update_one(
        {"guild_id": guild_id},
        {"$set": {"crystal_codes_enabled": enabled}},
        upsert=True,
    )
    uid, uname = _dash_user(data)
    registrar_log_dashboard(
        "crystal_codes_status", uname, uid,
        f"{'ligou' if enabled else 'desligou'} a Crystal Codes", guild_id,
    )
    _cc_console(guild_id, "info", f"{'▶ Iniciar' if enabled else '■ Parar'} solicitado por {uname} pelo painel.")
    return jsonify({"ok": True, "enabled": enabled})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/tokens", methods=["GET"])
@require_internal_key
def crystal_codes_tokens_list(guild_id):
    docs = list(crystal_codes_tokens.find({"guild_id": guild_id, "revoked": {"$ne": True}}))
    return jsonify({"ok": True, "tokens": [
        {
            "id": str(d["_id"]),
            "name": d.get("name", "Token"),
            "prefix": d.get("prefix", ""),
            "created_at": d.get("created_at"),
        }
        for d in docs
    ]})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/tokens", methods=["POST"])
@require_internal_key
def crystal_codes_tokens_create(guild_id):
    data = request.get_json(force=True)
    name = (data.get("name") or "Token").strip()[:40] or "Token"

    active_count = crystal_codes_tokens.count_documents({"guild_id": guild_id, "revoked": {"$ne": True}})
    if active_count >= MAX_CRYSTAL_CODES_TOKENS_PER_GUILD:
        return jsonify({
            "ok": False,
            "error": f"Limite de {MAX_CRYSTAL_CODES_TOKENS_PER_GUILD} tokens ativos atingido.",
        }), 400

    raw_token = _generate_crystal_codes_token()
    doc = {
        "guild_id": guild_id,
        "name": name,
        "token_hash": _hash_key(raw_token),
        "prefix": raw_token[:14] + "…",
        "created_at": int(time.time()),
        "revoked": False,
    }
    result = crystal_codes_tokens.insert_one(doc)
    uid, uname = _dash_user(data)
    registrar_log_dashboard("crystal_codes_token", uname, uid, f'gerou o token "{name}"', guild_id)
    return jsonify({"ok": True, "id": str(result.inserted_id), "token": raw_token, "name": name})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/tokens/<token_id>", methods=["DELETE"])
@require_internal_key
def crystal_codes_tokens_revoke(guild_id, token_id):
    from bson import ObjectId
    try:
        oid = ObjectId(token_id)
    except Exception:
        return jsonify({"ok": False, "error": "id inválido"}), 400

    res = crystal_codes_tokens.update_one(
        {"_id": oid, "guild_id": guild_id},
        {"$set": {"revoked": True}},
    )
    if res.matched_count == 0:
        return jsonify({"ok": False, "error": "token não encontrado"}), 404
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/files", methods=["GET"])
@require_internal_key
def crystal_codes_files_list(guild_id):
    docs = list(crystal_codes_files.find({"guild_id": guild_id}).sort("name", 1))
    return jsonify({"ok": True, "files": [
        {
            "name": d["name"],
            "size": len(d.get("content", "").encode("utf-8")),
            "updated_at": d.get("updated_at"),
        }
        for d in docs
    ]})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/files/<path:name>", methods=["GET"])
@require_internal_key
def crystal_codes_file_get(guild_id, name):
    doc = crystal_codes_files.find_one({"guild_id": guild_id, "name": name})
    if not doc:
        return jsonify({"ok": False, "error": "arquivo não encontrado"}), 404
    return jsonify({"ok": True, "name": name, "content": doc.get("content", "")})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/files/<path:name>/save", methods=["POST"])
@require_internal_key
def crystal_codes_file_save(guild_id, name):
    data = request.get_json(force=True)

    if not _cc_valid_filename(name):
        return jsonify({
            "ok": False,
            "error": "Nome de arquivo inválido. Use letras/números/-/_ terminando em .cc",
        }), 400

    content = data.get("content", "")
    if len(content.encode("utf-8")) > MAX_CRYSTAL_CODES_FILE_SIZE:
        return jsonify({"ok": False, "error": "Arquivo grande demais (máx. ~60KB)."}), 400

    existing = crystal_codes_files.find_one({"guild_id": guild_id, "name": name})
    if not existing and crystal_codes_files.count_documents({"guild_id": guild_id}) >= MAX_CRYSTAL_CODES_FILES_PER_GUILD:
        return jsonify({
            "ok": False,
            "error": f"Limite de {MAX_CRYSTAL_CODES_FILES_PER_GUILD} arquivos atingido.",
        }), 400

    crystal_codes_files.update_one(
        {"guild_id": guild_id, "name": name},
        {"$set": {"content": content, "updated_at": int(time.time())}},
        upsert=True,
    )
    uid, uname = _dash_user(data)
    acao = "editou" if existing else "criou"
    registrar_log_dashboard("crystal_codes_file", uname, uid, f'{acao} o arquivo "{name}"', guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/files/<path:name>", methods=["DELETE"])
@require_internal_key
def crystal_codes_file_delete(guild_id, name):
    res = crystal_codes_files.delete_one({"guild_id": guild_id, "name": name})
    if res.deleted_count == 0:
        return jsonify({"ok": False, "error": "arquivo não encontrado"}), 404
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/crystal-codes/files/bulk-import", methods=["POST"])
@require_internal_key
def crystal_codes_files_bulk_import(guild_id):
    data = request.get_json(force=True)
    files = data.get("files") or {}
    imported = 0
    now = int(time.time())
    existing_count = crystal_codes_files.count_documents({"guild_id": guild_id})

    for name, content in files.items():
        if not _cc_valid_filename(name):
            continue
        if len(content.encode("utf-8")) > MAX_CRYSTAL_CODES_FILE_SIZE:
            continue
        already = crystal_codes_files.find_one({"guild_id": guild_id, "name": name})
        if not already and existing_count + imported >= MAX_CRYSTAL_CODES_FILES_PER_GUILD:
            continue
        crystal_codes_files.update_one(
            {"guild_id": guild_id, "name": name},
            {"$set": {"content": content, "updated_at": now}},
            upsert=True,
        )
        imported += 1

    uid, uname = _dash_user(data)
    registrar_log_dashboard(
        "crystal_codes_import", uname, uid,
        f"importou {imported} arquivo(s) via .zip", guild_id,
    )
    return jsonify({"ok": True, "imported": imported})


# ─── API PÚBLICA /v1 — autenticada com "Authorization: Bearer <crystal_key>" ──
# Esta é a API de verdade que devs externos usam com sua Crystal Key. Fica
# deliberadamente pequena e somente-leitura — endpoints novos podem ser
# adicionados aqui conforme a documentação for crescendo.

def require_crystal_key(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify({
                "ok": False,
                "error": "Cabeçalho Authorization ausente. Use: Authorization: Bearer SUA_CRYSTAL_KEY",
            }), 401

        raw_key = auth.removeprefix("Bearer ").strip()
        key_doc = crystal_keys.find_one({"key_hash": _hash_key(raw_key), "revoked": {"$ne": True}})
        if not key_doc:
            return jsonify({"ok": False, "error": "Crystal Key inválida ou revogada."}), 401

        crystal_keys.update_one(
            {"_id": key_doc["_id"]},
            {"$set": {"last_used_at": int(time.time())}, "$inc": {"requests_count": 1}},
        )
        request.crystal_key_user_id = key_doc["user_id"]
        return f(*args, **kwargs)
    return decorated


@app.route("/v1/stats")
@require_crystal_key
def v1_stats():
    st = _get_bot_status()
    return jsonify({
        "ok": True,
        "ready": st.get("ready", False),
        "users": st.get("users", 0),
        "servers": st.get("servers", 0),
        "commands": st.get("commands_count", 0),
    })


@app.route("/v1/commands")
@require_crystal_key
def v1_commands():
    st = _get_bot_status()
    return jsonify({"ok": True, "commands": st.get("commands", [])})


@app.route("/v1/guild/<int:guild_id>")
@require_crystal_key
def v1_guild(guild_id):
    st = _get_bot_status()
    guild = next((g for g in st.get("guilds", []) if g["id"] == str(guild_id)), None)
    if not guild:
        return jsonify({"ok": False, "error": "O Crystal não está nesse servidor."}), 404
    return jsonify({"ok": True, "guild": guild})


@app.route("/v1/economy/<int:user_id>")
@require_crystal_key
def v1_economy(user_id):
    u = economy.find_one({"user_id": user_id})
    if not u:
        return jsonify({"ok": True, "user_id": user_id, "wallet": 0, "streak": 0})
    return jsonify({
        "ok": True,
        "user_id": user_id,
        "wallet": u.get("wallet", 0),
        "streak": u.get("streak", 0),
    })


@app.route("/v1/xp/<int:guild_id>/<int:user_id>")
@require_crystal_key
def v1_xp(guild_id, user_id):
    u = xp_users.find_one({"guild_id": guild_id, "user_id": user_id})
    total_xp = u.get("total_xp", 0) if u else 0
    return jsonify({
        "ok": True,
        "guild_id": guild_id,
        "user_id": user_id,
        "total_xp": total_xp,
        "level": total_xp // 1000,
    })

# ─── LOGS DE AUDITORIA DA DASHBOARD ─────────────────────────────────────────

def registrar_log_dashboard(action, user_name, user_id, details, guild_id=None):
    """Envia o log de alteração da Dashboard para o bot."""
    try:
        payload = {
            "action": action,
            "user_name": user_name,
            "user_id": user_id,
            "details": details,
            "guild_id": guild_id,
        }

        r = http_requests.post(
            "https://bot.crystalbot.xyz/dashboard-log",
            json=payload,
            headers={"X-Internal-Key": INTERNAL_API_KEY},
            timeout=5,
        )

        print(f"[DASH LOG] {r.status_code} - {r.text}")

    except Exception as e:
        print(f"[ERRO LOG COG]: {e}")


# ─── PAINEL ADMIN (admin.crystalbot.xyz) ─────────────────────────────────────
# Endpoints usados só pelo serviço `admin`. Continuam atrás do X-Internal-Key
# (rede interna) — quem decide se o usuário logado é dev é o serviço `admin`,
# chamando /internal/admin/check-dev antes de liberar qualquer página.

def _day_start_ts() -> float:
    """Timestamp (epoch) do início do dia atual, no fuso America/Sao_Paulo."""
    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    inicio = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    return inicio.timestamp()


@app.route("/internal/admin/check-dev")
@require_internal_key
def admin_check_dev():
    try:
        user_id = int(request.args.get("user_id", ""))
    except ValueError:
        return jsonify({"ok": True, "is_dev": False})
    is_dev = devs.find_one({"user_id": user_id}) is not None
    return jsonify({"ok": True, "is_dev": is_dev})


@app.route("/internal/admin/overview")
@require_internal_key
def admin_overview():
    st = _get_bot_status()
    hoje = _day_start_ts()

    comandos_hoje = logs.count_documents({"tipo": "command", "timestamp": {"$gte": hoje}})
    comandos_total = logs.count_documents({"tipo": "command"})
    usuarios_hoje = logs.count_documents({"tipo": "user_new", "timestamp": {"$gte": hoje}})
    servidores_hoje = logs.count_documents({"tipo": "guild_join", "timestamp": {"$gte": hoje}})

    return jsonify({
        "ok": True,
        "comandos_hoje": comandos_hoje,
        "comandos_total": comandos_total,
        "usuarios_hoje": usuarios_hoje,
        "usuarios_total": known_users.count_documents({}),
        "servidores_hoje": servidores_hoje,
        "servidores_total": st.get("servers", 0),
    })


# ─── LOGS (com filtro por servidor/usuário) ─────────────────────────────────

@app.route("/internal/admin/logs")
@require_internal_key
def admin_logs():
    tipo = request.args.get("tipo", "").strip()
    guild_id = request.args.get("guild_id", "").strip()
    user_id = request.args.get("user_id", "").strip()
    busca = request.args.get("q", "").strip()
    try:
        page = max(int(request.args.get("page", 1)), 1)
    except (TypeError, ValueError):
        page = 1
    per_page = 30

    query = {}
    if tipo:
        query["tipo"] = tipo
    if guild_id:
        try:
            query["guild_id"] = int(guild_id)
        except ValueError:
            pass
    if user_id:
        try:
            query["user_id"] = int(user_id)
        except ValueError:
            pass
    if busca:
        query["$or"] = [
            {"guild_name": {"$regex": re.escape(busca), "$options": "i"}},
            {"username": {"$regex": re.escape(busca), "$options": "i"}},
        ]

    total = logs.count_documents(query)
    docs = list(
        logs.find(query)
        .sort("timestamp", -1)
        .skip((page - 1) * per_page)
        .limit(per_page)
    )
    for d in docs:
        d["_id"] = str(d["_id"])

    return jsonify({"ok": True, "logs": docs, "total": total, "page": page, "per_page": per_page})


# ─── BUSCA (autocomplete — aceita ID ou nome de usuário) ────────────────────

@app.route("/internal/admin/search/users")
@require_internal_key
def admin_search_users():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify({"ok": True, "results": []})

    query = {"username": {"$regex": re.escape(q), "$options": "i"}}
    if q.isdigit():
        query = {"$or": [{"user_id": int(q)}, query]}

    docs = list(known_users.find(query).limit(10))
    return jsonify({"ok": True, "results": [
        {"user_id": d["user_id"], "username": d.get("username", "Desconhecido"), "avatar": d.get("avatar")}
        for d in docs
    ]})


@app.route("/internal/admin/search/servers")
@require_internal_key
def admin_search_servers():
    q = request.args.get("q", "").strip()
    st = _get_bot_status()
    guilds = st.get("guilds", [])
    if not q:
        return jsonify({"ok": True, "results": guilds[:10]})

    ql = q.lower()
    results = [g for g in guilds if q == str(g["id"]) or ql in g["name"].lower()][:10]
    return jsonify({"ok": True, "results": results})


# ─── BANIMENTOS ──────────────────────────────────────────────────────────────

@app.route("/internal/admin/bans/overview")
@require_internal_key
def admin_bans_overview():
    return jsonify({
        "ok": True,
        "usuarios_banidos": banned_users.count_documents({}),
        "servidores_banidos": banned_servers.count_documents({}),
    })


@app.route("/internal/admin/bans/users")
@require_internal_key
def admin_bans_users_list():
    q = request.args.get("q", "").strip().lower()
    result = []
    for d in banned_users.find({}):
        uid = d["user_id"]
        ku = known_users.find_one({"user_id": uid}) or {}
        username = ku.get("username", "Desconhecido")
        if q and q not in username.lower() and q != str(uid):
            continue
        result.append({"user_id": uid, "username": username, "avatar": ku.get("avatar")})
    return jsonify({"ok": True, "banned": result})


@app.route("/internal/admin/bans/servers")
@require_internal_key
def admin_bans_servers_list():
    q = request.args.get("q", "").strip().lower()
    st = _get_bot_status()
    guilds_by_id = {g["id"]: g for g in st.get("guilds", [])}
    result = []
    for d in banned_servers.find({}):
        sid = d["server_id"]
        g = guilds_by_id.get(str(sid))
        name = g["name"] if g else "Desconhecido (bot não está mais lá)"
        if q and q not in name.lower() and q != str(sid):
            continue
        result.append({
            "server_id": sid,
            "name": name,
            "member_count": g.get("member_count") if g else None,
        })
    return jsonify({"ok": True, "banned": result})


@app.route("/internal/admin/bans/user", methods=["POST"])
@require_internal_key
def admin_ban_user_toggle():
    data = request.get_json(force=True)
    user_id = data.get("user_id")
    action = data.get("action")
    if not isinstance(user_id, int):
        return jsonify({"ok": False, "error": "user_id inválido"}), 400
    if action == "ban":
        banned_users.update_one({"user_id": user_id}, {"$set": {"user_id": user_id}}, upsert=True)
    elif action == "unban":
        banned_users.delete_one({"user_id": user_id})
    else:
        return jsonify({"ok": False, "error": "action inválida"}), 400
    return jsonify({"ok": True})


@app.route("/internal/admin/bans/server", methods=["POST"])
@require_internal_key
def admin_ban_server_toggle():
    data = request.get_json(force=True)
    server_id = data.get("server_id")
    action = data.get("action")
    if not isinstance(server_id, int):
        return jsonify({"ok": False, "error": "server_id inválido"}), 400
    if action == "ban":
        banned_servers.update_one({"server_id": server_id}, {"$set": {"server_id": server_id}}, upsert=True)
    elif action == "unban":
        banned_servers.delete_one({"server_id": server_id})
    else:
        return jsonify({"ok": False, "error": "action inválida"}), 400
    return jsonify({"ok": True})


# ─── ECONOMIA ────────────────────────────────────────────────────────────────

@app.route("/internal/admin/economy/top")
@require_internal_key
def admin_economy_top():
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 200))
    except (TypeError, ValueError):
        limit = 50
    docs = list(economy.find({}).sort("wallet", -1).limit(limit))
    result = []
    for d in docs:
        ku = known_users.find_one({"user_id": d["user_id"]}) or {}
        result.append({
            "user_id": d["user_id"],
            "username": ku.get("username", "Desconhecido"),
            "avatar": ku.get("avatar"),
            "wallet": d.get("wallet", 0),
        })
    return jsonify({"ok": True, "ranking": result})


@app.route("/internal/admin/economy/search")
@require_internal_key
def admin_economy_search():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify({"ok": True, "results": []})
    query = {"username": {"$regex": re.escape(q), "$options": "i"}}
    if q.isdigit():
        query = {"$or": [{"user_id": int(q)}, query]}
    result = []
    for ku in known_users.find(query).limit(10):
        d = economy.find_one({"user_id": ku["user_id"]}) or {}
        result.append({
            "user_id": ku["user_id"],
            "username": ku.get("username", "Desconhecido"),
            "avatar": ku.get("avatar"),
            "wallet": d.get("wallet", 0),
        })
    return jsonify({"ok": True, "results": result})


@app.route("/internal/admin/economy/edit", methods=["POST"])
@require_internal_key
def admin_economy_edit():
    data = request.get_json(force=True)
    user_id = data.get("user_id")
    modo = data.get("modo")
    quantidade = data.get("quantidade")
    if not isinstance(user_id, int) or not isinstance(quantidade, int):
        return jsonify({"ok": False, "error": "dados inválidos"}), 400

    doc = economy.find_one({"user_id": user_id})
    if not doc:
        economy.insert_one({"user_id": user_id, "wallet": 0, "last_daily": 0, "last_work": 0})
        doc = {"wallet": 0}

    if modo == "adicionar":
        economy.update_one({"user_id": user_id}, {"$inc": {"wallet": quantidade}})
    elif modo == "remover":
        nova = max(0, doc.get("wallet", 0) - quantidade)
        economy.update_one({"user_id": user_id}, {"$set": {"wallet": nova}})
    elif modo == "sobrepor":
        economy.update_one({"user_id": user_id}, {"$set": {"wallet": quantidade}})
    else:
        return jsonify({"ok": False, "error": "modo inválido"}), 400

    atualizado = economy.find_one({"user_id": user_id})
    return jsonify({"ok": True, "wallet": atualizado.get("wallet", 0)})


# ─── VIPS (Premium pessoal — espelha *cmdadmin addkey/removerkey) ───────────

@app.route("/internal/admin/vips/list")
@require_internal_key
def admin_vips_list():
    ordem = request.args.get("ordem", "desc")
    agora = int(time.time())
    result = []
    for d in users.find({"premium_until": {"$gt": agora}}):
        ku = known_users.find_one({"user_id": d["user_id"]}) or {}
        result.append({
            "user_id": d["user_id"],
            "username": ku.get("username", "Desconhecido"),
            "avatar": ku.get("avatar"),
            "premium_until": d["premium_until"],
            "segundos_restantes": d["premium_until"] - agora,
        })
    result.sort(key=lambda x: x["segundos_restantes"], reverse=(ordem != "asc"))
    return jsonify({"ok": True, "vips": result})


@app.route("/internal/admin/vips/add", methods=["POST"])
@require_internal_key
def admin_vips_add():
    data = request.get_json(force=True)
    user_id = data.get("user_id")
    dias = data.get("dias")
    if not isinstance(user_id, int) or not isinstance(dias, int) or dias <= 0:
        return jsonify({"ok": False, "error": "dados inválidos"}), 400

    agora = int(time.time())
    segundos = dias * 86400
    doc = users.find_one({"user_id": user_id})
    novo = (doc["premium_until"] + segundos) if (doc and doc.get("premium_until", 0) > agora) else (agora + segundos)
    users.update_one({"user_id": user_id}, {"$set": {"premium_until": novo}}, upsert=True)
    return jsonify({"ok": True, "premium_until": novo})


@app.route("/internal/admin/vips/remove", methods=["POST"])
@require_internal_key
def admin_vips_remove():
    data = request.get_json(force=True)
    user_id = data.get("user_id")
    if not isinstance(user_id, int):
        return jsonify({"ok": False, "error": "user_id inválido"}), 400
    users.update_one({"user_id": user_id}, {"$set": {"premium_until": 0}})
    cascade = config_servidores.update_many(
        {"premium_ativado_por": user_id, "premium_ativo": True},
        {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
    )
    return jsonify({"ok": True, "servidores_afetados": cascade.modified_count})


# ─── SERVIDORES (por cluster: crystal / arcane — via INSTANCE) ──────────

@app.route("/internal/admin/servers/list")
@require_internal_key
def admin_servers_list():
    q = request.args.get("q", "").strip().lower()
    clusters = []
    for doc in bot_status.find({"_id": {"$regex": "^status:"}}):
        instance_id = doc["_id"].replace("status:", "")
        guilds = doc.get("guilds", [])
        filtrados = (
            [g for g in guilds if q == str(g["id"]) or q in g["name"].lower()]
            if q else guilds
        )
        clusters.append({
            "cluster": instance_id,
            "total": len(guilds),
            "servidores": filtrados,
        })
    return jsonify({"ok": True, "clusters": clusters})



# ── Mensagens automáticas · Backups · Jobs (dashboard → bot) ─────────────────
def _automsg_publica(d: dict) -> dict:
    emb = d.get("embed")
    if emb is None:   # formato antigo
        emb = {"title": d.get("nome", ""), "description": d.get("conteudo", ""), "color": d.get("cor") or "#5865F2"}
    return {
        "nome": d["nome"], "canal_id": str(d.get("canal_id") or ""), "intervalo": d.get("intervalo", 60),
        "ativo": bool(d.get("ativo")), "modo": d.get("modo") or "embed", "texto": d.get("texto", ""),
        "embed": {k: emb.get(k, "") for k in ("title", "description", "color", "footer", "thumbnail", "image")},
    }


@app.route("/internal/guild/<int:guild_id>/x/automsgs", methods=["GET"])
@require_internal_key
def x_automsgs_list(guild_id):
    docs = list(mensagens_auto.find({"guild_id": guild_id}).sort("nome", 1).limit(100))
    return jsonify({
        "mensagens": [_automsg_publica(d) for d in docs],
        "limite": MAX_AUTOMSG_PREMIUM if _is_guild_premium(guild_id) else MAX_AUTOMSG_FREE,
    })


@app.route("/internal/guild/<int:guild_id>/x/automsgs", methods=["POST"])
@require_internal_key
def x_automsgs_save(guild_id):
    d = request.get_json(force=True) or {}
    nome = (d.get("nome") or "").strip()[:100]
    original = (d.get("original") or "").strip()[:100]
    if not nome:
        return jsonify({"error": "Dê um nome para a mensagem."}), 400
    try:
        canal_id = int(d.get("canal_id"))
        intervalo = int(d.get("intervalo"))
    except (TypeError, ValueError):
        return jsonify({"error": "Escolha um canal e um intervalo válido."}), 400
    if intervalo < 1 or intervalo > 43200:
        return jsonify({"error": "O intervalo deve ficar entre 1 e 43200 minutos."}), 400
    modo = d.get("modo") if d.get("modo") in ("text", "embed", "both") else "embed"
    texto = (d.get("texto") or "")[:2000]
    emb = d.get("embed") or {}
    embed = {k: str(emb.get(k) or "")[:4000 if k == "description" else 512] for k in
             ("title", "description", "color", "footer", "thumbnail", "image")}
    if modo in ("text", "both") and not texto.strip() and modo == "text":
        return jsonify({"error": "Escreva o texto da mensagem."}), 400
    if modo in ("embed", "both") and not (embed["title"] or embed["description"] or embed["image"]):
        if modo == "embed" or not texto.strip():
            return jsonify({"error": "O embed precisa de título, descrição ou imagem."}), 400

    alvo = original or nome
    existente = mensagens_auto.find_one({"guild_id": guild_id, "nome": alvo})
    if not existente:
        limite = MAX_AUTOMSG_PREMIUM if _is_guild_premium(guild_id) else MAX_AUTOMSG_FREE
        if mensagens_auto.count_documents({"guild_id": guild_id}) >= limite:
            return jsonify({"error": f"Limite de {limite} mensagens automáticas atingido."
                            + ("" if _is_guild_premium(guild_id) else " Ative o Premium de Servidor para subir o limite.")}), 400
    if nome != alvo and mensagens_auto.find_one({"guild_id": guild_id, "nome": nome}):
        return jsonify({"error": "Já existe uma mensagem com esse nome."}), 400

    novo = {"nome": nome, "canal_id": canal_id, "intervalo": intervalo, "modo": modo,
            "texto": texto, "embed": embed, "ativo": bool(d.get("ativo"))}
    mensagens_auto.update_one({"guild_id": guild_id, "nome": alvo},
                              {"$set": novo, "$setOnInsert": {"ultimo_envio": None},
                               "$unset": {"conteudo": "", "cor": ""}}, upsert=True)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/x/automsgs/<path:nome>", methods=["DELETE"])
@require_internal_key
def x_automsgs_delete(guild_id, nome):
    r = mensagens_auto.delete_one({"guild_id": guild_id, "nome": nome})
    return jsonify({"ok": bool(r.deleted_count)})


@app.route("/internal/guild/<int:guild_id>/x/automsgs/<path:nome>/toggle", methods=["POST"])
@require_internal_key
def x_automsgs_toggle(guild_id, nome):
    d = mensagens_auto.find_one({"guild_id": guild_id, "nome": nome})
    if not d:
        return jsonify({"error": "Mensagem não encontrada."}), 404
    mensagens_auto.update_one({"_id": d["_id"]}, {"$set": {"ativo": not d.get("ativo")}})
    return jsonify({"ok": True, "ativo": not d.get("ativo")})


@app.route("/internal/guild/<int:guild_id>/x/backups", methods=["GET"])
@require_internal_key
def x_backups_list(guild_id):
    docs = list(server_backups_col.find({"guild_id": guild_id}, {"data": 0}).sort("criado_em", -1).limit(30))
    premium = _is_guild_premium(guild_id)
    return jsonify({
        "backups": [{"nome": d["nome"], "criado_em": d.get("criado_em", 0), "automatico": bool(d.get("automatico"))} for d in docs],
        "limite": MAX_BACKUPS_PREMIUM if premium else MAX_BACKUPS_FREE,
    })


@app.route("/internal/guild/<int:guild_id>/x/backups/<path:nome>", methods=["DELETE"])
@require_internal_key
def x_backups_delete(guild_id, nome):
    r = server_backups_col.delete_one({"guild_id": guild_id, "nome": nome})
    return jsonify({"ok": bool(r.deleted_count)})


def _cc_console(guild_id, nivel, texto):
    try:
        crystal_codes_console.insert_one({"guild_id": guild_id, "ts": int(time.time()), "nivel": nivel,
                                          "modulo": "painel", "texto": texto[:500]})
    except Exception:
        pass


@app.route("/internal/guild/<int:guild_id>/x/cc/console", methods=["GET"])
@require_internal_key
def x_cc_console(guild_id):
    docs = list(crystal_codes_console.find({"guild_id": guild_id}).sort("ts", -1).limit(200))
    docs.reverse()
    return jsonify({"linhas": [{"ts": d["ts"], "nivel": d.get("nivel", "log"), "modulo": d.get("modulo", ""),
                                "texto": d.get("texto", "")} for d in docs]})


@app.route("/internal/guild/<int:guild_id>/x/cc/console", methods=["DELETE"])
@require_internal_key
def x_cc_console_clear(guild_id):
    crystal_codes_console.delete_many({"guild_id": guild_id})
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/x/cc/stats", methods=["GET"])
@require_internal_key
def x_cc_stats(guild_id):
    cfg = config_servidores.find_one({"guild_id": guild_id}) or {}
    ontem = int(time.time()) - 86400
    base = {"guild_id": guild_id, "ts": {"$gte": ontem}}
    ultimo = crystal_codes_console.find_one({"guild_id": guild_id, "nivel": "ok", "texto": {"$regex": "^▶"}},
                                            sort=[("ts", -1)])
    return jsonify({
        "enabled": bool(cfg.get("crystal_codes_enabled", False)),
        "arquivos": crystal_codes_files.count_documents({"guild_id": guild_id}),
        "tokens": crystal_codes_tokens.count_documents({"guild_id": guild_id, "revoked": {"$ne": True}}),
        "variaveis": crystal_codes_globals.count_documents({"guild_id": guild_id}),
        "eventos_24h": crystal_codes_console.count_documents({**base, "texto": {"$regex": "^⚡"}}),
        "erros_24h": crystal_codes_console.count_documents({**base, "nivel": "erro"}),
        "carregado_em": (ultimo or {}).get("ts"),
    })


@app.route("/internal/guild/<int:guild_id>/x/cc/vars", methods=["GET"])
@require_internal_key
def x_cc_vars(guild_id):
    docs = list(crystal_codes_globals.find({"guild_id": guild_id}).sort("name", 1).limit(200))
    return jsonify({"vars": [{"name": d["name"], "value": d.get("value")} for d in docs]})


def _valor_cc_ok(v):
    if v is None or isinstance(v, (str, int, float, bool)):
        return True
    return isinstance(v, list) and all(_valor_cc_ok(i) for i in v)


@app.route("/internal/guild/<int:guild_id>/x/cc/vars", methods=["POST"])
@require_internal_key
def x_cc_vars_set(guild_id):
    d = request.get_json(force=True) or {}
    nome = (d.get("name") or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,39}", nome):
        return jsonify({"error": "Nome inválido (letras, números e _; máx. 40)."}), 400
    valor = d.get("value")
    if not _valor_cc_ok(valor) or len(json.dumps(valor, default=str)) > 4000:
        return jsonify({"error": "Valor inválido (texto, número, verdadeiro/falso ou lista; máx. 4000 caracteres)."}), 400
    if not crystal_codes_globals.find_one({"guild_id": guild_id, "name": nome}) \
            and crystal_codes_globals.count_documents({"guild_id": guild_id}) >= 200:
        return jsonify({"error": "Limite de 200 variáveis."}), 400
    crystal_codes_globals.update_one({"guild_id": guild_id, "name": nome}, {"$set": {"value": valor}}, upsert=True)
    uid, uname = _dash_user(d)
    registrar_log_dashboard("crystal_codes_var", uname, uid, f'definiu a variável global "{nome}"', guild_id)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/x/cc/vars/<nome>", methods=["DELETE"])
@require_internal_key
def x_cc_vars_del(guild_id, nome):
    r = crystal_codes_globals.delete_one({"guild_id": guild_id, "name": nome})
    return jsonify({"ok": bool(r.deleted_count)})


@app.route("/internal/guild/<int:guild_id>/x/jobs", methods=["POST"])
@require_internal_key
def x_jobs_create(guild_id):
    d = request.get_json(force=True) or {}
    tipo = d.get("tipo")
    if tipo not in ("backup_create", "backup_restore", "automsg_teste", "cc_restart", "cc_validar", "flow_reload", "raid_lockdown_on", "raid_lockdown_off"):
        return jsonify({"error": "Tipo inválido."}), 400
    nome = (d.get("nome") or "").strip()[:100]
    if tipo.startswith("cc_"):
        nome = nome or ("Reinício" if tipo == "cc_restart" else "Validação")
    if tipo == "flow_reload":
        nome = nome or "painel"
    if tipo.startswith("raid_"):
        nome = nome or "painel"
    if not nome:
        return jsonify({"error": "Informe o nome."}), 400
    if tipo == "backup_restore" and (d.get("confirmacao") or "").strip() != nome:
        return jsonify({"error": "Confirmação incorreta: digite o nome exato do backup."}), 400
    if dashboard_jobs.find_one({"guild_id": guild_id, "status": {"$in": ["pending", "running"]},
                                "tipo": {"$in": ["backup_create", "backup_restore"]}}) and tipo.startswith("backup_"):
        return jsonify({"error": "Já existe um backup em andamento neste servidor."}), 409
    dashboard_jobs.delete_many({"criado_em": {"$lt": int(time.time()) - 86400}})   # limpeza
    r = dashboard_jobs.insert_one({
        "guild_id": guild_id, "tipo": tipo, "nome": nome, "user_id": d.get("_user_id"),
        "status": "pending", "criado_em": int(time.time()),
    })
    return jsonify({"ok": True, "job_id": str(r.inserted_id)})


@app.route("/internal/guild/<int:guild_id>/x/jobs/<job_id>", methods=["GET"])
@require_internal_key
def x_jobs_status(guild_id, job_id):
    from bson import ObjectId
    try:
        j = dashboard_jobs.find_one({"_id": ObjectId(job_id), "guild_id": guild_id})
    except Exception:
        j = None
    if not j:
        return jsonify({"error": "Job não encontrado."}), 404
    status, msg = j["status"], j.get("mensagem", "")
    if status == "pending" and int(time.time()) - j.get("criado_em", 0) > 90:
        status, msg = "erro", "O bot não respondeu. Ele está online e neste servidor?"
        dashboard_jobs.update_one({"_id": j["_id"], "status": "pending"}, {"$set": {"status": "erro", "mensagem": msg}})
    return jsonify({"status": status, "mensagem": msg})


# ─── CRYSTAL FLOW (editor visual em blocos) ───────────────────────────────────
# O editor (Blockly) roda no navegador; aqui só guardamos o JSON do workspace.
# Quem executa é o bot (cogs/crystal_flow.py), que recarrega a cada ~30s ou
# na hora via job `flow_reload`.
from crystalflow import spec as _flow_spec

MAX_FLOW_PROJETOS = 10
MAX_FLOW_BYTES = 600_000
_FLOW_NOME = re.compile(r"^[\w\- ]{1,40}$", re.UNICODE)


def _ticket_reload(guild_id, user_id=None):
    """Pede ao bot para reconectar os botões/menu dos painéis de ticket (views persistentes)."""
    try:
        dashboard_jobs.insert_one({"guild_id": guild_id, "tipo": "ticket_reload", "nome": "painel", "user_id": user_id,
                                   "status": "pending", "criado_em": int(time.time())})
    except Exception:
        pass


def _flow_reload(guild_id, user_id=None):
    try:
        dashboard_jobs.insert_one({"guild_id": guild_id, "tipo": "flow_reload", "nome": "painel", "user_id": user_id,
                                   "status": "pending", "criado_em": int(time.time())})
    except Exception:
        pass


def _flow_console(guild_id, nivel, texto):
    try:
        crystal_flow_console.insert_one({"guild_id": guild_id, "ts": int(time.time()), "nivel": nivel,
                                         "fluxo": "painel", "texto": texto[:500]})
    except Exception:
        pass


@app.route("/internal/guild/<int:guild_id>/x/flow/spec", methods=["GET"])
@require_internal_key
def x_flow_spec(guild_id):
    return jsonify(_flow_spec.editor_payload())


@app.route("/internal/guild/<int:guild_id>/x/flow/projects", methods=["GET"])
@require_internal_key
def x_flow_list(guild_id):
    docs = list(crystal_flow_projects.find({"guild_id": guild_id}, {"workspace": 0}).sort("name", 1))
    return jsonify({"projetos": [{"name": d["name"], "enabled": bool(d.get("enabled")),
                                  "updated_at": d.get("updated_at", 0), "updated_by": d.get("updated_by", "")}
                                 for d in docs], "limite": MAX_FLOW_PROJETOS})


@app.route("/internal/guild/<int:guild_id>/x/flow/projects/<path:nome>", methods=["GET"])
@require_internal_key
def x_flow_get(guild_id, nome):
    d = crystal_flow_projects.find_one({"guild_id": guild_id, "name": nome})
    if not d:
        return jsonify({"error": "Projeto não encontrado."}), 404
    return jsonify({"name": d["name"], "enabled": bool(d.get("enabled")), "workspace": d.get("workspace") or {},
                    "updated_at": d.get("updated_at", 0)})


@app.route("/internal/guild/<int:guild_id>/x/flow/projects/<path:nome>", methods=["POST"])
@require_internal_key
def x_flow_save(guild_id, nome):
    data = request.get_json(force=True) or {}
    nome = nome.strip()
    if not _FLOW_NOME.match(nome):
        return jsonify({"error": "Nome inválido (use letras, números, espaço, - e _; até 40)."}), 400
    ws = data.get("workspace")
    if len(json.dumps(ws or {}).encode("utf-8")) > MAX_FLOW_BYTES:
        return jsonify({"error": "Projeto grande demais (máx. ~600KB)."}), 400
    erros = _flow_spec.validar_workspace(ws)
    if erros:
        return jsonify({"error": "Projeto inválido: " + "; ".join(erros[:3])}), 400
    existe = crystal_flow_projects.find_one({"guild_id": guild_id, "name": nome}, {"_id": 1})
    if not existe and crystal_flow_projects.count_documents({"guild_id": guild_id}) >= MAX_FLOW_PROJETOS:
        return jsonify({"error": f"Limite de {MAX_FLOW_PROJETOS} projetos atingido."}), 400
    uid, uname = _dash_user(data)
    upd = {"workspace": ws, "updated_at": int(time.time()), "updated_by": uname or uid or ""}
    if "enabled" in data:
        upd["enabled"] = bool(data["enabled"])
    op = {"$set": upd}
    if "enabled" not in data:
        op["$setOnInsert"] = {"enabled": False}
    crystal_flow_projects.update_one({"guild_id": guild_id, "name": nome}, op, upsert=True)
    registrar_log_dashboard("crystal_flow", uname, uid, f'{"editou" if existe else "criou"} o fluxo "{nome}"', guild_id)
    _flow_reload(guild_id, uid)
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/x/flow/projects/<path:nome>/toggle", methods=["POST"])
@require_internal_key
def x_flow_toggle(guild_id, nome):
    data = request.get_json(force=True) or {}
    ligar = bool(data.get("enabled"))
    r = crystal_flow_projects.update_one({"guild_id": guild_id, "name": nome}, {"$set": {"enabled": ligar}})
    if not r.matched_count:
        return jsonify({"error": "Projeto não encontrado."}), 404
    uid, uname = _dash_user(data)
    registrar_log_dashboard("crystal_flow", uname, uid, f'{"ligou" if ligar else "desligou"} o fluxo "{nome}"', guild_id)
    _flow_console(guild_id, "info", f'{"▶ Ligar" if ligar else "■ Desligar"} "{nome}" solicitado por {uname or "painel"}.')
    _flow_reload(guild_id, uid)
    return jsonify({"ok": True, "enabled": ligar})


@app.route("/internal/guild/<int:guild_id>/x/flow/projects/<path:nome>", methods=["DELETE"])
@require_internal_key
def x_flow_delete(guild_id, nome):
    r = crystal_flow_projects.delete_one({"guild_id": guild_id, "name": nome})
    if r.deleted_count:
        registrar_log_dashboard("crystal_flow", None, None, f'apagou o fluxo "{nome}"', guild_id)
        _flow_reload(guild_id)
    return jsonify({"ok": bool(r.deleted_count)})


@app.route("/internal/guild/<int:guild_id>/x/flow/console", methods=["GET"])
@require_internal_key
def x_flow_console(guild_id):
    docs = list(crystal_flow_console.find({"guild_id": guild_id}).sort("ts", -1).limit(200))
    docs.reverse()
    return jsonify({"linhas": [{"ts": d["ts"], "nivel": d.get("nivel", "log"), "fluxo": d.get("fluxo", ""),
                                "texto": d.get("texto", "")} for d in docs]})


@app.route("/internal/guild/<int:guild_id>/x/flow/console", methods=["DELETE"])
@require_internal_key
def x_flow_console_clear(guild_id):
    crystal_flow_console.delete_many({"guild_id": guild_id})
    return jsonify({"ok": True})


@app.route("/internal/guild/<int:guild_id>/x/flow/vars", methods=["GET"])
@require_internal_key
def x_flow_vars(guild_id):
    docs = list(crystal_flow_vars.find({"guild_id": guild_id}).sort("name", 1).limit(300))
    return jsonify({"vars": [{"name": d["name"], "value": d.get("value")} for d in docs]})


@app.route("/internal/guild/<int:guild_id>/x/flow/vars/<path:nome>", methods=["DELETE"])
@require_internal_key
def x_flow_var_delete(guild_id, nome):
    r = crystal_flow_vars.delete_one({"guild_id": guild_id, "name": nome})
    return jsonify({"ok": bool(r.deleted_count)})


# ─── MARKETPLACE (templates instaláveis) ──────────────────────────────────────
# Código em marketplace.py; registrado aqui no fim para enxergar todas as rotas
# internas que ele reaproveita para instalar (config, tickets, flow, .cc...).
import marketplace as _marketplace
_marketplace.register(
    app, require_internal_key=require_internal_key, is_guild_premium=_is_guild_premium,
    bot_headers=_bot_headers, discord_api=DISCORD_API, internal_key=INTERNAL_API_KEY,
    registrar_log=registrar_log_dashboard, dash_user=_dash_user,
)


import admin_extra as _admin_extra
_admin_extra.register(app, require_internal_key=require_internal_key, day_start_ts=_day_start_ts)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8001"))
    app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)
