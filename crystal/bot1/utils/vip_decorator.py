import time
from discord.ext import commands
from utils.db import users, config_servidores

# Limites do plano Premium de SERVIDOR (ativado via /vip servidor ou dashboard)
MAX_SERVIDORES_PREMIUM_POR_USUARIO = 3


async def is_premium(user_id: int) -> bool:
    """Premium PESSOAL — vale para o usuário em qualquer lugar (DM, cassino, etc)."""
    data = await users.find_one({"user_id": user_id})

    if not data:
        return False

    return data.get("premium_until", 0) > int(time.time())


async def get_premium_until(user_id: int) -> int:
    data = await users.find_one({"user_id": user_id})
    return data.get("premium_until", 0) if data else 0


def premium_only():
    async def predicate(ctx: commands.Context):
        if not await is_premium(ctx.author.id):
            await ctx.reply("Ops. Parece que você não tem **Premium**! Portanto não pode usar este comando!\n"
                            "Se você deseja utilizar este comando entre no meu servidor oficial!")
            return False
        return True

    return commands.check(predicate)


# ─────────────────────────────────────────────────────────────────────────────
# PREMIUM DE SERVIDOR
# ─────────────────────────────────────────────────────────────────────────────
# Um usuário com Premium pessoal pode "doar" o benefício para até
# MAX_SERVIDORES_PREMIUM_POR_USUARIO servidores. O premium do servidor fica
# ativo enquanto o Premium do usuário que ativou continuar válido — por isso
# guardamos quem ativou (`premium_ativado_por`) para poder checar/expirar.

async def is_server_premium(guild_id: int) -> bool:
    """
    Retorna True só se o servidor está marcado como premium E o plano de
    quem ativou ainda está valendo (checagem "ao vivo", sem depender só do loop).
    """
    cfg = await config_servidores.find_one({"guild_id": guild_id})
    if not cfg or not cfg.get("premium_ativo"):
        return False

    ativado_por = cfg.get("premium_ativado_por")
    if not ativado_por:
        return False

    if await is_premium(ativado_por):
        return True

    # O plano de quem ativou expirou — desativa o premium do servidor agora
    # mesmo, em vez de esperar o loop periódico.
    await config_servidores.update_one(
        {"guild_id": guild_id},
        {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
    )
    return False


async def count_servidores_premium_ativos(user_id: int) -> int:
    return await config_servidores.count_documents({
        "premium_ativo": True,
        "premium_ativado_por": user_id,
    })


async def desativar_servidores_premium_de(user_id: int) -> int:
    """Desativa todos os premiums de servidor ativados por esse usuário (ex: ao remover o premium pessoal dele)."""
    result = await config_servidores.update_many(
        {"premium_ativo": True, "premium_ativado_por": user_id},
        {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
    )
    return result.modified_count


def server_premium_only():
    async def predicate(ctx: commands.Context):
        if not ctx.guild or not await is_server_premium(ctx.guild.id):
            await ctx.reply(
                "❌ Este servidor não tem **Premium de Servidor** ativo.\n"
                "Use `/vip servidor ativar` (requer Premium pessoal ativo) para liberar este recurso aqui.",
                ephemeral=True, mention_author=False,
            )
            return False
        return True

    return commands.check(predicate)
