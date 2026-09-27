import discord
from discord.ext import commands, tasks
from discord import app_commands
from utils.db import youtube_config
from utils.ban_decorator import not_banned
from utils.youtube import resolver_canal, buscar_ultimo_video, aplicar_placeholders, DEFAULT_MESSAGE


# ══════════════════════════════════════════════════════════════════
# LOOP — checa os canais ativos e manda a notificação quando sai vídeo novo
# ══════════════════════════════════════════════════════════════════

class LoopYoutubeMixin:

    @tasks.loop(minutes=5)
    async def loop_youtube(self):
        try:
            cursor = youtube_config.find({"ativo": True})
            configs = await cursor.to_list(length=1000)
        except Exception:
            return

        for cfg in configs:
            # bot.get_guild só acha a guild no shard que é dono dela — em bot1
            # e bot2 rodando ao mesmo tempo isso evita notificar 2x.
            guild = self.bot.get_guild(cfg.get("guild_id"))
            if not guild:
                continue

            canal = guild.get_channel(cfg.get("canal_id"))
            if not canal:
                continue

            yt_channel_id = cfg.get("yt_channel_id")
            if not yt_channel_id:
                continue

            video = await buscar_ultimo_video(self.bot.session, yt_channel_id)
            if not video or not video.get("video_id"):
                continue

            if video["video_id"] == cfg.get("last_video_id"):
                continue

            texto = aplicar_placeholders(
                cfg.get("mensagem") or DEFAULT_MESSAGE,
                video["video_id"],
                video["title"],
            )

            try:
                await canal.send(texto)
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
# COG
# ══════════════════════════════════════════════════════════════════

class YoutubeNotify(commands.Cog, LoopYoutubeMixin):
    def __init__(self, bot):
        self.bot = bot
        self.loop_youtube.start()

    def cog_unload(self):
        self.loop_youtube.cancel()

    # =========================
    # GRUPO: /youtube
    # =========================
    @commands.hybrid_group(
        name="youtube",
        description="「 Crystal 」Notificações de vídeo novo do YouTube",
        aliases=["yt"],
        invoke_without_command=True,
    )
    @not_banned()
    async def youtube(self, ctx: commands.Context):
        cfg = await youtube_config.find_one({"guild_id": ctx.guild.id}) if ctx.guild else None

        status = "🔴 Não configurado"
        if cfg:
            status = "🟢 Ativo" if cfg.get("ativo") else "🟡 Configurado, mas desativado"

        embed = discord.Embed(
            title="▶️ Notificações do YouTube",
            description=(
                "`/youtube configurar` — Configura o canal do YouTube e a mensagem\n"
                "`/youtube ativar` — Ativa as notificações\n"
                "`/youtube desativar` — Desativa as notificações\n"
                "`/youtube excluir` — Exclui a configuração\n"
                "`/youtube placeholders` — Mostra as variáveis disponíveis\n\n"
                f"**Status atual:** {status}"
            ),
            color=discord.Color.red(),
        )
        if cfg and cfg.get("yt_channel_name"):
            embed.add_field(name="Canal do YouTube", value=cfg["yt_channel_name"], inline=True)
        if cfg and cfg.get("canal_id"):
            canal = ctx.guild.get_channel(cfg["canal_id"]) if ctx.guild else None
            embed.add_field(name="Canal de avisos", value=canal.mention if canal else "*canal apagado*", inline=True)

        await ctx.reply(embed=embed, mention_author=False)

    @youtube.command(
        name="configurar",
        description="「 Crystal 」Configura o canal do YouTube e a mensagem personalizada",
        aliases=["config", "set", "setup"],
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(
        canal="Canal do Discord onde os avisos serão enviados",
        canal_youtube="Link, @handle, nome de usuário ou ID do canal do YouTube",
        mensagem="Mensagem enviada (use /youtube placeholders pra ver as variáveis)",
    )
    async def youtube_configurar(
        self,
        ctx: commands.Context,
        canal: discord.TextChannel,
        canal_youtube: str,
        *,
        mensagem: str = DEFAULT_MESSAGE,
    ):
        await ctx.defer(ephemeral=True)

        resolvido = await resolver_canal(self.bot.session, canal_youtube)
        if not resolvido:
            embed = discord.Embed(
                title="❌ Canal do YouTube não encontrado",
                description=(
                    "Não consegui encontrar esse canal. Verifique o link, o `@handle` ou o ID "
                    "e tente novamente.\n\nExemplos válidos:\n"
                    "`@NomeDoCanal`\n"
                    "`https://www.youtube.com/@NomeDoCanal`\n"
                    "`UCxxxxxxxxxxxxxxxxxxxxxx`"
                ),
                color=discord.Color.red(),
            )
            return await ctx.reply(embed=embed, ephemeral=True)

        existente = await youtube_config.find_one({"guild_id": ctx.guild.id})

        doc = {
            "guild_id": ctx.guild.id,
            "canal_id": canal.id,
            "yt_channel_id": resolvido["channel_id"],
            "yt_channel_name": resolvido["channel_name"],
            "mensagem": mensagem,
            "ativo": bool(existente.get("ativo")) if existente else False,
            # Baseline: só notifica vídeos publicados DEPOIS desta configuração.
            "last_video_id": resolvido.get("last_video_id"),
            "configurado_por": ctx.author.id,
        }
        await youtube_config.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": doc},
            upsert=True,
        )

        embed = discord.Embed(
            title="✅ Notificações do YouTube configuradas",
            description=(
                f"**Canal do YouTube:** {resolvido['channel_name']}\n"
                f"**Canal de avisos:** {canal.mention}\n"
                f"**Mensagem:** {mensagem}\n\n"
                + ("Use `/youtube ativar` para começar a receber os avisos." if not doc["ativo"] else "✅ As notificações já estão ativas.")
            ),
            color=discord.Color.green(),
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @youtube.command(
        name="ativar",
        description="「 Crystal 」Ativa as notificações do YouTube",
        aliases=["enable", "on"],
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def youtube_ativar(self, ctx: commands.Context):
        cfg = await youtube_config.find_one({"guild_id": ctx.guild.id})
        if not cfg:
            return await ctx.reply(
                "❌ Nenhuma configuração encontrada. Use `/youtube configurar` primeiro.",
                ephemeral=True,
            )
        if cfg.get("ativo"):
            return await ctx.reply("ℹ️ As notificações já estão ativas.", ephemeral=True)

        await youtube_config.update_one({"guild_id": ctx.guild.id}, {"$set": {"ativo": True}})
        await ctx.reply("✅ Notificações do YouTube **ativadas**.", ephemeral=True)

    @youtube.command(
        name="desativar",
        description="「 Crystal 」Desativa as notificações do YouTube",
        aliases=["disable", "off"],
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def youtube_desativar(self, ctx: commands.Context):
        cfg = await youtube_config.find_one({"guild_id": ctx.guild.id})
        if not cfg:
            return await ctx.reply(
                "❌ Nenhuma configuração encontrada. Use `/youtube configurar` primeiro.",
                ephemeral=True,
            )
        if not cfg.get("ativo"):
            return await ctx.reply("ℹ️ As notificações já estão desativadas.", ephemeral=True)

        await youtube_config.update_one({"guild_id": ctx.guild.id}, {"$set": {"ativo": False}})
        await ctx.reply("✅ Notificações do YouTube **desativadas**.", ephemeral=True)

    @youtube.command(
        name="excluir",
        description="「 Crystal 」Exclui a configuração de notificações do YouTube",
        aliases=["remove", "delete", "deletar"],
    )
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
        description="「 Crystal 」Mostra a lista de placeholders disponíveis",
        aliases=["variaveis", "variavel"],
    )
    @not_banned()
    async def youtube_placeholders(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📋 Placeholders — Notificações do YouTube",
            description=(
                "Use estas variáveis na mensagem personalizada (`/youtube configurar`):\n\n"
                "`{video-title}` → Título do vídeo\n"
                "`{video-url}` → Link do vídeo\n"
                "`{video-thumb}` → Link da miniatura (thumbnail) do vídeo"
            ),
            color=discord.Color.red(),
        )
        await ctx.reply(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(YoutubeNotify(bot))
