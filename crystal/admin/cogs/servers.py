from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get

bp = Blueprint("servers", __name__)


@bp.route("/servers")
@require_dev
def servers_page():
    return render_template("servers.html", user=session["user"])


@bp.route("/api/servers/list")
@require_dev
def proxy_servers_list():
    return proxy_get("/internal/admin/servers/list", q=request.args.get("q", ""))
