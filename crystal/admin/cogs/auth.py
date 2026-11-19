"""Login com Discord (só `identify`) + checagem contra a collection `devs`."""
from urllib.parse import urlencode

from flask import Blueprint, render_template, session, redirect, request

from core import CLIENT_ID, api_get, api_post, get_redirect_uri

bp = Blueprint("auth", __name__)


def _next_seguro(path):
    # só caminhos internos ("/x"), nunca "//host" nem URLs externas
    return path if path and path.startswith("/") and not path.startswith("//") else "/overview"


@bp.route("/")
def home():
    if "user" in session and session.get("is_dev"):
        return redirect("/overview")
    return redirect("/login")


@bp.route("/login")
def login():
    if not CLIENT_ID:
        return ("❌ CLIENT_ID não configurado.", 500)
    session["post_login_redirect"] = _next_seguro(request.args.get("next"))
    params = urlencode({
        "client_id": CLIENT_ID,
        "redirect_uri": get_redirect_uri(),
        "response_type": "code",
        "scope": "identify",
    })
    return redirect("https://discord.com/api/oauth2/authorize?" + params)


@bp.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        return redirect("/login")

    try:
        r = api_post("/internal/oauth/exchange", {"code": code, "redirect_uri": get_redirect_uri()})
        ok = r.status_code == 200 and r.json().get("ok")
    except Exception:
        ok = False
    if not ok:
        return ("❌ Falha na autenticação com o Discord.", 400)

    data = r.json()
    user = data.get("user")
    try:
        dev_check = api_get("/internal/admin/check-dev", user_id=user["id"])
        is_dev = dev_check.status_code == 200 and dev_check.json().get("is_dev", False)
    except Exception:
        is_dev = False

    session["access_token"] = data.get("access_token")
    session["user"] = user
    session["is_dev"] = is_dev

    if not is_dev:
        return render_template("acesso_negado.html"), 403
    return redirect(_next_seguro(session.pop("post_login_redirect", "/overview")))


@bp.route("/logout")
def logout():
    session.clear()
    return redirect("/login")
