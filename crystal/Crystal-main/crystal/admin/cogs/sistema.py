"""Sistema: devs (collection `devs`) e status dos serviços (status.crystalbot.xyz)."""
from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get, proxy_post

bp = Blueprint("sistema", __name__)


@bp.route("/sistema")
@require_dev
def sistema_page():
    return render_template("sistema.html", user=session["user"])


@bp.route("/api/devs")
@require_dev
def proxy_devs():
    return proxy_get("/internal/admin/devs")


@bp.route("/api/devs/add", methods=["POST"])
@require_dev
def proxy_devs_add():
    return proxy_post("/internal/admin/devs/add")


@bp.route("/api/devs/remove", methods=["POST"])
@require_dev
def proxy_devs_remove():
    body = dict(request.get_json(silent=True) or {})
    body["by"] = session["user"]["id"]   # impede se auto-remover
    return proxy_post("/internal/admin/devs/remove", body)


@bp.route("/api/status")
@require_dev
def proxy_status():
    return proxy_get("/internal/admin/status")


@bp.route("/api/status/set", methods=["POST"])
@require_dev
def proxy_status_set():
    body = dict(request.get_json(silent=True) or {})
    body["by"] = session["user"]["id"]
    return proxy_post("/internal/admin/status/set", body)
