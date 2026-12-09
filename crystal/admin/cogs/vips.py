from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get, proxy_post

bp = Blueprint("vips", __name__)


@bp.route("/vips")
@require_dev
def vips_page():
    return render_template("vips.html", user=session["user"])


@bp.route("/api/vips/list")
@require_dev
def proxy_vips_list():
    return proxy_get("/internal/admin/vips/list", ordem=request.args.get("ordem", "desc"))


@bp.route("/api/vips/add", methods=["POST"])
@require_dev
def proxy_vips_add():
    return proxy_post("/internal/admin/vips/add")


@bp.route("/api/vips/remove", methods=["POST"])
@require_dev
def proxy_vips_remove():
    return proxy_post("/internal/admin/vips/remove")
