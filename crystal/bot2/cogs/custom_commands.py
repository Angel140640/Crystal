"""
Comandos personalizados criados pela dashboard.
Cada servidor pode ter até 50 comandos /slash próprios, guardados no Mongo
(collection `custom_commands`) e sincronizados aqui como comandos de barra
por servidor (guild commands — aparecem na hora, sem esperar o cache global
de até 1h dos comandos globais).
"""
import asyncio
import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.db import custom_commands


def _apply_placeholders(text: str, interaction: discord.Interaction) -> str:
    if not text:
        return text
    user = interaction.user
    guild = interaction.guild
    channel = interaction.channel
    out = (
        text
        .replace("{user}", user.mention)
        .replace("{user.mention}", user.mention)
        .replace("{user.name}", getattr(user, "display_name", user.name))
        .replace("{user.tag}", str(user))
        .replace("{user.id}", str(user.id))
    )
    if guild:
        out = (
            out
            .replace("{guild}", guild.name)
            .replace("{guild.name}", guild.name)
            .replace("{server}", guild.name)
            .replace("{guild.id}", str(guild.id))
            .replace("{guild.size}", str(guild.member_count))
            .replace("{members}", str(guild.member_count))
            .replace("{member_count}", str(guild.member_count))
        )
    if channel:
        out = out.replace("{channel}", getattr(channel, "mention", channel.name)).replace("{channel.id}", str(channel.id))
    return out


def _build_embed(cfg: dict, interaction: discord.Interaction) -> discord.Embed | None:
    if not cfg:
        return None
    if not (cfg.get("title") or cfg.get("description") or cfg.get("footer")):
        return None
    color_str = (cfg.get("color") or "#5865F2").lstrip("#")
    try:
        color = int(color_str, 16)
    except ValueError:
        color = 0x5865F2
    embed = discord.Embed(color=color)
    if cfg.get("title"):
        embed.title = _apply_placeholders(cfg["title"], interaction)
    if cfg.get("description"):
        embed.description = _apply_placeholders(cfg["description"], interaction)
    if cfg.get("footer"):
        embed.set_footer(text=_apply_placeholders(cfg["footer"], interaction))
    if cfg.get("thumbnail") == "user_avatar":
        embed.set_thumbnail(url=str(interaction.user.display_avatar.url))
    elif cfg.get("thumbnail") == "guild_icon" and interaction.guild and interaction.guild.icon:
        embed.set_thumbnail(url=str(interaction.guild.icon.url))
    elif cfg.get("thumbnail", "").startswith("http"):
        embed.set_thumbnail(url=cfg["thumbnail"])
    if cfg.get("image"):
        embed.set_image(url=cfg["image"])
    for field in (cfg.get("fields") or []):
        embed.add_field(
            name=_apply_placeholders(field.get("name") or "\u200b", interaction),
            value=_apply_placeholders(field.get("value") or "\u200b", interaction),
            inline=bool(field.get("inline", False)),
        )
    return embed


def _build_view(buttons: list[dict]) -> discord.ui.View | None:
    if not buttons:
        return None
    view = discord.ui.View(timeout=None)
    for b in buttons[:5]:
        url = b.get("url", "")
        if not url.startswith("http"):
            continue
        view.add_item(discord.ui.Button(
            label=(b.get("label") or "Link")[:80],
            url=url,
            emoji=b.get("emoji") or None,
            style=discord.ButtonStyle.link,
        ))
    return view


class CustomCommands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._synced_hash: dict[int, str] = {}

    async def cog_load(self):
        self.sync_loop.start()

    async def cog_unload(self):
        self.sync_loop.cancel()

    def _make_callback(self, doc: dict):
        cmd_type = doc.get("type", "text")
        text = doc.get("text", "")
        embed_cfg = doc.get("embed") or {}
        buttons = doc.get("buttons") or []

        async def _callback(interaction: discord.Interaction):
            content = _apply_placeholders(text, interaction) if cmd_type in ("text", "both") and text else None
            embed = _build_embed(embed_cfg, interaction) if cmd_type in ("embed", "both") else None
            view = _build_view(buttons)
            if not content and not embed:
                content = "\u200b"
            await interaction.response.send_message(content=content, embed=embed, view=view)

        return _callback

    async def _sync_guild(self, guild: discord.Guild, docs: list[dict]):
        self.bot.tree.clear_commands(guild=guild)
        for doc in docs:
            name = doc.get("name")
            if not name:
                continue
            cb = self._make_callback(doc)
            cmd = app_commands.Command(
                name=name,
                description=f"Comando personalizado「 {name} 」",
                callback=cb,
            )
            try:
                self.bot.tree.add_command(cmd, guild=guild)
            except Exception as e:
                print(f"❌ Erro ao registrar comando personalizado /{name} em {guild.id}: {e}")
        try:
            await self.bot.tree.sync(guild=guild)
            print(f"✅ {len(docs)} comando(s) personalizado(s) sincronizado(s) em {guild.name}")
        except Exception as e:
            print(f"❌ Erro ao sincronizar comandos personalizados em {guild.id}: {e}")

    async def sync_all(self):
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            docs = await custom_commands.find({"guild_id": guild.id}).to_list(length=100)
            h = str(sorted((d.get("name"), d.get("type"), d.get("text"), str(d.get("embed")), str(d.get("buttons"))) for d in docs))
            if self._synced_hash.get(guild.id) == h:
                continue
            self._synced_hash[guild.id] = h
            await self._sync_guild(guild, docs)

    @tasks.loop(seconds=60)
    async def sync_loop(self):
        try:
            await self.sync_all()
        except Exception as e:
            print(f"⚠️ Erro no loop de comandos personalizados: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(CustomCommands(bot))
