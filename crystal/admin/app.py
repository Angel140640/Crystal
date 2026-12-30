"""
Crystal — serviço ADMIN (admin.crystalbot.xyz)
Flask "de vitrine", igual ao serviço `site`: renderiza templates e cuida da
sessão. Não fala com o MongoDB nem com o Discord diretamente — tudo passa
pelo serviço `api` (rede interna, via X-Internal-Key).

Só usuários cadastrados na collection `devs` (gerenciada pelo bot,
`*cmdadmin devs add/remov/list`, ou pela aba Sistema) passam do login.

Organização: core.py (helpers) + cogs/*.py (um Blueprint por área do painel).
"""

import os

from dotenv import load_dotenv
from flask import Flask

load_dotenv()

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = os.getenv("FLASK_SECRET") or __import__("secrets").token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)

from cogs import register_all  # noqa: E402  (depende do load_dotenv acima)

register_all(app)

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8002"))
    app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)
