from discord.ext import commands
from discord import app_commands
from utils.db import banned_users, banned_servers


async def _is_user_banned(user_id: int) -> bool:
    user = await banned_users.find_one({"user_id": user_id})
    return user is not None


async def _is_server_banned(server_id: int) -> bool:
    server = await banned_servers.find_one({"server_id": server_id})
    return server is not None


def not_banned():

    # PREFIXO
    async def prefix_check(ctx: commands.Context):
        if await _is_user_banned(ctx.author.id):
            await ctx.reply(
                "🚫 Você está banido de usar este bot.",
                mention_author=False
            )
            return False

        if ctx.guild and await _is_server_banned(ctx.guild.id):
            await ctx.reply(
                "🚫 Este servidor está banido de usar este bot.",
                mention_author=False
            )
            return False

        return True

    # SLASH / HYBRID
    async def slash_check(interaction):
        if await _is_user_banned(interaction.user.id):
            await interaction.response.send_message(
                "🚫 Você está banido de usar este bot.",
                ephemeral=True
            )
            return False

        guild_id = interaction.guild_id
        if guild_id and await _is_server_banned(guild_id):
            await interaction.response.send_message(
                "🚫 Este servidor está banido de usar este bot.",
                ephemeral=True
            )
            return False

        return True

    def decorator(func):
        func = commands.check(prefix_check)(func)
        func = app_commands.check(slash_check)(func)
        return func

    return decorator
