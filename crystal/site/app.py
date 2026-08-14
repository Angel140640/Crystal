"""
Crystal — serviço SITE
Flask "de vitrine": renderiza os templates e cuida da sessão do usuário.
Não fala com o MongoDB nem com o Discord diretamente — tudo isso passa
pelo serviço `api`, chamado aqui via HTTP (rede interna do Docker).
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
    send_from_directory
)
from dotenv import load_dotenv

load_dotenv()


app = Flask(
    __name__,
    template_folder="templates",
    static_folder="static"
)

app.secret_key = os.getenv(
    "FLASK_SECRET",
    "crystal-default-secret-2026"
)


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


def _api_headers():
    headers = {}

    if INTERNAL_API_KEY:
        headers["X-Internal-Key"] = INTERNAL_API_KEY

    return headers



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
            return redirect("/login")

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
        commands=commands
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



# ─── OAUTH2 DISCORD ──────────────────────────────────────────────────────────


@app.route("/login")
def login():

    if not CLIENT_ID:

        return (
            "❌ CLIENT_ID não configurado.",
            500
        )


    redirect_uri = get_redirect_uri()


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



    return redirect(
        "/dashboard"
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
