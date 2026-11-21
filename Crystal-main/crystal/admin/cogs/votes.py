"""Votos da Crystal no top.gg (histórico gravado pelo webhook do bot)."""
from flask import Blueprint, render_template, session, request

from core import require_dev, proxy_get, pagina_arg

bp = Blueprint("votes", __name__)


@bp.route("/votes")
@require_dev
def votes_page():
    return render_template("votes.html", user=session["user"])


@bp.route("/api/votes")
@require_dev
def proxy_votes():
    return proxy_get("/internal/admin/votes", page=pagina_arg(), q=request.args.get("q", ""))
