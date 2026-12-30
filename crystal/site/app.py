"""
Crystal — serviço SITE
Flask "de vitrine": renderiza os templates e cuida da sessão do usuário.
Não fala com o MongoDB nem com o Discord diretamente — tudo isso passa
pelo serviço `api`, chamado aqui via HTTP (rede interna do Docker).
"""

import io
import os
import zipfile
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
    send_from_directory,
    send_file
)
from dotenv import load_dotenv

load_dotenv()


app = Flask(
    __name__,
    template_folder="templates",
    static_folder="static"
)

app.secret_key = (os.getenv("FLASK_SECRET") or __import__("secrets").token_hex(32))


API_URL = os.getenv(
    "API_URL",
    "https://api.crystalbot.xyz"
)

INTERNAL_API_KEY = os.getenv(
    "INTERNAL_API_KEY",
    ""
)

CLIENT_ID = os.getenv(
    "CLIENT_ID"
)

PUBLIC_URL = os.getenv(
    "PUBLIC_URL",
    "https://site.crystalbot.xyz"
)


# ─── API HELPERS ─────────────────────────────────────────────────────────────


def _viewer_id():
    """ID de quem está logado (None se não houver sessão / fora de request)."""
    try:
        user = session.get("user")
    except RuntimeError:
        return None
    return str(user["id"]) if user and user.get("id") else None


def _api_headers():
    headers = {}

    if INTERNAL_API_KEY:
        headers["X-Internal-Key"] = INTERNAL_API_KEY

    # a API usa isso pra barrar usuário/servidor banido (ver _gate_banidos)
    viewer = _viewer_id()
    if viewer:
        headers["X-Viewer-Id"] = viewer

    return headers


def _ban_message(r):
    """Se a API recusou por ban, devolve (mensagem, 403); senão None."""
    if r.status_code != 403:
        return None
    try:
        erro = r.json().get("error")
    except ValueError:
        return None
    if erro == "banned_user":
        session.clear()
        return ("🚫 Você está banido de usar a Crystal.", 403)
    if erro == "banned_server":
        return ("🚫 Este servidor está banido de usar a Crystal.", 403)
    return None



def api_get(path, **params):
    return requests.get(
        f"{API_URL}{path}",
        params=params,
        headers=_api_headers(),
        timeout=10
    )



def api_post(path, json_body):
    return requests.post(
        f"{API_URL}{path}",
        json=json_body,
        headers=_api_headers(),
        timeout=10
    )


# ─── AUTH HELPERS ────────────────────────────────────────────────────────────


def get_redirect_uri():

    explicit = os.getenv("REDIRECT_URI")

    if explicit:
        return explicit

    try:
        return f"{request.scheme}://{request.host}/callback"

    except Exception:
        return f"{PUBLIC_URL}/callback"



def require_auth(func):

    @wraps(func)
    def wrapper(*args, **kwargs):

        if "user" not in session:
            return redirect(f"/login?next={request.path}")

        return func(*args, **kwargs)

    return wrapper



def require_guild_admin(func):

    @wraps(func)
    def wrapper(*args, guild_id, **kwargs):

        if "user" not in session:
            return redirect("/login")


        r = api_get(
            "/internal/guilds",
            access_token=session.get(
                "access_token",
                ""
            )
        )


        banido = _ban_message(r)

        if banido:
            return banido


        if r.status_code != 200:
            return (
                "❌ Erro ao validar permissões.",
                502
            )


        guilds = r.json().get(
            "guilds",
            []
        )


        if not any(
            int(g["id"]) == guild_id
            for g in guilds
        ):
            return (
                "❌ Sem permissão para gerenciar este servidor.",
                403
            )


        return func(
            *args,
            guild_id=guild_id,
            **kwargs
        )


    return wrapper



# ─── ESTÁTICOS ───────────────────────────────────────────────────────────────


@app.route("/style.css")
def stylesheet():

    return send_from_directory(
        "static",
        "style.css",
        mimetype="text/css"
    )



@app.route("/crystal.png")
def crystal_logo():

    return send_from_directory(
        "static",
        "crystal.png",
        mimetype="image/png"
    )



# ─── PERFIS (bot + desenvolvedor) ────────────────────────────────────────────
# Nome/avatar reais vêm da API (que fala com o Discord). Cache de 10 min aqui
# também; se a API/Discord falhar, usa valores padrão e o site continua igual.

_PERFIS_CACHE = {"ts": 0.0, "data": None}
_PERFIS_TTL = 600


def get_perfis():
    import time as _time

    agora = _time.time()

    if _PERFIS_CACHE["data"] and agora - _PERFIS_CACHE["ts"] < _PERFIS_TTL:
        return _PERFIS_CACHE["data"]

    perfis = {
        "bot": {"id": CLIENT_ID or "", "name": "Crystal ★", "avatar": "/crystal.png"},
        "dev": {"id": "", "name": "arc4NG3Lane", "avatar": ""},
    }

    try:
        r = api_get("/internal/perfis")

        if r.status_code == 200:
            data = r.json()

            if data.get("ok"):
                if data.get("bot"):
                    perfis["bot"].update({k: v for k, v in data["bot"].items() if v})

                if data.get("dev"):
                    perfis["dev"].update({k: v for k, v in data["dev"].items() if v})

                _PERFIS_CACHE.update(ts=agora, data=perfis)
                return perfis

    except Exception as e:
        print(f"[PERFIS] Erro: {e}")

    # falha: guarda por pouco tempo p/ não martelar a API a cada visita
    _PERFIS_CACHE.update(ts=agora - _PERFIS_TTL + 60, data=perfis)
    return perfis


# ─── PÁGINA INICIAL ──────────────────────────────────────────────────────────


@app.route("/")
def home():
    users = 0
    servers = 0
    commands = 0

    try:
        r = api_get("/internal/home-stats")

        if r.status_code == 200:
            data = r.json()

            if data.get("ready"):
                users = data.get("users", 0)
                servers = data.get("servers", 0)
                commands = data.get("commands", 0)

    except Exception as e:
        print(f"[HOME STATS] Erro: {e}")

    return render_template(
        "index.html",
        users=f"{users:,}".replace(",", "."),
        servers=f"{servers:,}".replace(",", "."),
        commands=commands,
        perfis=get_perfis()
    )



# ─── COMANDOS ────────────────────────────────────────────────────────────────


@app.route("/comandos")
def comandos():

    r = api_get(
        "/internal/commands"
    )


    if r.status_code != 200:

        return (
            "<h1>Crystal está iniciando...</h1>"
            "<p>Aguarde alguns segundos e atualize a página.</p>"
        )


    data = r.json()


    if not data.get("ready"):

        return (
            "<h1>Crystal está iniciando...</h1>"
            "<p>Aguarde alguns segundos e atualize a página.</p>"
        )


    categorias_visiveis = data.get(
        "categorias_visiveis",
        {}
    )


    categorias = {}


    for cmd in data.get(
        "commands",
        []
    ):

        cog_name = cmd.get(
            "cog",
            "Outros"
        )


        if cog_name not in categorias_visiveis:
            continue


        if cog_name not in categorias:

            icone, nome_amigavel = categorias_visiveis[cog_name][:2]

            categorias[cog_name] = {
                "icone": icone,
                "nome": nome_amigavel,
                "comandos": []
            }


        categorias[cog_name]["comandos"].append(cmd)



    return render_template(
        "comandos.html",
        categorias=categorias
    )
# ─── PÁGINAS EXTRAS ──────────────────────────────────────────────────────────


@app.route("/contato")
def contato():

    return render_template(
        "contato.html"
    )



@app.route("/loja")
def loja():

    return render_template(
        "loja.html"
    )



# ─── PÁGINAS LEGAIS ──────────────────────────────────────────────────────────


@app.route("/termos")
def termos():

    return render_template(
        "termos.html"
    )



@app.route("/privacidade")
def privacidade():

    return render_template(
        "privacidade.html"
    )



# ─── OAUTH2 DISCORD ──────────────────────────────────────────────────────────


@app.route("/login")
def login():

    if not CLIENT_ID:

        return (
            "❌ CLIENT_ID não configurado.",
            500
        )


    redirect_uri = get_redirect_uri()


    next_path = request.args.get("next", "/dashboard")
    session["post_login_redirect"] = next_path if next_path.startswith("/") else "/dashboard"


    params = urlencode({

        "client_id": CLIENT_ID,

        "redirect_uri": redirect_uri,

        "response_type": "code",

        "scope": "identify guilds"

    })


    return redirect(
        "https://discord.com/api/oauth2/authorize?"
        + params
    )



@app.route("/callback")
def callback():

    code = request.args.get(
        "code"
    )


    if not code:

        return redirect("/")



    r = api_post(

        "/internal/oauth/exchange",

        {

            "code": code,

            "redirect_uri": get_redirect_uri()

        }

    )



    banido = _ban_message(r)

    if banido:

        return banido


    if r.status_code != 200 or not r.json().get("ok"):

        return (
            "❌ Falha na autenticação com o Discord.",
            400
        )



    data = r.json()



    session["access_token"] = data.get(
        "access_token"
    )

    session["user"] = data.get(
        "user"
    )



    dest = session.pop(
        "post_login_redirect",
        "/dashboard"
    )

    return redirect(
        dest
    )



@app.route("/logout")
def logout():

    session.clear()

    return redirect(
        "/"
    )



# ─── DASHBOARD ────────────────────────────────────────────────────────────────


@app.route("/dashboard")
@require_auth
def dashboard():

    user = session["user"]


    r = api_get(

        "/internal/guilds",

        access_token=session.get(
            "access_token",
            ""
        )

    )


    banido = _ban_message(r)

    if banido:

        return banido


    guilds = []


    if r.status_code == 200:

        guilds = r.json().get(
            "guilds",
            []
        )



    return render_template(

        "dashboard.html",

        user=user,

        guilds=guilds

    )



@app.route("/dashboard/<int:guild_id>")
@require_auth
@require_guild_admin
def dashboard_guild(guild_id):

    user = session["user"]



    gi = api_get(

        f"/internal/guild/{guild_id}",

        access_token=session.get(
            "access_token",
            ""
        )

    )



    banido = _ban_message(gi)

    if banido:

        return banido


    if gi.status_code != 200 or not gi.json().get("ok"):

        return (
            "❌ Bot não está neste servidor.",
            404
        )



    guild_data = gi.json()



    config_response = api_get(

        f"/internal/guild/{guild_id}/config"

    )



    cfg = {}


    if config_response.status_code == 200:

        cfg = config_response.json().get(
            "cfg",
            {}
        )



    return render_template(

        "dashboard_guild.html",

        user=user,

        guild=guild_data["guild"],

        cfg=cfg,

        channels=guild_data["channels"],

        roles=guild_data["roles"]

    )



# ─── MARKETPLACE (biblioteca de templates) ───────────────────────────────────
# /marketplace                      → escolhe o servidor (igual ao /dashboard)
# /marketplace/servidor/<id>        → biblioteca; "Instalar" aplica o template no servidor
# O trabalho pesado (instalar/desinstalar) é feito pela API; aqui só proxy + login.

@app.route("/marketplace")
@require_auth
def marketplace_home():
    user = session["user"]
    r = api_get("/internal/guilds", access_token=session.get("access_token", ""))
    banido = _ban_message(r)
    if banido:
        return banido
    guilds = r.json().get("guilds", []) if r.status_code == 200 else []
    return render_template("dashboard.html", user=user, guilds=guilds,
                           destino="/marketplace/servidor", active_page_override="marketplace")


@app.route("/marketplace/servidor/<int:guild_id>")
@require_auth
@require_guild_admin
def marketplace_guild(guild_id):
    gi = api_get(f"/internal/guild/{guild_id}", access_token=session.get("access_token", ""))
    banido = _ban_message(gi)
    if banido:
        return banido
    if gi.status_code != 200 or not gi.json().get("ok"):
        return ("❌ Bot não está neste servidor.", 404)
    d = gi.json()
    # só canais de texto/anúncio (0 e 5) servem de destino para os templates
    canais = [c for c in d.get("channels", []) if c.get("type") in (0, 5, "text", "news", None)]
    return render_template("marketplace.html", user=session["user"], guild=d["guild"],
                           channels=canais, roles=d.get("roles", []), active_page="marketplace")


def _mkt_user():
    u = session.get("user") or {}
    return {"_user_id": u.get("id"), "_user_name": u.get("username")}


@app.route("/api/marketplace/<int:guild_id>/templates", methods=["GET"])
@require_auth
@require_guild_admin
def api_marketplace_templates(guild_id):
    r = requests.get(f"{API_URL}/internal/marketplace/templates",
                     params={"guild_id": guild_id, "q": request.args.get("q", ""),
                             "categoria": request.args.get("categoria", ""), "tipo": request.args.get("tipo", "")},
                     headers=_api_headers(), timeout=15)
    try:
        return jsonify(r.json()), r.status_code
    except ValueError:
        return jsonify({"error": "Resposta inválida da API."}), 502


@app.route("/api/marketplace/<int:guild_id>/install/<slug>", methods=["POST"])
@require_auth
@require_guild_admin
def api_marketplace_install(guild_id, slug):
    data = request.get_json(force=True, silent=True) or {}
    corpo = {"vars": data.get("vars") or {}, **_mkt_user()}
    r = requests.post(f"{API_URL}/internal/guild/{guild_id}/marketplace/install/{slug}", json=corpo,
                      headers=_api_headers(), timeout=60)
    try:
        return jsonify(r.json()), r.status_code
    except ValueError:
        return jsonify({"ok": False, "error": "Resposta inválida da API."}), 502


@app.route("/api/marketplace/<int:guild_id>/uninstall/<slug>", methods=["POST"])
@require_auth
@require_guild_admin
def api_marketplace_uninstall(guild_id, slug):
    r = requests.post(f"{API_URL}/internal/guild/{guild_id}/marketplace/uninstall/{slug}", json=_mkt_user(),
                      headers=_api_headers(), timeout=30)
    try:
        return jsonify(r.json()), r.status_code
    except ValueError:
        return jsonify({"ok": False, "error": "Resposta inválida da API."}), 502


# ─── DASHBOARD API ───────────────────────────────────────────────────────────


@app.route(
    "/api/dashboard/<int:guild_id>/save",
    methods=["POST"]
)
@require_auth
@require_guild_admin
def api_save(guild_id):

    data = request.get_json(
        force=True
    )
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]


    r = api_post(

        f"/internal/guild/{guild_id}/config/save",

        data

    )


    return jsonify(
        r.json()
    ), r.status_code



@app.route(
    "/api/dashboard/<int:guild_id>/custom-commands",
    methods=["POST"]
)
@require_auth
@require_guild_admin
def api_custom_command_save(guild_id):

    data = request.get_json(
        force=True
    )
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]


    r = api_post(

        f"/internal/guild/{guild_id}/custom-commands",

        data

    )


    return jsonify(
        r.json()
    ), r.status_code



@app.route(
    "/api/dashboard/<int:guild_id>/custom-commands/<name>",
    methods=["DELETE"]
)
@require_auth
@require_guild_admin
def api_custom_command_delete(guild_id, name):

    r = requests.delete(

        f"{API_URL}/internal/guild/{guild_id}/custom-commands/{name}",

        headers=_api_headers(),

        params={
            "_user_id": session["user"]["id"],
            "_user_name": session["user"]["username"],
        },

        timeout=10

    )


    return jsonify(
        r.json()
    ), r.status_code



# ─── PAINÉIS DE TICKET ────────────────────────────────────────────────────────


@app.route(
    "/api/dashboard/<int:guild_id>/tickets/paineis",
    methods=["POST"]
)
@require_auth
@require_guild_admin
def api_ticket_painel_create(guild_id):

    data = request.get_json(
        force=True
    )
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]


    r = api_post(

        f"/internal/guild/{guild_id}/tickets/paineis",

        data

    )


    return jsonify(
        r.json()
    ), r.status_code



@app.route(
    "/api/dashboard/<int:guild_id>/tickets/paineis/<panel_id>",
    methods=["PUT"]
)
@require_auth
@require_guild_admin
def api_ticket_painel_edit(guild_id, panel_id):

    data = request.get_json(
        force=True
    )
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]


    r = requests.put(

        f"{API_URL}/internal/guild/{guild_id}/tickets/paineis/{panel_id}",

        json=data,

        headers=_api_headers(),

        timeout=10

    )


    return jsonify(
        r.json()
    ), r.status_code



@app.route(
    "/api/dashboard/<int:guild_id>/tickets/paineis/<panel_id>",
    methods=["DELETE"]
)
@require_auth
@require_guild_admin
def api_ticket_painel_delete(guild_id, panel_id):

    r = requests.delete(

        f"{API_URL}/internal/guild/{guild_id}/tickets/paineis/{panel_id}",

        headers=_api_headers(),

        params={
            "_user_id": session["user"]["id"],
            "_user_name": session["user"]["username"],
        },

        timeout=10

    )


    return jsonify(
        r.json()
    ), r.status_code




# ─── VERIFICAÇÃO ─────────────────────────────────────────────────────────────
# A configuração é salva pela rota genérica /api/dashboard/<id>/save
# (section="verificacao"); aqui só o envio/atualização do painel no Discord.


@app.route("/api/dashboard/<int:guild_id>/verificacao/enviar", methods=["POST"])
@require_auth
@require_guild_admin
def api_verificacao_enviar(guild_id):
    r = api_post(
        f"/internal/guild/{guild_id}/verificacao/enviar",
        {"_user_id": session["user"]["id"], "_user_name": session["user"]["username"]},
    )
    return jsonify(r.json()), r.status_code


# ─── NOTIFICAÇÕES DO YOUTUBE ──────────────────────────────────────────────────
# A configuração em si (canal, mensagem, ativo/inativo) é salva pela rota
# genérica /api/dashboard/<guild_id>/save (section="youtube"), igual ao
# welcome/leave. Só a exclusão total precisa de rota própria.


@app.route(
    "/api/dashboard/<int:guild_id>/youtube",
    methods=["DELETE"]
)
@require_auth
@require_guild_admin
def api_youtube_delete(guild_id):

    r = requests.delete(

        f"{API_URL}/internal/guild/{guild_id}/youtube",

        headers=_api_headers(),

        params={
            "_user_id": session["user"]["id"],
            "_user_name": session["user"]["username"],
        },

        timeout=10

    )


    return jsonify(
        r.json()
    ), r.status_code



# ─── PREMIUM (aba "Premium" da dashboard) ────────────────────────────────────
# A aba (dashboard_guild.html) chama estas 3 rotas; elas só injetam o
# access_token / user_id da sessão e repassam pro serviço `api`, que já tem
# a lógica (/internal/user/<id>/premium e /internal/guild/<id>/premium/...).


@app.route(
    "/api/dashboard/premium/me",
    methods=["GET"]
)
@require_auth
def api_premium_me():

    user_id = int(
        session["user"]["id"]
    )

    r = api_get(
        f"/internal/user/{user_id}/premium"
    )

    return jsonify(
        r.json()
    ), r.status_code



@app.route(
    "/api/dashboard/<int:guild_id>/premium/activate",
    methods=["POST"]
)
@require_auth
@require_guild_admin
def api_premium_activate(guild_id):

    r = api_post(

        f"/internal/guild/{guild_id}/premium/activate",

        {
            "access_token": session.get(
                "access_token",
                ""
            ),
            "user_id": session["user"]["id"],
            "_user_name": session["user"]["username"],
        }

    )

    return jsonify(
        r.json()
    ), r.status_code



@app.route(
    "/api/dashboard/<int:guild_id>/premium/deactivate",
    methods=["POST"]
)
@require_auth
@require_guild_admin
def api_premium_deactivate(guild_id):

    r = api_post(

        f"/internal/guild/{guild_id}/premium/deactivate",

        {
            "access_token": session.get(
                "access_token",
                ""
            ),
            "user_id": session["user"]["id"],
            "_user_name": session["user"]["username"],
        }

    )

    return jsonify(
        r.json()
    ), r.status_code



# ─── PROXY GENÉRICO DA DASHBOARD (/x/*) ─────────────────────────────────────────
# Mensagens automáticas, backups e jobs: tudo repassado ao serviço `api`.
@app.route("/api/dashboard/<int:guild_id>/x/<path:sub>", methods=["GET", "POST", "DELETE"])
@require_auth
@require_guild_admin
def api_dashboard_x(guild_id, sub):
    url = f"{API_URL}/internal/guild/{guild_id}/x/{sub}"
    if request.method == "GET":
        r = requests.get(url, headers=_api_headers(), timeout=15)
    elif request.method == "DELETE":
        r = requests.delete(url, headers=_api_headers(), timeout=15)
    else:
        data = request.get_json(force=True, silent=True) or {}
        data["_user_id"] = session["user"]["id"]
        r = requests.post(url, json=data, headers=_api_headers(), timeout=15)
    try:
        return jsonify(r.json()), r.status_code
    except ValueError:
        return jsonify({"error": "Resposta inválida da API."}), 502


# ─── CRYSTAL CODES (tokens + arquivos .cc por servidor) ────────────────────────
# A execução de verdade dos scripts acontece no processo do bot; aqui a gente
# só expõe CRUD de tokens/arquivos, tudo proxy pro serviço `api` (mesmo padrão
# das outras rotas /api/dashboard/<guild_id>/...).


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/status", methods=["GET"])
@require_auth
@require_guild_admin
def api_crystal_status_get(guild_id):

    r = api_get(f"/internal/guild/{guild_id}/crystal-codes/status")

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/status", methods=["POST"])
@require_auth
@require_guild_admin
def api_crystal_status_set(guild_id):

    data = request.get_json(force=True) or {}
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]

    r = api_post(f"/internal/guild/{guild_id}/crystal-codes/status", data)

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/tokens", methods=["GET"])
@require_auth
@require_guild_admin
def api_crystal_tokens_list(guild_id):

    r = api_get(f"/internal/guild/{guild_id}/crystal-codes/tokens")

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/tokens", methods=["POST"])
@require_auth
@require_guild_admin
def api_crystal_tokens_create(guild_id):

    data = request.get_json(force=True) or {}
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]

    r = api_post(f"/internal/guild/{guild_id}/crystal-codes/tokens", data)

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/tokens/<token_id>", methods=["DELETE"])
@require_auth
@require_guild_admin
def api_crystal_tokens_revoke(guild_id, token_id):

    r = requests.delete(
        f"{API_URL}/internal/guild/{guild_id}/crystal-codes/tokens/{token_id}",
        headers=_api_headers(),
        timeout=10,
    )

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/files", methods=["GET"])
@require_auth
@require_guild_admin
def api_crystal_files_list(guild_id):

    r = api_get(f"/internal/guild/{guild_id}/crystal-codes/files")

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/files/<path:name>", methods=["GET"])
@require_auth
@require_guild_admin
def api_crystal_file_get(guild_id, name):

    r = api_get(f"/internal/guild/{guild_id}/crystal-codes/files/{name}")

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/files/<path:name>", methods=["PUT"])
@require_auth
@require_guild_admin
def api_crystal_file_save(guild_id, name):

    data = request.get_json(force=True) or {}
    data["_user_id"] = session["user"]["id"]
    data["_user_name"] = session["user"]["username"]

    r = api_post(f"/internal/guild/{guild_id}/crystal-codes/files/{name}/save", data)

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/files/<path:name>", methods=["DELETE"])
@require_auth
@require_guild_admin
def api_crystal_file_delete(guild_id, name):

    r = requests.delete(
        f"{API_URL}/internal/guild/{guild_id}/crystal-codes/files/{name}",
        headers=_api_headers(),
        timeout=10,
    )

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/files/upload", methods=["POST"])
@require_auth
@require_guild_admin
def api_crystal_files_upload(guild_id):

    upload = request.files.get("file")

    if not upload or not upload.filename.lower().endswith(".zip"):
        return jsonify({"ok": False, "error": "Envie um arquivo .zip"}), 400

    try:
        zbytes = io.BytesIO(upload.read())
        with zipfile.ZipFile(zbytes) as zf:
            files = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                fname = os.path.basename(info.filename)
                if not fname.lower().endswith(".cc"):
                    continue
                content = zf.read(info).decode("utf-8", errors="replace")
                files[fname] = content
    except zipfile.BadZipFile:
        return jsonify({"ok": False, "error": "Arquivo .zip inválido."}), 400

    if not files:
        return jsonify({"ok": False, "error": "Nenhum arquivo .cc encontrado dentro do .zip."}), 400

    r = api_post(
        f"/internal/guild/{guild_id}/crystal-codes/files/bulk-import",
        {
            "files": files,
            "_user_id": session["user"]["id"],
            "_user_name": session["user"]["username"],
        },
    )

    return jsonify(r.json()), r.status_code


@app.route("/api/dashboard/<int:guild_id>/crystal-codes/files/download", methods=["GET"])
@require_auth
@require_guild_admin
def api_crystal_files_download(guild_id):

    r = api_get(f"/internal/guild/{guild_id}/crystal-codes/files")

    if r.status_code != 200:
        return ("❌ Erro ao buscar arquivos.", 502)

    files = r.json().get("files", [])

    mem = io.BytesIO()
    with zipfile.ZipFile(mem, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            detail = api_get(f"/internal/guild/{guild_id}/crystal-codes/files/{f['name']}")
            content = detail.json().get("content", "") if detail.status_code == 200 else ""
            zf.writestr(f["name"], content)
    mem.seek(0)

    return send_file(
        mem,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"crystal-codes-{guild_id}.zip",
    )


# ─── DAILY ───────────────────────────────────────────────────────────────────


@app.route("/daily")
@require_auth
def daily_page():

    user_id = int(
        session["user"]["id"]
    )



    r = api_get(

        f"/internal/daily/{user_id}"

    )


    banido = _ban_message(r)

    if banido:

        return banido


    if r.status_code == 200:

        data = r.json()

    else:

        data = {

            "streak": 0,

            "can_claim": False,

            "last_daily": "Nunca"

        }



    return render_template(

        "daily.html",

        streak=data.get(
            "streak",
            0
        ),

        can_claim=data.get(
            "can_claim",
            False
        ),

        last_daily=data.get(
            "last_daily",
            "Nunca"
        )

    )



@app.route(
    "/api/daily/claim",
    methods=["POST"]
)
@require_auth
def api_daily_claim():

    user_id = int(
        session["user"]["id"]
    )



    data = request.get_json(
        force=True
    )



    payload = {

        "user_id": user_id,

        "captcha_token": data.get(
            "captcha_token"
        ),

        "ip": request.headers.get(

            "X-Forwarded-For",

            request.remote_addr

        )

    }



    r = api_post(

        "/internal/daily/claim",

        payload

    )



    return jsonify(
        r.json()
    ), r.status_code



# ─── START ───────────────────────────────────────────────────────────────────


if __name__ == "__main__":

    port = int(
        os.getenv(
            "PORT",
            "8000"
        )
    )


    app.run(

        host="0.0.0.0",

        port=port,

        use_reloader=False,

        threaded=True

    )
