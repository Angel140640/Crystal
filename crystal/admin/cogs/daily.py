"""Quem resgatou o daily (bot + site) — usa economy.last_daily/streak."""
from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get, pagina_arg

bp = Blueprint("daily", __name__)


@bp.route("/daily")
@require_dev
def daily_page():
    return render_template("daily.html", user=session["user"])


@bp.route("/api/daily")
@require_dev
def proxy_daily():
    return proxy_get("/internal/admin/daily", page=pagina_arg(), q=request.args.get("q", ""),
                     modo=request.args.get("modo", "hoje"))
