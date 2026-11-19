from flask import Blueprint, render_template, session

from core import require_dev, proxy_get

bp = Blueprint("overview", __name__)


@bp.route("/overview")
@require_dev
def overview():
    return render_template("overview.html", user=session["user"])


@bp.route("/api/overview")
@require_dev
def proxy_overview():
    return proxy_get("/internal/admin/overview")


@bp.route("/api/overview/extra")
@require_dev
def proxy_overview_extra():
    return proxy_get("/internal/admin/overview/extra")
