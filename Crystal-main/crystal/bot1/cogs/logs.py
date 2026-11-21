import datetime
import hmac
import os
import time
import discord
from discord.ext import commands
from aiohttp import web
from utils.db import logs as logs_col, known_users

INTERNAL_API_KEY = (os.getenv("INTERNAL_API_KEY") or "").strip()


def _cut(valor, limite: int) -> str:
    """Corta texto pra caber nos limites do Discord (embed field = 1024)."""
    texto = "" if valor is None else str(valor)
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def _int_ou_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None

class LogsCog(commands.Cog):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.PORTA_HTTP = 2052
        self.site = None
        self._runner = None

        # =========================================================================
        # CONFIGURAÇÃO DE CANAIS DE LOG DOS SERVIDORES E DASHBOARD
        # =========================================================================
        self.CHANNEL_GUILD_JOIN = 1533563234639155210  # Log quando o bot entra
        self.CHANNEL_GUILD_REMOVE = (
            1533563280851734640  # Log quando o bot sai/é removido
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
            "Moderação": 1533563755231707266,
            "Administração": 1533563807874551848,
            "Utilidade": 1533563855404269648,
            "Diversão": 1533563907753639957,
            "Economia": 1533563958093676706,
            # --- Imagem 2 ---
            "Música": 1533563993057398898,
            "Premium": 1533564029698703361,
            "Configuração": 1533564082123313192,
            "Tickets": 1533564123026296882,
            # --- Imagem 3 ---
            "Registro": 1533564189052895312,
            "Níveis": 1533564242563698688,
            "IA Moderação": 1533564296460763288,
            "Parcerias": 1533564337061630044,
            # --- Categoria Padrão (Fallback) ---
            "Geral": 1533564390731677696,
        }

# =========================================================================
    # INICIALIZAÇÃO DO SERVIDOR HTTP DENTRO DA COG
    # =========================================================================
    async def cog_load(self):
        """Ativa o escutador HTTP da Cog quando ela é carregada."""
        try:
            await logs_col.create_index([("timestamp", -1)])
            await logs_col.create_index([("tipo", 1), ("timestamp", -1)])
            await logs_col.create_index("guild_id")
            await logs_col.create_index("user_id")
        except Exception as e:
            print(f"[LogsCog] Não consegui criar índices de logs: {e}")

        if not INTERNAL_API_KEY:
            print("[LogsCog] ⚠️ INTERNAL_API_KEY não definido — /dashboard-log vai recusar tudo.")
        try:
            app = web.Application(client_max_size=256 * 1024)
            app.router.add_post("/dashboard-log", self.handle_dashboard_log_request)
            self._runner = web.AppRunner(app)
            await self._runner.setup()
            self.site = web.TCPSite(self._runner, "0.0.0.0", self.PORTA_HTTP)
            await self.site.start()
            print(f"[LogsCog] Servidor de logs da Dashboard ativo na porta {self.PORTA_HTTP}")
        except Exception as e:
            # porta ocupada etc. não pode impedir a cog (e os logs de comandos) de carregar
            print(f"[LogsCog] ❌ Não consegui iniciar o servidor HTTP na porta {self.PORTA_HTTP}: {e}")
            if self._runner:
                try:
                    await self._runner.cleanup()
                except Exception:
                    pass
            self._runner = None
            self.site = None

    async def cog_unload(self):
        """Desliga o servidor HTTP quando a Cog for descarregada/recarregada."""
        if self._runner:
            try:
                await self._runner.cleanup()
            except Exception:
                pass
        self._runner = None
        self.site = None

    # =========================================================================
    # HANDLER DA REQUISIÇÃO DA DASHBOARD
    # =========================================================================
    async def handle_dashboard_log_request(self, request: web.Request):
        """Recebe o JSON enviado pela Dashboard/API, grava no Mongo e avisa no canal."""
        chave = request.headers.get("X-Internal-Key", "")
        if not INTERNAL_API_KEY or not hmac.compare_digest(chave.encode(), INTERNAL_API_KEY.encode()):
            return web.json_response({"ok": False, "error": "não autorizado"}, status=401)

        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("corpo inválido")
        except Exception:
            return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)

        action = _cut(data.get("action") or "Alteração na Dashboard", 200)
        user_name = _cut(data.get("user_name") or "Usuário Desconhecido", 100)
        user_id = _int_ou_none(data.get("user_id")) or 0
        details = data.get("details")
        if details is None or details == "":
            details = "Sem detalhes"
        elif not isinstance(details, str):
            import json as _json
            try:
                details = _json.dumps(details, ensure_ascii=False, default=str)
            except Exception:
                details = str(details)
        details = _cut(details, 2000)
        guild_id = _int_ou_none(data.get("guild_id"))

        # Mongo primeiro: um erro ao postar no Discord não pode perder o log do painel
        await self._write_log(
            "dashboard",
            action=action,
            user_id=user_id,
            user_name=user_name,
            details=details,
            guild_id=guild_id,
        )
        try:
            await self.send_dashboard_log_embed(action, user_name, user_id, details, guild_id)
        except Exception as e:
            print(f"[LogsCog] Falha ao enviar log da dashboard no Discord: {e}")
        return web.json_response({"ok": True, "status": "Log registrado"})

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
            name="🛠️ Seção / Ação", value=_cut(f"`{action}`", 1024), inline=False
        )
        embed.add_field(
            name="👤 Usuário",
            value=_cut(f"**{user_name}** (`{user_id}`)", 1024),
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
            value=f"```json\n{_cut(str(details).replace(chr(96)*3, chr(39)*3), 960)}\n```",
            inline=False,
        )
        embed.set_footer(text="Crystal API Audit Logger")

        await channel.send(embed=embed)

    # =========================================================================
    # FUNÇÕES AUXILIARES / HELPERS
    # =========================================================================
    async def _safe_send(self, channel, embed):
        try:
            await channel.send(embed=embed)
        except Exception as e:
            print(f"[LogsCog] Falha ao enviar log no canal {getattr(channel, 'id', '?')}: {e}")

    def get_server_stats(self, guild: discord.Guild):
        bots = sum(1 for member in guild.members if member.bot)
        humans = max(0, (guild.member_count or 0) - bots)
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

        await self._safe_send(channel, embed)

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

        await self._safe_send(channel, embed)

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
            if isinstance(args, (list, tuple)) and not args:
                args_str = "Nenhum"

        else:  # Interaction (Comando Slash puro)
            author = ctx_or_interaction.user
            guild = ctx_or_interaction.guild
            channel_obj = ctx_or_interaction.channel
            cmd_obj = ctx_or_interaction.command
            command_name = cmd_obj.qualified_name if cmd_obj else "Desconhecido"
            binding = getattr(cmd_obj, "binding", None)
            cog_name = (
                getattr(binding, "qualified_name", None) or binding.__class__.__name__
                if binding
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
            error=_cut(error, 500) if error else None,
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
            status = _cut(f"❌ Erro: `{error}`", 1000)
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
            value=_cut(f"{author.mention} (`{author.id}`)", 1024),
            inline=False,
        )
        embed.add_field(
            name="💻 Comando", value=_cut(f"`/{command_name}`", 1024), inline=True
        )
        embed.add_field(name="🏷️ Tipo", value=cmd_type, inline=True)
        embed.add_field(
            name="📂 Categoria", value=f"`{cog_name}`", inline=True
        )
        embed.add_field(
            name="📝 Argumentos",
            value=f"```py\n{_cut((args_str or 'Nenhum').replace(chr(96)*3, chr(39)*3), 900)}\n```",
            inline=False,
        )
        embed.add_field(name="🏰 Servidor", value=_cut(guild_info, 1024), inline=False)
        embed.add_field(name="💬 Canal", value=_cut(channel_info, 1024), inline=True)
        embed.add_field(
            name="🔌 Shard", value=f"Shard #{shard_id}", inline=True
        )
        embed.add_field(name="📌 Resultado", value=status, inline=False)

        await self._safe_send(target_channel, embed)

    @commands.Cog.listener()
    async def on_command_completion(self, ctx: commands.Context):
        try:
            await self.log_command_execution(ctx)
        except Exception as e:
            print(f"[LogsCog] Erro ao logar comando: {e}")

    @commands.Cog.listener()
    async def on_command_error(
        self, ctx: commands.Context, error: commands.CommandError
    ):
        # comando inexistente / sem comando resolvido não é execução de comando
        if ctx.command is None or isinstance(error, commands.CommandNotFound):
            return
        try:
            await self.log_command_execution(ctx, error=error)
        except Exception as e:
            print(f"[LogsCog] Erro ao logar erro de comando: {e}")

    @commands.Cog.listener()
    async def on_app_command_completion(
        self, interaction: discord.Interaction, command
    ):
        """Slash commands puros (app_commands). Híbridos já passam por on_command_completion."""
        if isinstance(command, commands.hybrid.HybridAppCommand):
            return
        try:
            await self.log_command_execution(interaction)
        except Exception as e:
            print(f"[LogsCog] Erro ao logar slash command: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(LogsCog(bot))
