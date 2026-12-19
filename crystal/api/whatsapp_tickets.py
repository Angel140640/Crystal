"""
Crystal — tickets pelo WhatsApp (bot "Crystal Suporte").

Usa SOMENTE a WhatsApp Business Cloud API oficial (Meta). Fluxo:

  1. A pessoa chama o número do bot (link wa.me / QR code) e manda qualquer mensagem.
  2. O bot responde com as boas-vindas e o botão "Abrir atendimento".
  3. Ao clicar (ou digitar "abrir atendimento") é criado um ticket em
        https://api.crystalbot.xyz/whatsapp/tickets/<id>
     O bot avisa a pessoa e os administradores (WA_ADMIN_NUMBERS).
  4. Quem abriu (link do ticket) e os administradores (link com ?adm=<token>) conversam na página.
     Mensagens da pessoa no WhatsApp também entram no ticket, e respostas do admin vão para o WhatsApp dela.
  5. Ao fechar, o transcript em HTML é enviado como documento pelo WhatsApp a quem abriu
     e ao admin responsável.

Limites da API oficial (não dá para contornar):
  · o bot só responde a quem falou com ele nas últimas 24 h (ou por template aprovado);
    por isso cada admin precisa mandar uma mensagem ao bot de vez em quando para receber avisos;
  · canais do WhatsApp não têm API: não existe "avisar quando alguém entra no canal".

Variáveis de ambiente (.env do serviço api):
  WA_PHONE_NUMBER_ID   id do número (Meta > WhatsApp > Configuração da API)
  WA_ACCESS_TOKEN      token permanente do usuário do sistema
  WA_VERIFY_TOKEN      texto qualquer, igual ao que você colocar no webhook da Meta
  WA_APP_SECRET        "Chave secreta do app" (valida a assinatura do webhook)
  WA_ADMIN_NUMBERS     números dos admins, só dígitos com DDI, separados por vírgula (ex.: 5511999999999)
  WA_PUBLIC_BASE       padrão https://api.crystalbot.xyz
  WA_API_VERSION       padrão v21.0
  WA_DISCORD_WEBHOOK_URL (opcional) também avisa um canal do Discord quando abrir ticket
"""
import hashlib
import hmac
import html as _html
import json
import os
import re
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from flask import Response, jsonify, request

from db import db

TZ_BR = ZoneInfo("America/Sao_Paulo")

ABRIR_ID = "abrir_atendimento"
MSG_BOAS_VINDAS = (
    "Olá! Seja bem-vindo ao canal da Crystal ★!\n"
    "Caso precise de alguma coisa, você pode clicar no botão abaixo para abrir um ticket de atendimento!"
)
BOAS_VINDAS_INTERVALO = 6 * 3600     # não repete as boas-vindas em menos de 6 h
MAX_TEXTO = 1500
MAX_MSGS_TICKET = 2000


def _cfg(nome, padrao=""):
    return os.getenv(nome, padrao)


def _digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _admins() -> list[str]:
    return [d for d in (_digitos(x) for x in _cfg("WA_ADMIN_NUMBERS").split(",")) if d]


def _base() -> str:
    return _cfg("WA_PUBLIC_BASE", "https://api.crystalbot.xyz").rstrip("/")


def _segredo() -> bytes:
    return (_cfg("WA_TICKET_SECRET") or _cfg("WA_APP_SECRET") or _cfg("INTERNAL_API_KEY") or "crystal-wa").encode()


def _token_admin(ticket_id: str, telefone: str) -> str:
    """Token por (ticket, admin): vai só no link que o admin recebe."""
    return hmac.new(_segredo(), f"{ticket_id}:{telefone}".encode(), hashlib.sha256).hexdigest()[:32]


def _admin_do_token(ticket_id: str, token: str | None) -> str | None:
    """Devolve o telefone do admin dono do token (ou None)."""
    if not token:
        return None
    for tel in _admins():
        if hmac.compare_digest(_token_admin(ticket_id, tel), token):
            return tel
    return None


def _link(ticket_id: str, tel_admin: str | None = None) -> str:
    u = f"{_base()}/whatsapp/tickets/{ticket_id}"
    return u + (f"?adm={_token_admin(ticket_id, tel_admin)}" if tel_admin else "")


def _agora() -> float:
    return time.time()


def _fmt(ts: float) -> str:
    return datetime.fromtimestamp(ts, TZ_BR).strftime("%d/%m/%Y %H:%M:%S")


# ---------------------------------------------------------------- coleções
def _tickets():
    return db["wa_tickets"]


def _contatos():
    return db["wa_contacts"]


def _vistos():
    return db["wa_seen"]


# ---------------------------------------------------------------- WhatsApp Cloud API
def _graph(caminho: str) -> str:
    return f"https://graph.facebook.com/{_cfg('WA_API_VERSION', 'v21.0')}/{caminho}"


def _headers() -> dict:
    return {"Authorization": f"Bearer {_cfg('WA_ACCESS_TOKEN')}"}


def _wa_enviar(payload: dict) -> tuple[bool, str]:
    """POST /messages. Nunca levanta exceção; devolve (ok, detalhe). O token nunca é logado."""
    if not (_cfg("WA_PHONE_NUMBER_ID") and _cfg("WA_ACCESS_TOKEN")):
        return False, "WhatsApp não configurado (WA_PHONE_NUMBER_ID/WA_ACCESS_TOKEN)"
    corpo = {"messaging_product": "whatsapp", "recipient_type": "individual", **payload}
    try:
        r = requests.post(_graph(f"{_cfg('WA_PHONE_NUMBER_ID')}/messages"), headers=_headers(), json=corpo, timeout=15)
        if r.status_code < 300:
            return True, "ok"
        try:
            e = r.json().get("error", {})
            return False, f"{r.status_code} código {e.get('code')}: {e.get('message')}"
        except Exception:
            return False, f"HTTP {r.status_code}"
    except requests.RequestException as e:
        return False, f"{type(e).__name__}"


def wa_texto(para: str, texto: str):
    return _wa_enviar({"to": para, "type": "text", "text": {"body": texto[:4000], "preview_url": True}})


def wa_botao_abrir(para: str):
    return _wa_enviar({
        "to": para, "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": MSG_BOAS_VINDAS},
            "action": {"buttons": [{"type": "reply", "reply": {"id": ABRIR_ID, "title": "Abrir atendimento"}}]},
        },
    })


def wa_documento(para: str, nome: str, conteudo: bytes, legenda: str):
    """Sobe o arquivo (POST /media) e envia como documento."""
    if not (_cfg("WA_PHONE_NUMBER_ID") and _cfg("WA_ACCESS_TOKEN")):
        return False, "WhatsApp não configurado"
    try:
        r = requests.post(
            _graph(f"{_cfg('WA_PHONE_NUMBER_ID')}/media"), headers=_headers(), timeout=30,
            data={"messaging_product": "whatsapp", "type": "text/html"},
            files={"file": (nome, conteudo, "text/html")},
        )
        if r.status_code >= 300:
            return False, f"upload HTTP {r.status_code}"
        media_id = r.json().get("id")
    except (requests.RequestException, ValueError) as e:
        return False, f"upload {type(e).__name__}"
    return _wa_enviar({"to": para, "type": "document",
                       "document": {"id": media_id, "filename": nome, "caption": legenda[:1000]}})


def _avisar_discord(texto: str):
    url = _cfg("WA_DISCORD_WEBHOOK_URL")
    if not url:
        return
    try:
        requests.post(url, json={"content": texto[:1900], "allowed_mentions": {"parse": []}}, timeout=10)
    except requests.RequestException:
        pass


# ---------------------------------------------------------------- tickets
def _ticket_aberto_de(telefone: str):
    return _tickets().find_one({"phone": telefone, "status": "open"})


def _add_msg(ticket_id: str, de: str, nome: str, texto: str, *, so_se_aberto=True):
    """Adiciona uma mensagem de forma atômica. de: creator | admin | system."""
    filtro = {"_id": ticket_id}
    if so_se_aberto:
        filtro["status"] = "open"
    t = _tickets().find_one_and_update(filtro, {"$inc": {"seq": 1}}, return_document=True)
    if not t:
        return None
    if t["seq"] > MAX_MSGS_TICKET:
        return None
    msg = {"n": t["seq"], "de": de, "nome": nome, "texto": texto, "ts": _agora()}
    _tickets().update_one({"_id": ticket_id}, {"$push": {"messages": msg}})
    return msg


def abrir_ticket(telefone: str, nome: str) -> tuple[dict, bool]:
    """Cria (ou reaproveita) o ticket aberto da pessoa. Devolve (ticket, novo)."""
    existente = _ticket_aberto_de(telefone)
    if existente:
        return existente, False
    tid = secrets.token_hex(12)
    doc = {"_id": tid, "phone": telefone, "name": nome or "Sem nome", "status": "open", "seq": 0,
           "created_at": _agora(), "closed_at": None, "responsavel": None, "messages": []}
    _tickets().insert_one(doc)
    _add_msg(tid, "system", "Crystal Suporte", "Ticket aberto. Descreva o que você precisa; a equipe responde por aqui.")
    return _tickets().find_one({"_id": tid}), True


def _html_transcript(t: dict) -> str:
    linhas = []
    for m in t.get("messages", []):
        cls = {"creator": "c", "admin": "a"}.get(m["de"], "s")
        linhas.append(
            f'<div class="m {cls}"><div class="h"><b>{_html.escape(m["nome"])}</b> '
            f'<span>{_html.escape(_fmt(m["ts"]))}</span></div>'
            f'<div class="t">{_html.escape(m["texto"])}</div></div>'
        )
    abertura = _fmt(t["created_at"])
    fechamento = _fmt(t["closed_at"]) if t.get("closed_at") else "—"
    return f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Transcript — ticket {t['_id'][:8]}</title>
<style>body{{font-family:system-ui,sans-serif;background:#0e0f14;color:#e8e8ee;margin:0;padding:16px}}
.w{{max-width:760px;margin:auto}}h1{{font-size:20px;margin:0 0 4px}}.i{{color:#9a9aa8;font-size:13px;margin-bottom:16px}}
.m{{border-radius:10px;padding:8px 12px;margin:8px 0;background:#1b1d27}}.m.a{{border-left:3px solid #ff4d5e}}
.m.c{{border-left:3px solid #4da3ff}}.m.s{{border-left:3px solid #6b6b78;color:#b8b8c4}}
.h span{{color:#8a8a98;font-size:12px;margin-left:8px}}.t{{white-space:pre-wrap;word-wrap:break-word;margin-top:4px}}</style></head>
<body><div class="w"><h1>Transcript do ticket {t['_id'][:8]} — Crystal ★</h1>
<div class="i">Aberto por {_html.escape(t.get('name') or '')} em {abertura} · fechado em {fechamento}</div>
{''.join(linhas)}</div></body></html>"""


def fechar_ticket(ticket_id: str, por: str) -> dict | None:
    """Fecha, gera o transcript e envia por WhatsApp (best-effort). Devolve o relatório de envios."""
    t = _tickets().find_one_and_update(
        {"_id": ticket_id, "status": "open"},
        {"$set": {"status": "closed", "closed_at": _agora(), "closed_by": por}}, return_document=True)
    if not t:
        return None
    _add_msg(ticket_id, "system", "Crystal Suporte", f"Ticket fechado por {por}.", so_se_aberto=False)
    t = _tickets().find_one({"_id": ticket_id})
    conteudo = _html_transcript(t).encode("utf-8")
    nome_arq = f"transcript-{ticket_id[:8]}.html"
    _tickets().update_one({"_id": ticket_id}, {"$set": {"transcript_len": len(conteudo)}})
    destinos = [t["phone"]]
    resp = t.get("responsavel")
    destinos += [resp] if resp else _admins()
    relatorio = {}
    for tel in dict.fromkeys(destinos):
        ok, det = wa_documento(tel, nome_arq, conteudo,
                               f"📄 Transcript do ticket {ticket_id[:8]} — Crystal ★")
        relatorio[tel[-4:].rjust(len(tel), "*")] = det if not ok else "ok"
    _tickets().update_one({"_id": ticket_id}, {"$set": {"envio_transcript": relatorio}})
    return relatorio


# ---------------------------------------------------------------- webhook
def _assinatura_ok(corpo: bytes) -> bool:
    segredo = _cfg("WA_APP_SECRET")
    if not segredo:
        return False                                  # sem segredo configurado, nada é aceito
    recebida = request.headers.get("X-Hub-Signature-256", "")
    esperada = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(recebida, esperada)


def _primeira_vez(wamid: str) -> bool:
    """Meta reenvia webhooks; processa cada mensagem uma vez só."""
    if not wamid:
        return True
    try:
        _vistos().insert_one({"_id": wamid, "ts": _agora()})
        return True
    except Exception:
        return False


def _texto_norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def tratar_mensagem(m: dict, nome: str):
    """Regras do bot para UMA mensagem recebida."""
    de = _digitos(m.get("from"))
    tipo = m.get("type")
    texto, botao_id = "", None
    if tipo == "text":
        texto = (m.get("text") or {}).get("body", "")
    elif tipo == "interactive":
        br = (m.get("interactive") or {}).get("button_reply") or {}
        botao_id, texto = br.get("id"), br.get("title", "")
    elif tipo == "button":
        texto = (m.get("button") or {}).get("text", "")
    else:
        texto = ""

    admin = de in _admins()
    quer_abrir = botao_id == ABRIR_ID or _texto_norm(texto) == "abrir atendimento"

    if quer_abrir:
        t, novo = abrir_ticket(de, nome)
        wa_texto(de, f"✅ {'Ticket aberto' if novo else 'Você já tem um ticket aberto'}!\n"
                     f"Acompanhe e converse com a equipe aqui:\n{_link(t['_id'])}\n\n"
                     "Também pode responder aqui no WhatsApp: suas mensagens entram no ticket.")
        if novo:
            aviso = f"🎫 Novo ticket aberto por {t['name']} (+{de})."
            for tel in _admins():
                wa_texto(tel, f"{aviso}\nAtender: {_link(t['_id'], tel)}")
            _avisar_discord(f"{aviso} Veja no WhatsApp dos admins.")
        return

    if admin and _texto_norm(texto) in ("tickets", "/tickets"):
        abertos = list(_tickets().find({"status": "open"}))
        if not abertos:
            wa_texto(de, "Nenhum ticket aberto agora. ✅")
        else:
            wa_texto(de, "🎫 Tickets abertos:\n" + "\n".join(
                f"• {t['name']} — {_link(t['_id'], de)}" for t in abertos[:15]))
        return

    t = _ticket_aberto_de(de)
    if t and texto:                                   # conversa dentro do ticket aberto
        _add_msg(t["_id"], "creator", t["name"], texto[:MAX_TEXTO])
        return

    # sem ticket e sem pedido: boas-vindas (no máximo a cada 6 h)
    c = _contatos().find_one({"_id": de}) or {}
    if _agora() - c.get("welcome_ts", 0) >= BOAS_VINDAS_INTERVALO:
        ok, _ = wa_botao_abrir(de)
        if ok:
            _contatos().update_one({"_id": de}, {"$set": {"welcome_ts": _agora(), "name": nome}}, upsert=True)


# ---------------------------------------------------------------- página
PAGINA = """<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Ticket — Crystal ★</title><style>
:root{--bg:#0e0f14;--card:#171923;--txt:#e8e8ee;--mut:#9a9aa8;--ac:#ff4d5e;--bl:#4da3ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,sans-serif;display:flex;flex-direction:column;height:100dvh}
header{padding:12px 16px;background:var(--card);display:flex;gap:12px;align-items:center;flex-wrap:wrap;border-bottom:1px solid #262938}
header b{font-size:16px}header span{color:var(--mut);font-size:13px}.sp{flex:1}
button{background:var(--ac);color:#fff;border:0;border-radius:8px;padding:9px 14px;font-weight:600;cursor:pointer}button:disabled{opacity:.5}
button.g{background:#2a2d3d}#log{flex:1;overflow:auto;padding:14px 16px}
.m{max-width:78%;margin:6px 0;padding:8px 12px;border-radius:12px;background:var(--card);white-space:pre-wrap;word-wrap:break-word}
.m small{display:block;color:var(--mut);font-size:11px;margin-bottom:2px}.m.eu{margin-left:auto;background:#24304a}
.m.s{margin:8px auto;max-width:92%;text-align:center;color:var(--mut);background:transparent;font-size:13px}
form{display:flex;gap:8px;padding:12px;background:var(--card);border-top:1px solid #262938}
textarea{flex:1;resize:none;background:#0e0f14;color:var(--txt);border:1px solid #2c3042;border-radius:8px;padding:10px;font:inherit;max-height:120px}
#aviso{padding:6px 16px;color:var(--mut);font-size:13px}</style></head><body>
<header><b>🎫 Ticket __ID8__</b><span id="st"></span><span id="papel"></span><div class="sp"></div>
<a id="tr" style="display:none;color:var(--bl);font-size:14px" target="_blank">Transcript</a>
<button id="fechar" class="g">Fechar ticket</button></header>
<div id="log"></div><div id="aviso"></div>
<form id="f"><textarea id="t" rows="1" maxlength="1500" placeholder="Escreva uma mensagem..."></textarea><button id="b">Enviar</button></form>
<script>
const ID="__ID__",ADM=new URLSearchParams(location.search).get("adm")||"";
const q=ADM?("?adm="+encodeURIComponent(ADM)):"";const U="/whatsapp/tickets/"+ID;
let ultimo=0,fechado=false,papel="creator";
const $=s=>document.querySelector(s);
function pinta(m){const d=document.createElement("div");d.className="m "+(m.de=="system"?"s":(m.de==papel?"eu":""));
 const n=document.createElement("small");n.textContent=m.nome+" · "+m.hora;const t=document.createElement("div");t.textContent=m.texto;
 if(m.de!="system")d.appendChild(n);d.appendChild(t);$("#log").appendChild(d);}
async function puxa(){try{const r=await fetch(U+"/messages"+q+(q?"&":"?")+"after="+ultimo);if(!r.ok){$("#aviso").textContent="Acesso negado ou ticket inexistente.";return}
 const j=await r.json();papel=j.papel;$("#papel").textContent=papel=="admin"?"· você é: suporte":"· você é: quem abriu";
 const perto=$("#log").scrollHeight-$("#log").scrollTop-$("#log").clientHeight<80;
 j.messages.forEach(m=>{pinta(m);ultimo=Math.max(ultimo,m.n)});if(j.messages.length&&perto)$("#log").scrollTop=1e9;
 fechado=j.status!="open";$("#st").textContent=fechado?"🔴 fechado":"🟢 aberto";$("#t").disabled=$("#b").disabled=$("#fechar").disabled=fechado;
 if(fechado){$("#tr").style.display="";$("#tr").href=U+"/transcript"+q}}catch(e){}}
$("#f").onsubmit=async e=>{e.preventDefault();const v=$("#t").value.trim();if(!v||fechado)return;$("#t").value="";
 const r=await fetch(U+"/messages"+q,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text:v})});
 if(!r.ok){$("#aviso").textContent="Não foi possível enviar ("+r.status+").";}else{$("#aviso").textContent="";puxa()}};
$("#t").addEventListener("keydown",e=>{if(e.key=="Enter"&&!e.shiftKey){e.preventDefault();$("#f").requestSubmit()}});
$("#fechar").onclick=async()=>{if(!confirm("Fechar este ticket? O transcript será enviado por WhatsApp."))return;
 const r=await fetch(U+"/close"+q,{method:"POST"});$("#aviso").textContent=r.ok?"Ticket fechado. Transcript enviado por WhatsApp.":"Não foi possível fechar.";puxa()};
puxa();setInterval(puxa,3000);
</script></body></html>"""


def _papel(t: dict) -> tuple[str | None, str | None]:
    """(papel, telefone_admin). papel: admin | creator. O link com ?adm= válido vira admin."""
    tel = _admin_do_token(t["_id"], request.args.get("adm"))
    if tel:
        return "admin", tel
    if request.args.get("adm"):
        return None, None                              # token de admin inválido: nega
    return "creator", None


def register(app):
    try:                                                 # webhooks já vistos expiram em 7 dias
        _vistos().create_index("ts", expireAfterSeconds=7 * 86400)
    except Exception:
        pass

    @app.route("/whatsapp/webhook", methods=["GET"])
    def wa_webhook_verificar():
        ok = (request.args.get("hub.mode") == "subscribe" and _cfg("WA_VERIFY_TOKEN")
              and hmac.compare_digest(request.args.get("hub.verify_token", ""), _cfg("WA_VERIFY_TOKEN")))
        if ok:
            return Response(request.args.get("hub.challenge", ""), mimetype="text/plain")
        return Response("forbidden", status=403)

    @app.route("/whatsapp/webhook", methods=["POST"])
    def wa_webhook_receber():
        corpo = request.get_data()
        if not _assinatura_ok(corpo):
            return Response("assinatura inválida", status=403)
        try:
            dados = json.loads(corpo)
        except ValueError:
            return Response("ok", status=200)
        for entrada in dados.get("entry", []):
            for ch in entrada.get("changes", []):
                v = ch.get("value", {})
                nomes = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in v.get("contacts", [])}
                for m in v.get("messages", []):
                    if not _primeira_vez(m.get("id")):
                        continue
                    try:
                        tratar_mensagem(m, nomes.get(m.get("from"), ""))
                    except Exception as e:                     # nunca devolve erro ao Meta (ele reenviaria)
                        print(f"[whatsapp] erro tratando mensagem: {type(e).__name__}: {e}")
        return Response("ok", status=200)

    @app.route("/whatsapp/tickets/<tid>", methods=["GET"])
    def wa_pagina(tid):
        if not re.fullmatch(r"[0-9a-f]{24}", tid):
            return Response("Ticket não encontrado.", status=404)
        t = _tickets().find_one({"_id": tid})
        papel, _ = _papel(t) if t else (None, None)
        if not t or not papel:
            return Response("Ticket não encontrado.", status=404)
        r = Response(PAGINA.replace("__ID8__", tid[:8]).replace("__ID__", tid), mimetype="text/html")
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Robots-Tag"] = "noindex"
        r.headers["Referrer-Policy"] = "no-referrer"       # o link-segredo não vaza para outros sites
        return r

    @app.route("/whatsapp/tickets/<tid>/messages", methods=["GET"])
    def wa_msgs(tid):
        t = _tickets().find_one({"_id": tid}) if re.fullmatch(r"[0-9a-f]{24}", tid) else None
        papel, _ = _papel(t) if t else (None, None)
        if not papel:
            return jsonify({"ok": False}), 404
        try:
            depois = int(request.args.get("after", "0"))
        except ValueError:
            depois = 0
        msgs = [{"n": m["n"], "de": m["de"], "nome": m["nome"], "texto": m["texto"], "hora": _fmt(m["ts"])}
                for m in t.get("messages", []) if m["n"] > depois]
        return jsonify({"ok": True, "status": t["status"], "papel": papel, "messages": msgs})

    @app.route("/whatsapp/tickets/<tid>/messages", methods=["POST"])
    def wa_enviar_msg(tid):
        t = _tickets().find_one({"_id": tid}) if re.fullmatch(r"[0-9a-f]{24}", tid) else None
        papel, tel = _papel(t) if t else (None, None)
        if not papel:
            return jsonify({"ok": False}), 404
        if t["status"] != "open":
            return jsonify({"ok": False, "erro": "ticket fechado"}), 409
        texto = str((request.get_json(silent=True) or {}).get("text", "")).strip()[:MAX_TEXTO]
        if not texto:
            return jsonify({"ok": False, "erro": "mensagem vazia"}), 400
        if papel == "admin":
            _tickets().update_one({"_id": tid, "responsavel": None}, {"$set": {"responsavel": tel}})
            m = _add_msg(tid, "admin", "Suporte Crystal ★", texto)
            if m:
                wa_texto(t["phone"], f"💬 *Suporte Crystal ★*\n{texto}")      # vai para o WhatsApp de quem abriu
        else:
            m = _add_msg(tid, "creator", t["name"], texto)
        if not m:
            return jsonify({"ok": False, "erro": "limite do ticket"}), 429
        return jsonify({"ok": True, "n": m["n"]})

    @app.route("/whatsapp/tickets/<tid>/close", methods=["POST"])
    def wa_fechar(tid):
        t = _tickets().find_one({"_id": tid}) if re.fullmatch(r"[0-9a-f]{24}", tid) else None
        papel, tel = _papel(t) if t else (None, None)
        if not papel:
            return jsonify({"ok": False}), 404
        quem = "Suporte" if papel == "admin" else t["name"]
        if papel == "admin":
            _tickets().update_one({"_id": tid, "responsavel": None}, {"$set": {"responsavel": tel}})
        rel = fechar_ticket(tid, quem)
        if rel is None:
            return jsonify({"ok": False, "erro": "já fechado"}), 409
        return jsonify({"ok": True, "envio": rel})

    @app.route("/whatsapp/tickets/<tid>/transcript", methods=["GET"])
    def wa_transcript(tid):
        t = _tickets().find_one({"_id": tid}) if re.fullmatch(r"[0-9a-f]{24}", tid) else None
        papel, _ = _papel(t) if t else (None, None)
        if not papel or t["status"] != "closed":
            return Response("Não disponível.", status=404)
        r = Response(_html_transcript(t), mimetype="text/html")
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Robots-Tag"] = "noindex"
        return r

