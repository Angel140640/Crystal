from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get, proxy_post

bp = Blueprint("economy", __name__)


@bp.route("/economy")
@require_dev
def economy_page():
    return render_template("economy.html", user=session["user"])


@bp.route("/api/economy/top")
@require_dev
def proxy_economy_top():
    return proxy_get("/internal/admin/economy/top")


@bp.route("/api/economy/search")
@require_dev
def proxy_economy_search():
    return proxy_get("/internal/admin/economy/search", q=request.args.get("q", ""))


@bp.route("/api/economy/edit", methods=["POST"])
@require_dev
def proxy_economy_edit():
    return proxy_post("/internal/admin/economy/edit")
