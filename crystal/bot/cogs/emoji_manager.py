import re
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

EMOJI_REGEX = re.compile(r"<(a?):(\w+):(\d+)>")
EMOJI_EXTS = ("image/png", "image/jpeg", "image/gif", "image/webp")
STICKER_EXTS = ("image/png", "image/gif", "image/apng")
EMOJI_MAX_SIZE = 256 * 1024  # 256 KB
STICKER_MAX_SIZE = 512 * 1024  # 512 KB

STICKER_FORMATS = {
    discord.StickerFormatType.png: "PNG",
    discord.StickerFormatType.apng: "APNG",
    discord.StickerFormatType.lottie: "Lottie",
    discord.StickerFormatType.gif: "GIF",
}


def clean_name(raw: str) -> str:
    """Deixa o nome válido para emoji/figurinha (2-32 chars, letras/números/_)."""
    name = raw.rsplit(".", 1)[0] if "." in raw else raw
    name = re.sub(r"\W+", "_", name).strip("_")
    if len(name) < 2:
        name = "emoji_" + name if name else "emoji_novo"
    return name[:32]


def embed_base(title: str, color: discord.Color = discord.Color.red()) -> discord.Embed:
    return discord.Embed(title=title, color=color)


class Emojis(commands.Cog):
    """Gerenciamento de emojis e figurinhas do servidor."""

    emoji = app_commands.Group(
        name="emoji",
        description="Gerencia os emojis do servidor",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )
    figurinha = app_commands.Group(
        name="figurinha",
        description="Gerencia as figurinhas do servidor",
        guild_only=True,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ------------------------------------------------------------------ #
    # Tratamento de erros
    # ------------------------------------------------------------------ #
    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        if isinstance(error, app_commands.MissingPermissions):
            msg = "❌ Você precisa da permissão **Gerenciar Servidor** para usar isso."
        elif isinstance(error, app_commands.BotMissingPermissions):
            msg = "❌ Eu preciso da permissão **Gerenciar Expressões** para fazer isso."
        else:
            msg = f"❌ Ocorreu um erro inesperado: `{error}`"
            print(f"[Emojis] erro: {error!r}")

        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    async def _resolve_emoji(
        self, guild: discord.Guild, query: str
    ) -> tuple[Optional[discord.Emoji], Optional[discord.PartialEmoji]]:
        """Retorna (emoji do servidor, emoji parcial de outro servidor)."""
        query = query.strip()
        match = EMOJI_REGEX.fullmatch(query)
        emoji_id = None
        if match:
            emoji_id = int(match.group(3))
        elif query.isdigit():
            emoji_id = int(query)

        if emoji_id:
            emoji = guild.get_emoji(emoji_id)
            if emoji is None:
                try:
                    emoji = await guild.fetch_emoji(emoji_id)
                except discord.NotFound:
                    emoji = None
            if emoji:
                return emoji, None
            if match:
                return None, discord.PartialEmoji(
                    name=match.group(2), animated=bool(match.group(1)), id=emoji_id
                )
            return None, None

        # busca por nome
        lowered = query.strip(":").lower()
        for e in guild.emojis:
            if e.name.lower() == lowered:
                return e, None
        return None, None

    async def _resolve_sticker(
        self, guild: discord.Guild, query: str
    ) -> Optional[discord.GuildSticker]:
        query = query.strip()
        if query.isdigit():
            sticker = guild.get_sticker(int(query))
            if sticker:
                return sticker
            try:
                return await guild.fetch_sticker(int(query))
            except (discord.NotFound, discord.HTTPException):
                return None
        lowered = query.lower()
        for s in await guild.fetch_stickers():
            if s.name.lower() == lowered:
                return s
        return None

    @staticmethod
    async def _read_attachment(
        attachment: discord.Attachment, allowed: tuple, max_size: int
    ) -> bytes:
        ctype = (attachment.content_type or "").split(";")[0].lower()
        if ctype not in allowed:
            raise ValueError(
                "Formato inválido. Formatos aceitos: "
                + ", ".join(t.split("/")[1].upper() for t in allowed)
                + "."
            )
        if attachment.size > max_size:
            raise ValueError(
                f"O arquivo é muito grande ({attachment.size / 1024:.0f} KB). "
                f"O limite é {max_size // 1024} KB."
            )
        return await attachment.read()

    # ------------------------------------------------------------------ #
    # Autocomplete
    # ------------------------------------------------------------------ #
    async def emoji_autocomplete(self, interaction: discord.Interaction, current: str):
        guild = interaction.guild
        if not guild:
            return []
        current = current.lower()
        return [
            app_commands.Choice(name=f"{e.name}{' (animado)' if e.animated else ''}", value=str(e.id))
            for e in guild.emojis
            if current in e.name.lower()
        ][:25]

    async def sticker_autocomplete(self, interaction: discord.Interaction, current: str):
        guild = interaction.guild
        if not guild:
            return []
        current = current.lower()
        return [
            app_commands.Choice(name=s.name[:100], value=str(s.id))
            for s in guild.stickers
            if current in s.name.lower()
        ][:25]

    # ------------------------------------------------------------------ #
    # /emoji
    # ------------------------------------------------------------------ #
    @emoji.command(name="info", description="Mostra as informações de um emoji")
    @app_commands.describe(emoji="O emoji (cole o emoji, o ID ou escolha pelo nome)")
    @app_commands.autocomplete(emoji=emoji_autocomplete)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def emoji_info(self, interaction: discord.Interaction, emoji: str):
        await interaction.response.defer(ephemeral=True)
        found, partial = await self._resolve_emoji(interaction.guild, emoji)

        if found is None and partial is None:
            return await interaction.followup.send("❌ Não encontrei esse emoji.")

        if found:
            embed = embed_base(f"Emoji: {found.name}")
            embed.set_thumbnail(url=found.url)
            embed.add_field(name="Nome", value=f"`{found.name}`")
            embed.add_field(name="ID", value=f"`{found.id}`")
            embed.add_field(name="Menção", value=f"`{found}`")
            embed.add_field(name="Animado", value="Sim" if found.animated else "Não")
            embed.add_field(name="Disponível", value="Sim" if found.available else "Não")
            embed.add_field(name="Gerenciado (integração)", value="Sim" if found.managed else "Não")
            if found.user:
                embed.add_field(
                    name="Criado por", value=f"{found.user.mention} (`{found.user.id}`)"
                )
            embed.add_field(
                name="Criado em",
                value=f"{discord.utils.format_dt(found.created_at, 'F')}\n"
                f"({discord.utils.format_dt(found.created_at, 'R')})",
                inline=False,
            )
            if found.roles:
                embed.add_field(
                    name="Restrito aos cargos",
                    value=" ".join(r.mention for r in found.roles),
                    inline=False,
                )
            embed.add_field(name="Link", value=f"[Abrir imagem]({found.url})", inline=False)
        else:
            embed = embed_base(f"Emoji: {partial.name}", discord.Color.orange())
            embed.set_thumbnail(url=partial.url)
            embed.description = (
                "Este emoji **não é deste servidor**, então só consigo "
                "mostrar informações básicas."
            )
            embed.add_field(name="Nome", value=f"`{partial.name}`")
            embed.add_field(name="ID", value=f"`{partial.id}`")
            embed.add_field(name="Menção", value=f"`{partial}`")
            embed.add_field(name="Animado", value="Sim" if partial.animated else "Não")
            embed.add_field(
                name="Criado em",
                value=f"{discord.utils.format_dt(partial.created_at, 'F')}\n"
                f"({discord.utils.format_dt(partial.created_at, 'R')})",
                inline=False,
            )

        await interaction.followup.send(embed=embed)

    @emoji.command(name="adicionar", description="Adiciona um emoji ao servidor a partir de um anexo")
    @app_commands.describe(
        anexo="Imagem do emoji (PNG, JPG, GIF ou WEBP, até 256 KB)",
        nome="Nome do emoji (opcional, usa o nome do arquivo por padrão)",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(manage_expressions=True)
    async def emoji_adicionar(
        self,
        interaction: discord.Interaction,
        anexo: discord.Attachment,
        nome: Optional[str] = None,
    ):
        await interaction.response.defer()
        try:
            data = await self._read_attachment(anexo, EMOJI_EXTS, EMOJI_MAX_SIZE)
        except ValueError as e:
            return await interaction.followup.send(f"❌ {e}", ephemeral=True)

        name = clean_name(nome or anexo.filename)
        try:
            created = await interaction.guild.create_custom_emoji(
                name=name, image=data, reason=f"Adicionado por {interaction.user} ({interaction.user.id})"
            )
        except discord.Forbidden:
            return await interaction.followup.send(
                "❌ Não tenho permissão para criar emojis aqui.", ephemeral=True
            )
        except discord.HTTPException as e:
            return await interaction.followup.send(
                f"❌ Não consegui criar o emoji: `{e.text}`\n"
                "Verifique se o servidor não atingiu o limite de emojis.",
                ephemeral=True,
            )

        embed = embed_base("✅ Emoji adicionado", discord.Color.green())
        embed.set_thumbnail(url=created.url)
        embed.description = f"{created} `{created.name}` foi adicionado ao servidor!"
        embed.add_field(name="ID", value=f"`{created.id}`")
        embed.add_field(name="Menção", value=f"`{created}`")
        await interaction.followup.send(embed=embed)

    @emoji.command(name="remover", description="Remove um emoji personalizado do servidor")
    @app_commands.describe(emoji="O emoji que será removido")
    @app_commands.autocomplete(emoji=emoji_autocomplete)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(manage_expressions=True)
    async def emoji_remover(self, interaction: discord.Interaction, emoji: str):
        await interaction.response.defer()
        found, _ = await self._resolve_emoji(interaction.guild, emoji)
        if found is None:
            return await interaction.followup.send(
                "❌ Não encontrei esse emoji **neste servidor**.", ephemeral=True
            )
        if found.managed:
            return await interaction.followup.send(
                "❌ Esse emoji é gerenciado por uma integração e não pode ser removido.",
                ephemeral=True,
            )

        name, emoji_id, url = found.name, found.id, found.url
        try:
            await found.delete(reason=f"Removido por {interaction.user} ({interaction.user.id})")
        except discord.Forbidden:
            return await interaction.followup.send(
                "❌ Não tenho permissão para remover esse emoji.", ephemeral=True
            )
        except discord.HTTPException as e:
            return await interaction.followup.send(f"❌ Erro ao remover: `{e.text}`", ephemeral=True)

        embed = embed_base("🗑️ Emoji removido", discord.Color.red())
        embed.set_thumbnail(url=url)
        embed.description = f"O emoji `{name}` (`{emoji_id}`) foi removido do servidor."
        await interaction.followup.send(embed=embed)

    # ------------------------------------------------------------------ #
    # /figurinha
    # ------------------------------------------------------------------ #
    @figurinha.command(name="info", description="Mostra as informações de uma figurinha")
    @app_commands.describe(figurinha="A figurinha (escolha pelo nome ou cole o ID)")
    @app_commands.autocomplete(figurinha=sticker_autocomplete)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def figurinha_info(self, interaction: discord.Interaction, figurinha: str):
        await interaction.response.defer(ephemeral=True)
        sticker = await self._resolve_sticker(interaction.guild, figurinha)
        if sticker is None:
            return await interaction.followup.send("❌ Não encontrei essa figurinha neste servidor.")

        embed = embed_base(f"Figurinha: {sticker.name}")
        embed.set_thumbnail(url=sticker.url)
        embed.add_field(name="Nome", value=f"`{sticker.name}`")
        embed.add_field(name="ID", value=f"`{sticker.id}`")
        embed.add_field(name="Formato", value=STICKER_FORMATS.get(sticker.format, str(sticker.format)))
        embed.add_field(name="Emoji relacionado", value=sticker.emoji or "Nenhum")
        embed.add_field(name="Disponível", value="Sim" if sticker.available else "Não")
        if sticker.user:
            embed.add_field(
                name="Criada por", value=f"{sticker.user.mention} (`{sticker.user.id}`)"
            )
        if sticker.description:
            embed.add_field(name="Descrição", value=sticker.description, inline=False)
        embed.add_field(
            name="Criada em",
            value=f"{discord.utils.format_dt(sticker.created_at, 'F')}\n"
            f"({discord.utils.format_dt(sticker.created_at, 'R')})",
            inline=False,
        )
        embed.add_field(name="Link", value=f"[Abrir imagem]({sticker.url})", inline=False)
        await interaction.followup.send(embed=embed)

    @figurinha.command(name="adicionar", description="Adiciona uma figurinha ao servidor a partir de um anexo")
    @app_commands.describe(
        anexo="Imagem da figurinha (PNG, APNG ou GIF, até 512 KB)",
        nome="Nome da figurinha (opcional, usa o nome do arquivo por padrão)",
        descricao="Descrição da figurinha (opcional)",
        emoji="Emoji relacionado, ex: 😀 (opcional, padrão: ⭐)",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(manage_expressions=True)
    async def figurinha_adicionar(
        self,
        interaction: discord.Interaction,
        anexo: discord.Attachment,
        nome: Optional[str] = None,
        descricao: Optional[str] = None,
        emoji: Optional[str] = None,
    ):
        await interaction.response.defer()
        try:
            data = await self._read_attachment(anexo, STICKER_EXTS, STICKER_MAX_SIZE)
        except ValueError as e:
            return await interaction.followup.send(f"❌ {e}", ephemeral=True)

        # Discord exige nome de 2 a 30 caracteres para figurinhas
        name = clean_name(nome or anexo.filename)[:30]
        import io

        file = discord.File(io.BytesIO(data), filename=anexo.filename)
        try:
            sticker = await interaction.guild.create_sticker(
                name=name,
                description=(descricao or name)[:100],
                emoji=(emoji or "⭐").strip(),
                file=file,
                reason=f"Adicionada por {interaction.user} ({interaction.user.id})",
            )
        except discord.Forbidden:
            return await interaction.followup.send(
                "❌ Não tenho permissão para criar figurinhas aqui.", ephemeral=True
            )
        except discord.HTTPException as e:
            return await interaction.followup.send(
                f"❌ Não consegui criar a figurinha: `{e.text}`\n"
                "Verifique o limite de figurinhas do servidor e se o emoji informado é válido.",
                ephemeral=True,
            )

        embed = embed_base("✅ Figurinha adicionada", discord.Color.green())
        embed.set_thumbnail(url=sticker.url)
        embed.description = f"A figurinha `{sticker.name}` foi adicionada ao servidor!"
        embed.add_field(name="ID", value=f"`{sticker.id}`")
        embed.add_field(name="Emoji relacionado", value=sticker.emoji or "Nenhum")
        await interaction.followup.send(embed=embed)

    @figurinha.command(name="remover", description="Remove uma figurinha do servidor")
    @app_commands.describe(figurinha="A figurinha que será removida")
    @app_commands.autocomplete(figurinha=sticker_autocomplete)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.bot_has_permissions(manage_expressions=True)
    async def figurinha_remover(self, interaction: discord.Interaction, figurinha: str):
        await interaction.response.defer()
        sticker = await self._resolve_sticker(interaction.guild, figurinha)
        if sticker is None:
            return await interaction.followup.send(
                "❌ Não encontrei essa figurinha neste servidor.", ephemeral=True
            )

        name, sticker_id, url = sticker.name, sticker.id, sticker.url
        try:
            await sticker.delete(reason=f"Removida por {interaction.user} ({interaction.user.id})")
        except discord.Forbidden:
            return await interaction.followup.send(
                "❌ Não tenho permissão para remover essa figurinha.", ephemeral=True
            )
        except discord.HTTPException as e:
            return await interaction.followup.send(f"❌ Erro ao remover: `{e.text}`", ephemeral=True)

        embed = embed_base("🗑️ Figurinha removida", discord.Color.red())
        embed.set_thumbnail(url=url)
        embed.description = f"A figurinha `{name}` (`{sticker_id}`) foi removida do servidor."
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Emojis(bot))
