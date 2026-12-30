import time

from discord.ext import commands
from discord import app_commands
from utils.db import banned_users, banned_servers

# Formato dos documentos (os campos novos são opcionais — bans antigos continuam valendo):
#   banned_users   : {user_id,   motivo?, banido_em?, banido_por?, expira_em?}
#   banned_servers : {server_id, motivo?, banido_em?, banido_por?, expira_em?}
# `expira_em` = timestamp (segundos). Sem ele (ou None) o ban é PERMANENTE.


def _expirado(doc: dict) -> bool:
    exp = doc.get("expira_em")
    return bool(exp) and exp <= time.time()


async def get_user_ban(user_id: int):
    """Documento do ban ativo do usuário (ou None). Ban vencido é apagado na hora."""
    doc = await banned_users.find_one({"user_id": user_id})
    if doc and _expirado(doc):
        await banned_users.delete_one({"user_id": user_id, "expira_em": doc["expira_em"]})
        return None
    return doc


async def get_server_ban(server_id: int):
    doc = await banned_servers.find_one({"server_id": server_id})
    if doc and _expirado(doc):
        await banned_servers.delete_one({"server_id": server_id, "expira_em": doc["expira_em"]})
        return None
    return doc


async def purgar_bans_expirados() -> int:
    """Apaga todos os bans temporários vencidos. Retorna quantos foram removidos."""
    agora = time.time()
    filtro = {"expira_em": {"$ne": None, "$lte": agora}}
    u = await banned_users.delete_many(filtro)
    s = await banned_servers.delete_many(filtro)
    return u.deleted_count + s.deleted_count


async def _is_user_banned(user_id: int) -> bool:
    return await get_user_ban(user_id) is not None


async def _is_server_banned(server_id: int) -> bool:
    return await get_server_ban(server_id) is not None


def _detalhes(doc: dict) -> str:
    """Linhas extras da mensagem de ban: motivo + até quando."""
    linhas = []
    if doc.get("motivo"):
        linhas.append(f"**Motivo:** {doc['motivo']}")
    if doc.get("expira_em"):
        linhas.append(f"**Expira:** <t:{int(doc['expira_em'])}:R>")
    else:
        linhas.append("**Duração:** permanente")
    return "\n" + "\n".join(linhas)


def not_banned():

    # PREFIXO
    async def prefix_check(ctx: commands.Context):
        # `*crystal apelo` precisa funcionar para banidos (o grupo /crystal tem este check)
        if ctx.command is not None and ctx.command.qualified_name == "crystal":
            resto = ctx.view.buffer[ctx.view.index:].strip().split(" ")[0].lower()
            if resto in ("apelo", "appeal", "apelar"):
                return True
        ban = await get_user_ban(ctx.author.id)
        if ban:
            await ctx.reply(
                "🚫 Você está banido de usar este bot." + _detalhes(ban),
                mention_author=False
            )
            return False

        if ctx.guild:
            ban_srv = await get_server_ban(ctx.guild.id)
            if ban_srv:
                await ctx.reply(
                    "🚫 Este servidor está banido de usar este bot." + _detalhes(ban_srv),
                    mention_author=False
                )
                return False

        return True

    # SLASH / HYBRID
    async def slash_check(interaction):
        ban = await get_user_ban(interaction.user.id)
        if ban:
            await interaction.response.send_message(
                "🚫 Você está banido de usar este bot." + _detalhes(ban),
                ephemeral=True
            )
            return False

        guild_id = interaction.guild_id
        if guild_id:
            ban_srv = await get_server_ban(guild_id)
            if ban_srv:
                await interaction.response.send_message(
                    "🚫 Este servidor está banido de usar este bot." + _detalhes(ban_srv),
                    ephemeral=True
                )
                return False

        return True

    def decorator(func):
        func = commands.check(prefix_check)(func)
        func = app_commands.check(slash_check)(func)
        return func

    return decorator
