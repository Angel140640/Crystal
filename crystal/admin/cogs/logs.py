from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get

bp = Blueprint("logs", __name__)


@bp.route("/logs")
@require_dev
def logs_page():
    return render_template("logs.html", user=session["user"])


@bp.route("/api/logs")
@require_dev
def proxy_logs():
    return proxy_get("/internal/admin/logs", **request.args)


@bp.route("/api/search/users")
@require_dev
def proxy_search_users():
    return proxy_get("/internal/admin/search/users", q=request.args.get("q", ""))


@bp.route("/api/search/servers")
@require_dev
def proxy_search_servers():
    return proxy_get("/internal/admin/search/servers", q=request.args.get("q", ""))
