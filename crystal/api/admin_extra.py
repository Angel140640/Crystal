"""
Rotas extras do painel admin (admin.crystalbot.xyz), separadas do app.py:
  · /internal/admin/overview/extra   → cards extras da Visão Geral
  · /internal/admin/votes            → quem votou na Crystal no top.gg
  · /internal/admin/daily            → quem resgatou o daily
  · /internal/admin/devs[/add|/remove]
  · /internal/admin/status[/set]     → status.crystalbot.xyz (mesmo que *cmdadmin update)
Tudo atrás do X-Internal-Key; quem confere se o usuário é dev é o serviço `admin`.
"""
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import jsonify, request

from db import (
    economy, users, known_users, devs, logs,
    topgg_votes, topgg_vote_log, status_services, status_events,
    marketplace_templates, marketplace_installs,
)

TZ_BR = ZoneInfo("America/Sao_Paulo")
PER_PAGE = 25

# mesmos ids/rótulos de bot*/cogs/admin_commands.py (STATUS_SERVICOS)
STATUS_SERVICOS = {
    "crystal-bot": "Crystal Cluster #crystal",
    "crystal-bot2": "Crystal Cluster #arcane",
    "crystal-site": "Site",
    "crystal-api": "Api",
    "crystal-docs": "Documentação",
}
STATUS_VALIDOS = {"ok", "maint", "warn", "down"}


def _int(v, padrao, minimo=1, maximo=10_000):
    try:
        return max(minimo, min(int(v), maximo))
    except (TypeError, ValueError):
        return padrao


def _user_info(uid):
    ku = known_users.find_one({"user_id": uid}) or {}
    return {
        "user_id": uid,
        "username": ku.get("username") or "Desconhecido",
        "avatar": ku.get("avatar"),
    }


def _resolver_usuarios(q: str):
    """Texto → lista de user_ids (por ID exato ou nome parecido)."""
    q = (q or "").strip()
    if not q:
        return None
    ids = set()
    if q.isdigit():
        ids.add(int(q))
    for ku in known_users.find({"username": {"$regex": re.escape(q), "$options": "i"}}).limit(50):
        ids.add(ku["user_id"])
    return list(ids)


def register(app, *, require_internal_key, day_start_ts):

    # ─── Visão geral: cards extras ───────────────────────────────────────────
    @app.route("/internal/admin/overview/extra")
    @require_internal_key
    def admin_overview_extra():
        hoje = day_start_ts()
        agora = int(time.time())
        return jsonify({
            "ok": True,
            "votos_hoje": topgg_vote_log.count_documents({"ts": {"$gte": hoje}}),
            "votos_total": topgg_vote_log.count_documents({}),
            "daily_hoje": economy.count_documents({"last_daily": {"$gte": int(hoje)}}),
            "vips_ativos": users.count_documents({"premium_until": {"$gt": agora}}),
            "devs": devs.count_documents({}),
            "templates": marketplace_templates.count_documents({"publicado": {"$ne": False}}),
            "instalacoes": marketplace_installs.count_documents({}),
            "comandos_erro_hoje": logs.count_documents(
                {"tipo": "command", "status": "erro", "timestamp": {"$gte": hoje}}),
            "dashboard_hoje": logs.count_documents(
                {"tipo": "dashboard", "timestamp": {"$gte": hoje}}),
        })

    # ─── Votos do top.gg ─────────────────────────────────────────────────────
    @app.route("/internal/admin/votes")
    @require_internal_key
    def admin_votes():
        page = _int(request.args.get("page"), 1)
        q = request.args.get("q", "")
        hoje = day_start_ts()
        semana = hoje - 6 * 86400

        query = {}
        ids = _resolver_usuarios(q)
        if ids is not None:
            query["user_id"] = {"$in": ids}

        total = topgg_vote_log.count_documents(query)
        docs = list(
            topgg_vote_log.find(query).sort("ts", -1)
            .skip((page - 1) * PER_PAGE).limit(PER_PAGE)
        )
        votos = []
        for d in docs:
            info = _user_info(d["user_id"])
            votos.append({
                **info,
                "ts": d.get("ts"),
                "bot_name": d.get("bot_name"),
                "reward": d.get("reward"),
                "rubis": d.get("rubis", 0),
                "vip_dias": d.get("vip_dias", 0),
                "cycle": d.get("cycle"),
                "total_votes": d.get("total_votes"),
            })

        top = []
        for d in topgg_votes.find({}).sort("total_votes", -1).limit(10):
            top.append({**_user_info(d["user_id"]), "total": d.get("total_votes", 0),
                        "ciclo": d.get("cycle_votes", 0), "ultimo": d.get("last_vote_at")})

        # votos por dia (7 dias, fuso de Brasília)
        por_dia = []
        for i in range(6, -1, -1):
            ini = hoje - i * 86400
            por_dia.append({
                "dia": datetime.fromtimestamp(ini, TZ_BR).strftime("%d/%m"),
                "votos": topgg_vote_log.count_documents({"ts": {"$gte": ini, "$lt": ini + 86400}}),
            })

        return jsonify({
            "ok": True,
            "resumo": {
                "hoje": topgg_vote_log.count_documents({"ts": {"$gte": hoje}}),
                "semana": topgg_vote_log.count_documents({"ts": {"$gte": semana}}),
                "total_registrado": topgg_vote_log.count_documents({}),
                "eleitores": topgg_votes.count_documents({}),
                "total_contado": sum(d.get("total_votes", 0) for d in topgg_votes.find({}, {"total_votes": 1})),
            },
            "por_dia": por_dia,
            "top": top,
            "votos": votos,
            "total": total, "page": page, "per_page": PER_PAGE,
        })

    # ─── Daily ───────────────────────────────────────────────────────────────
    @app.route("/internal/admin/daily")
    @require_internal_key
    def admin_daily():
        page = _int(request.args.get("page"), 1)
        q = request.args.get("q", "")
        modo = request.args.get("modo", "hoje")      # hoje | todos
        hoje = int(day_start_ts())

        query = {"last_daily": {"$gt": 0}}
        if modo != "todos":
            query["last_daily"] = {"$gte": hoje}
        ids = _resolver_usuarios(q)
        if ids is not None:
            query["user_id"] = {"$in": ids}

        total = economy.count_documents(query)
        docs = list(
            economy.find(query).sort("last_daily", -1)
            .skip((page - 1) * PER_PAGE).limit(PER_PAGE)
        )
        resgates = []
        for d in docs:
            ultimo = int(d.get("last_daily") or 0)
            resgates.append({
                **_user_info(d["user_id"]),
                "last_daily": ultimo,
                "resgatou_hoje": ultimo >= hoje,
                "streak": d.get("streak", 0),
                "wallet": d.get("wallet", 0),
            })

        top_streak = [
            {**_user_info(d["user_id"]), "streak": d.get("streak", 0),
             "last_daily": int(d.get("last_daily") or 0)}
            for d in economy.find({"streak": {"$gt": 0}}).sort("streak", -1).limit(10)
        ]

        por_dia = []
        for i in range(6, -1, -1):
            ini = hoje - i * 86400
            por_dia.append({
                "dia": datetime.fromtimestamp(ini, TZ_BR).strftime("%d/%m"),
                # economy só guarda o último resgate; o log "daily" (site) complementa o histórico
                "resgates": logs.count_documents({"tipo": "daily", "timestamp": {"$gte": ini, "$lt": ini + 86400}}),
            })

        recompensa = list(logs.aggregate([
            {"$match": {"tipo": "daily", "timestamp": {"$gte": hoje}}},
            {"$group": {"_id": None, "total": {"$sum": "$reward"}}},
        ]))
        return jsonify({
            "ok": True,
            "resumo": {
                "hoje": economy.count_documents({"last_daily": {"$gte": hoje}}),
                "contas": economy.count_documents({}),
                "com_streak": economy.count_documents({"streak": {"$gt": 0}}),
                "rubis_hoje_site": recompensa[0]["total"] if recompensa else 0,
            },
            "por_dia": por_dia,
            "top_streak": top_streak,
            "resgates": resgates,
            "total": total, "page": page, "per_page": PER_PAGE, "modo": modo,
        })

    # ─── Devs (collection `devs`, a mesma do *cmdadmin devs) ─────────────────
    @app.route("/internal/admin/devs")
    @require_internal_key
    def admin_devs_list():
        return jsonify({"ok": True, "devs": [_user_info(d["user_id"]) for d in devs.find({})]})

    @app.route("/internal/admin/devs/add", methods=["POST"])
    @require_internal_key
    def admin_devs_add():
        uid = (request.get_json(force=True) or {}).get("user_id")
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "user_id inválido"}), 400
        devs.update_one({"user_id": uid}, {"$set": {"user_id": uid, "added_at": int(time.time())}}, upsert=True)
        return jsonify({"ok": True})

    @app.route("/internal/admin/devs/remove", methods=["POST"])
    @require_internal_key
    def admin_devs_remove():
        body = request.get_json(force=True) or {}
        try:
            uid = int(body.get("user_id"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "user_id inválido"}), 400
        if devs.count_documents({}) <= 1:
            return jsonify({"ok": False, "error": "não dá pra remover o último dev"}), 400
        if body.get("by") and str(body.get("by")) == str(uid):
            return jsonify({"ok": False, "error": "você não pode remover a si mesmo pelo painel"}), 400
        r = devs.delete_one({"user_id": uid})
        return jsonify({"ok": True, "removido": r.deleted_count})

    # ─── Status dos serviços ─────────────────────────────────────────────────
    @app.route("/internal/admin/status")
    @require_internal_key
    def admin_status():
        atuais = {d["_id"]: d for d in status_services.find({})}
        servicos = []
        for sid, nome in STATUS_SERVICOS.items():
            d = atuais.get(sid) or {}
            servicos.append({
                "id": sid, "nome": nome,
                "status": d.get("status", "ok"),
                "reason": d.get("reason"),
                "source": d.get("source"),
                "since": d.get("since"),
            })
        eventos = []
        for e in status_events.find({}).sort("started_at", -1).limit(15):
            eventos.append({
                "service": e.get("service"),
                "nome": STATUS_SERVICOS.get(e.get("service"), e.get("service")),
                "status": e.get("status"), "reason": e.get("reason"),
                "started_at": e.get("started_at"), "ended_at": e.get("ended_at"),
                "kind": e.get("kind"),
            })
        return jsonify({"ok": True, "servicos": servicos, "eventos": eventos})

    @app.route("/internal/admin/status/set", methods=["POST"])
    @require_internal_key
    def admin_status_set():
        body = request.get_json(force=True) or {}
        sid = body.get("service")
        status = body.get("status")
        motivo = (body.get("reason") or "").strip()[:500] or None
        if sid not in STATUS_SERVICOS or status not in STATUS_VALIDOS:
            return jsonify({"ok": False, "error": "serviço ou status inválido"}), 400
        if status in ("warn", "down") and not motivo:
            return jsonify({"ok": False, "error": "informe uma descrição para 🟡/🔴"}), 400
        if status in ("ok", "maint"):
            motivo = None
        try:
            by = int(body.get("by")) if body.get("by") else None
        except (TypeError, ValueError):
            by = None

        agora = time.time()
        # mesma lógica de _status_definir() no bot: qualquer troca encerra incidentes abertos
        status_events.update_many({"service": sid, "ended_at": None}, {"$set": {"ended_at": agora}})
        if status in ("warn", "down"):
            status_events.insert_one({
                "service": sid, "status": status,
                "kind": "crash" if status == "warn" else "kill",
                "reason": motivo, "started_at": agora, "ended_at": None, "by": by,
            })
        status_services.update_one(
            {"_id": sid},
            {"$set": {"status": status, "reason": motivo, "source": "manual", "since": agora, "by": by},
             "$unset": {"prev": "", "prev_reason": "", "prev_since": ""}},
            upsert=True,
        )
        return jsonify({"ok": True})
