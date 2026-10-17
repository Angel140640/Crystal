import asyncio
import re
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

# Collections MongoDB (Motor) vindas do utils/db.py central
from utils.db import starboard_config, starboard_posts
from utils.ban_decorator import not_banned

MIN_REACOES = 5
EMOJI_PADRAO = "⭐"
COR_EMBED = 0xFFAC33
IMAGEM_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")
VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv")


def norm(e: str) -> str:
    """Remove o variation selector (⭐️ == ⭐)."""
    return e.replace("\ufe0f", "")


class Starboard(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.locks: dict[int, asyncio.Lock] = {}

    # ---------- helpers de banco (MongoDB) ----------
    # starboard_config: {_id: guild_id, channel_id, emoji, enabled}
    # starboard_posts:  {guild_id, message_id, star_message_id}
    async def get_config(self, guild_id: int) -> Optional[dict]:
        return await starboard_config.find_one({"_id": guild_id})

    async def get_post(self, guild_id: int, message_id: int) -> Optional[int]:
        doc = await starboard_posts.find_one(
            {"guild_id": guild_id, "message_id": message_id}
        )
        return doc["star_message_id"] if doc else None

    async def save_post(self, guild_id: int, message_id: int, star_message_id: int):
        await starboard_posts.update_one(
            {"guild_id": guild_id, "message_id": message_id},
            {"$set": {"star_message_id": star_message_id}},
            upsert=True,
        )

    async def delete_post(self, guild_id: int, message_id: int):
        await starboard_posts.delete_one(
            {"guild_id": guild_id, "message_id": message_id}
        )

    # ---------- helpers de emoji ----------
    def parse_emoji(self, raw: str) -> Optional[str]:
        """Retorna a chave do emoji: id (str) se custom, ou o unicode. None se inválido."""
        raw = raw.strip()
        if raw.isdigit():
            return raw if self.bot.get_emoji(int(raw)) else None
        m = re.fullmatch(r"<a?:\w+:(\d+)>", raw)
        if m:
            return m.group(1) if self.bot.get_emoji(int(m.group(1))) else None
        raw = norm(raw)
        if not raw or len(raw) > 16 or raw.isascii():
            return None
        return raw

    def display_emoji(self, key: str) -> str:
        if key.isdigit():
            e = self.bot.get_emoji(int(key))
            return str(e) if e else "⭐"
        return key

    @staticmethod
    def reaction_key(emoji) -> str:
        return str(emoji.id) if getattr(emoji, "id", None) else norm(emoji.name)

    # ---------- comandos ----------
    @commands.hybrid_group(
        name="starboard",
        description="Configura o starboard do servidor",
        invoke_without_command=True,
    )
    @commands.guild_only()
    @not_banned()
    async def starboard(self, ctx: commands.Context):
        await ctx.send(
            "Use `/starboard configurar`, `/starboard ativar` ou `/starboard desativar`.",
            ephemeral=True,
        )

    @starboard.command(name="configurar", description="Configura canal e emoji do starboard")
    @app_commands.describe(
        canal="Canal onde as mensagens destacadas serão enviadas",
        emoji="Emoji padrão do Discord ou personalizado (ID ou <:nome:id>). Padrão: ⭐",
    )
    @commands.has_permissions(manage_guild=True)
    @commands.guild_only()
    @not_banned()
    async def configurar(
        self,
        ctx: commands.Context,
        canal: discord.TextChannel,
        emoji: Optional[str] = EMOJI_PADRAO,
    ):
        key = self.parse_emoji(emoji or EMOJI_PADRAO)
        if key is None:
            return await ctx.send(
                "❌ Emoji inválido. Use um emoji padrão, um emoji personalizado "
                "(`<:nome:id>`) ou o **ID** de um emoji que o bot consiga ver.",
                ephemeral=True,
            )

        perms = canal.permissions_for(ctx.guild.me)
        if not (perms.send_messages and perms.embed_links):
            return await ctx.send(
                f"❌ Preciso de **Enviar mensagens** e **Inserir links** em {canal.mention}.",
                ephemeral=True,
            )

        # $setOnInsert mantém "enabled" se já existir config
        await starboard_config.update_one(
            {"_id": ctx.guild.id},
            {
                "$set": {"channel_id": canal.id, "emoji": key},
                "$setOnInsert": {"enabled": False},
            },
            upsert=True,
        )
        await ctx.send(
            f"✅ Starboard configurado: {canal.mention} com {self.display_emoji(key)} "
            f"(mínimo de **{MIN_REACOES}** reações).\nUse `/starboard ativar` para ligar.",
            ephemeral=True,
        )

    @starboard.command(name="ativar", description="Ativa o starboard")
    @commands.has_permissions(manage_guild=True)
    @commands.guild_only()
    @not_banned()
    async def ativar(self, ctx: commands.Context):
        if not await self.get_config(ctx.guild.id):
            return await ctx.send(
                "❌ Configure primeiro com `/starboard configurar`.", ephemeral=True
            )
        await starboard_config.update_one(
            {"_id": ctx.guild.id}, {"$set": {"enabled": True}}
        )
        await ctx.send("✅ Starboard **ativado**.", ephemeral=True)

    @starboard.command(name="desativar", description="Desativa o starboard")
    @commands.has_permissions(manage_guild=True)
    @commands.guild_only()
    @not_banned()
    async def desativar(self, ctx: commands.Context):
        if not await self.get_config(ctx.guild.id):
            return await ctx.send("❌ O starboard não está configurado.", ephemeral=True)
        await starboard_config.update_one(
            {"_id": ctx.guild.id}, {"$set": {"enabled": False}}
        )
        await ctx.send("✅ Starboard **desativado**.", ephemeral=True)

    # ---------- construção do embed ----------
    def build_embed(self, message: discord.Message):
        embed = discord.Embed(
            description=message.content or None,
            color=COR_EMBED,
            timestamp=message.created_at,
        )
        embed.set_author(
            name=message.author.display_name,
            icon_url=message.author.display_avatar.url,
        )

        image_set = False
        extras = []
        for att in message.attachments:
            name = att.filename.lower()
            is_img = (att.content_type or "").startswith("image/") or name.endswith(IMAGEM_EXT)
            is_vid = (att.content_type or "").startswith("video/") or name.endswith(VIDEO_EXT)
            if is_img and not image_set:
                embed.set_image(url=att.url)
                image_set = True
            elif is_vid:
                # embeds não suportam vídeo: vai como link
                extras.append(f"🎬 [{att.filename}]({att.url})")
            else:
                extras.append(f"📎 [{att.filename}]({att.url})")

        # imagens/gifs vindos de links (ex: tenor, imgur)
        if not image_set:
            for e in message.embeds:
                if e.type in ("image", "gifv") and e.thumbnail and e.thumbnail.url:
                    embed.set_image(url=e.thumbnail.url)
                    image_set = True
                    break
                if e.image and e.image.url:
                    embed.set_image(url=e.image.url)
                    image_set = True
                    break
                if e.type == "video" and e.url:
                    extras.append(f"🎬 {e.url}")

        if extras:
            embed.add_field(name="Anexos", value="\n".join(extras)[:1024], inline=False)

        if message.reference and isinstance(message.reference.resolved, discord.Message):
            ref = message.reference.resolved
            embed.add_field(
                name="Em resposta a",
                value=f"[{ref.author.display_name}]({ref.jump_url})",
                inline=False,
            )

        embed.set_footer(text=f"ID: {message.id}")
        return embed

    @staticmethod
    def build_view(message: discord.Message):
        view = discord.ui.View()
        view.add_item(
            discord.ui.Button(
                style=discord.ButtonStyle.link,
                label="Ir para a mensagem",
                url=message.jump_url,
            )
        )
        return view

    # ---------- lógica principal ----------
    async def process(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id:
            return
        cfg = await self.get_config(payload.guild_id)
        if not cfg or not cfg.get("enabled"):
            return
        key = cfg["emoji"]
        star_channel_id = cfg["channel_id"]
        if self.reaction_key(payload.emoji) != key:
            return
        if payload.channel_id == star_channel_id:
            return

        guild = self.bot.get_guild(payload.guild_id)
        star_channel = guild.get_channel(star_channel_id) if guild else None
        channel = guild.get_channel_or_thread(payload.channel_id) if guild else None
        if not star_channel or not channel:
            return

        # não vaza conteúdo NSFW para canal comum
        if getattr(channel, "nsfw", False) and not star_channel.nsfw:
            return

        lock = self.locks.setdefault(payload.message_id, asyncio.Lock())
        async with lock:
            try:
                message = await channel.fetch_message(payload.message_id)
            except (discord.NotFound, discord.Forbidden):
                return

            count = 0
            for r in message.reactions:
                if self.reaction_key(r.emoji) == key:
                    count = r.count
                    break

            star_id = await self.get_post(payload.guild_id, message.id)
            content = f"{self.display_emoji(key)} **{count}** | {channel.mention}"

            if star_id:
                try:
                    star_msg = await star_channel.fetch_message(star_id)
                except discord.NotFound:
                    await self.delete_post(payload.guild_id, message.id)
                    star_id = None
                else:
                    if count < MIN_REACOES:
                        await star_msg.delete()
                        await self.delete_post(payload.guild_id, message.id)
                    else:
                        await star_msg.edit(content=content)
                    return

            if count >= MIN_REACOES:
                star_msg = await star_channel.send(
                    content=content,
                    embed=self.build_embed(message),
                    view=self.build_view(message),
                )
                await self.save_post(payload.guild_id, message.id, star_msg.id)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        await self.process(payload)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        await self.process(payload)


async def setup(bot: commands.Bot):
    await bot.add_cog(Starboard(bot))
