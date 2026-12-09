import discord
from discord.ext import commands
from discord import app_commands
import re

from utils.ban_decorator import not_banned
from utils.db import parcerias_col, logs_parcerias_col
from utils.cache import cached_find_one


# ══════════════════════════════════════════════════════════════════
# MODALS DE CONFIGURAÇÃO
# ══════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════
# PAINEL INTERATIVO (VIEW)
# ══════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════
# COG PRINCIPAL
# ══════════════════════════════════════════════════════════════════

class Parcerias(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── LISTENER ────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not message.content.strip():
            return

        data = await cached_find_one(parcerias_col, {"guild_id": message.guild.id}, ttl=20)
        if not data or not data.get("status") or not data.get("canal_id"):
            return

        if message.channel.id != data["canal_id"]:
            return

        # Verifica permissão: admin, manage_messages ou cargo configurado
        is_staff = (
            message.author.guild_permissions.administrator
            or message.author.guild_permissions.manage_messages
        )
        if not is_staff and data.get("cargo_id"):
            role = message.guild.get_role(data["cargo_id"])
            if role and role in message.author.roles:
                is_staff = True

        if not is_staff:
            return

        # Texto: da mensagem respondida (reply) ou da própria mensagem
        partnership_text = ""
        replied_msg: discord.Message | None = None

        if message.reference and message.reference.message_id:
            try:
                replied_msg = await message.channel.fetch_message(message.reference.message_id)
                partnership_text = replied_msg.content
            except Exception:
                pass

        if not partnership_text:
            partnership_text = message.content

        if not partnership_text:
            return

        # Extrai links e monta botões
        urls = re.findall(r"https?://[^\s\)\]>\"']+", partnership_text)
        view = discord.ui.View(timeout=None)
        added_urls: set[str] = set()
        invite_url: str | None = None

        for raw_url in urls:
            if len(view.children) >= 25:
                break
            url = raw_url.rstrip(".,;:!?)")
            if url in added_urls:
                continue
            added_urls.add(url)

            u = url.lower()
            if re.search(r"discord\.gg/|discord\.com/invite/|discordapp\.com/invite/", u):
                invite_url = url
                label, emoji = "Entrar no Servidor", "💬"
            elif "github.com"    in u: label, emoji = "GitHub",      "🐙"
            elif "youtube.com"   in u or "youtu.be" in u: label, emoji = "YouTube",     "▶️"
            elif "instagram.com" in u: label, emoji = "Instagram",   "📸"
            elif "twitch.tv"     in u: label, emoji = "Twitch",      "🎮"
            elif "twitter.com"   in u or "x.com" in u: label, emoji = "Twitter / X",   "🐦"
            elif "top.gg"        in u: label, emoji = "Top.gg",      "⬆️"
            elif "disboard.org"  in u: label, emoji = "Disboard",    "📋"
            else:
                m = re.search(r"https?://(?:www\.)?([^/\s]+)", url)
                label = m.group(1)[:40] if m else "Acessar Link"
                emoji = "🔗"

            try:
                view.add_item(discord.ui.Button(
                    label=label[:80], url=url,
                    emoji=emoji, style=discord.ButtonStyle.link,
                ))
            except Exception:
                pass

        # Convite padrão do banco (se nenhum foi extraído)
        if not invite_url and data.get("invite"):
            fallback = data["invite"].strip()
            if fallback:
                if not fallback.startswith(("http://", "https://")):
                    fallback = f"https://{fallback}"
                try:
                    view.add_item(discord.ui.Button(
                        label="Entrar no Servidor", url=fallback,
                        emoji="💬", style=discord.ButtonStyle.link,
                    ))
                    invite_url = fallback
                except Exception:
                    pass

        # Monta embed
        cor_hex = (data.get("cor") or "#00ff00").lstrip("#")
        try:
            cor = int(cor_hex, 16)
        except ValueError:
            cor = discord.Color.green().value

        desc_template = data.get("descricao") or "{texto}"
        if "{texto}" in desc_template:
            description = desc_template.replace("{texto}", partnership_text)
        elif "{parceria}" in desc_template:
            description = desc_template.replace("{parceria}", partnership_text)
        elif desc_template == "Configuração padrão da parceria.":
            description = partnership_text
        else:
            description = f"{desc_template}\n\n{partnership_text}"

        if len(description) > 4096:
            description = description[:4093] + "..."

        embed = discord.Embed(
            title=data.get("titulo") or None,
            description=description,
            color=cor,
        )
        if data.get("footer"):
            embed.set_footer(text=data["footer"])
        if data.get("thumbnail"):
            embed.set_thumbnail(url=data["thumbnail"])
        if data.get("banner"):
            embed.set_image(url=data["banner"])

        content = f"<@&{data['cargo_id']}>" if data.get("cargo_id") else None
        final_view = view if view.children else None

        msg_parceria = await message.channel.send(
            content=content, embed=embed, view=final_view
        )

        try:
            await message.delete()
        except discord.HTTPException:
            pass

        if replied_msg and replied_msg.channel.id == message.channel.id:
            try:
                await replied_msg.delete()
            except discord.HTTPException:
                pass

        await parcerias_col.update_one(
            {"guild_id": message.guild.id},
            {"$set": {"ultima_msg_id": msg_parceria.id}},
        )

        # Log
        logs_data = await logs_parcerias_col.find_one({"guild_id": message.guild.id})
        if logs_data and logs_data.get("canal_logs_id"):
            canal_logs = message.guild.get_channel(logs_data["canal_logs_id"])
            if canal_logs:
                log_embed = discord.Embed(
                    title="🤝 Nova Parceria Registrada",
                    color=discord.Color.green(),
                    timestamp=discord.utils.utcnow(),
                )
                log_embed.add_field(name="Promotor", value=message.author.mention, inline=True)
                log_embed.add_field(name="Canal",    value=message.channel.mention, inline=True)
                if invite_url:
                    log_embed.add_field(name="Convite", value=invite_url, inline=False)
                log_embed.set_footer(text=f"ID: {message.author.id}")
                try:
                    await canal_logs.send(embed=log_embed)
                except Exception:
                    pass

    # ── GRUPO: PARCERIA ─────────────────────────────────────────

    @commands.hybrid_group(
        name="parceria",
        description="「 Parcerias 」Gerencie o sistema de parcerias do servidor.",
        invoke_without_command=True,
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def parceria(self, ctx: commands.Context):
        data = await parcerias_col.find_one({"guild_id": ctx.guild.id})
        canal_mention = f"<#{data['canal_id']}>"  if data and data.get("canal_id") else "*Não configurado*"
        cargo_mention = f"<@&{data['cargo_id']}>" if data and data.get("cargo_id") else "*Nenhum*"
        status_txt    = "🟢 Ativado"              if data and data.get("status")    else "🔴 Desativado"

        embed = discord.Embed(title="📡 Sistema de Parcerias", color=discord.Color.blurple())
        embed.add_field(name="Canal",        value=canal_mention, inline=True)
        embed.add_field(name="Cargo (Ping)", value=cargo_mention, inline=True)
        embed.add_field(name="Status",       value=status_txt,    inline=True)
        embed.add_field(
            name="Subcomandos",
            value=(
                "⚙️ Configure o sistema (ativar, mensagem, canal) em **crystalbot.xyz/dashboard**\n"
                "`/parceria logs <canal>` — Canal de logs"
            ),
            inline=False,
        )
        await ctx.reply(embed=embed, mention_author=False)


    @parceria.command(name="logs", description="「 Parcerias 」Define o canal para os registros de parcerias.")
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(canal="Canal de texto para os logs")
    async def logs(self, ctx: commands.Context, canal: discord.TextChannel):
        await ctx.defer()
        await logs_parcerias_col.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"canal_logs_id": canal.id}},
            upsert=True,
        )
        await ctx.send(f"✅ Logs de parcerias serão enviados para {canal.mention}.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Parcerias(bot))
