import re

import discord
from discord.ext import commands, tasks

from utils.db import youtube_config
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.youtube import (
    resolver_canal_ex, buscar_ultimo_video, montar_mensagem,
    DEFAULT_MESSAGE, DEFAULT_EMBED, MODOS,
)

MODO_LABEL = {"text": "💬 Texto", "embed": "🎨 Embed", "both": "📋 Texto + Embed"}
COR_YT = 0xFF0000
VIDEO_EXEMPLO = {"video_id": "dQw4w9WgXcQ", "title": "Título de exemplo do vídeo"}


# ══════════════════════════════════════════════════════════════════
# LOOP — checa os canais ativos e manda a notificação quando sai vídeo novo
# ══════════════════════════════════════════════════════════════════

class LoopYoutubeMixin:

    @tasks.loop(minutes=5)
    async def loop_youtube(self):
        try:
            configs = await youtube_config.find({"ativo": True}).to_list(length=1000)
        except Exception:
            return

        for cfg in configs:
            # bot.get_guild só acha a guild no shard que é dono dela — com bot1
            # e bot2 rodando juntos isso evita notificar 2x.
            guild = self.bot.get_guild(cfg.get("guild_id"))
            if not guild:
                continue

            canal = guild.get_channel(cfg.get("canal_id") or 0)
            yt_channel_id = cfg.get("yt_channel_id")
            if not canal or not yt_channel_id:
                continue

            video = await buscar_ultimo_video(self.bot.session, yt_channel_id)
            if not video or video["video_id"] == cfg.get("last_video_id"):
                continue

            try:
                content, embed = montar_mensagem(cfg, video["video_id"], video["title"])
                await canal.send(content=content, embed=embed)
            except Exception:
                pass

            await youtube_config.update_one(
                {"_id": cfg["_id"]},
                {"$set": {"last_video_id": video["video_id"]}},
            )

    @loop_youtube.before_loop
    async def before_loop_youtube(self):
        await self.bot.wait_until_ready()


# ══════════════════════════════════════════════════════════════════
# PAINEL INTERATIVO
# ══════════════════════════════════════════════════════════════════

async def _carregar(guild_id: int) -> dict:
    return await youtube_config.find_one({"guild_id": guild_id}) or {}


async def _salvar(guild_id: int, user_id: int, **campos):
    campos["configurado_por"] = user_id
    padroes = {"ativo": False, "modo": "text"}
    ao_inserir = {k: v for k, v in padroes.items() if k not in campos}
    await youtube_config.update_one(
        {"guild_id": guild_id},
        {"$set": campos, "$setOnInsert": ao_inserir},
        upsert=True,
    )


def _resumo_embed(e: dict) -> str:
    e = e or DEFAULT_EMBED
    partes = []
    if e.get("title"):
        partes.append(f"**Título:** {e['title'][:80]}")
    if e.get("description"):
        partes.append(f"**Descrição:** {e['description'][:120]}")
    partes.append(f"**Cor:** `{e.get('color') or '#FF0000'}`")
    if e.get("footer"):
        partes.append(f"**Rodapé:** {e['footer'][:60]}")
    if e.get("image"):
        partes.append(f"**Imagem:** `{e['image'][:60]}`")
    if e.get("thumbnail") == "video_thumb":
        partes.append("**Miniatura pequena:** ligada")
    if e.get("fields"):
        partes.append(f"**Fields:** {len(e['fields'])}")
    return "\n".join(partes)


def _embed_painel(cfg: dict, guild: discord.Guild) -> discord.Embed:
    configurado = bool(cfg.get("yt_channel_id"))
    if not cfg:
        status = "🔴 Não configurado"
    elif cfg.get("ativo"):
        status = "🟢 Ativo"
    else:
        status = "🟡 Desativado"

    modo = cfg.get("modo") if cfg.get("modo") in MODOS else "text"

    embed = discord.Embed(
        title="▶️ Notificações do YouTube",
        description=(
            "Configure abaixo. Tudo é salvo automaticamente a cada alteração.\n"
            "Use `/youtube placeholders` para ver as variáveis."
        ),
        color=COR_YT,
    )
    embed.add_field(name="Status", value=status, inline=True)

    canal = guild.get_channel(cfg.get("canal_id") or 0)
    embed.add_field(
        name="Canal de avisos",
        value=canal.mention if canal else "*não definido*",
        inline=True,
    )
    if configurado:
        embed.add_field(
            name="Canal do YouTube",
            value=f"[{cfg.get('yt_channel_name') or cfg['yt_channel_id']}]"
                  f"(https://www.youtube.com/channel/{cfg['yt_channel_id']})",
            inline=True,
        )
    else:
        embed.add_field(name="Canal do YouTube", value="*não definido*", inline=True)

    embed.add_field(name="Formato", value=MODO_LABEL[modo], inline=False)

    if modo in ("text", "both"):
        msg = (cfg.get("mensagem") or DEFAULT_MESSAGE)
        embed.add_field(name="Mensagem", value=f"```{msg[:500]}```", inline=False)
    if modo in ("embed", "both"):
        embed.add_field(name="Embed", value=_resumo_embed(cfg.get("embed")), inline=False)

    embed.set_footer(text="Só vídeos postados depois de definir o canal são notificados.")
    return embed


class CanalYoutubeModal(discord.ui.Modal, title="Canal do YouTube"):
    entrada = discord.ui.TextInput(
        label="Link, @handle ou ID do canal",
        placeholder="@NomeDoCanal  |  https://youtube.com/@NomeDoCanal  |  UC...",
        max_length=200,
    )

    def __init__(self, painel: "YoutubePanel"):
        super().__init__()
        self.painel = painel

    async def on_submit(self, interaction: discord.Interaction):
        # Resolver o canal faz requisições externas (pode passar de 3s).
        await interaction.response.defer()

        resolvido, motivo = await resolver_canal_ex(interaction.client.session, str(self.entrada))
        if not resolvido:
            return await interaction.followup.send(
                "❌ Não consegui usar esse canal.\n"
                f"**Motivo:** {motivo}\n"
                "Confira o link, o `@handle` ou o ID e tente de novo.",
                ephemeral=True,
            )

        await _salvar(
            interaction.guild_id, interaction.user.id,
            yt_channel_id=resolvido["channel_id"],
            yt_channel_name=resolvido["channel_name"],
            yt_channel_raw=str(self.entrada).strip(),
            # Baseline: só notifica vídeos publicados DEPOIS de agora.
            last_video_id=resolvido.get("last_video_id"),
        )
        await self.painel.renderizar(interaction)


class MensagemModal(discord.ui.Modal, title="Mensagem personalizada"):
    texto = discord.ui.TextInput(
        label="Mensagem",
        placeholder="Variáveis: {video-title} {video-url} {video-thumb}",
        style=discord.TextStyle.paragraph,
        max_length=2000,
    )

    def __init__(self, painel: "YoutubePanel", atual: str):
        super().__init__()
        self.painel = painel
        self.texto.default = atual[:2000]

    async def on_submit(self, interaction: discord.Interaction):
        await _salvar(interaction.guild_id, interaction.user.id, mensagem=str(self.texto).strip() or DEFAULT_MESSAGE)
        await self.painel.renderizar(interaction)


class EmbedModal(discord.ui.Modal, title="Embed da notificação"):
    titulo = discord.ui.TextInput(label="Título", required=False, max_length=256)
    descricao = discord.ui.TextInput(label="Descrição", required=False, style=discord.TextStyle.paragraph, max_length=4000)
    cor = discord.ui.TextInput(label="Cor (hex, ex: #FF0000)", required=False, max_length=7)
    rodape = discord.ui.TextInput(label="Rodapé", required=False, max_length=2048)
    imagem = discord.ui.TextInput(
        label="Imagem (URL ou {video-thumb})", required=False, max_length=300,
    )

    def __init__(self, painel: "YoutubePanel", atual: dict):
        super().__init__()
        self.painel = painel
        self.atual = dict(atual or DEFAULT_EMBED)
        self.titulo.default = self.atual.get("title") or None
        self.descricao.default = self.atual.get("description") or None
        self.cor.default = self.atual.get("color") or "#FF0000"
        self.rodape.default = self.atual.get("footer") or None
        self.imagem.default = self.atual.get("image") or None

    async def on_submit(self, interaction: discord.Interaction):
        cor = str(self.cor).strip() or "#FF0000"
        if not re.fullmatch(r"#?[0-9a-fA-F]{6}", cor):
            return await interaction.response.send_message(
                "❌ Cor inválida. Use o formato hexadecimal, ex: `#FF0000`.", ephemeral=True,
            )
        if not cor.startswith("#"):
            cor = "#" + cor

        novo = {
            **self.atual,
            "title": str(self.titulo).strip(),
            "description": str(self.descricao).strip(),
            "color": cor,
            "footer": str(self.rodape).strip(),
            "image": str(self.imagem).strip(),
        }
        await _salvar(interaction.guild_id, interaction.user.id, embed=novo)
        await self.painel.renderizar(interaction)


class YoutubePanel(CrystalView):

    def __init__(self, author_id: int, guild: discord.Guild, cfg: dict):
        super().__init__(timeout=600)
        self.author_id = author_id
        self.guild = guild
        self.cfg = cfg
        self._confirmar_exclusao = False
        self.sincronizar()

    # ── infraestrutura ────────────────────────────────────────────
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "❌ Esse painel pertence a outra pessoa. Use `/youtube configurar` para abrir o seu.",
                ephemeral=True,
            )
            return False
        return True

    def sincronizar(self):
        modo = self.cfg.get("modo") if self.cfg.get("modo") in MODOS else "text"

        for op in self.modo_select.options:
            op.default = (op.value == modo)

        self.btn_mensagem.disabled = (modo == "embed")
        self.btn_embed.disabled = (modo == "text")
        self.btn_thumb.disabled = (modo == "text")

        thumb_on = (self.cfg.get("embed") or {}).get("thumbnail") == "video_thumb"
        self.btn_thumb.label = "Miniatura pequena: " + ("ligada" if thumb_on else "desligada")
        self.btn_thumb.style = discord.ButtonStyle.success if thumb_on else discord.ButtonStyle.secondary

        ativo = bool(self.cfg.get("ativo"))
        self.btn_toggle.label = "Desativar" if ativo else "Ativar"
        self.btn_toggle.emoji = "⏸️" if ativo else "✅"
        self.btn_toggle.style = discord.ButtonStyle.secondary if ativo else discord.ButtonStyle.success

        self.btn_excluir.label = "Confirmar exclusão" if self._confirmar_exclusao else "Excluir"
        self.btn_excluir.style = discord.ButtonStyle.danger

    async def renderizar(self, interaction: discord.Interaction, *, resetar_confirmacao: bool = True):
        if resetar_confirmacao:
            self._confirmar_exclusao = False
        self.cfg = await _carregar(interaction.guild_id)
        self.sincronizar()
        embed = _embed_painel(self.cfg, self.guild)

        if interaction.response.is_done():
            await interaction.edit_original_response(embed=embed, view=self)
        else:
            await interaction.response.edit_message(embed=embed, view=self)

    # ── linha 0: canal do Discord ─────────────────────────────────
    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.text, discord.ChannelType.news],
        placeholder="📢 Canal de avisos (Discord)",
        row=0,
    )
    async def canal_select(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        canal = self.guild.get_channel(select.values[0].id)
        if canal is None:
            return await interaction.response.send_message("❌ Canal não encontrado.", ephemeral=True)

        perms = canal.permissions_for(self.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return await interaction.response.send_message(
                f"❌ Eu preciso das permissões **Ver canal**, **Enviar mensagens** e "
                f"**Inserir links** em {canal.mention}.",
                ephemeral=True,
            )

        await _salvar(interaction.guild_id, interaction.user.id, canal_id=canal.id)
        await self.renderizar(interaction)

    # ── linha 1: formato ──────────────────────────────────────────
    @discord.ui.select(
        placeholder="🧩 Formato da notificação",
        options=[
            discord.SelectOption(label="Texto", value="text", emoji="💬", description="Somente mensagem de texto"),
            discord.SelectOption(label="Embed", value="embed", emoji="🎨", description="Somente embed"),
            discord.SelectOption(label="Texto + Embed", value="both", emoji="📋", description="Mensagem e embed juntos"),
        ],
        row=1,
    )
    async def modo_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        await _salvar(interaction.guild_id, interaction.user.id, modo=select.values[0])
        await self.renderizar(interaction)

    # ── linha 2: edição ───────────────────────────────────────────
    @discord.ui.button(label="Canal do YouTube", emoji="📺", style=discord.ButtonStyle.primary, row=2)
    async def btn_canal_yt(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CanalYoutubeModal(self))

    @discord.ui.button(label="Mensagem", emoji="✏️", style=discord.ButtonStyle.secondary, row=2)
    async def btn_mensagem(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            MensagemModal(self, self.cfg.get("mensagem") or DEFAULT_MESSAGE)
        )

    @discord.ui.button(label="Embed", emoji="🎨", style=discord.ButtonStyle.secondary, row=2)
    async def btn_embed(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedModal(self, self.cfg.get("embed")))

    @discord.ui.button(label="Miniatura pequena", emoji="🖼️", style=discord.ButtonStyle.secondary, row=2)
    async def btn_thumb(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed_cfg = dict(self.cfg.get("embed") or DEFAULT_EMBED)
        embed_cfg["thumbnail"] = "" if embed_cfg.get("thumbnail") == "video_thumb" else "video_thumb"
        await _salvar(interaction.guild_id, interaction.user.id, embed=embed_cfg)
        await self.renderizar(interaction)

    # ── linha 3: ações ────────────────────────────────────────────
    @discord.ui.button(label="Prévia", emoji="👁️", style=discord.ButtonStyle.secondary, row=3)
    async def btn_previa(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True, thinking=True)

        video = VIDEO_EXEMPLO
        if self.cfg.get("yt_channel_id"):
            real = await buscar_ultimo_video(interaction.client.session, self.cfg["yt_channel_id"])
            if real:
                video = real

        content, embed = montar_mensagem(self.cfg, video["video_id"], video["title"])
        await interaction.followup.send(content=content, embed=embed, ephemeral=True)

    @discord.ui.button(label="Ativar", emoji="✅", style=discord.ButtonStyle.success, row=3)
    async def btn_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await _carregar(interaction.guild_id)
        novo = not cfg.get("ativo")

        if novo:
            faltando = []
            if not cfg.get("canal_id"):
                faltando.append("o **canal de avisos**")
            if not cfg.get("yt_channel_id"):
                faltando.append("o **canal do YouTube**")
            if faltando:
                return await interaction.response.send_message(
                    "❌ Antes de ativar, defina " + " e ".join(faltando) + ".", ephemeral=True,
                )

        await _salvar(interaction.guild_id, interaction.user.id, ativo=novo)
        await self.renderizar(interaction)

    @discord.ui.button(label="Excluir", emoji="🗑️", style=discord.ButtonStyle.danger, row=3)
    async def btn_excluir(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._confirmar_exclusao:
            self._confirmar_exclusao = True
            return await self.renderizar(interaction, resetar_confirmacao=False)

        await youtube_config.delete_one({"guild_id": interaction.guild_id})
        self.stop()
        await interaction.response.edit_message(
            content="🗑️ Configuração de notificações do YouTube **excluída**.",
            embed=None, view=None,
        )


# ══════════════════════════════════════════════════════════════════
# COG
# ══════════════════════════════════════════════════════════════════

class YoutubeNotify(commands.Cog, LoopYoutubeMixin):
    def __init__(self, bot):
        self.bot = bot
        self.loop_youtube.start()

    def cog_unload(self):
        self.loop_youtube.cancel()

    @commands.hybrid_group(
        name="youtube",
        description="「 Youtube 」Notificações de vídeo novo do YouTube",
        aliases=["yt"],
        invoke_without_command=True,
    )
    @commands.guild_only()
    @not_banned()
    async def youtube(self, ctx: commands.Context):
        cfg = await _carregar(ctx.guild.id)
        embed = discord.Embed(
            title="▶️ Notificações do YouTube",
            description=(
                "`/youtube configurar` — Abre o painel de configuração\n"
                "`/youtube ativar` — Ativa as notificações\n"
                "`/youtube desativar` — Desativa as notificações\n"
                "`/youtube excluir` — Exclui a configuração\n"
                "`/youtube placeholders` — Mostra as variáveis disponíveis"
            ),
            color=COR_YT,
        )
        status = "🔴 Não configurado" if not cfg else ("🟢 Ativo" if cfg.get("ativo") else "🟡 Desativado")
        embed.add_field(name="Status", value=status)
        await ctx.reply(embed=embed, mention_author=False)

    @youtube.command(
        name="configurar",
        description="「 Youtube 」Abre o painel: canal do YouTube, canal de avisos e mensagem/embed",
        aliases=["config", "setup", "painel"],
    )
    @commands.guild_only()
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def youtube_configurar(self, ctx: commands.Context):
        cfg = await _carregar(ctx.guild.id)
        view = YoutubePanel(ctx.author.id, ctx.guild, cfg)
        msg = await ctx.reply(embed=_embed_painel(cfg, ctx.guild), view=view, ephemeral=True)
        view.message = msg

    @youtube.command(
        name="ativar",
        description="「 Youtube 」Ativa as notificações do YouTube",
        aliases=["enable", "on"],
    )
    @commands.guild_only()
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def youtube_ativar(self, ctx: commands.Context):
        cfg = await _carregar(ctx.guild.id)
        if not cfg:
            return await ctx.reply("❌ Nada configurado ainda. Use `/youtube configurar` primeiro.", ephemeral=True)

        faltando = []
        if not cfg.get("canal_id"):
            faltando.append("o **canal de avisos**")
        if not cfg.get("yt_channel_id"):
            faltando.append("o **canal do YouTube**")
        if faltando:
            return await ctx.reply(
                "❌ Antes de ativar, defina " + " e ".join(faltando) + " em `/youtube configurar`.",
                ephemeral=True,
            )
        if cfg.get("ativo"):
            return await ctx.reply("ℹ️ As notificações já estão ativas.", ephemeral=True)

        await youtube_config.update_one({"guild_id": ctx.guild.id}, {"$set": {"ativo": True}})
        await ctx.reply("✅ Notificações do YouTube **ativadas**.", ephemeral=True)

    @youtube.command(
        name="desativar",
        description="「 Youtube 」Desativa as notificações do YouTube",
        aliases=["disable", "off"],
    )
    @commands.guild_only()
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def youtube_desativar(self, ctx: commands.Context):
        cfg = await _carregar(ctx.guild.id)
        if not cfg:
            return await ctx.reply("❌ Nada configurado ainda. Use `/youtube configurar` primeiro.", ephemeral=True)
        if not cfg.get("ativo"):
            return await ctx.reply("ℹ️ As notificações já estão desativadas.", ephemeral=True)

        await youtube_config.update_one({"guild_id": ctx.guild.id}, {"$set": {"ativo": False}})
        await ctx.reply("✅ Notificações do YouTube **desativadas**.", ephemeral=True)

    @youtube.command(
        name="excluir",
        description="「 Youtube 」Exclui a configuração de notificações do YouTube",
        aliases=["remove", "delete", "deletar"],
    )
    @commands.guild_only()
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def youtube_excluir(self, ctx: commands.Context):
        resultado = await youtube_config.delete_one({"guild_id": ctx.guild.id})
        if resultado.deleted_count:
            await ctx.reply("✅ Configuração de notificações do YouTube **excluída**.", ephemeral=True)
        else:
            await ctx.reply("❌ Nenhuma configuração encontrada.", ephemeral=True)

    @youtube.command(
        name="placeholders",
        description="「 Youtube 」Mostra a lista de placeholders disponíveis",
        aliases=["variaveis", "variavel"],
    )
    @not_banned()
    async def youtube_placeholders(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📋 Placeholders — Notificações do YouTube",
            description=(
                "Use nas mensagens e nos campos do embed (título, descrição, rodapé, imagem, fields):\n\n"
                "`{video-title}` → Título do vídeo\n"
                "`{video-url}` → Link do vídeo\n"
                "`{video-thumb}` → Link da miniatura (thumbnail) do vídeo"
            ),
            color=COR_YT,
        )
        await ctx.reply(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(YoutubeNotify(bot))
