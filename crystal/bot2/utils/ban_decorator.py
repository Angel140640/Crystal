from discord.ext import commands
from discord import app_commands
from utils.db import banned_users


async def _is_banned(user_id: int) -> bool:
    user = await banned_users.find_one({"user_id": user_id})
    return user is not None


def not_banned():

    # PREFIXO
    async def prefix_check(ctx: commands.Context):
        if await _is_banned(ctx.author.id):
            await ctx.reply(
                "🚫 Você está banido de usar este bot.",
                mention_author=False
            )
            return False
        return True

    # SLASH / HYBRID
    async def slash_check(interaction):
        if await _is_banned(interaction.user.id):
            await interaction.response.send_message(
                "🚫 Você está banido de usar este bot.",
                ephemeral=True
            )
            return False
        return True

    def decorator(func):
        func = commands.check(prefix_check)(func)
        func = app_commands.check(slash_check)(func)
        return func

    return decorator