"""Gerência dos templates do Marketplace (site.crystalbot.xyz/marketplace)."""
from urllib.parse import quote

from flask import Blueprint, render_template, session

from core import require_dev, proxy_get, proxy_post, proxy_delete

bp = Blueprint("marketplace_admin", __name__)


@bp.route("/marketplace")
@require_dev
def marketplace_page():
    return render_template("marketplace.html", user=session["user"])


@bp.route("/api/marketplace/templates")
@require_dev
def proxy_mkt_list():
    return proxy_get("/internal/admin/marketplace/templates")


@bp.route("/api/marketplace/templates/<slug>")
@require_dev
def proxy_mkt_get(slug):
    return proxy_get(f"/internal/admin/marketplace/templates/{quote(slug, safe='')}")


@bp.route("/api/marketplace/templates", methods=["POST"])
@require_dev
def proxy_mkt_save():
    return proxy_post("/internal/admin/marketplace/templates", ids=False)


@bp.route("/api/marketplace/templates/<slug>/publicar", methods=["POST"])
@require_dev
def proxy_mkt_publish(slug):
    return proxy_post(f"/internal/admin/marketplace/templates/{quote(slug, safe='')}/publicar", ids=False)


@bp.route("/api/marketplace/templates/<slug>", methods=["DELETE"])
@require_dev
def proxy_mkt_delete(slug):
    return proxy_delete(f"/internal/admin/marketplace/templates/{quote(slug, safe='')}")
