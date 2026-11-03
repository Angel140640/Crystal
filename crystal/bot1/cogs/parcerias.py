import discord
from discord.ext import commands
from discord import app_commands
import asyncio
import re

from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.db import parcerias_col, logs_parcerias_col
from utils.cache import cached_find_one, invalidate


# ══════════════════════════════════════════════════════════════════
# MODALS DE CONFIGURAÇÃO
# ══════════════════════════════════════════════════════════════════

class EmbedTextModal(discord.ui.Modal, title="Configurar Texto da Parceria"):
    # Atributos de CLASSE — _init_children() faz deepcopy por instância
    titulo    = discord.ui.TextInput(label="Título da Embed",                         required=False, max_length=256)
    descricao = discord.ui.TextInput(label="Descrição  (use {texto} para o conteúdo)",style=discord.TextStyle.paragraph, required=True, max_length=4000)
    footer    = discord.ui.TextInput(label="Rodapé (Footer)",                         required=False, max_length=2048)
    cor       = discord.ui.TextInput(label="Cor da Embed (hex: #ff0000)",             required=False, max_length=7, placeholder="#ffffff")

    def __init__(self, panel: "ConfigPanel"):
        super().__init__(timeout=180.0)
        self.panel = panel
        d = panel.data or {}
        # Setando defaults na cópia da instância (NÃO altera o atributo de classe)
        self.titulo.default    = d.get("titulo")    or ""
        self.descricao.default = d.get("descricao") or "{texto}"
        self.footer.default    = d.get("footer")    or ""
        self.cor.default       = d.get("cor")       or "#00ff00"

    async def on_submit(self, interaction: discord.Interaction):
        cor_val = self.cor.value.strip()
        if cor_val and not cor_val.startswith("#"):
            cor_val = f"#{cor_val}"

        await parcerias_col.update_one(
            {"guild_id": self.panel.guild_id},
            {"$set": {
                "titulo":    self.titulo.value,
                "descricao": self.descricao.value,
                "footer":    self.footer.value,
                "cor":       cor_val or "#00ff00",
            }},
        )
        await self.panel.load_data()
        st_emb, prev_emb = self.panel.generate_preview()
        await interaction.response.edit_message(embeds=[st_emb, prev_emb], view=self.panel)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        try:
            await interaction.response.send_message(f"❌ Erro ao salvar: `{error}`", ephemeral=True)
        except Exception:
            pass


class EmbedMediaModal(discord.ui.Modal, title="Configurar Mídias da Parceria"):
    thumbnail = discord.ui.TextInput(label="Link da Thumbnail (Ícone)",    required=False)
    banner    = discord.ui.TextInput(label="Link do Banner (Imagem Grande)",required=False)
    invite    = discord.ui.TextInput(label="Link de Convite Padrão",        required=False)

    def __init__(self, panel: "ConfigPanel"):
        super().__init__(timeout=180.0)
        self.panel = panel
        d = panel.data or {}
        self.thumbnail.default = d.get("thumbnail") or ""
        self.banner.default    = d.get("banner")    or ""
        self.invite.default    = d.get("invite")    or ""

    async def on_submit(self, interaction: discord.Interaction):
        await parcerias_col.update_one(
            {"guild_id": self.panel.guild_id},
            {"$set": {
                "thumbnail": self.thumbnail.value.strip(),
                "banner":    self.banner.value.strip(),
                "invite":    self.invite.value.strip(),
            }},
        )
        await self.panel.load_data()
        st_emb, prev_emb = self.panel.generate_preview()
        await interaction.response.edit_message(embeds=[st_emb, prev_emb], view=self.panel)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        try:
            await interaction.response.send_message(f"❌ Erro ao salvar: `{error}`", ephemeral=True)
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════
# PAINEL INTERATIVO (VIEW)
# ══════════════════════════════════════════════════════════════════

class ConfigPanel(CrystalView):
    def __init__(self, ctx: commands.Context, guild_id: int):
        super().__init__(timeout=180)
        self.ctx = ctx
        self.guild_id = guild_id
        self.data: dict | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                "Apenas quem executou o comando pode interagir aqui.", ephemeral=True
            )
            return False
        return True

    async def load_data(self):
        res = await parcerias_col.find_one({"guild_id": self.guild_id})
        if not res:
            res = {
                "guild_id":  self.guild_id,
                "titulo":    "Nova Parceria!",
                "descricao": "{texto}",
                "footer":    "",
                "cor":       "#00ff00",
                "thumbnail": "",
                "banner":    "",
                "invite":    "",
                "cargo_id":  None,
                "canal_id":  None,
                "status":    False,
            }
            await parcerias_col.insert_one(res)
        self.data = res

    def generate_preview(self) -> tuple[discord.Embed, discord.Embed]:
        d = self.data or {}

        cor_hex = (d.get("cor") or "#00ff00").lstrip("#")
        try:
            cor = int(cor_hex, 16)
        except ValueError:
            cor = discord.Color.green().value

        desc_preview = (d.get("descricao") or "{texto}").replace(
            "{texto}", "[Texto da parceria enviado no chat]"
        )

        prev_embed = discord.Embed(
            title=d.get("titulo") or None,
            description=desc_preview,
            color=cor,
        )
        if d.get("footer"):
            prev_embed.set_footer(text=d["footer"])
        if d.get("thumbnail"):
            prev_embed.set_thumbnail(url=d["thumbnail"])
        if d.get("banner"):
            prev_embed.set_image(url=d["banner"])

        cargo_mention = f"<@&{d['cargo_id']}>" if d.get("cargo_id") else "Nenhum"
        canal_mention = f"<#{d['canal_id']}>"   if d.get("canal_id") else "Nenhum"
        status_txt    = "🟢 Ativado"             if d.get("status")   else "🔴 Desativado"

        status_embed = discord.Embed(
            title="⚙️ Painel de Configuração de Parcerias",
            color=discord.Color.blue(),
        )
        status_embed.add_field(name="Ping (Cargo)",      value=cargo_mention,               inline=True)
        status_embed.add_field(name="Canal de Postagem", value=canal_mention,               inline=True)
        status_embed.add_field(name="Status",            value=status_txt,                  inline=True)
        status_embed.add_field(name="Convite Padrão",    value=d.get("invite") or "Nenhum", inline=False)

        return status_embed, prev_embed

    # ── Botão: Textos ──────────────────────────────────────────

    @discord.ui.button(label="📝 Textos", style=discord.ButtonStyle.primary, row=0)
    async def edit_text(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedTextModal(self))

    # ── Botão: Mídias & Link ───────────────────────────────────

    @discord.ui.button(label="🖼️ Mídias & Link", style=discord.ButtonStyle.primary, row=0)
    async def edit_media(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedMediaModal(self))

    # ── Botão: Cargo ───────────────────────────────────────────

    @discord.ui.button(label="🔔 Configurar Cargo (Ping)", style=discord.ButtonStyle.secondary, row=1)
    async def set_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Mencione o cargo para o Ping ou envie seu ID:", ephemeral=True
        )

        def check(m: discord.Message):
            return m.author.id == self.ctx.author.id and m.channel.id == self.ctx.channel.id

        try:
            msg = await self.ctx.bot.wait_for("message", check=check, timeout=30)
        except asyncio.TimeoutError:
            await interaction.followup.send("❌ Tempo esgotado.", ephemeral=True)
            return

        role: discord.Role | None = None
        if msg.role_mentions:
            role = msg.role_mentions[0]
        else:
            try:
                role = interaction.guild.get_role(int(msg.content.strip()))
            except ValueError:
                pass

        try:
            await msg.delete()
        except Exception:
            pass

        if not role:
            await interaction.followup.send("❌ Cargo não encontrado.", ephemeral=True)
            return

        await parcerias_col.update_one(
            {"guild_id": self.guild_id}, {"$set": {"cargo_id": role.id}}
        )
        await self.load_data()
        st_emb, prev_emb = self.generate_preview()
        await interaction.message.edit(embeds=[st_emb, prev_emb])
        await interaction.followup.send(f"✅ Cargo {role.mention} configurado!", ephemeral=True)

    # ── Botão: Canal ───────────────────────────────────────────

    @discord.ui.button(label="📺 Configurar Canal", style=discord.ButtonStyle.secondary, row=1)
    async def set_channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Mencione o canal para as parcerias ou envie seu ID:", ephemeral=True
        )

        def check(m: discord.Message):
            return m.author.id == self.ctx.author.id and m.channel.id == self.ctx.channel.id

        try:
            msg = await self.ctx.bot.wait_for("message", check=check, timeout=30)
        except asyncio.TimeoutError:
            await interaction.followup.send("❌ Tempo esgotado.", ephemeral=True)
            return

        channel: discord.TextChannel | None = None
        if msg.channel_mentions:
            channel = msg.channel_mentions[0]
        else:
            try:
                channel = interaction.guild.get_channel(int(msg.content.strip()))
            except ValueError:
                pass

        try:
            await msg.delete()
        except Exception:
            pass

        if not channel:
            await interaction.followup.send("❌ Canal inválido.", ephemeral=True)
            return

        await parcerias_col.update_one(
            {"guild_id": self.guild_id}, {"$set": {"canal_id": channel.id}}
        )
        await self.load_data()
        st_emb, prev_emb = self.generate_preview()
        await interaction.message.edit(embeds=[st_emb, prev_emb])
        await interaction.followup.send(f"✅ Canal {channel.mention} configurado!", ephemeral=True)

    # ── Botão: Ativar/Desativar ────────────────────────────────

    @discord.ui.button(label="🟢 Ativar / Desativar", style=discord.ButtonStyle.success, row=2)
    async def toggle_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        new_status = not (self.data or {}).get("status", False)
        await parcerias_col.update_one(
            {"guild_id": self.guild_id}, {"$set": {"status": new_status}}
        )
        await self.load_data()
        st_emb, prev_emb = self.generate_preview()
        await interaction.response.edit_message(embeds=[st_emb, prev_emb], view=self)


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
                "`/parceria configurar` — Painel completo\n"
                "`/parceria ativar` — Ativa o sistema\n"
                "`/parceria desativar` — Desativa o sistema\n"
                "`/parceria logs <canal>` — Canal de logs"
            ),
            inline=False,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @parceria.command(name="configurar", description="「 Parcerias 」Abre o painel dinâmico de configuração.")
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def configurar(self, ctx: commands.Context):
        await ctx.defer()
        view = ConfigPanel(ctx, ctx.guild.id)
        await view.load_data()
        st_emb, prev_emb = view.generate_preview()
        await ctx.send(
            content="Aqui está a pré-visualização atual da sua parceria:",
            embeds=[st_emb, prev_emb],
            view=view,
        )

    @parceria.command(name="ativar", description="「 Parcerias 」Ativa o sistema de parcerias automáticas.")
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def ativar(self, ctx: commands.Context):
        await ctx.defer()
        data = await parcerias_col.find_one({"guild_id": ctx.guild.id})

        if not data or not data.get("canal_id"):
            return await ctx.send("❌ Configure o canal primeiro em `/parceria configurar`.")

        canal = ctx.guild.get_channel(data["canal_id"])
        if not canal:
            return await ctx.send("❌ Canal de destino não encontrado. Reconfigure.")

        await parcerias_col.update_one({"guild_id": ctx.guild.id}, {"$set": {"status": True}})
        await ctx.send(f"🟢 Sistema de parcerias **ativado** no canal {canal.mention}!")

    @parceria.command(name="desativar", description="「 Parcerias 」Desativa o sistema de parcerias.")
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def desativar(self, ctx: commands.Context):
        await ctx.defer()
        res = await parcerias_col.find_one({"guild_id": ctx.guild.id})

        if not res or not res.get("status"):
            return await ctx.send("⚠️ O sistema já está desativado.")

        await parcerias_col.update_one({"guild_id": ctx.guild.id}, {"$set": {"status": False}})
        await ctx.send("🔴 Sistema de parcerias **desativado**.")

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
