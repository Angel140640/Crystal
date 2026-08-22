"""
Crystal — serviço ADMIN (admin.crystalbot.xyz)
Flask "de vitrine", igual ao serviço `site`: renderiza templates e cuida da
sessão. Não fala com o MongoDB nem com o Discord diretamente — tudo passa
pelo serviço `api` (rede interna, via X-Internal-Key).

Só usuários cadastrados na collection `devs` (gerenciada pelo próprio bot,
`*cmdadmin devs add/remov/list`) conseguem passar do login.
"""

import os
from functools import wraps
from urllib.parse import urlencode

import requests
from flask import (
    Flask,
    render_template,
    session,
    redirect,
    request,
    jsonify,
)
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = os.getenv("FLASK_SECRET", "crystal-admin-default-secret-2026")

API_URL = os.getenv("API_URL", "https://api.crystalbot.xyz")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")
CLIENT_ID = os.getenv("CLIENT_ID")
PUBLIC_URL = os.getenv("PUBLIC_URL", "https://admin.crystalbot.xyz")


# ─── API HELPERS ─────────────────────────────────────────────────────────────

def _api_headers():
    headers = {}
    if INTERNAL_API_KEY:
        headers["X-Internal-Key"] = INTERNAL_API_KEY
    return headers


def api_get(path, **params):
    return requests.get(f"{API_URL}{path}", params=params, headers=_api_headers(), timeout=10)


def api_post(path, json_body):
    return requests.post(f"{API_URL}{path}", json=json_body, headers=_api_headers(), timeout=10)


# ─── AUTH ─────────────────────────────────────────────────────────────────────

def get_redirect_uri():
    explicit = os.getenv("REDIRECT_URI")
    if explicit:
        return explicit
    try:
        return f"{request.scheme}://{request.host}/callback"
    except Exception:
        return f"{PUBLIC_URL}/callback"


def require_dev(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return redirect(f"/login?next={request.path}")
        if not session.get("is_dev"):
            return render_template("acesso_negado.html"), 403
        return func(*args, **kwargs)
    return wrapper


@app.route("/")
def home():
    if "user" in session and session.get("is_dev"):
        return redirect("/overview")
    return redirect("/login")


@app.route("/login")
def login():
    if not CLIENT_ID:
        return ("❌ CLIENT_ID não configurado.", 500)

    redirect_uri = get_redirect_uri()
    next_path = request.args.get("next", "/overview")
    session["post_login_redirect"] = next_path if next_path.startswith("/") else "/overview"

    params = urlencode({
        "client_id": CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        # só "identify" — o painel admin não precisa saber em quais servidores
        # o usuário está, só quem ele é (pra checar contra a collection `devs`)
        "scope": "identify",
    })
    return redirect("https://discord.com/api/oauth2/authorize?" + params)


@app.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        return redirect("/login")

    r = api_post("/internal/oauth/exchange", {"code": code, "redirect_uri": get_redirect_uri()})
    if r.status_code != 200 or not r.json().get("ok"):
        return ("❌ Falha na autenticação com o Discord.", 400)

    data = r.json()
    user = data.get("user")

    dev_check = api_get("/internal/admin/check-dev", user_id=user["id"])
    is_dev = dev_check.status_code == 200 and dev_check.json().get("is_dev", False)

    session["access_token"] = data.get("access_token")
    session["user"] = user
    session["is_dev"] = is_dev

    if not is_dev:
        return render_template("acesso_negado.html"), 403

    dest = session.pop("post_login_redirect", "/overview")
    return redirect(dest)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


# ─── PÁGINAS ──────────────────────────────────────────────────────────────────

@app.route("/overview")
@require_dev
def overview():
    return render_template("overview.html", user=session["user"])


@app.route("/logs")
@require_dev
def logs_page():
    return render_template("logs.html", user=session["user"])


@app.route("/bans")
@require_dev
def bans_page():
    return render_template("bans.html", user=session["user"])


@app.route("/economy")
@require_dev
def economy_page():
    return render_template("economy.html", user=session["user"])


@app.route("/vips")
@require_dev
def vips_page():
    return render_template("vips.html", user=session["user"])


@app.route("/servers")
@require_dev
def servers_page():
    return render_template("servers.html", user=session["user"])


# ─── PROXY JSON (chamado pelo JS das páginas acima) ──────────────────────────
# Tudo aqui embaixo exige sessão de dev válida — o front-end nunca fala com a
# `api` diretamente, sempre passa por essas rotas (assim o X-Internal-Key
# nunca é exposto ao navegador).

@app.route("/api/overview")
@require_dev
def proxy_overview():
    r = api_get("/internal/admin/overview")
    return jsonify(r.json()), r.status_code


@app.route("/api/logs")
@require_dev
def proxy_logs():
    r = api_get("/internal/admin/logs", **request.args)
    return jsonify(r.json()), r.status_code


@app.route("/api/search/users")
@require_dev
def proxy_search_users():
    r = api_get("/internal/admin/search/users", q=request.args.get("q", ""))
    return jsonify(r.json()), r.status_code


@app.route("/api/search/servers")
@require_dev
def proxy_search_servers():
    r = api_get("/internal/admin/search/servers", q=request.args.get("q", ""))
    return jsonify(r.json()), r.status_code


@app.route("/api/bans/overview")
@require_dev
def proxy_bans_overview():
    r = api_get("/internal/admin/bans/overview")
    return jsonify(r.json()), r.status_code


@app.route("/api/bans/users")
@require_dev
def proxy_bans_users():
    r = api_get("/internal/admin/bans/users", q=request.args.get("q", ""))
    return jsonify(r.json()), r.status_code


@app.route("/api/bans/servers")
@require_dev
def proxy_bans_servers():
    r = api_get("/internal/admin/bans/servers", q=request.args.get("q", ""))
    return jsonify(r.json()), r.status_code


@app.route("/api/bans/user", methods=["POST"])
@require_dev
def proxy_ban_user_toggle():
    r = api_post("/internal/admin/bans/user", request.get_json(force=True))
    return jsonify(r.json()), r.status_code


@app.route("/api/bans/server", methods=["POST"])
@require_dev
def proxy_ban_server_toggle():
    r = api_post("/internal/admin/bans/server", request.get_json(force=True))
    return jsonify(r.json()), r.status_code


@app.route("/api/economy/top")
@require_dev
def proxy_economy_top():
    r = api_get("/internal/admin/economy/top")
    return jsonify(r.json()), r.status_code


@app.route("/api/economy/search")
@require_dev
def proxy_economy_search():
    r = api_get("/internal/admin/economy/search", q=request.args.get("q", ""))
    return jsonify(r.json()), r.status_code


@app.route("/api/economy/edit", methods=["POST"])
@require_dev
def proxy_economy_edit():
    r = api_post("/internal/admin/economy/edit", request.get_json(force=True))
    return jsonify(r.json()), r.status_code


@app.route("/api/vips/list")
@require_dev
def proxy_vips_list():
    r = api_get("/internal/admin/vips/list", ordem=request.args.get("ordem", "desc"))
    return jsonify(r.json()), r.status_code


@app.route("/api/vips/add", methods=["POST"])
@require_dev
def proxy_vips_add():
    r = api_post("/internal/admin/vips/add", request.get_json(force=True))
    return jsonify(r.json()), r.status_code


@app.route("/api/vips/remove", methods=["POST"])
@require_dev
def proxy_vips_remove():
    r = api_post("/internal/admin/vips/remove", request.get_json(force=True))
    return jsonify(r.json()), r.status_code


@app.route("/api/servers/list")
@require_dev
def proxy_servers_list():
    r = api_get("/internal/admin/servers/list", q=request.args.get("q", ""))
    return jsonify(r.json()), r.status_code


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8002"))
    app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)
