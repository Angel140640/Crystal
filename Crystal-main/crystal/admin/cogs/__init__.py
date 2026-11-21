"""
"Cogs" do painel admin — cada arquivo é um Blueprint com uma área do painel
(páginas + proxies JSON). Pra criar uma nova: crie o arquivo com `bp = Blueprint(...)`
e adicione o nome em NOMES.
"""
from importlib import import_module

NOMES = [
    "auth", "overview", "logs", "bans", "economy", "vips", "servers",
    "daily", "votes", "marketplace", "sistema",
]


def register_all(app):
    for nome in NOMES:
        app.register_blueprint(import_module(f"cogs.{nome}").bp)
