from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get, proxy_post

bp = Blueprint("bans", __name__)


@bp.route("/bans")
@require_dev
def bans_page():
    return render_template("bans.html", user=session["user"])


@bp.route("/api/bans/overview")
@require_dev
def proxy_bans_overview():
    return proxy_get("/internal/admin/bans/overview")


@bp.route("/api/bans/users")
@require_dev
def proxy_bans_users():
    return proxy_get("/internal/admin/bans/users", q=request.args.get("q", ""))


@bp.route("/api/bans/servers")
@require_dev
def proxy_bans_servers():
    return proxy_get("/internal/admin/bans/servers", q=request.args.get("q", ""))


@bp.route("/api/bans/user", methods=["POST"])
@require_dev
def proxy_ban_user_toggle():
    return proxy_post("/internal/admin/bans/user")


@bp.route("/api/bans/server", methods=["POST"])
@require_dev
def proxy_ban_server_toggle():
    return proxy_post("/internal/admin/bans/server")
