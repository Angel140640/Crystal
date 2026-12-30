import discord
from discord.ext import commands
from utils.db import welcome_db, leave_db


def _apply(text: str, member: discord.Member) -> str:
    guild = member.guild
    return (
        text
        .replace("{user}", member.mention)
        .replace("{user.mention}", member.mention)
        .replace("{user.name}", member.display_name)
        .replace("{user.tag}", str(member))
        .replace("{user.id}", str(member.id))
        .replace("{guild}", guild.name)
        .replace("{server}", guild.name)
        .replace("{guild.name}", guild.name)
        .replace("{guild.id}", str(guild.id))
        .replace("{guild.size}", str(guild.member_count))
        .replace("{members}", str(guild.member_count))
        .replace("{member_count}", str(guild.member_count))
    )


def _build_embed(cfg: dict, member: discord.Member) -> discord.Embed | None:
    if not cfg:
        return None
    has_content = cfg.get("title") or cfg.get("description") or cfg.get("footer")
    if not has_content:
        return None

    color_str = (cfg.get("color") or "#5865F2").lstrip("#")
    try:
        color = int(color_str, 16)
    except ValueError:
        color = 0x5865F2

    embed = discord.Embed(color=color)

    if cfg.get("title"):
        embed.title = _apply(cfg["title"], member)
    if cfg.get("description"):
        embed.description = _apply(cfg["description"], member)
    if cfg.get("footer"):
        embed.set_footer(text=_apply(cfg["footer"], member))

    thumb = cfg.get("thumbnail", "")
    if thumb == "user_avatar":
        embed.set_thumbnail(url=str(member.display_avatar.url))
    elif thumb == "guild_icon" and member.guild.icon:
        embed.set_thumbnail(url=str(member.guild.icon.url))

    if cfg.get("image"):
        embed.set_image(url=cfg["image"])

    for field in (cfg.get("fields") or []):
        name   = _apply(field.get("name") or "\u200b", member)
        value  = _apply(field.get("value") or "\u200b", member)
        inline = bool(field.get("inline", False))
        embed.add_field(name=name, value=value, inline=inline)

    return embed


class Entrada(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        data = await welcome_db.find_one({"guild_id": member.guild.id})
        if not data or not data.get("enabled"):
            return

        if data.get("channel_id"):
            channel = member.guild.get_channel(data["channel_id"])
            if channel:
                mode = data.get("mode", "text")
                text  = _apply(data.get("message") or "Bem-vindo ao **{guild}**, {user}! 🎉", member) if mode != "embed" else None
                embed = _build_embed(data.get("embed"), member) if mode != "text" else None
                try:
                    await channel.send(content=text, embed=embed)
                except Exception:
                    pass

        if data.get("dm_enabled"):
            dm_mode  = data.get("dm_mode", "text")
            dm_text  = _apply(data["dm_message"], member) if dm_mode != "embed" and data.get("dm_message") else None
            dm_embed = _build_embed(data.get("dm_embed"), member) if dm_mode != "text" else None
            if dm_text or dm_embed:
                try:
                    await member.send(content=dm_text, embed=dm_embed)
                except Exception:
                    pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        data = await leave_db.find_one({"guild_id": member.guild.id})
        if not data or not data.get("enabled"):
            return

        if data.get("channel_id"):
            channel = member.guild.get_channel(data["channel_id"])
            if channel:
                mode  = data.get("mode", "text")
                text  = _apply(data.get("message") or "**{user.name}** saiu do servidor.", member) if mode != "embed" else None
                embed = _build_embed(data.get("embed"), member) if mode != "text" else None
                try:
                    await channel.send(content=text, embed=embed)
                except Exception:
                    pass

    # =========================
    # PLACEHOLDERS (standalone)
    # =========================

    # =========================
    # GRUPO: ENTRADA
    # =========================


    # =========================
    # GRUPO: SAIDA
    # =========================


async def setup(bot):
    await bot.add_cog(Entrada(bot))
