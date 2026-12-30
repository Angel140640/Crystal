"""
Crystal Flow — blocos que falam com o Discord, o banco e a web.

Tudo aqui usa `rt.ctx` (preenchido pelo cog):
    bot, guild, interaction (ou None), resp (dict com "done"/"deferred")
e `rt.event` (dados do evento: member, channel, message_id, text, ...).
IDs de membros/canais/cargos circulam como números; qualquer bloco aceita
menção, ID ou nome (vazio = o do evento, quando faz sentido).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import aiohttp
import discord

from utils.db import (
    punicoes_log, warns, mod_config, xp_users, economy, prefixes,
    crystal_flow_member_vars,
)
from .engine import (
    A, F, FlowError, FlowLimit, num, txt, boo, humanizar, is_num,
)

PERIGOSAS = {"administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members",
             "kick_members", "manage_webhooks", "mention_everyone", "moderate_members",
             "manage_messages", "manage_nicknames", "manage_expressions"}
MENCOES = discord.AllowedMentions(everyone=False, roles=True, users=True, replied_user=False)
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
ESTILOS = {"primary": discord.ButtonStyle.primary, "secondary": discord.ButtonStyle.secondary,
           "success": discord.ButtonStyle.success, "danger": discord.ButtonStyle.danger}


# ──────────────────────────────────────────────────────────────────────────────
# resolução de alvos
# ──────────────────────────────────────────────────────────────────────────────

def _id(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and v == int(v):
        return int(v)
    m = re.fullmatch(r"\s*<[@#&!]*(\d{15,22})>\s*|\s*(\d{15,22})\s*", txt(v))
    return int(m.group(1) or m.group(2)) if m else None


def guild_(rt) -> discord.Guild:
    return rt.ctx["guild"]


async def r_member(rt, v, *, user_ok=False):
    """Membro (ou usuário, se user_ok). Vazio = membro do evento. None se não achar."""
    g = guild_(rt)
    if v is None or txt(v).strip() == "":
        v = rt.event.get("member")
    uid = _id(v)
    if uid:
        m = g.get_member(uid)
        if m:
            return m
        try:
            return await g.fetch_member(uid)
        except discord.HTTPException:
            pass
        if user_ok:
            try:
                return rt.ctx["bot"].get_user(uid) or await rt.ctx["bot"].fetch_user(uid)
            except discord.HTTPException:
                return None
        return None
    q = txt(v).strip().lstrip("@").lower()
    if not q:
        return None
    exatos = [m for m in g.members if q in (m.name.lower(), m.display_name.lower(), (m.global_name or "").lower())]
    if len(exatos) == 1:
        return exatos[0]
    if not exatos:
        try:
            achados = await g.query_members(query=q, limit=2)
        except Exception:
            achados = []
        if len(achados) == 1:
            return achados[0]
    return None


async def m_req(rt, v):
    m = await r_member(rt, v)
    if not m:
        raise FlowError(f"Membro não encontrado: {txt(v) or '(vazio)'}")
    return m


async def r_channel(rt, v, *, required=True):
    g = guild_(rt)
    if v is None or txt(v).strip() == "":
        v = rt.event.get("channel")
    cid = _id(v)
    ch = g.get_channel_or_thread(cid) if cid else None
    if ch is None and cid:
        try:
            ch = await g.fetch_channel(cid)
        except discord.HTTPException:
            ch = None
    if ch is None and not cid:
        q = txt(v).strip().lstrip("#").lower().replace(" ", "-")
        ch = next((c for c in g.channels if c.name.lower() == q), None) if q else None
    if ch is None and required:
        raise FlowError(f"Canal não encontrado: {txt(v) or '(vazio)'}")
    return ch


async def r_role(rt, v, *, required=True):
    g = guild_(rt)
    if v is None or txt(v).strip() == "":
        v = rt.event.get("role")
    rid = _id(v)
    r = g.get_role(rid) if rid else None
    if r is None and not rid:
        q = txt(v).strip().lstrip("@").lower()
        r = next((x for x in g.roles if x.name.lower() == q), None) if q else None
    if r is None and required:
        raise FlowError(f"Cargo não encontrado: {txt(v) or '(vazio)'}")
    return r


def _cor(v, padrao=None):
    t = txt(v).strip().lstrip("#")
    if not t:
        return padrao
    nomes = {"vermelho": 0xE74C3C, "azul": 0x3498DB, "verde": 0x2ECC71, "amarelo": 0xF1C40F, "roxo": 0x9B59B6,
             "rosa": 0xFF69B4, "laranja": 0xE67E22, "preto": 0x010101, "branco": 0xFFFFFF, "cinza": 0x95A5A6}
    if t.lower() in nomes:
        return discord.Colour(nomes[t.lower()])
    if re.fullmatch(r"[0-9a-fA-F]{6}", t):
        return discord.Colour(int(t, 16))
    raise FlowError(f"Cor inválida: {v!r} (use #RRGGBB).")


def _perms(v) -> list[str]:
    out = []
    validos = set(discord.Permissions.VALID_FLAGS)
    for p in re.split(r"[,\s;]+", txt(v)):
        p = p.strip().lower()
        if not p:
            continue
        if p not in validos:
            raise FlowError(f"Permissão desconhecida: {p}")
        out.append(p)
    return out


def _motivo(rt, m) -> str:
    return f"Crystal Flow ({rt.flow_nome or 'fluxo'}): {txt(m) or 'sem motivo'}"[:500]


async def _log_pun(rt, uid, tipo, motivo, duracao=None):
    try:
        await punicoes_log.insert_one({"guild_id": guild_(rt).id, "user_id": uid, "tipo": tipo,
                                       "motivo": txt(motivo) or "Não especificado", "moderador_id": rt.ctx["bot"].user.id,
                                       "ts": int(time.time()), "duracao": duracao, "via": "crystal_flow"})
    except Exception:
        pass


async def _discord(rt, coro):
    """Executa uma chamada ao Discord contando a ação e traduzindo erros."""
    rt.acao()
    try:
        return await coro
    except discord.Forbidden:
        raise FlowError("O Discord recusou (permissão ou hierarquia do bot).")
    except discord.NotFound:
        raise FlowError("Não encontrado no Discord (já apagado?).")
    except discord.HTTPException as e:
        raise FlowError(f"Erro do Discord ({e.status}): {str(e.text)[:120]}")


# ──────────────────────────────────────────────────────────────────────────────
# placeholders {membro} etc.
# ──────────────────────────────────────────────────────────────────────────────

def montar_fmt(rt):
    g = guild_(rt)

    def hook(k: str):
        e = rt.event
        tabela = {
            "membro": e.get("member_mention"), "membro.nome": e.get("member_name"), "membro.id": e.get("member"),
            "membro.tag": e.get("member_tag"), "membro.avatar": e.get("member_avatar"),
            "canal": f"<#{e['channel']}>" if e.get("channel") else None, "canal.nome": e.get("channel_name"),
            "canal.id": e.get("channel"), "servidor": g.name, "servidor.nome": g.name,
            "servidor.membros": g.member_count, "servidor.id": g.id,
            "mensagem": e.get("text"), "mensagem.id": e.get("message_id"), "mensagem.link": e.get("message_link"),
            "cargo": f"<@&{e['role']}>" if e.get("role") else None, "cargo.nome": e.get("role_name"),
            "motivo": e.get("reason"), "nivel": e.get("level"), "args": e.get("args"), "argumentos": e.get("args"),
            "emoji": e.get("emoji"), "dados": e.get("data"), "opcao": e.get("select_value"),
            "ticket": e.get("ticket_number"), "convite": e.get("invite"),
            "hora": datetime.now(timezone(timedelta(hours=-3))).strftime("%H:%M"),
            "data": datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y"),
        }
        v = tabela.get(k)
        return None if v is None else txt(v)
    return hook


# ──────────────────────────────────────────────────────────────────────────────
# MENSAGENS
# ──────────────────────────────────────────────────────────────────────────────

async def _enviar(rt, ch, **kw):
    if not hasattr(ch, "send"):
        raise FlowError("Esse canal não aceita mensagens.")
    kw.setdefault("allowed_mentions", MENCOES)
    m = await _discord(rt, ch.send(**kw))
    rt.ctx["last_msg"] = m.id
    return m


def _texto(rt, t, limite=2000) -> str:
    return rt.fmt(t)[:limite]


@A("msg_send")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    t = _texto(rt, a["TEXT"])
    if not t.strip():
        raise FlowError("Mensagem vazia.")
    await _enviar(rt, ch, content=t)


@A("msg_reply")
async def _(rt, a):
    ch = await r_channel(rt, "")
    mid = _id(rt.event.get("message_id"))
    ref = discord.MessageReference(message_id=mid, channel_id=ch.id, fail_if_not_exists=False) if mid else None
    await _enviar(rt, ch, content=_texto(rt, a["TEXT"]), reference=ref)


@A("msg_reply_id")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    mid = _id(a["ID"])
    if not mid:
        raise FlowError("ID de mensagem inválido.")
    await _enviar(rt, ch, content=_texto(rt, a["TEXT"]),
                  reference=discord.MessageReference(message_id=mid, channel_id=ch.id, fail_if_not_exists=False))


@A("msg_dm")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    try:
        await _discord(rt, m.send(_texto(rt, a["TEXT"]), allowed_mentions=MENCOES))
    except FlowError as e:
        raise FlowError(f"Não consegui enviar DM para {m.display_name}: {e}")


def _embed(rt, a, cor_padrao="#8B5CF6") -> discord.Embed:
    e = discord.Embed(title=_texto(rt, a.get("TITLE"), 256) or None,
                      description=_texto(rt, a.get("DESC"), 4000) or None,
                      colour=_cor(a.get("COLOR"), _cor(cor_padrao)))
    if txt(a.get("IMG")).startswith("http"):
        e.set_image(url=rt.fmt(a["IMG"]))
    if txt(a.get("THUMB")).startswith("http"):
        e.set_thumbnail(url=rt.fmt(a["THUMB"]))
    if txt(a.get("FOOT")):
        e.set_footer(text=_texto(rt, a["FOOT"], 2000))
    for i in (1, 2, 3):
        n, v = a.get(f"F{i}N"), a.get(f"F{i}V")
        if txt(n) and txt(v):
            e.add_field(name=_texto(rt, n, 256), value=_texto(rt, v, 1024), inline=True)
    if not (e.title or e.description or e.fields or e.image):
        raise FlowError("Embed vazio.")
    return e


@A("msg_embed", "msg_embed_ext")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _enviar(rt, ch, embed=_embed(rt, a))


@A("msg_embed_dm")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.send(embed=_embed(rt, a), allowed_mentions=MENCOES))


def _view(items, horas=6):
    v = discord.ui.View(timeout=horas * 3600)
    for it in items:
        v.add_item(it)
    return v


async def _noop(interaction):  # o clique é tratado pelo on_interaction do cog
    return None


def _botao(rt, label, bid, estilo):
    bid = txt(bid).strip()
    if not bid:
        return None
    b = discord.ui.Button(label=_texto(rt, label, 80) or "Botão", custom_id=f"cf:{bid}"[:100],
                          style=ESTILOS.get(estilo, discord.ButtonStyle.primary))
    b.callback = _noop
    return b


@A("msg_buttons")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    b = _botao(rt, a["LABEL"], a["ID"], a["STYLE"])
    if not b:
        raise FlowError("Informe o id do botão.")
    await _enviar(rt, ch, content=_texto(rt, a["TEXT"]), view=_view([b]))


@A("msg_buttons3")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    bs = [x for i, x in enumerate((_botao(rt, a[f"L{i}"], a[f"I{i}"], "primary") for i in (1, 2, 3))) if x]
    if not bs:
        raise FlowError("Informe ao menos um botão com id.")
    await _enviar(rt, ch, content=_texto(rt, a["TEXT"]), view=_view(bs))


@A("msg_link_button")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    url = rt.fmt(a["URL"]).strip()
    if not url.startswith(("http://", "https://")):
        raise FlowError("O link do botão precisa começar com http:// ou https://")
    await _enviar(rt, ch, content=_texto(rt, a["TEXT"]),
                  view=_view([discord.ui.Button(label=_texto(rt, a["LABEL"], 80) or "Abrir", url=url)]))


@A("msg_menu")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    ops = [o.strip()[:100] for o in txt(a["OPTS"]).split(",") if o.strip()][:25]
    if not ops or not txt(a["ID"]).strip():
        raise FlowError("Informe o id do menu e ao menos uma opção.")
    sel = discord.ui.Select(custom_id=f"cf:{txt(a['ID']).strip()}"[:100],
                            options=[discord.SelectOption(label=o, value=o) for o in ops], placeholder="Escolha…")
    sel.callback = _noop
    await _enviar(rt, ch, content=_texto(rt, a["TEXT"]), view=_view([sel]))


async def _msg(rt, ch, mid):
    mid = _id(mid)
    if not mid:
        raise FlowError("ID de mensagem inválido.")
    return ch.get_partial_message(mid)


@A("msg_edit")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    pm = await _msg(rt, ch, a["ID"])
    await _discord(rt, pm.edit(content=_texto(rt, a["TEXT"])))


@A("msg_delete")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    pm = await _msg(rt, ch, a["ID"])
    await _discord(rt, pm.delete())


@A("msg_delete_event")
async def _(rt, a):
    ch = await r_channel(rt, "")
    pm = await _msg(rt, ch, rt.event.get("message_id"))
    await _discord(rt, pm.delete())


@A("msg_react")
async def _(rt, a):
    ch = await r_channel(rt, "")
    pm = await _msg(rt, ch, rt.event.get("message_id"))
    await _discord(rt, pm.add_reaction(txt(a["EMOJI"]).strip()))


@A("msg_react_id")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    pm = await _msg(rt, ch, a["ID"])
    await _discord(rt, pm.add_reaction(txt(a["EMOJI"]).strip()))


@A("msg_pin")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, (await _msg(rt, ch, a["ID"])).pin())


@A("msg_unpin")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, (await _msg(rt, ch, a["ID"])).unpin())


@A("msg_purge")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    n = max(1, min(int(num(a["N"], 10)), 100))
    await _discord(rt, ch.purge(limit=n, reason=_motivo(rt, "limpar")))


@A("msg_purge_user")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    m = await m_req(rt, a["M"])
    n = max(1, min(int(num(a["N"], 10)), 100))
    await _discord(rt, ch.purge(limit=200, check=lambda x: x.author.id == m.id, reason=_motivo(rt, "limpar")))


@A("msg_thread")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    if not isinstance(ch, discord.TextChannel):
        raise FlowError("Só dá para criar tópicos em canais de texto.")
    await _discord(rt, ch.create_thread(name=_texto(rt, a["NAME"], 100) or "Discussão",
                                        type=discord.ChannelType.public_thread))


@A("msg_thread_from")
async def _(rt, a):
    ch = await r_channel(rt, "")
    pm = await _msg(rt, ch, rt.event.get("message_id"))
    await _discord(rt, pm.create_thread(name=_texto(rt, a["NAME"], 100) or "Discussão"))


@A("msg_typing")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    if hasattr(ch, "typing"):
        async with ch.typing():
            await asyncio.sleep(3)


async def _responder_interacao(rt, **kw):
    it = rt.ctx.get("interaction")
    if it is None:
        raise FlowError("Esse bloco só funciona em fluxos de botão, menu ou formulário.")
    resp = rt.ctx["resp"]
    rt.acao()
    try:
        if not resp.get("done"):
            resp["done"] = True
            await it.response.send_message(**kw)
        else:
            await it.followup.send(**kw)
    except discord.HTTPException as e:
        raise FlowError(f"Erro ao responder: {e.status}")


@A("msg_answer")
async def _(rt, a):
    await _responder_interacao(rt, content=_texto(rt, a["TEXT"]) or "Feito!", ephemeral=boo(a["EPH"]),
                               allowed_mentions=MENCOES)


@A("msg_modal")
async def _(rt, a):
    it = rt.ctx.get("interaction")
    resp = rt.ctx.get("resp", {})
    if it is None or resp.get("done"):
        raise FlowError("O formulário precisa ser a primeira resposta de um clique em botão/menu.")
    if not txt(a["ID"]).strip():
        raise FlowError("Informe o id do formulário.")
    modal = discord.ui.Modal(title=_texto(rt, a["TITLE"], 45) or "Formulário", custom_id=f"cf:{txt(a['ID']).strip()}"[:100])
    for i in (1, 2, 3):
        q = _texto(rt, a[f"Q{i}"], 45)
        if q:
            modal.add_item(discord.ui.TextInput(label=q, custom_id=f"q{i}", required=True,
                                                style=discord.TextStyle.paragraph if i == 3 else discord.TextStyle.short,
                                                max_length=1000))
    if not modal.children:
        raise FlowError("Coloque ao menos uma pergunta.")
    resp["done"] = True
    rt.acao()
    await it.response.send_modal(modal)


_HOOK_OK = re.compile(r"^https://(?:(?:ptb|canary)\.)?(?:discord|discordapp)\.com/api/webhooks/\d+/[\w-]+$")


@A("msg_webhook")
async def _(rt, a):
    url = txt(a["URL"]).strip()
    if not _HOOK_OK.match(url):
        raise FlowError("URL de webhook inválida (precisa ser um webhook do Discord).")
    rt.acao()
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json={"content": _texto(rt, a["TEXT"]), "allowed_mentions": {"parse": []}},
                          timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status >= 300:
                raise FlowError(f"Webhook respondeu {r.status}.")


@A("msg_get")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    try:
        return (await _discord(rt, (await _msg(rt, ch, a["ID"])).fetch())).content
    except FlowError:
        return ""


@A("msg_author")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    try:
        return (await _discord(rt, (await _msg(rt, ch, a["ID"])).fetch())).author.id
    except FlowError:
        return ""


@A("msg_last")
async def _(rt, a): return rt.ctx.get("last_msg", "")


@A("msg_react_count")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    m = await _discord(rt, (await _msg(rt, ch, a["ID"])).fetch())
    e = txt(a["EMOJI"]).strip()
    return next((r.count for r in m.reactions if str(r.emoji) == e), 0)


# ──────────────────────────────────────────────────────────────────────────────
# MEMBROS — consulta
# ──────────────────────────────────────────────────────────────────────────────

async def _mu(rt, v):
    return await r_member(rt, v, user_ok=True)


@A("mb_id")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return m.id if m else ""


@A("mb_name")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return (getattr(m, "display_name", None) or m.name) if m else txt(rt.event.get("member_name"))


@A("mb_user")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return m.name if m else ""


@A("mb_mention")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return m.mention if m else ""


@A("mb_avatar")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return str(m.display_avatar.url) if m else ""


@A("mb_nick")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return (m.nick or "") if m else ""


@A("mb_top_role")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return m.top_role.id if m else ""


@A("mb_roles")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return [r.id for r in m.roles if not r.is_default()] if m else []


@A("mb_roles_count")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return len(m.roles) - 1 if m else 0


@A("mb_voice_channel")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return m.voice.channel.id if m and m.voice and m.voice.channel else ""


@A("mb_created_ts")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return int(m.created_at.timestamp()) if m else 0


@A("mb_joined_ts")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return int(m.joined_at.timestamp()) if m and m.joined_at else 0


@A("mb_age_days")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return int((datetime.now(timezone.utc) - m.created_at).total_seconds() // 86400) if m else 0


@A("mb_joined_days")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return int((datetime.now(timezone.utc) - m.joined_at).total_seconds() // 86400) if m and m.joined_at else 0


@A("mb_timeout_left")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    t = getattr(m, "timed_out_until", None)
    return max(0, int((t - datetime.now(timezone.utc)).total_seconds())) if t else 0


@A("mb_warns")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    d = await warns.find_one({"guild_id": guild_(rt).id, "user_id": m.id}) if m else None
    return len((d or {}).get("warns") or [])


@A("mb_punish_count")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    if not m:
        return 0
    f = {"guild_id": guild_(rt).id, "user_id": m.id}
    if a["TYPE"] != "all":
        f["tipo"] = a["TYPE"]
    return await punicoes_log.count_documents(f)


@A("mb_find")
async def _(rt, a):
    m = await r_member(rt, a["T"])
    return m.id if m else ""


@A("mb_has_role")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    r = await r_role(rt, a["R"], required=False)
    return bool(m and r and r in m.roles)


@A("mb_has_perm")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    p = txt(a["P"]).strip().lower()
    return bool(m and p in discord.Permissions.VALID_FLAGS and getattr(m.guild_permissions, p, False))


@A("mb_is_bot")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return bool(m and m.bot)


@A("mb_is_admin")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return bool(m and m.guild_permissions.administrator)


@A("mb_is_owner")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    return bool(m and m.id == guild_(rt).owner_id)


@A("mb_is_booster")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return bool(m and m.premium_since)


@A("mb_in_voice")
async def _(rt, a):
    m = await r_member(rt, a["M"])
    return bool(m and m.voice and m.voice.channel)


@A("mb_exists")
async def _(rt, a):
    return bool(await r_member(rt, a["M"]))


# ── membros — ações ──

@A("mb_ban")
async def _(rt, a):
    g = guild_(rt)
    alvo = await r_member(rt, a["M"], user_ok=True)
    if not alvo:
        uid = _id(a["M"])
        if not uid:
            raise FlowError(f"Membro não encontrado: {txt(a['M'])}")
        alvo = discord.Object(id=uid)
    dias = max(0, min(int(num(a["D"], 0)), 7))
    await _discord(rt, g.ban(alvo, reason=_motivo(rt, rt.fmt(a["REASON"])), delete_message_seconds=dias * 86400))
    await _log_pun(rt, alvo.id, "ban", rt.fmt(a["REASON"]))


@A("mb_unban")
async def _(rt, a):
    uid = _id(a["ID"])
    if not uid:
        raise FlowError("Informe o ID de quem desbanir.")
    await _discord(rt, guild_(rt).unban(discord.Object(id=uid), reason=_motivo(rt, rt.fmt(a["REASON"]))))
    await _log_pun(rt, uid, "unban", rt.fmt(a["REASON"]))


@A("mb_kick")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.kick(reason=_motivo(rt, rt.fmt(a["REASON"]))))
    await _log_pun(rt, m.id, "kick", rt.fmt(a["REASON"]))


@A("mb_timeout")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    seg = max(1, min(int(num(a["SEC"], 600)), 28 * 86400))
    await _discord(rt, m.timeout(timedelta(seconds=seg), reason=_motivo(rt, rt.fmt(a["REASON"]))))
    await _log_pun(rt, m.id, "mute", rt.fmt(a["REASON"]), seg)


@A("mb_untimeout")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.timeout(None, reason=_motivo(rt, "remover timeout")))
    await _log_pun(rt, m.id, "unmute", None)


@A("mb_warn")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    if not m:
        raise FlowError("Membro não encontrado.")
    motivo = rt.fmt(a["REASON"])[:200] or "Não especificado"
    await warns.update_one({"guild_id": guild_(rt).id, "user_id": m.id}, {"$push": {"warns": motivo}}, upsert=True)
    await _log_pun(rt, m.id, "warn", motivo)


@A("mb_warn_clear")
async def _(rt, a):
    m = await _mu(rt, a["M"])
    if m:
        await warns.delete_one({"guild_id": guild_(rt).id, "user_id": m.id})


@A("mb_nickname")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.edit(nick=rt.fmt(a["NICK"])[:32] or None, reason=_motivo(rt, "apelido")))


@A("mb_role_add")
async def _(rt, a):
    m, r = await m_req(rt, a["M"]), await r_role(rt, a["R"])
    await _discord(rt, m.add_roles(r, reason=_motivo(rt, "dar cargo")))


@A("mb_role_remove")
async def _(rt, a):
    m, r = await m_req(rt, a["M"]), await r_role(rt, a["R"])
    await _discord(rt, m.remove_roles(r, reason=_motivo(rt, "tirar cargo")))


@A("mb_role_toggle")
async def _(rt, a):
    m, r = await m_req(rt, a["M"]), await r_role(rt, a["R"])
    if r in m.roles:
        await _discord(rt, m.remove_roles(r, reason=_motivo(rt, "alternar cargo")))
    else:
        await _discord(rt, m.add_roles(r, reason=_motivo(rt, "alternar cargo")))


@A("mb_move")
async def _(rt, a):
    m, ch = await m_req(rt, a["M"]), await r_channel(rt, a["CH"])
    if not isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
        raise FlowError("O destino precisa ser um canal de voz.")
    await _discord(rt, m.move_to(ch, reason=_motivo(rt, "mover")))


@A("mb_disconnect")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.move_to(None, reason=_motivo(rt, "desconectar")))


@A("mb_vmute")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.edit(mute=boo(a["ON"]), reason=_motivo(rt, "mute de voz")))


@A("mb_vdeaf")
async def _(rt, a):
    m = await m_req(rt, a["M"])
    await _discord(rt, m.edit(deafen=boo(a["ON"]), reason=_motivo(rt, "ensurdecer")))


# ──────────────────────────────────────────────────────────────────────────────
# CARGOS
# ──────────────────────────────────────────────────────────────────────────────

@A("rl_create")
async def _(rt, a):
    g = guild_(rt)
    nome = rt.fmt(a["NAME"])[:100] or "Novo cargo"
    perms = _perms(a["PERMS"])
    r = await _discord(rt, g.create_role(
        name=nome, colour=_cor(a["COLOR"], discord.Colour.default()),
        permissions=discord.Permissions(**{p: True for p in perms}) if perms else discord.Permissions.none(),
        hoist=boo(a["HOIST"]), mentionable=boo(a["MENT"]), reason=_motivo(rt, "criar cargo")))
    rt.ctx["last_role"] = r.id


@A("rl_delete")
async def _(rt, a):
    r = await r_role(rt, a["R"])
    await _discord(rt, r.delete(reason=_motivo(rt, "apagar cargo")))


@A("rl_edit")
async def _(rt, a):
    r = await r_role(rt, a["R"])
    kw = {}
    if txt(a["NAME"]).strip():
        kw["name"] = rt.fmt(a["NAME"])[:100]
    if txt(a["COLOR"]).strip():
        kw["colour"] = _cor(a["COLOR"])
    if kw:
        await _discord(rt, r.edit(reason=_motivo(rt, "editar cargo"), **kw))


async def _perms_cargo(rt, a, ligar: bool):
    r = await r_role(rt, a["R"])
    p = discord.Permissions(r.permissions.value)
    for n in _perms(a["PERMS"]):
        setattr(p, n, ligar)
    await _discord(rt, r.edit(permissions=p, reason=_motivo(rt, "permissões do cargo")))


@A("rl_perms_add")
async def _(rt, a): await _perms_cargo(rt, a, True)
@A("rl_perms_remove")
async def _(rt, a): await _perms_cargo(rt, a, False)


@A("rl_find")
async def _(rt, a):
    r = await r_role(rt, a["NAME"], required=False)
    return r.id if r else ""


@A("rl_last")
async def _(rt, a): return rt.ctx.get("last_role", "")


@A("rl_name")
async def _(rt, a):
    r = await r_role(rt, a["R"], required=False)
    return r.name if r else txt(rt.event.get("role_name"))


@A("rl_mention")
async def _(rt, a):
    r = await r_role(rt, a["R"], required=False)
    return r.mention if r else ""


@A("rl_color")
async def _(rt, a):
    r = await r_role(rt, a["R"], required=False)
    return "#%06X" % r.colour.value if r else ""


@A("rl_members")
async def _(rt, a):
    r = await r_role(rt, a["R"], required=False)
    return len(r.members) if r else 0


@A("rl_member_list")
async def _(rt, a):
    r = await r_role(rt, a["R"], required=False)
    return [m.id for m in r.members][:2000] if r else []


@A("rl_exists")
async def _(rt, a): return bool(await r_role(rt, a["R"], required=False))


@A("rl_dangerous")
async def _(rt, a):
    r = await r_role(rt, a["R"], required=False)
    return bool(r and any(getattr(r.permissions, p, False) for p in PERIGOSAS))


# ──────────────────────────────────────────────────────────────────────────────
# CANAIS
# ──────────────────────────────────────────────────────────────────────────────

@A("ch_create")
async def _(rt, a):
    g = guild_(rt)
    nome = rt.fmt(a["NAME"])[:100] or "novo-canal"
    cat = await r_channel(rt, a["CAT"], required=False) if txt(a["CAT"]).strip() else None
    if cat is not None and not isinstance(cat, discord.CategoryChannel):
        cat = None
    kw = {"reason": _motivo(rt, "criar canal")}
    if boo(a["PRIV"]):
        kw["overwrites"] = {g.default_role: discord.PermissionOverwrite(view_channel=False),
                            g.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)}
    t = a["TYPE"]
    if t == "category":
        c = await _discord(rt, g.create_category(nome, **kw))
    elif t == "voice":
        c = await _discord(rt, g.create_voice_channel(nome, category=cat, **kw))
    elif t == "forum":
        c = await _discord(rt, g.create_forum(nome, category=cat, **kw))
    else:
        c = await _discord(rt, g.create_text_channel(nome, category=cat, news=(t == "news"), **kw))
    rt.ctx["last_channel"] = c.id


@A("ch_delete")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, ch.delete(reason=_motivo(rt, "apagar canal")))


@A("ch_rename")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, ch.edit(name=rt.fmt(a["NAME"])[:100], reason=_motivo(rt, "renomear")))


@A("ch_topic")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, ch.edit(topic=rt.fmt(a["TEXT"])[:1000], reason=_motivo(rt, "tópico")))


@A("ch_slowmode")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, ch.edit(slowmode_delay=max(0, min(int(num(a["SEC"], 0)), 21600)), reason=_motivo(rt, "modo lento")))


async def _ow_everyone(rt, a, **perm):
    ch = await r_channel(rt, a["CH"])
    g = guild_(rt)
    ow = ch.overwrites_for(g.default_role)
    for k, v in perm.items():
        setattr(ow, k, v)
    await _discord(rt, ch.set_permissions(g.default_role, overwrite=ow, reason=_motivo(rt, "permissões do canal")))


@A("ch_lock")
async def _(rt, a): await _ow_everyone(rt, a, send_messages=False)
@A("ch_unlock")
async def _(rt, a): await _ow_everyone(rt, a, send_messages=None)
@A("ch_hide")
async def _(rt, a): await _ow_everyone(rt, a, view_channel=False)
@A("ch_show")
async def _(rt, a): await _ow_everyone(rt, a, view_channel=None)


@A("ch_perm")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    alvo = await r_role(rt, a["TARGET"], required=False) or await r_member(rt, a["TARGET"])
    if alvo is None:
        raise FlowError("Alvo (cargo ou membro) não encontrado.")
    p = txt(a["PERM"]).strip().lower()
    if p not in discord.Permissions.VALID_FLAGS:
        raise FlowError(f"Permissão desconhecida: {p}")
    ow = ch.overwrites_for(alvo)
    v = int(num(a["VAL"], -1))
    setattr(ow, p, True if v == 1 else False if v == 0 else None)
    await _discord(rt, ch.set_permissions(alvo, overwrite=ow, reason=_motivo(rt, "permissão do canal")))


@A("ch_add_user")
async def _(rt, a):
    ch, m = await r_channel(rt, a["CH"]), await m_req(rt, a["M"])
    await _discord(rt, ch.set_permissions(m, view_channel=True, send_messages=True, read_message_history=True,
                                          reason=_motivo(rt, "dar acesso")))


@A("ch_remove_user")
async def _(rt, a):
    ch, m = await r_channel(rt, a["CH"]), await m_req(rt, a["M"])
    await _discord(rt, ch.set_permissions(m, overwrite=None, reason=_motivo(rt, "tirar acesso")))


@A("ch_move")
async def _(rt, a):
    ch, cat = await r_channel(rt, a["CH"]), await r_channel(rt, a["CAT"])
    if not isinstance(cat, discord.CategoryChannel):
        raise FlowError("O destino precisa ser uma categoria.")
    await _discord(rt, ch.edit(category=cat, reason=_motivo(rt, "mover canal")))


@A("ch_clone")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    c = await _discord(rt, ch.clone(reason=_motivo(rt, "clonar canal")))
    rt.ctx["last_channel"] = c.id


@A("ch_nsfw")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, ch.edit(nsfw=boo(a["ON"]), reason=_motivo(rt, "nsfw")))


@A("ch_vlimit")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    await _discord(rt, ch.edit(user_limit=max(0, min(int(num(a["N"], 0)), 99)), reason=_motivo(rt, "limite de voz")))


@A("ch_archive")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    if not isinstance(ch, discord.Thread):
        raise FlowError("Isso não é um tópico.")
    await _discord(rt, ch.edit(archived=True, reason=_motivo(rt, "arquivar")))


@A("ch_find")
async def _(rt, a):
    q = txt(a["NAME"]).strip().lstrip("#").lower().replace(" ", "-")
    c = next((c for c in guild_(rt).channels if c.name.lower() == q), None)
    return c.id if c else ""


@A("ch_last")
async def _(rt, a): return rt.ctx.get("last_channel", "")


@A("ch_name")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return ch.name if ch else txt(rt.event.get("channel_name"))


@A("ch_mention")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return ch.mention if ch else ""


@A("ch_type")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return str(ch.type).split(".")[-1] if ch else ""


@A("ch_category")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return ch.category.id if ch and getattr(ch, "category", None) else ""


@A("ch_voice_count")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return len(getattr(ch, "members", [])) if isinstance(ch, (discord.VoiceChannel, discord.StageChannel)) else 0


@A("ch_voice_members")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return [m.id for m in ch.members] if isinstance(ch, (discord.VoiceChannel, discord.StageChannel)) else []


@A("ch_topic_get")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"], required=False)
    return getattr(ch, "topic", "") or ""


@A("ch_exists")
async def _(rt, a): return bool(await r_channel(rt, a["CH"], required=False))


# ──────────────────────────────────────────────────────────────────────────────
# SERVIDOR / MODERAÇÃO
# ──────────────────────────────────────────────────────────────────────────────

@A("sv_name")
async def _(rt, a): return guild_(rt).name
@A("sv_id")
async def _(rt, a): return guild_(rt).id
@A("sv_members")
async def _(rt, a): return guild_(rt).member_count or 0
@A("sv_humans")
async def _(rt, a): return sum(1 for m in guild_(rt).members if not m.bot)
@A("sv_bots")
async def _(rt, a): return sum(1 for m in guild_(rt).members if m.bot)
@A("sv_boosts")
async def _(rt, a): return guild_(rt).premium_subscription_count or 0
@A("sv_tier")
async def _(rt, a): return guild_(rt).premium_tier
@A("sv_owner")
async def _(rt, a): return guild_(rt).owner_id
@A("sv_created_days")
async def _(rt, a): return int((datetime.now(timezone.utc) - guild_(rt).created_at).total_seconds() // 86400)
@A("sv_channels")
async def _(rt, a): return len(guild_(rt).channels)
@A("sv_roles")
async def _(rt, a): return len(guild_(rt).roles)
@A("sv_emojis")
async def _(rt, a): return len(guild_(rt).emojis)
@A("sv_icon")
async def _(rt, a): return str(guild_(rt).icon.url) if guild_(rt).icon else ""


@A("sv_bans")
async def _(rt, a):
    rt.acao()
    n = 0
    async for _b in guild_(rt).bans(limit=5000):
        n += 1
    return n


@A("sv_prefix")
async def _(rt, a):
    d = await prefixes.find_one({"guild_id": guild_(rt).id})
    return (d or {}).get("prefix", "*")


@A("sv_invite")
async def _(rt, a):
    ch = await r_channel(rt, a["CH"])
    inv = await _discord(rt, ch.create_invite(max_age=max(0, min(int(num(a["SEC"], 86400)), 604800)),
                                              max_uses=max(0, min(int(num(a["USES"], 0)), 100)),
                                              reason=_motivo(rt, "criar convite")))
    return inv.url


@A("sv_rename")
async def _(rt, a):
    await _discord(rt, guild_(rt).edit(name=rt.fmt(a["NAME"])[:100], reason=_motivo(rt, "renomear servidor")))


@A("ml_channel")
async def _(rt, a):
    cfg = await mod_config.find_one({"guild_id": guild_(rt).id}) or {}
    return cfg.get("log_channel") or ""


@A("ml_log")
async def _(rt, a):
    cfg = await mod_config.find_one({"guild_id": guild_(rt).id}) or {}
    ch = guild_(rt).get_channel(cfg.get("log_channel") or 0)
    if not ch:
        raise FlowError("Este servidor não tem canal de logs de moderação configurado.")
    await _enviar(rt, ch, embed=discord.Embed(title="📋 Crystal Flow", description=_texto(rt, a["TEXT"], 3500),
                                              colour=discord.Colour.purple()))


# ──────────────────────────────────────────────────────────────────────────────
# MEMÓRIA POR MEMBRO
# ──────────────────────────────────────────────────────────────────────────────

async def _mv_uid(rt, v):
    m = await r_member(rt, v, user_ok=True)
    if not m:
        raise FlowError("Membro não encontrado.")
    return m.id


def _mv_nome(n) -> str:
    n = txt(n).strip()[:40]
    if not n:
        raise FlowError("Informe o nome da memória.")
    return n


@A("mv_get")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    d = await crystal_flow_member_vars.find_one({"guild_id": guild_(rt).id, "user_id": uid, "name": _mv_nome(a["NAME"])})
    return d["value"] if d else 0


@A("mv_set")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    v = a["VALUE"]
    if isinstance(v, (list, dict)):
        v = txt(v)
    await crystal_flow_member_vars.update_one(
        {"guild_id": guild_(rt).id, "user_id": uid, "name": _mv_nome(a["NAME"])},
        {"$set": {"value": v if isinstance(v, (int, float, bool, str)) or v is None else txt(v)}}, upsert=True)


@A("mv_change")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    await crystal_flow_member_vars.update_one(
        {"guild_id": guild_(rt).id, "user_id": uid, "name": _mv_nome(a["NAME"])},
        {"$inc": {"value": num(a["VALUE"], 1)}}, upsert=True)


@A("mv_top")
async def _(rt, a):
    n = max(1, min(int(num(a["N"], 10)), 100))
    docs = await crystal_flow_member_vars.find({"guild_id": guild_(rt).id, "name": _mv_nome(a["NAME"])}) \
        .sort("value", -1).to_list(length=n)
    return [d["user_id"] for d in docs]


@A("mv_reset")
async def _(rt, a):
    await crystal_flow_member_vars.delete_many({"guild_id": guild_(rt).id, "name": _mv_nome(a["NAME"])})


# ──────────────────────────────────────────────────────────────────────────────
# XP e ECONOMIA (usa as mesmas coleções dos sistemas de XP e moedas do bot)
# ──────────────────────────────────────────────────────────────────────────────

async def _xp(rt, v):
    uid = await _mv_uid(rt, v)
    d = await xp_users.find_one({"guild_id": guild_(rt).id, "user_id": uid})
    return uid, int((d or {}).get("total_xp", 0))


@A("xp_get")
async def _(rt, a): return (await _xp(rt, a["M"]))[1]
@A("xp_level")
async def _(rt, a): return (await _xp(rt, a["M"]))[1] // 1000


@A("xp_add")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    await xp_users.update_one({"guild_id": guild_(rt).id, "user_id": uid},
                              {"$inc": {"total_xp": int(num(a["N"], 0))}}, upsert=True)


@A("xp_set")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    await xp_users.update_one({"guild_id": guild_(rt).id, "user_id": uid},
                              {"$set": {"total_xp": max(0, int(num(a["N"], 0)))}}, upsert=True)


@A("xp_rank")
async def _(rt, a):
    uid, xp = await _xp(rt, a["M"])
    return await xp_users.count_documents({"guild_id": guild_(rt).id, "total_xp": {"$gt": xp}}) + 1


@A("xp_top")
async def _(rt, a):
    docs = await xp_users.find({"guild_id": guild_(rt).id}).sort("total_xp", -1).to_list(length=max(1, min(int(num(a["N"], 10)), 100)))
    return [d["user_id"] for d in docs]


async def _carteira(rt, v):
    uid = await _mv_uid(rt, v)
    d = await economy.find_one({"user_id": uid})
    return uid, int((d or {}).get("wallet", 0))


@A("ec_balance")
async def _(rt, a): return (await _carteira(rt, a["M"]))[1]


@A("ec_add")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    n = int(num(a["N"], 0))
    if abs(n) > 1_000_000_000:
        raise FlowError("Valor grande demais.")
    await economy.update_one({"user_id": uid}, {"$inc": {"wallet": abs(n)}}, upsert=True)


@A("ec_remove")
async def _(rt, a):
    uid, saldo = await _carteira(rt, a["M"])
    n = min(abs(int(num(a["N"], 0))), saldo)
    await economy.update_one({"user_id": uid}, {"$inc": {"wallet": -n}})


@A("ec_set")
async def _(rt, a):
    uid = await _mv_uid(rt, a["M"])
    await economy.update_one({"user_id": uid}, {"$set": {"wallet": max(0, min(int(num(a["N"], 0)), 1_000_000_000))}}, upsert=True)


@A("ec_transfer")
async def _(rt, a):
    de, para = await _mv_uid(rt, a["A"]), await _mv_uid(rt, a["B"])
    n = abs(int(num(a["N"], 0)))
    rt.last_ok = False
    if n <= 0 or de == para:
        return
    r = await economy.find_one_and_update({"user_id": de, "wallet": {"$gte": n}}, {"$inc": {"wallet": -n}})
    if r:
        await economy.update_one({"user_id": para}, {"$inc": {"wallet": n}}, upsert=True)
        rt.last_ok = True


@A("ec_last_ok")
async def _(rt, a): return rt.last_ok


@A("ec_top")
async def _(rt, a):
    ids = {m.id for m in guild_(rt).members}
    docs = await economy.find({"user_id": {"$in": list(ids)[:5000]}}).sort("wallet", -1).to_list(length=max(1, min(int(num(a["N"], 10)), 100)))
    return [d["user_id"] for d in docs]


# ──────────────────────────────────────────────────────────────────────────────
# WEB (com proteção contra SSRF) e IA
# ──────────────────────────────────────────────────────────────────────────────

MAX_HTTP = 5
MAX_BYTES = 200_000


class _ResolverSeguro(aiohttp.abc.AbstractResolver):
    """Só deixa conectar em IPs públicos (bloqueia localhost, rede interna, metadata…)."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        out = []
        for fam, _t, _p, _c, sa in infos:
            ip = sa[0].split("%")[0]
            if not ipaddress.ip_address(ip).is_global:
                raise OSError("Endereço bloqueado (rede privada).")
            out.append({"hostname": host, "host": ip, "port": port, "family": fam, "proto": 0,
                        "flags": socket.AI_NUMERICHOST})
        if not out:
            raise OSError("Sem endereço.")
        return out

    async def close(self):
        return None


def _url_ok(url: str):
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FlowError("URL inválida (use http:// ou https://).")
    if p.port not in (None, 80, 443):
        raise FlowError("Só as portas 80 e 443 são permitidas.")
    try:
        ip = ipaddress.ip_address(p.hostname)
    except ValueError:
        return
    if not ip.is_global:
        raise FlowError("Endereço bloqueado (rede privada).")


async def _http(rt, metodo: str, url: str, corpo=None) -> str:
    rt.shared["_http"] = rt.shared.get("_http", {})
    chave = id(rt)
    rt.shared["_http"][chave] = rt.shared["_http"].get(chave, 0) + 1
    if rt.shared["_http"][chave] > MAX_HTTP:
        raise FlowLimit(f"Limite de {MAX_HTTP} requisições web por execução.")
    rt.acao()
    url = txt(url).strip()
    conn = aiohttp.TCPConnector(resolver=_ResolverSeguro(), use_dns_cache=False)
    try:
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=8)) as s:
            for _salto in range(4):
                _url_ok(url)
                kw = {"allow_redirects": False, "headers": {"User-Agent": "CrystalFlow/1.0"}}
                if metodo == "POST":
                    kw["data"] = corpo
                    kw["headers"]["Content-Type"] = "application/json"
                async with s.request(metodo, url, **kw) as r:
                    if r.status in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                        url = urllib.parse.urljoin(url, r.headers["Location"])
                        metodo, corpo = "GET", None
                        continue
                    dados = await r.content.read(MAX_BYTES)
                    return dados.decode("utf-8", "replace")
            raise FlowError("Redirecionamentos demais.")
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as e:
        raise FlowError(f"Falha na requisição: {str(e)[:100] or type(e).__name__}")


@A("http_get")
async def _(rt, a): return await _http(rt, "GET", rt.fmt(a["URL"]))


@A("http_post")
async def _(rt, a): return await _http(rt, "POST", rt.fmt(a["URL"]), rt.fmt(a["BODY"]).encode("utf-8")[:100_000])


@A("js_get")
async def _(rt, a):
    d = a["JSON"]
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except (json.JSONDecodeError, ValueError):
            return ""
    for k in [p for p in txt(a["PATH"]).split(".") if p != ""]:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and k.lstrip("-").isdigit() and -len(d) <= int(k) < len(d):
            d = d[int(k)]
        else:
            return ""
        if d is None:
            return ""
    return d


@A("ai_ask")
async def _(rt, a):
    from utils.vip_decorator import is_server_premium
    if not await is_server_premium(guild_(rt).id):
        raise FlowError("O bloco de IA é exclusivo do Premium de Servidor.")
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise FlowError("A IA não está configurada neste bot.")
    bucket = rt.shared.setdefault("ai", [])
    agora = time.time()
    bucket[:] = [t for t in bucket if agora - t < 60]
    if len(bucket) >= 6:
        raise FlowError("Limite de 6 perguntas por minuto à IA neste servidor.")
    bucket.append(agora)
    rt.acao()
    prompt = rt.fmt(a["PROMPT"])[:1500]
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as s:
            async with s.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json={
                "model": "openai/gpt-oss-120b", "reasoning_effort": "low", "max_tokens": 500, "temperature": 0.5,
                "messages": [{"role": "system", "content": "Responda em português do Brasil, curto e direto, em texto simples."},
                             {"role": "user", "content": prompt}]}) as r:
                if r.status != 200:
                    raise FlowError(f"A IA respondeu com erro ({r.status}).")
                j = await r.json()
                return (j["choices"][0]["message"].get("content") or "").strip()[:1800]
    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError):
        raise FlowError("A IA não respondeu agora.")


# ──────────────────────────────────────────────────────────────────────────────
# FILTROS DE CHAPÉU que dependem de resolver IDs
# ──────────────────────────────────────────────────────────────────────────────

@F("evt_message_in")
async def _(rt, hat, a):
    alvo = _id(a["CH"])
    return alvo is None or alvo == _id(rt.event.get("channel"))


@F("evt_role_given", "evt_role_removed")
async def _(rt, hat, a):
    v = a["ROLE"]
    if txt(v).strip() == "":
        return True
    rid = _id(v)
    if rid:
        return rid == _id(rt.event.get("role"))
    return txt(v).strip().lstrip("@").lower() == txt(rt.event.get("role_name")).lower()
