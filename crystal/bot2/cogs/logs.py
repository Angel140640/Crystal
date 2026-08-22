import datetime
import time
import discord
from discord.ext import commands
from aiohttp import web
from utils.db import logs as logs_col, known_users

class LogsCog(commands.Cog):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.PORTA_HTTP = 8050
        self.site = None

        # =========================================================================
        # CONFIGURAÇÃO DE CANAIS DE LOG DOS SERVIDORES E DASHBOARD
        # =========================================================================
        self.CHANNEL_GUILD_JOIN = 1533976490272624812  # Log quando o bot entra
        self.CHANNEL_GUILD_REMOVE = (
            1533976624004075574  # Log quando o bot sai/é removido
        )
        self.CHANNEL_DASHBOARD = (
            1533563330483191898  # Log de eventos/alterações na Dashboard
        )

        # =========================================================================
        # MAPEAMENTO DE CANAIS POR CATEGORIA DE COMANDOS
        # (Substitua os IDs pelos canais de log correspondentes no seu servidor)
        # =========================================================================
        self.COMMAND_CATEGORY_CHANNELS = {
            # --- Imagem 1 ---
            "Moderação": 1533976742140706856,
            "Administração": 1533976791851466922,
            "Utilidade": 1534215929431458032,
            "Diversão": 1534216089196826624,
            "Economia": 1534217405189066922,
            # --- Imagem 2 ---
            "Música": 1534217563989475519,
            "Premium": 1534217620046479462,
            "Configuração": 1534217729840517190,
            "Tickets": 1534217801693265952,
            # --- Imagem 3 ---
            "Registro": 1534217864041730119,
            "Níveis": 1534217938612260925,
            "IA Moderação": 1534218022535954452,
            "Parcerias": 1534218081604206613,
            # --- Categoria Padrão (Fallback) ---
            "Geral": 1534218118304632965,
        }

# =========================================================================
    # INICIALIZAÇÃO DO SERVIDOR HTTP DENTRO DA COG
    # =========================================================================
    async def cog_load(self):
        """Ativa o escutador HTTP da Cog quando ela é carregada."""
        app = web.Application()
        # Rota HTTP interna para receber logs da Dashboard
        app.router.add_post(
            "/dashboard-log", self.handle_dashboard_log_request
        )

        runner = web.AppRunner(app)
        await runner.setup()
        self.site = web.TCPSite(runner, "0.0.0.0", self.PORTA_HTTP)
        await self.site.start()
        print(
            f"[LogsCog] Servidor de logs da Dashboard ativo na porta {self.PORTA_HTTP}"
        )

    async def cog_unload(self):
        """Desliga o servidor HTTP quando a Cog for descarregada/recarregada."""
        if self.site:
            await self.site.stop()

    # =========================================================================
    # HANDLER DA REQUISIÇÃO DA DASHBOARD
    # =========================================================================
    async def handle_dashboard_log_request(self, request: web.Request):
        """Recebe o JSON enviado pela Dashboard/API e dispara a mensagem no canal."""
        try:
            data = await request.json()

            action = data.get("action", "Alteração na Dashboard")
            user_name = data.get("user_name", "Usuário Desconhecido")
            user_id = data.get("user_id", 0)
            details = data.get("details", "Sem detalhes")
            guild_id = data.get("guild_id")

            # Chama o método interno de log no Discord
            await self.send_dashboard_log_embed(
                action, user_name, user_id, details, guild_id
            )
            await self._write_log(
                "dashboard",
                action=action,
                user_id=user_id,
                user_name=user_name,
                details=details,
                guild_id=guild_id,
            )
            return web.json_response({"ok": True, "status": "Log registrado"})
        except Exception as e:
            return web.json_response(
                {"ok": False, "error": str(e)}, status=400
            )

    async def send_dashboard_log_embed(
        self,
        action: str,
        user_name: str,
        user_id: int,
        details: str,
        guild_id: int = None,
    ):
        """Constrói e envia o Embed de logs no canal correto do servidor."""
        channel = self.bot.get_channel(self.CHANNEL_DASHBOARD)
        if not channel:
            return

        embed = discord.Embed(
            title="🌐 Alteração via Dashboard",
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.add_field(
            name="🛠️ Seção / Ação", value=f"`{action}`", inline=False
        )
        embed.add_field(
            name="👤 Usuário",
            value=f"**{user_name}** (`{user_id}`)",
            inline=True,
        )

        if guild_id:
            guild = self.bot.get_guild(guild_id)
            guild_str = (
                f"{guild.name} (`{guild.id}`)" if guild else f"ID: `{guild_id}`"
            )
            embed.add_field(name="🏰 Servidor", value=guild_str, inline=True)

        embed.add_field(
            name="📋 Detalhes da Alteração",
            value=f"```json\n{details}\n```",
            inline=False,
        )
        embed.set_footer(text="Crystal API Audit Logger")

        await channel.send(embed=embed)

    # =========================================================================
    # FUNÇÕES AUXILIARES / HELPERS
    # =========================================================================
    def get_server_stats(self, guild: discord.Guild):
        bots = sum(1 for member in guild.members if member.bot)
        humans = guild.member_count - bots
        return humans, bots

    def get_shard_id(self, guild: discord.Guild) -> int:
        if hasattr(self.bot, "shard_count") and self.bot.shard_count:
            return (guild.id >> 22) % self.bot.shard_count
        return guild.shard_id or 0

    # =========================================================================
    # PERSISTÊNCIA NO MONGO (usada pelo painel admin.crystalbot.xyz)
    # =========================================================================
    async def _cache_known_user(self, user) -> bool:
        """Atualiza o cache de usuários conhecidos (id + username) e informa
        se esse usuário está sendo visto pela primeira vez (usado pra contar
        'usuários novos' no painel admin)."""
        if not user:
            return False
        try:
            result = await known_users.update_one(
                {"user_id": user.id},
                {
                    "$set": {
                        "username": str(user.name),
                        "discriminator": getattr(user, "discriminator", "0"),
                        "avatar": str(user.display_avatar.url) if getattr(user, "display_avatar", None) else None,
                        "last_seen": time.time(),
                    },
                    "$setOnInsert": {"first_seen": time.time()},
                },
                upsert=True,
            )
            return result.upserted_id is not None
        except Exception as e:
            print(f"[LogsCog] Erro ao cachear usuário conhecido: {e}")
            return False

    async def _write_log(self, tipo: str, **campos):
        """Grava um evento na collection `logs`, consumida pelo painel admin
        (página de Logs, com filtro por servidor/usuário, e pela Visão Geral
        pra contar totais/eventos do dia)."""
        try:
            doc = {"tipo": tipo, "timestamp": time.time(), **campos}
            await logs_col.insert_one(doc)
        except Exception as e:
            print(f"[LogsCog] Erro ao gravar log no Mongo: {e}")

    # =========================================================================
    # EVENTO 1: ENTRADA EM SERVIDORES
    # =========================================================================
    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        humans, bots = self.get_server_stats(guild)

        await self._write_log(
            "guild_join",
            guild_id=guild.id,
            guild_name=guild.name,
            member_count=guild.member_count,
            owner_id=guild.owner_id,
        )

        channel = self.bot.get_channel(self.CHANNEL_GUILD_JOIN)
        if not channel:
            return

        shard_id = self.get_shard_id(guild)
        created_at = guild.created_at.strftime("%d/%m/%Y às %H:%M:%S")
        owner = (
            guild.owner.mention
            if guild.owner
            else f"ID do Dono: `{guild.owner_id}`"
        )
        icon_url = (
            guild.icon.url if guild.icon else self.bot.user.display_avatar.url
        )

        embed = discord.Embed(
            title="📥 Bot Adicionado a um Novo Servidor!",
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.set_thumbnail(url=icon_url)
        embed.add_field(
            name="🏰 Nome do Servidor", value=guild.name, inline=True
        )
        embed.add_field(name="🆔 ID do Servidor", value=guild.id, inline=True)
        embed.add_field(name="👑 Dono do Servidor", value=owner, inline=False)
        embed.add_field(
            name="📅 Data de Criação", value=created_at, inline=True
        )
        embed.add_field(
            name="👥 Membros",
            value=f"👤 Humanos: **{humans}**\n🤖 Bots: **{bots}**\n📊 Total: **{guild.member_count}**",
            inline=True,
        )
        embed.add_field(
            name="🔌 Shard", value=f"Shard #{shard_id}", inline=True
        )
        embed.set_footer(
            text=f"Total de Servidores Atuais: {len(self.bot.guilds)}"
        )

        await channel.send(embed=embed)

    # =========================================================================
    # EVENTO 2: REMOÇÃO DE SERVIDORES
    # =========================================================================
    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        humans, bots = self.get_server_stats(guild)

        await self._write_log(
            "guild_remove",
            guild_id=guild.id,
            guild_name=guild.name,
            member_count=guild.member_count,
            owner_id=guild.owner_id,
        )

        channel = self.bot.get_channel(self.CHANNEL_GUILD_REMOVE)
        if not channel:
            return

        shard_id = self.get_shard_id(guild)
        created_at = (
            guild.created_at.strftime("%d/%m/%Y às %H:%M:%S")
            if guild.created_at
            else "N/A"
        )
        owner = (
            guild.owner.mention
            if guild.owner
            else f"ID do Dono: `{guild.owner_id}`"
        )
        icon_url = (
            guild.icon.url if guild.icon else self.bot.user.display_avatar.url
        )

        embed = discord.Embed(
            title="📤 Bot Removido de um Servidor",
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.set_thumbnail(url=icon_url)
        embed.add_field(
            name="🏰 Nome do Servidor", value=guild.name, inline=True
        )
        embed.add_field(name="🆔 ID do Servidor", value=guild.id, inline=True)
        embed.add_field(name="👑 Dono do Servidor", value=owner, inline=False)
        embed.add_field(
            name="📅 Data de Criação", value=created_at, inline=True
        )
        embed.add_field(
            name="👥 Membros",
            value=f"👤 Humanos: **{humans}**\n🤖 Bots: **{bots}**\n📊 Total: **{guild.member_count}**",
            inline=True,
        )
        embed.add_field(
            name="🔌 Shard", value=f"Shard #{shard_id}", inline=True
        )
        embed.set_footer(
            text=f"Total de Servidores Atuais: {len(self.bot.guilds)}"
        )

        await channel.send(embed=embed)

    # =========================================================================
    # EVENTO 3: EXECUÇÃO DE COMANDOS (Dividido por Categoria)
    # =========================================================================
    async def log_command_execution(
        self, ctx_or_interaction, error: Exception = None
    ):
        """Registra a execução de comandos divididos nos seus respectivos canais de categoria."""

        if isinstance(ctx_or_interaction, commands.Context):
            author = ctx_or_interaction.author
            guild = ctx_or_interaction.guild
            channel_obj = ctx_or_interaction.channel
            command_name = (
                ctx_or_interaction.command.qualified_name
                if ctx_or_interaction.command
                else "Desconhecido"
            )
            cog_name = (
                ctx_or_interaction.command.cog_name
                if ctx_or_interaction.command and ctx_or_interaction.command.cog
                else "Geral"
            )

            cmd_type = (
                "Slash Command"
                if ctx_or_interaction.interaction
                else "Comando de Prefixo"
            )

            args = (
                ctx_or_interaction.kwargs
                if ctx_or_interaction.kwargs
                else ctx_or_interaction.args[2:]
            )
            args_str = (
                ", ".join(f"{k}: {v}" for k, v in args.items())
                if isinstance(args, dict)
                else str(args)
            )

        else:  # Interaction (Comando Slash puro)
            author = ctx_or_interaction.user
            guild = ctx_or_interaction.guild
            channel_obj = ctx_or_interaction.channel
            command_name = ctx_or_interaction.command.name
            cog_name = (
                ctx_or_interaction.command.binding.__class__.__name__
                if ctx_or_interaction.command.binding
                else "Geral"
            )
            cmd_type = "Slash Command"

            options = getattr(ctx_or_interaction.namespace, "__dict__", {})
            args_str = (
                ", ".join(f"{k}: {v}" for k, v in options.items())
                if options
                else "Nenhum"
            )

        guild_info = (
            f"{guild.name} (`{guild.id}`)"
            if guild
            else "Mensagem Direta (DM)"
        )
        channel_info = (
            f"{channel_obj.name} (`{channel_obj.id}`)"
            if channel_obj
            else "DM"
        )
        shard_id = self.get_shard_id(guild) if guild else "N/A"

        # Persistência no Mongo (painel admin.crystalbot.xyz) — independe de o
        # canal de log do Discord existir, por isso roda antes do early-return.
        is_new_user = await self._cache_known_user(author)
        await self._write_log(
            "command",
            user_id=author.id,
            username=str(author.name),
            guild_id=guild.id if guild else None,
            guild_name=guild.name if guild else None,
            command=command_name,
            cmd_type=cmd_type,
            status="erro" if error else "sucesso",
            error=str(error) if error else None,
        )
        if is_new_user:
            await self._write_log("user_new", user_id=author.id, username=str(author.name))

        log_channel_id = self.COMMAND_CATEGORY_CHANNELS.get(
            cog_name, self.COMMAND_CATEGORY_CHANNELS.get("Geral")
        )
        target_channel = self.bot.get_channel(log_channel_id)

        if not target_channel:
            return

        if error:
            status = f"❌ Erro: `{error}`"
            color = discord.Color.red()
        else:
            status = "✅ Sucesso"
            color = discord.Color.blue()

        embed = discord.Embed(
            title="⚙️ Comando Executado",
            color=color,
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.add_field(
            name="👤 Usuário",
            value=f"{author.mention} (`{author.id}`)",
            inline=False,
        )
        embed.add_field(
            name="💻 Comando", value=f"`/{command_name}`", inline=True
        )
        embed.add_field(name="🏷️ Tipo", value=cmd_type, inline=True)
        embed.add_field(
            name="📂 Categoria", value=f"`{cog_name}`", inline=True
        )
        embed.add_field(
            name="📝 Argumentos",
            value=f"```py\n{args_str if args_str else 'Nenhum'}\n```",
            inline=False,
        )
        embed.add_field(name="🏰 Servidor", value=guild_info, inline=False)
        embed.add_field(name="💬 Canal", value=channel_info, inline=True)
        embed.add_field(
            name="🔌 Shard", value=f"Shard #{shard_id}", inline=True
        )
        embed.add_field(name="📌 Resultado", value=status, inline=False)

        await target_channel.send(embed=embed)

    @commands.Cog.listener()
    async def on_command_completion(self, ctx: commands.Context):
        await self.log_command_execution(ctx)

    @commands.Cog.listener()
    async def on_command_error(
        self, ctx: commands.Context, error: commands.CommandError
    ):
        await self.log_command_execution(ctx, error=error)


async def setup(bot: commands.Bot):
    await bot.add_cog(LogsCog(bot))
