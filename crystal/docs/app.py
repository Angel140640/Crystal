"""
Crystal — serviço DOCS
Processo separado (não integrado ao `site`) que serve a documentação da
Crystal em docs.crystalbot.xyz, porta 8080. Duas partes:

  1) /docs/intro, /docs/<slug>       — documentação de uso
  2) /docs/devs, /docs/devs/<slug>   — documentação para desenvolvedores

Também hospeda o gerenciamento de Crystal Keys (login com Discord + criar/
revogar chaves), falando com o serviço `api` pelos endpoints /internal/keys/*
— exatamente como o `site` fala com a `api` para tudo o mais.
"""
import os
from functools import wraps
from urllib.parse import urlencode

import requests
from flask import (
    Flask, render_template, session, redirect, request, jsonify, send_from_directory, abort
)
from dotenv import load_dotenv

from nav import DOCS_NAV, DEVS_NAV, CRYSTAL_CODES_NAV, ALL_PAGES, flat_ordered_pages
from content_loader import render_markdown_file

load_dotenv()

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = os.getenv("FLASK_SECRET") or __import__("secrets").token_hex(32)

API_URL = os.getenv("API_URL", "http://api:8001")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")
CLIENT_ID = os.getenv("CLIENT_ID")
PUBLIC_URL = os.getenv("PUBLIC_URL", "https://docs.crystalbot.xyz")
PUBLIC_API_URL = os.getenv("PUBLIC_API_URL", "https://api.crystalbot.xyz")


def _api_headers():
    h = {}
    if INTERNAL_API_KEY:
        h["X-Internal-Key"] = INTERNAL_API_KEY
    return h


def api_get(path, **params):
    return requests.get(f"{API_URL}{path}", params=params, headers=_api_headers(), timeout=10)


def api_post(path, json_body):
    return requests.post(f"{API_URL}{path}", json=json_body, headers=_api_headers(), timeout=10)


def api_delete(path, **params):
    return requests.delete(f"{API_URL}{path}", params=params, headers=_api_headers(), timeout=10)


def get_redirect_uri():
    explicit = os.getenv("REDIRECT_URI")
    if explicit:
        return explicit
    try:
        return f"{request.scheme}://{request.host}/callback"
    except Exception:
        return f"{PUBLIC_URL}/callback"


def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session:
            return redirect(f"/login?next={request.path}")
        return f(*args, **kwargs)
    return decorated


# ─── ESTÁTICOS ────────────────────────────────────────────────────────────────

@app.route("/crystal.png")
def crystal_logo():
    return send_from_directory("static", "images/crystal.png", mimetype="image/png")


# ─── OAUTH2 (sessão própria deste processo, igual ao `site`) ──────────────────

@app.route("/login")
def login():
    if not CLIENT_ID:
        return "❌ CLIENT_ID não configurado.", 500
    next_path = request.args.get("next", "/keys")
    session["post_login_redirect"] = next_path if next_path.startswith("/") else "/keys"
    params = urlencode({
        "client_id": CLIENT_ID,
        "redirect_uri": get_redirect_uri(),
        "response_type": "code",
        "scope": "identify",
    })
    return redirect(f"https://discord.com/api/oauth2/authorize?{params}")


@app.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        return redirect("/docs/intro")

    r = api_post("/internal/oauth/exchange", {"code": code, "redirect_uri": get_redirect_uri()})
    if r.status_code != 200 or not r.json().get("ok"):
        return "❌ Falha na autenticação com o Discord.", 400

    data = r.json()
    session["access_token"] = data["access_token"]
    session["user"] = data["user"]
    dest = session.pop("post_login_redirect", "/keys")
    return redirect(dest)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/docs/intro")


# ─── DOCUMENTAÇÃO ──────────────────────────────────────────────────────────────

def _render_doc_page(slug: str, section: str):
    page = ALL_PAGES.get(slug)
    if not page:
        abort(404)

    doc = render_markdown_file(page["file"])

    pages = flat_ordered_pages()
    idx = next((i for i, p in enumerate(pages) if p["slug"] == slug), None)
    prev_page = pages[idx - 1] if idx is not None and idx > 0 else None
    next_page = pages[idx + 1] if idx is not None and idx < len(pages) - 1 else None

    return render_template(
        "doc_page.html",
        title=doc["title"],
        description=doc["description"],
        content_html=doc["html"],
        current_slug=slug,
        section=section,
        docs_nav=DOCS_NAV,
        devs_nav=DEVS_NAV,
        crystal_codes_nav=CRYSTAL_CODES_NAV,
        prev_page=prev_page,
        next_page=next_page,
        user=session.get("user"),
        public_api_url=PUBLIC_API_URL,
    )


@app.route("/")
def home():
    return redirect("/docs/intro")


@app.route("/docs/intro")
def docs_intro():
    return _render_doc_page("intro", section="docs")


@app.route("/docs/devs")
def docs_devs_index():
    return _render_doc_page("devs", section="devs")


@app.route("/docs/devs/<path:slug>")
def docs_devs_page(slug):
    return _render_doc_page(f"devs/{slug}", section="devs")


@app.route("/docs/crystal-codes")
def docs_crystal_codes_index():
    return _render_doc_page("crystal-codes", section="crystal-codes")


@app.route("/docs/crystal-codes/<path:slug>")
def docs_crystal_codes_page(slug):
    return _render_doc_page(f"crystal-codes/{slug}", section="crystal-codes")


@app.route("/docs/<slug>")
def docs_page(slug):
    if slug in ("devs", "crystal-codes"):
        # já tratado pelas rotas específicas acima; evita conflito de precedência
        abort(404)
    return _render_doc_page(slug, section="docs")


# ─── CRYSTAL KEYS ──────────────────────────────────────────────────────────────

@app.route("/keys")
@require_auth
def keys_page():
    user_id = session["user"]["id"]
    r = api_get("/internal/keys", user_id=user_id)
    keys = r.json().get("keys", []) if r.status_code == 200 else []
    return render_template(
        "keys.html",
        user=session["user"],
        keys=keys,
        public_api_url=PUBLIC_API_URL,
        docs_nav=DOCS_NAV,
        devs_nav=DEVS_NAV,
        crystal_codes_nav=CRYSTAL_CODES_NAV,
    )


@app.route("/api/keys/create", methods=["POST"])
@require_auth
def api_keys_create():
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "Minha Key").strip()[:60]
    r = api_post("/internal/keys", {"user_id": session["user"]["id"], "name": name})
    return jsonify(r.json()), r.status_code


@app.route("/api/keys/<key_id>/revoke", methods=["POST"])
@require_auth
def api_keys_revoke(key_id):
    r = api_delete(f"/internal/keys/{key_id}", user_id=session["user"]["id"])
    return jsonify(r.json()), r.status_code


# ─── ERROS ─────────────────────────────────────────────────────────────────────

@app.errorhandler(404)
def not_found(e):
    return render_template(
        "404.html",
        docs_nav=DOCS_NAV,
        devs_nav=DEVS_NAV,
        crystal_codes_nav=CRYSTAL_CODES_NAV,
        user=session.get("user"),
    ), 404


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)

