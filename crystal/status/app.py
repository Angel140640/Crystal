"""
Crystal — serviço STATUS
Serve status.crystalbot.xyz: uma página pública com o estado de cada serviço
da Crystal e o histórico dos últimos 50 dias (uma barrinha por dia).

Estados:
  ok    🟢 funcionando normalmente
  warn  🟡 falha(s) detectada(s)      (marcado com `*cmdadmin update crash`)
  down  🔴 desligou de repente        (detecção automática ou `... kill`)
  maint 🔵 em atualização             (marcado com `*cmdadmin update att`)

Este processo também roda o MONITOR: a cada CHECK_INTERVAL segundos ele
verifica se cada serviço está vivo e, se um deles cair, marca 🔴 sozinho —
exceto se o serviço estiver em 🔵 (atualização). Quando um serviço que caiu
sozinho volta, ele volta pro estado anterior sem ninguém precisar mexer.

Os comandos `*cmdadmin update ...` (cog admin_commands do bot) escrevem nas
mesmas collections que este serviço lê:
  status_services  — estado atual de cada serviço
  status_events    — incidentes (🟡 e 🔴) para o changelog
  status_daily     — segundos em cada estado, por serviço e por dia
"""
import os
import math
import time
import uuid
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, send_from_directory
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

load_dotenv()

app = Flask(__name__, template_folder="templates", static_folder="static")

TZ = ZoneInfo("America/Sao_Paulo")
DIAS = 50                                                # barrinhas na página
INTERVALO = int(os.getenv("CHECK_INTERVAL", "30"))       # segundos entre checagens
FALHAS_PARA_CAIR = int(os.getenv("CHECK_FAILS", "2"))    # checagens seguidas até dar 🔴
CLUSTER_STALE = int(os.getenv("CLUSTER_STALE_SECONDS", "100"))  # heartbeat do bot velho demais
HTTP_TIMEOUT = 8

# id = nome do serviço no sv (é o que se digita nos comandos)
SERVICOS = [
    {"id": "crystal-bot",  "nome": "Crystal Cluster #crystal", "tipo": "cluster", "instance": "crystal"},
    {"id": "crystal-bot2", "nome": "Crystal Cluster #arcane",  "tipo": "cluster", "instance": "arcane"},
    {"id": "crystal-site", "nome": "Site",         "tipo": "http", "url": os.getenv("CHECK_SITE_URL", "http://127.0.0.1:8000/")},
    {"id": "crystal-api",  "nome": "Api",          "tipo": "http", "url": os.getenv("CHECK_API_URL",  "http://127.0.0.1:3000/")},
    {"id": "crystal-docs", "nome": "Documentação", "tipo": "http", "url": os.getenv("CHECK_DOCS_URL", "http://127.0.0.1:8080/")},
]
NOMES = {s["id"]: s["nome"] for s in SERVICOS}

client = MongoClient(os.getenv("MONGO_URI"), serverSelectionTimeoutMS=5000)
db = client["crystal"]
svc_col = db["status_services"]
ev_col = db["status_events"]
day_col = db["status_daily"]
lock_col = db["status_lock"]
bot_status = db["bot_status"]


# ─── MONITOR ─────────────────────────────────────────────────────────────────

def _vivo(s: dict) -> bool:
    if s["tipo"] == "cluster":
        doc = bot_status.find_one({"_id": f"status:{s['instance']}"})
        if not doc:
            return False
        return (time.time() - doc.get("updated_at", 0)) <= CLUSTER_STALE
    try:
        # Qualquer resposta HTTP = o processo está de pé.
        requests.get(s["url"], timeout=HTTP_TIMEOUT, allow_redirects=False)
        return True
    except requests.RequestException:
        return False


_DONO = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"


def _sou_lider(agora: float) -> bool:
    """Trava simples no Mongo: garante que só UM processo monitore por vez."""
    try:
        lock_col.find_one_and_update(
            {"_id": "monitor", "$or": [{"ate": {"$lt": agora}}, {"dono": _DONO}]},
            {"$set": {"dono": _DONO, "ate": agora + INTERVALO * 3}},
            upsert=True,
        )
        return True
    except DuplicateKeyError:
        return False


def _cair(s: dict, doc: dict, agora: float):
    """Serviço parou de responder sozinho → 🔴 (automático)."""
    motivo = "Parou de responder (detecção automática)"
    svc_col.update_one(
        {"_id": s["id"]},
        {"$set": {
            "status": "down", "reason": motivo, "source": "auto", "since": agora,
            "prev": doc.get("status", "ok"), "prev_reason": doc.get("reason"),
            "prev_since": doc.get("since"),
        }},
    )
    ev_col.insert_one({
        "service": s["id"], "status": "down", "kind": "auto-down", "reason": motivo,
        "started_at": agora, "ended_at": None, "by": None,
    })


def _recuperar(s: dict, doc: dict, agora: float) -> str:
    """Serviço que caiu sozinho voltou → volta ao estado de antes."""
    ev_col.update_many(
        {"service": s["id"], "kind": "auto-down", "ended_at": None},
        {"$set": {"ended_at": agora}},
    )
    anterior = doc.get("prev") or "ok"
    if anterior not in ("ok", "warn"):
        anterior = "ok"
    svc_col.update_one(
        {"_id": s["id"]},
        {"$set": {
            "status": anterior,
            "reason": doc.get("prev_reason") if anterior == "warn" else None,
            "source": "manual" if anterior == "warn" else "auto",
            "since": (doc.get("prev_since") or agora) if anterior == "warn" else agora,
        }, "$unset": {"prev": "", "prev_reason": "", "prev_since": ""}},
    )
    return anterior


def _tick(falhas: dict, ultimo: list):
    agora = time.time()
    if not _sou_lider(agora):
        return
    dt = INTERVALO if not ultimo[0] else min(max(agora - ultimo[0], 1), INTERVALO * 3)
    ultimo[0] = agora
    dia = datetime.fromtimestamp(agora, TZ).strftime("%Y-%m-%d")

    for s in SERVICOS:
        vivo = _vivo(s)
        falhas[s["id"]] = 0 if vivo else falhas.get(s["id"], 0) + 1

        doc = svc_col.find_one({"_id": s["id"]})
        if not doc:
            doc = {"_id": s["id"], "status": "ok", "reason": None, "source": "auto", "since": agora}
            svc_col.update_one({"_id": s["id"]}, {"$setOnInsert": doc}, upsert=True)
        st = doc.get("status", "ok")

        if st != "maint":  # 🔵 = atualização: queda esperada, não vira 🔴
            if not vivo and falhas[s["id"]] >= FALHAS_PARA_CAIR and st != "down":
                _cair(s, doc, agora)
                st = "down"
            elif vivo and st == "down" and doc.get("source") == "auto":
                st = _recuperar(s, doc, agora)

        day_col.update_one(
            {"_id": f"{s['id']}:{dia}"},
            {"$setOnInsert": {"service": s["id"], "day": dia}, "$inc": {st: dt}},
            upsert=True,
        )


def _loop():
    falhas: dict = {}
    ultimo = [0.0]
    while True:
        try:
            _tick(falhas, ultimo)
        except Exception as e:
            print(f"⚠️ Erro no monitor de status: {e}")
        time.sleep(INTERVALO)


_monitor_iniciado = False


def iniciar_monitor():
    global _monitor_iniciado
    if _monitor_iniciado or os.getenv("STATUS_MONITOR", "1") == "0":
        return
    _monitor_iniciado = True
    threading.Thread(target=_loop, name="status-monitor", daemon=True).start()


# ─── DADOS DA PÁGINA ─────────────────────────────────────────────────────────

def _status_do_dia(d: dict | None) -> str:
    if not d:
        return "none"
    for st in ("down", "warn", "maint"):
        if d.get(st, 0) > 0:
            return st
    return "ok" if d.get("ok", 0) > 0 else "none"


def montar_status() -> dict:
    agora = time.time()
    hoje = datetime.now(TZ).date()
    dias = [(hoje - timedelta(days=i)).isoformat() for i in range(DIAS - 1, -1, -1)]

    diarios = {(d["service"], d["day"]): d for d in day_col.find({"day": {"$gte": dias[0]}})}
    estados = {d["_id"]: d for d in svc_col.find({})}

    servicos = []
    for s in SERVICOS:
        est = estados.get(s["id"])
        barras = []
        total = fora = 0
        for dia in dias:
            d = diarios.get((s["id"], dia))
            seg = {k: int(d.get(k, 0)) if d else 0 for k in ("ok", "warn", "down", "maint")}
            total += sum(seg.values())
            fora += seg["down"]
            barras.append({"dia": dia, "status": _status_do_dia(d), **seg})
        uptime = None
        if total > 0:
            uptime = math.floor((total - fora) / total * 10000) / 100
        servicos.append({
            "id": s["id"],
            "nome": s["nome"],
            "status": est["status"] if est else "unknown",
            "motivo": est.get("reason") if est else None,
            "desde": est.get("since") if est else None,
            "uptime": uptime,
            "dias": barras,
        })

    atuais = {sv["status"] for sv in servicos}
    if "down" in atuais:
        geral = "down"
    elif "warn" in atuais:
        geral = "warn"
    elif "maint" in atuais:
        geral = "maint"
    elif atuais == {"unknown"}:
        geral = "unknown"
    else:
        geral = "ok"

    incidentes = [
        {
            "servico": NOMES.get(e["service"], e["service"]),
            "status": e["status"],
            "motivo": e.get("reason"),
            "inicio": e.get("started_at"),
            "fim": e.get("ended_at"),
        }
        for e in ev_col.find({}).sort("started_at", -1).limit(12)
    ]

    return {"geral": geral, "servicos": servicos, "incidentes": incidentes, "agora": agora, "dias": DIAS}


# ─── ROTAS ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    try:
        dados = montar_status()
    except Exception as e:
        print(f"⚠️ Erro ao montar status: {e}")
        dados = None
    return render_template("status.html", dados=dados, dias=DIAS)


@app.route("/api/status")
def api_status():
    try:
        resp = jsonify(montar_status())
    except Exception as e:
        resp = jsonify({"erro": str(e)})
        resp.status_code = 503
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/health")
def health():
    return "ok"


@app.route("/crystal.png")
def crystal_logo():
    return send_from_directory("static", "images/crystal.png", mimetype="image/png")


iniciar_monitor()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8003"))
    app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)
