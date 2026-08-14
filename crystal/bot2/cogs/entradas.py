import discord
from discord.ext import commands
from discord import app_commands
from utils.db import welcome_db, leave_db
from utils.ban_decorator import not_banned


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
    @commands.hybrid_command(name="placeholders", description="「 W&L 」Mostra as variáveis disponíveis para mensagens", aliases=["variavel", "variaveis", "placeholder"])
    @not_banned()
    async def placeholders(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📋 Variáveis (Placeholders)",
            description=(
                "Use estas variáveis nas mensagens de boas-vindas, saída e level-up:\n\n"
                "`{user}` → Menção do usuário\n"
                "`{user.name}` → Nome do usuário\n"
                "`{user.id}` → ID do usuário\n"
                "`{user.tag}` → Tag completa (Nome#0000)\n"
                "`{guild}` → Nome do servidor\n"
                "`{guild.id}` → ID do servidor\n"
                "`{guild.size}` → Quantidade de membros\n"
                "`{members}` → Quantidade de membros\n"
                "`{level}` → Nível atingido *(somente para XP)*"
            ),
            color=discord.Color.blurple(),
        )
        await ctx.reply(embed=embed, ephemeral=True)

    # =========================
    # GRUPO: ENTRADA
    # =========================
    @commands.hybrid_group(
        name="entrada",
        description="「 W&L 」Comandos de boas-vindas",
        aliases=["welcome", "boasvindas", "bv"],
        invoke_without_command=True
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def entrada(self, ctx: commands.Context):
        embed = discord.Embed(
            title="👋 Comandos de Entrada",
            description=(
                "`/entrada configurar` — Configura o sistema de boas-vindas\n"
                "`/entrada remover` — Remove a configuração de boas-vindas\n"
            ),
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @entrada.command(name="configurar", description="「 W&L 」Configura o sistema de boas-vindas", aliases=["set", "config", "setup"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(canal="Canal onde a mensagem será enviada", mensagem="Mensagem de boas-vindas")
    async def entrada_configurar(self, ctx: commands.Context, canal: discord.TextChannel, *, mensagem: str = "Bem-vindo ao **{guild}**, {user}! 🎉 Você é o membro #{members}."):
        await welcome_db.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"enabled": True, "channel_id": canal.id, "message": mensagem, "mode": "text"}},
            upsert=True,
        )
        embed = discord.Embed(
            title="✅ Boas-vindas configuradas",
            description=f"**Canal:** {canal.mention}\n**Mensagem:** {mensagem}\n\nUse `/placeholders` para ver as variáveis disponíveis.",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @entrada.command(name="remover", description="「 W&L 」Remove a configuração de boas-vindas", aliases=["remove", "delete", "deletar"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def entrada_remover(self, ctx: commands.Context):
        result = await welcome_db.delete_one({"guild_id": ctx.guild.id})
        if result.deleted_count:
            await ctx.reply("✅ Sistema de boas-vindas removido.", ephemeral=True)
        else:
            await ctx.reply("❌ Nenhuma configuração encontrada.", ephemeral=True)

    # =========================
    # GRUPO: SAIDA
    # =========================
    @commands.hybrid_group(
        name="saida",
        description="「 W&L 」Comandos de saída",
        aliases=["leave", "tchau"],
        invoke_without_command=True
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def saida(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🚪 Comandos de Saída",
            description=(
                "`/saida configurar` — Configura a mensagem de saída\n"
                "`/saida remover` — Remove a configuração de saída\n"
            ),
            color=discord.Color.orange()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @saida.command(name="configurar", description="「 W&L 」Configura a mensagem de saída", aliases=["set", "config", "setup"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(canal="Canal onde a mensagem será enviada", mensagem="Mensagem de saída")
    async def saida_configurar(self, ctx: commands.Context, canal: discord.TextChannel, *, mensagem: str = "**{user.name}** saiu do servidor. Ficamos com {members} membros."):
        await leave_db.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"enabled": True, "channel_id": canal.id, "message": mensagem, "mode": "text"}},
            upsert=True,
        )
        embed = discord.Embed(
            title="✅ Mensagem de saída configurada",
            description=f"**Canal:** {canal.mention}\n**Mensagem:** {mensagem}",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @saida.command(name="remover", description="「 W&L 」Remove a configuração de saída", aliases=["remove", "delete", "deletar"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def saida_remover(self, ctx: commands.Context):
        result = await leave_db.delete_one({"guild_id": ctx.guild.id})
        if result.deleted_count:
            await ctx.reply("✅ Sistema de saída removido.", ephemeral=True)
        else:
            await ctx.reply("❌ Nenhuma configuração encontrada.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Entrada(bot))
