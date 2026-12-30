"""
Instância do bot (cluster). Escolhida na hora de subir, sem tocar em código:

    CRYSTAL_GATEWAY=1 INSTANCE=1 python app.py     # Crystal  (shards 0 e 1)
    CRYSTAL_GATEWAY=1 INSTANCE=2 python app.py     # Arcane   (shards 2 e 3)

Todo valor que muda entre os clusters (shards, portas, canais de log…) fica AQUI.
Pra criar uma 3ª instância basta adicionar uma entrada em INSTANCIAS.

`INSTANCE` também aceita o nome: `crystal` ou `arcane`.
"""
import os

SHARD_COUNT = 4

INSTANCIAS = {
    "1": {
        "nome": "crystal",              # vira o INSTANCE_ID (status:<nome> no Mongo, baseline, status.crystalbot.xyz)
        "shard_ids": [0, 1],
        "porta_logs": 2052,             # servidor HTTP de logs da dashboard (cogs/logs.py)
        "porta_topgg": 5001,            # webhook do Top.gg (desenvolvimento/topgg_vote.py)
        "canal_guild_join": 1533563234639155210,
        "canal_guild_leave": 1533563280851734640,
        "canais_categoria": {
            "Moderação": 1533563755231707266, "Administração": 1533563807874551848,
            "Utilidade": 1533563855404269648, "Diversão": 1533563907753639957,
            "Economia": 1533563958093676706, "Música": 1533563993057398898,
            "Premium": 1533564029698703361, "Configuração": 1533564082123313192,
            "Tickets": 1533564123026296882, "Registro": 1533564189052895312,
            "Níveis": 1533564242563698688, "IA Moderação": 1533564296460763288,
            "Parcerias": 1533564337061630044, "Geral": 1533564390731677696,
        },
        "cogs_ignoradas": [],
    },
    "2": {
        "nome": "arcane",
        "shard_ids": [2, 3],
        "porta_logs": 8050,
        "porta_topgg": 5050,
        "canal_guild_join": 1533976490272624812,
        "canal_guild_leave": 1533976624004075574,
        "canais_categoria": {
            "Moderação": 1533976742140706856, "Administração": 1533976791851466922,
            "Utilidade": 1534215929431458032, "Diversão": 1534216089196826624,
            "Economia": 1534217405189066922, "Música": 1534217563989475519,
            "Premium": 1534217620046479462, "Configuração": 1534217729840517190,
            "Tickets": 1534217801693265952, "Registro": 1534217864041730119,
            "Níveis": 1534217938612260925, "IA Moderação": 1534218022535954452,
            "Parcerias": 1534218081604206613, "Geral": 1534218118304632965,
        },
        "cogs_ignoradas": ["cogs.bolsajegue"],   # a Bolsa Jegue é só da Crystal
    },
}
_POR_NOME = {v["nome"]: k for k, v in INSTANCIAS.items()}


def _resolver() -> str:
    bruto = (os.getenv("INSTANCE") or "").strip().lower()
    if not bruto:
        legado = (os.getenv("INSTANCE_ID") or "").strip().lower()   # .env antigo (INSTANCE_ID=crystal|arcane)
        bruto = legado or "1"
    chave = bruto if bruto in INSTANCIAS else _POR_NOME.get(bruto)
    if chave is None:
        raise SystemExit(f"INSTANCE inválida: {bruto!r}. Use 1 (crystal) ou 2 (arcane).")
    return chave


NUMERO = _resolver()
CFG = INSTANCIAS[NUMERO]
NOME = CFG["nome"]                # "crystal" | "arcane"
INSTANCE_ID = NOME
SHARD_IDS = CFG["shard_ids"]
