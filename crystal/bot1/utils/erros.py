"""
Catálogo central de erros do bot.

Toda vez que um comando (prefixo, híbrido ou barra) ou uma interação de
componente (botão/select/modal) falha, é isso aqui que decide qual
código mostrar pro usuário e guarda o traceback completo pra investigar
depois — em vez de o Discord mostrar um erro cru ou o bot simplesmente
não responder nada.

Cada ERR-XXX é FIXO: sempre representa o mesmo tipo de causa. Se um
usuário te mandar print com um "ERR-004", por exemplo, já dá pra saber
na hora que é falta de permissão, sem precisar olhar log nenhum.
Só o "ERR-019" (erro desconhecido/bug de verdade) também vem com um
código de incidente aleatório, pra você achar o traceback exato no
Mongo (collection `error_logs`) ou no console.
"""
import random
import string
import time
import traceback

import discord
from discord.ext import commands
from discord import app_commands

from utils.db import db

error_logs = db["error_logs"]

# ─────────────────────────────────────────────────────────────────────────────
# CATÁLOGO — lista completa de todos os IDs de falha possíveis.
# ─────────────────────────────────────────────────────────────────────────────
CATALOGO = {
    "ERR-001": "Comando não encontrado.",
    "ERR-002": "Faltou um argumento obrigatório nesse comando.",
    "ERR-003": "Um dos argumentos que você mandou é inválido / não pôde ser entendido.",
    "ERR-004": "Você não tem permissão pra usar esse comando.",
    "ERR-005": "O bot não tem permissão suficiente no servidor pra fazer isso.",
    "ERR-006": "Esse comando está em cooldown, espere um pouco e tente de novo.",
    "ERR-007": "Esse comando é restrito à equipe do bot.",
    "ERR-008": "Esse comando não pode ser usado em DM.",
    "ERR-009": "Esse comando só pode ser usado em DM.",
    "ERR-010": "Uma verificação necessária pro comando falhou (ex: você está banido de usar o bot, o servidor não é premium, etc).",
    "ERR-011": "Esse comando está desativado no momento.",
    "ERR-012": "O que você digitou não é válido pra esse comando.",
    "ERR-013": "O bot não tem permissão no Discord pra completar essa ação (cargo, canal ou hierarquia).",
    "ERR-014": "Algo que o comando precisava (mensagem, canal, usuário, cargo...) não foi encontrado — pode ter sido apagado.",
    "ERR-015": "Erro de comunicação com a API do Discord. Geralmente é temporário.",
    "ERR-016": "O comando demorou demais pra responder.",
    "ERR-017": "Erro ao acessar o banco de dados. Geralmente é temporário.",
    "ERR-018": "Um botão, menu ou formulário falhou ao processar sua resposta.",
    "ERR-019": "Erro desconhecido — não é um dos casos esperados. Já foi logado com um código de referência pra investigação.",
}


def _incidente() -> str:
    """Código curto e aleatório pra rastrear o traceback exato depois."""
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


def classificar(erro: BaseException) -> str:
    """Decide qual ERR-XXX representa esse erro."""
    if isinstance(erro, commands.CommandNotFound):
        return "ERR-001"
    if isinstance(erro, commands.MissingRequiredArgument):
        return "ERR-002"
    if isinstance(erro, (commands.BadArgument, app_commands.TransformerError)):
        return "ERR-003"
    if isinstance(erro, (commands.MissingPermissions, app_commands.MissingPermissions)):
        return "ERR-004"
    if isinstance(erro, (commands.BotMissingPermissions, app_commands.BotMissingPermissions)):
        return "ERR-005"
    if isinstance(erro, (commands.CommandOnCooldown, app_commands.CommandOnCooldown)):
        return "ERR-006"
    if isinstance(erro, commands.NotOwner):
        return "ERR-007"
    if isinstance(erro, (commands.NoPrivateMessage, app_commands.NoPrivateMessage)):
        return "ERR-008"
    if isinstance(erro, commands.PrivateMessageOnly):
        return "ERR-009"
    if isinstance(erro, (commands.CheckFailure, app_commands.CheckFailure)):
        return "ERR-010"
    if isinstance(erro, commands.DisabledCommand):
        return "ERR-011"
    if isinstance(erro, commands.UserInputError):
        return "ERR-012"
    if isinstance(erro, discord.Forbidden):
        return "ERR-013"
    if isinstance(erro, discord.NotFound):
        return "ERR-014"
    if isinstance(erro, discord.HTTPException):
        return "ERR-015"
    if isinstance(erro, TimeoutError):
        return "ERR-016"
    if type(erro).__module__.startswith(("pymongo", "motor", "bson")):
        return "ERR-017"
    return "ERR-019"


async def registrar(bot, local: str, erro: BaseException, extra: dict = None) -> tuple:
    """
    Loga o erro no console + Mongo. Retorna (codigo, incidente) pra usar
    na mensagem de resposta ao usuário.
    """
    codigo = classificar(erro)
    incidente = _incidente()

    tb = "".join(traceback.format_exception(type(erro), erro, erro.__traceback__))
    print(f"⚠️ [{codigo}/{incidente}] Erro em {local}:\n{tb}")

    try:
        doc = {
            "codigo": codigo,
            "incidente": incidente,
            "local": local,
            "erro": str(erro)[:500],
            "tipo": type(erro).__name__,
            "traceback": tb[-4000:],
            "timestamp": time.time(),
        }
        if extra:
            doc.update(extra)
        await error_logs.insert_one(doc)
    except Exception as e:
        print(f"⚠️ Não consegui salvar o erro no Mongo: {e}")

    return codigo, incidente


def mensagem_usuario(codigo: str, incidente: str) -> str:
    descricao = CATALOGO.get(codigo, "Erro não catalogado.")
    texto = f"❌ **Ocorreu um erro ao executar isso.**\n`{codigo}` — {descricao}"
    if codigo == "ERR-019":
        texto += f"\n🔎 Código de referência: `{incidente}` — mande pra equipe se o erro persistir."
    return texto
