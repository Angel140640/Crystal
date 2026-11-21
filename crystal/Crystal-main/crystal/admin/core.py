"""
Núcleo compartilhado do painel admin: config, chamadas à `api` (X-Internal-Key),
guarda `require_dev` e helpers de proxy JSON usados por todas as "cogs" (blueprints).
"""
import os
from functools import wraps

import requests
from flask import render_template, session, redirect, request, jsonify

API_URL = os.getenv("API_URL", "https://api.crystalbot.xyz")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")
CLIENT_ID = os.getenv("CLIENT_ID")
PUBLIC_URL = os.getenv("PUBLIC_URL", "https://admin.crystalbot.xyz")


def _api_headers():
    headers = {}
    if INTERNAL_API_KEY:
        headers["X-Internal-Key"] = INTERNAL_API_KEY
    return headers


def api_get(path, **params):
    return requests.get(f"{API_URL}{path}", params=params, headers=_api_headers(), timeout=10)


def api_post(path, json_body):
    return requests.post(f"{API_URL}{path}", json=json_body, headers=_api_headers(), timeout=10)


def api_delete(path):
    return requests.delete(f"{API_URL}{path}", headers=_api_headers(), timeout=10)


def require_dev(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "sessão expirada"}), 401
            return redirect(f"/login?next={request.path}")
        if not session.get("is_dev"):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "sem permissão"}), 403
            return render_template("acesso_negado.html"), 403
        return func(*args, **kwargs)
    return wrapper


def get_redirect_uri():
    explicit = os.getenv("REDIRECT_URI")
    if explicit:
        return explicit
    try:
        return f"{request.scheme}://{request.host}/callback"
    except Exception:
        return f"{PUBLIC_URL}/callback"


# IDs do Discord (snowflakes) passam de 2^53: o JavaScript do navegador arredonda esses
# números e o botão "Desbanir"/"Remover VIP" acabava agindo no ID errado. Por isso, na ida
# pro navegador todo inteiro grande vira string, e na volta (POST) voltam a ser int.
_JS_MAX = 2 ** 53 - 1


def _parse_int(txt):
    n = int(txt)
    return txt if abs(n) > _JS_MAX else n


def _intify(obj):
    if isinstance(obj, dict):
        return {k: _intify(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_intify(v) for v in obj]
    if isinstance(obj, str) and obj.isdigit() and 16 <= len(obj) <= 20 and int(obj) > _JS_MAX:
        return int(obj)
    return obj


def _resposta(r):
    """Repassa a resposta da api (IDs grandes como string); se não vier JSON, devolve erro limpo."""
    try:
        return jsonify(r.json(parse_int=_parse_int)), r.status_code
    except ValueError:
        return jsonify({"ok": False, "error": f"api respondeu {r.status_code}"}), 502


def proxy_get(path, **params):
    try:
        return _resposta(api_get(path, **params))
    except requests.RequestException:
        return jsonify({"ok": False, "error": "api indisponível"}), 502


def proxy_post(path, body=None, ids=True):
    corpo = body if body is not None else (request.get_json(silent=True) or {})
    if ids:
        corpo = _intify(corpo)
    try:
        return _resposta(api_post(path, corpo))
    except requests.RequestException:
        return jsonify({"ok": False, "error": "api indisponível"}), 502


def proxy_delete(path):
    try:
        return _resposta(api_delete(path))
    except requests.RequestException:
        return jsonify({"ok": False, "error": "api indisponível"}), 502


def pagina_arg(default=1):
    try:
        return max(int(request.args.get("page", default)), 1)
    except (TypeError, ValueError):
        return default
