import discord
from discord.ext import commands, tasks
from discord import app_commands
import math
import re
import random
import aiohttp
import time
import asyncio
from datetime import datetime, timedelta, timezone
from utils.ban_decorator import not_banned
from utils.vip_decorator import premium_only, is_premium
from utils.db import users, afk_users, config, snippets
from utils.base_view import CrystalView
import socket
import os


def parse_tempo(tempo):
    tempo = tempo.lower().strip()
    unidades = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400, 'w': 604800}
    match = re.match(r"^(\d+)([smhdw]?)$", tempo)
    if not match:
        return 0
    valor, unidade = match.groups()
    return int(valor) * unidades.get(unidade, 1)


# ─────────────────────────────────────────────────────────────────────────────
# /crystal ajuda — coleta automática de subcomandos por categoria (container)
# ─────────────────────────────────────────────────────────────────────────────

CATEGORIAS_META = {
    "Economia":                  ("💎", "Economia"),
    "Bingo":                     ("🎱", "Bingo"),
    "Moderação":                 ("🛡️", "Moderação"),
    "Perfil":                    ("👤", "Perfil"),
    "Prefixo":                   ("⚙️", "Configurações"),
    "Tickets":                   ("🎫", "Tickets"),
    "Utilidades":                ("🔧", "Utilitários"),
    "Vip":                       ("💎", "Premium"),
    "XP":                        ("⭐", "Sistema de XP"),
    "Entrada":                   ("👋", "Boas-vindas"),
    "Diversão":                  ("🎭", "Diversão"),
    "Casamento":                 ("💍", "Casamento"),
    "Gerenciamento de Cargos":   ("🎭", "Cargos"),
    "MensagensAuto":             ("📨", "Msgs Automáticas"),
    "Cassino":                   ("🎰", "Cassino"),
    "Parcerias":                 ("🤝", "Parcerias"),
    "AdminCommands":             ("👑", "Administração"),
    "IAModeracao":               ("🤖", "IA Moderação"),
    "Eventos":                   ("📅", "Eventos"),
    "Memes":                     ("😂", "Memes"),
    "Counting":                  ("🔢", "Contador"),
    "TopGGRewards":              ("⬆️", "Top.gg"),
}


def _coletar_categorias(bot: commands.Bot) -> dict:
    """Percorre todos os comandos registrados e agrupa por categoria de cog, em tempo real."""
    categorias: dict = {}

    for cmd in sorted(bot.commands, key=lambda c: c.name):
        cog_name = cmd.cog_name or "Outros"
        emoji, nome = CATEGORIAS_META.get(cog_name, ("📁", cog_name))

        if cog_name not in categorias:
            categorias[cog_name] = {"emoji": emoji, "nome": nome, "comandos": []}

        if hasattr(cmd, "commands") and cmd.commands:
            for sub in sorted(cmd.commands, key=lambda c: c.name):
                desc = sub.description or "Sem descrição."
                if "」" in desc:
                    desc = desc.split("」", 1)[-1].strip()
                aliases = list(sub.aliases or [])
                alias_str = f" *(atalhos: {', '.join(aliases)})*" if aliases else ""
                categorias[cog_name]["comandos"].append(
                    f"`/{cmd.name} {sub.name}` — {desc}{alias_str}"
                )
        else:
            desc = cmd.description or "Sem descrição."
            if "」" in desc:
                desc = desc.split("」", 1)[-1].strip()
            aliases = list(cmd.aliases or [])
            alias_str = f" *(atalhos: {', '.join(aliases)})*" if aliases else ""
            categorias[cog_name]["comandos"].append(
                f"`/{cmd.name}` — {desc}{alias_str}"
            )

    return categorias


def _build_ajuda_embed(data: dict) -> discord.Embed:
    emoji = data["emoji"]
    nome = data["nome"]
    cmds = data["comandos"]

    embed = discord.Embed(
        title=f"{emoji} {nome}",
        description="\n".join(cmds) if cmds else "*Nenhum comando nesta categoria.*",
        color=discord.Color.from_str("#a78bfa"),
    )
    embed.set_footer(text=f"Crystal Bot  •  {len(cmds)} comando(s)  •  Use /crystal ajuda para navegar")
    return embed


def _buscar_comando(bot: commands.Bot, query: str):
    """Procura um comando (ou subcomando) pelo nome ou por qualquer um dos seus aliases."""
    query = query.lower().strip()
    if query.startswith("/"):
        query = query[1:].strip()

    direto = bot.get_command(query)
    if direto:
        return direto

    for cmd in bot.commands:
        alvo = [cmd.name.lower(), *[a.lower() for a in (cmd.aliases or [])]]
        if query in alvo:
            return cmd
        if hasattr(cmd, "commands") and cmd.commands:
            for sub in cmd.commands:
                alvo_sub = [sub.name.lower(), *[a.lower() for a in (sub.aliases or [])]]
                if query in alvo_sub:
                    return sub
    return None


def _gerar_exemplo(cmd: commands.Command) -> str:
    """Monta um exemplo de uso plausível com base nos parâmetros do comando."""
    partes = [f"/{cmd.qualified_name}"]

    for nome, param in cmd.clean_params.items():
        anno = param.annotation
        opcional = param.default is not param.empty

        if anno in (int,):
            valor = "100"
        elif anno in (float,):
            valor = "10.5"
        elif anno in (bool,):
            valor = "true"
        elif anno in (discord.Member, discord.User):
            valor = "@usuario"
        elif anno in (discord.TextChannel, discord.VoiceChannel, discord.abc.GuildChannel):
            valor = "#canal"
        elif anno is discord.Role:
            valor = "@cargo"
        else:
            valor = nome

        partes.append(f"[{valor}]" if opcional else valor)

    return " ".join(partes)


def _build_comando_embed(cmd: commands.Command, bot: commands.Bot) -> discord.Embed:
    desc = cmd.description or cmd.help or "Sem descrição disponível."
    if "」" in desc:
        desc = desc.split("」", 1)[-1].strip()

    aliases = list(cmd.aliases or [])
    aliases_str = ", ".join(f"`{a}`" for a in aliases) if aliases else "Nenhum"

    assinatura = f"/{cmd.qualified_name} {cmd.signature}".strip()
    uso = f"`{assinatura}`"
    exemplo = f"`{_gerar_exemplo(cmd)}`"

    embed = discord.Embed(
        title=f"📖 Comando: /{cmd.qualified_name}",
        description=desc,
        color=discord.Color.from_str("#a78bfa"),
    )
    embed.add_field(name="🔧 Como usar", value=uso, inline=False)
    embed.add_field(name="💡 Exemplo", value=exemplo, inline=False)
    embed.add_field(name="🔁 Atalhos (aliases)", value=aliases_str, inline=False)

    if cmd.cog_name:
        emoji, nome_cat = CATEGORIAS_META.get(cmd.cog_name, ("📁", cmd.cog_name))
        embed.add_field(name="📁 Categoria", value=f"{emoji} {nome_cat}", inline=True)

    embed.set_footer(text="Crystal Bot  •  Use /crystal ajuda para ver todos os comandos")
    return embed


class AjudaSelect(discord.ui.Select):
    def __init__(self, categorias: dict, ctx: commands.Context):
        self.categorias = categorias
        self.ctx = ctx

        options = [
            discord.SelectOption(
                label=data["nome"],
                value=cog_id,
                emoji=data["emoji"],
                description=f"{len(data['comandos'])} comando(s)",
            )
            for cog_id, data in categorias.items()
        ]

        super().__init__(
            placeholder="📋 Selecione uma categoria…",
            min_values=1,
            max_values=1,
            options=options[:25],
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message(
                "❌ Essa ajuda não é sua! Use `/crystal ajuda` para abrir a sua.", ephemeral=True
            )
        data = self.categorias.get(self.values[0])
        if not data:
            return await interaction.response.send_message("❌ Categoria não encontrada.", ephemeral=True)

        embed = _build_ajuda_embed(data)
        await interaction.response.edit_message(embed=embed, view=self.view)


class AjudaView(CrystalView):
    """Container de navegação — Select Menu que reflete os cogs carregados em tempo real."""

    def __init__(self, categorias: dict, ctx: commands.Context):
        super().__init__(timeout=180)
        self.add_item(AjudaSelect(categorias, ctx))
        self.add_item(discord.ui.Button(label="🌐 Website", url="https://site.crystalbot.xyz", style=discord.ButtonStyle.link))
        self.add_item(discord.ui.Button(label="💬 Suporte", url="https://discord.gg/jDnAzZhtDx", style=discord.ButtonStyle.link))

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True  # type: ignore
        try:
            await self.message.edit(view=self)
        except Exception:
            pass


class Utilidades(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # =========================
    # GRUPO: CRYSTAL
    # =========================
    @commands.hybrid_group(
        name="crystal",
        description="「 Utilitário 」Comandos sobre o bot Crystal",
        aliases=["cr", "bot"],
        invoke_without_command=True
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def crystal(self, ctx: commands.Context):
        await self.crystal_ajuda(ctx)

    @crystal.command(name="ajuda", description="「 Utilitário 」Veja todos os comandos do bot, ou os detalhes de um comando específico", aliases=["help", "comandos", "cmds"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(comando="Nome do comando que você quer ver em detalhes (opcional)")
    async def crystal_ajuda(self, ctx: commands.Context, *, comando: str = None):
        if comando:
            cmd_encontrado = _buscar_comando(self.bot, comando)
            if not cmd_encontrado:
                return await ctx.reply(
                    f"❌ Não encontrei nenhum comando chamado `{comando}`. Use `/crystal ajuda` para ver a lista completa.",
                    mention_author=False
                )
            embed = _build_comando_embed(cmd_encontrado, self.bot)
            return await ctx.reply(embed=embed, mention_author=False)

        categorias = _coletar_categorias(self.bot)

        if not categorias:
            return await ctx.reply("❌ Nenhuma categoria de comandos encontrada.", mention_author=False)

        primeira_id = next(iter(categorias))
        embed = _build_ajuda_embed(categorias[primeira_id])
        embed.set_author(name="✨ Crystal — Central de Comandos")
        embed.set_thumbnail(url=self.bot.user.display_avatar.url)

        view = AjudaView(categorias, ctx)
        msg = await ctx.reply(embed=embed, view=view, mention_author=False)
        view.message = msg  # type: ignore

    @crystal.command(name="info", description="「 Utilitário 」Exibe informações sobre o bot", aliases=["botinfo", "bi", "stats"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def crystal_info(self, ctx: commands.Context):
        guilds = len(self.bot.guilds)
        total_users = sum(g.member_count for g in self.bot.guilds)

        embed = discord.Embed(title="🤖 Informações da Crystal", color=discord.Color.from_str("#a78bfa"))
        embed.set_thumbnail(url=self.bot.user.display_avatar.url)

        embed.add_field(name="👾 Cluster", value="`arcane`")
        embed.add_field(name="🏠 Servidores", value=f"`{guilds}`", inline=True)
        embed.add_field(name="👥 Usuários", value=f"`{total_users}`", inline=True)
        embed.add_field(name="📡 Latência", value=f"`{round(self.bot.latency * 1000)}ms`", inline=True)
        embed.add_field(name="🐍 Python", value="`3.13`", inline=True)
        embed.add_field(name="📚 Biblioteca", value="`discord.py`", inline=True)
        embed.add_field(name="💻 Hospedagem", value="[Shard Cloud](https://shardcloud.app)", inline=True)
        embed.add_field(name="📜 Minha história", value="Eu fui desenvolvida e criada pelo arc4NG3Lane, por causa de um amigo dele que necessitava (pois foi banido de usar a loritta), então ele quis continuar o projeto e graças a ele e sua equipe de desenvolvedores eu sou o que sou hoje!", inline=True)

        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Adicionar", url=f"https://discord.com/api/oauth2/authorize?client_id={self.bot.user.id}&permissions=8&scope=bot%20applications.commands"))
        view.add_item(discord.ui.Button(label="Suporte", url="https://discord.gg/jDnAzZhtDx"))

        await ctx.reply(embed=embed, view=view, mention_author=False)

    @crystal.command(name="ping", description="「 Utilitário 」Veja a latência do bot", aliases=["latencia", "latência"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def crystal_ping(self, ctx: commands.Context):
        start = time.perf_counter()
        msg = await ctx.reply("🏓 Calculando latência...", mention_author=False)
        end = time.perf_counter()

        shard_id = ctx.guild.shard_id if ctx.guild else 0
        total_shards = self.bot.shard_count if self.bot.shard_count else 1

        api_ping = round(self.bot.latency * 1000)
        msg_ping = round((end - start) * 1000)

        extras_urls = {
            "site": ("🌐 Site Ping", "https://site.crystalbot.xyz"),
            "docs": ("📚 Docs Ping", "https://docs.crystalbot.xyz"),
            "api": ("🔌 API Ping", "https://api.crystalbot.xyz"),
        }
        extras_resultado = {}
        try:
            async with aiohttp.ClientSession() as session:
                for chave, (label, url) in extras_urls.items():
                    inicio = time.perf_counter()
                    try:
                        async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                            await resp.read()
                        fim = time.perf_counter()
                        extras_resultado[chave] = f"`{round((fim - inicio) * 1000)}ms`"
                    except Exception:
                        extras_resultado[chave] = "`Offline`"
        except Exception:
            for chave in extras_urls:
                extras_resultado.setdefault(chave, "`Offline`")

        embed = discord.Embed(title="🏓 Pong!", color=discord.Color.from_str("#a78bfa"))

        embed.add_field(
            name="🤖 Informações do bot",
            value=(
                f"📡 **API Ping:** `{api_ping}ms`\n"
                f"💬 **Message Ping:** `{msg_ping}ms`\n"
                f"💎 **Cluster/Shard:** `#arcane | {shard_id}/{total_shards}`"
            ),
            inline=False,
        )

        embed.add_field(
            name="✨ Informações Extras",
            value=(
                f"🌐 **Site Ping:** {extras_resultado['site']}\n"
                f"📚 **Docs Ping:** {extras_resultado['docs']}\n"
                f"🔌 **API Ping:** {extras_resultado['api']}"
            ),
            inline=False,
        )

        embed.set_footer(text="Crystal Bot  •  Latência medida em tempo real")

        await msg.edit(content=None, embed=embed)

    @crystal.command(name="site", description="「 Utilitário 」Acesse o website da Crystal", aliases=["dash", "web", "website", "dashboard"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def crystal_site(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🌐 Crystal — Website",
            description="Acesse nossa dashboard, veja comandos, configure seu servidor e muito mais!",
            color=discord.Color.from_str("#a78bfa")
        )
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Acessar Website", url="https://site.crystalbot.xyz", emoji="🌐"))
        await ctx.reply(embed=embed, view=view, mention_author=False)

    # O status de VIP saiu daqui — agora é o comando /vip status (cog Vip).

    # =========================
    # GRUPO: INFO
    # =========================
    @commands.hybrid_group(
        name="info",
        description="「 Utilitário 」Comandos de informações",
        aliases=["information", "inf"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def info(self, ctx: commands.Context):
        embed = discord.Embed(
            title="ℹ️ Comandos de Info",
            description=(
                "`/info avatar` — Avatar de um usuário\n"
                "`/info banner` — Banner de um usuário\n"
                "`/info server` — Informações do servidor\n"
                "`/info user` — Informações de um usuário\n"
            ),
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @info.command(name="avatar", description="「 Utilitário 」Mostra o avatar de um usuário", aliases=["av", "pfp", "foto"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="O usuário que deseja ver o avatar")
    async def info_avatar(self, ctx: commands.Context, membro: discord.User = None):
        membro = membro or ctx.author

        embed = discord.Embed(title=f"🖼️ Avatar de {membro.name}", color=discord.Color.blurple())
        embed.set_image(url=membro.display_avatar.url)

        view = discord.ui.View()
        for fmt in ["png", "jpg", "webp"]:
            url = membro.display_avatar.with_format(fmt).url
            view.add_item(discord.ui.Button(label=fmt.upper(), url=url))

        await ctx.reply(embed=embed, view=view)

    @info.command(
    name="cidade",
    description="Mostra informações sobre uma cidade."
)
    @app_commands.describe(
        cidade="Nome da cidade que deseja consultar"
)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def cidade(
        self,
        ctx: commands.Context,
        *,
        cidade: str
    ):
        await ctx.defer()

        try:
            async with self.bot.session.get(
                "http://api.openweathermap.org/geo/1.0/direct",
                params={
                    "q": cidade,
                    "limit": 1,
                    "appid": "c44e1c51a3cb57e947bca53840773b84"
                }
            ) as resp:
                geo_data = await resp.json()

            if not geo_data:
                return await ctx.reply(
                    "❌ Não encontrei essa cidade.",
                    mention_author=False
                )

            city = geo_data[0]

            lat = city["lat"]
            lon = city["lon"]
            nome = city["name"]
            pais = city["country"]

            async with self.bot.session.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={
                    "lat": lat,
                    "lon": lon,
                    "units": "metric",
                    "lang": "pt_br",
                    "appid": "c44e1c51a3cb57e947bca53840773b84"
                }
            ) as resp:
                weather = await resp.json()

            temperatura = round(weather["main"]["temp"])
            timezone_offset = weather.get("timezone", 0)
            utc_now = datetime.now(timezone.utc)
            local_time = utc_now + timedelta(seconds=timezone_offset)
            hora_formatada = local_time.strftime("%H:%M")
            
            hours = timezone_offset // 3600
            minutes = (abs(timezone_offset) % 3600) // 60
            fuso_str = f"UTC{'+' if timezone_offset >= 0 else '-'}{abs(hours):02d}:{minutes:02d}"

            async with self.bot.session.get(
                "https://api.openweathermap.org/data/2.5/forecast",
                params={"lat": lat, "lon": lon, "appid": "c44e1c51a3cb57e947bca53840773b84", "cnt": 1}
            ) as resp:
                forecast_data = await resp.json()
                populacao = forecast_data.get("city", {}).get("population", 0)
                pop_str = f"{populacao:,}".replace(",", ".") if populacao > 0 else "Não disponível"

            embed = discord.Embed(
                title=f"Cidade de {nome}",
                description=f"Informações sobre a cidade de {nome}.",
                color=discord.Color.blue()
            )

            embed.add_field(
                name="Hora",
                value=hora_formatada,
                inline=True
            )

            embed.add_field(
                name="Fuso Horário",
                value=fuso_str,
                inline=True
            )

            embed.add_field(
                name="Temperatura (°C)",
                value=f"{temperatura} °C",
                inline=True
            )

            embed.add_field(
                name="Habitantes",
                value=pop_str,
                inline=True
            )

            embed.set_footer(
                text=f"Informações sobre {nome}"
            )

            await ctx.reply(
                embed=embed,
                mention_author=False
            )

        except Exception as e:
            await ctx.reply(
                f"❌ Ocorreu um erro: `{e}`",
                mention_author=False
            )
  
    @info.command(name="banner", description="「 Utilitário 」Mostra o banner de um usuário", aliases=["bn", "capa"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="O usuário que deseja ver o banner")
    async def info_banner(self, ctx: commands.Context, membro: discord.User = None):
        membro = membro or ctx.author
        user = await self.bot.fetch_user(membro.id)

        if not user.banner:
            return await ctx.reply(f"❌ {membro.mention} não possui um banner.", ephemeral=True)

        embed = discord.Embed(title=f"🖼️ Banner de {membro.name}", color=discord.Color.blurple())
        embed.set_image(url=user.banner.url)
        await ctx.reply(embed=embed)

    @info.command(name="server", description="「 Utilitário 」Exibe informações sobre o servidor", aliases=["servidor", "serverinfo", "si"])
    @not_banned()
    async def info_server(self, ctx: commands.Context):
        guild = ctx.guild

        embed = discord.Embed(title=f"🏰 {guild.name}", color=discord.Color.blurple())
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        embed.add_field(name="🆔 ID", value=f"`{guild.id}`", inline=True)
        embed.add_field(name="👑 Dono", value=f"{guild.owner.mention}", inline=True)
        embed.add_field(name="📅 Criado em", value=f"<t:{int(guild.created_at.timestamp())}:R>", inline=True)

        humanos = len([m for m in guild.members if not m.bot])
        bots = guild.member_count - humanos
        embed.add_field(name="👥 Membros", value=f"Total: `{guild.member_count}`\nHumanos: `{humanos}`\nBots: `{bots}`", inline=True)
        embed.add_field(name="💬 Canais", value=f"Texto: `{len(guild.text_channels)}`\nVoz: `{len(guild.voice_channels)}`", inline=True)
        embed.add_field(name="🚀 Boosts", value=f"Nível: `{guild.premium_tier}`\nBoosts: `{guild.premium_subscription_count}`", inline=True)

        if guild.banner:
            embed.set_image(url=guild.banner.url)

        await ctx.reply(embed=embed)

    @info.command(name="user", description="「 Utilitário 」Exibe informações sobre um usuário", aliases=["usuario", "userinfo", "ui", "whois"])
    @not_banned()
    @app_commands.describe(membro="O usuário que deseja ver as informações")
    async def info_user(self, ctx: commands.Context, membro: discord.Member = None):
        membro = membro or ctx.author

        roles = [role.mention for role in reversed(membro.roles[1:])]

        embed = discord.Embed(title=f"👤 {membro.name}", color=membro.color)
        embed.set_thumbnail(url=membro.display_avatar.url)

        embed.add_field(name="🆔 ID", value=f"`{membro.id}`", inline=True)
        embed.add_field(name="🏷️ Tag", value=f"`{membro}`", inline=True)
        embed.add_field(name="📅 Conta criada", value=f"<t:{int(membro.created_at.timestamp())}:R>", inline=True)
        embed.add_field(name="📥 Entrou no servidor", value=f"<t:{int(membro.joined_at.timestamp())}:R>", inline=True)

        if roles:
            embed.add_field(name=f"🎭 Cargos ({len(roles)})", value=" ".join(roles[:15]) + ("..." if len(roles) > 15 else ""), inline=False)

        perms = []
        if membro.guild_permissions.administrator:
            perms.append("Administrador")
        if membro.guild_permissions.manage_guild:
            perms.append("Gerenciar Servidor")
        if membro.guild_permissions.ban_members:
            perms.append("Banir Membros")
        if perms:
            embed.add_field(name="🛡️ Permissões", value=", ".join(perms), inline=False)

        await ctx.reply(embed=embed)

    # =========================
    # COMANDOS STANDALONE
    # =========================

    @commands.hybrid_command(name="calc", description="「 Utilitário 」Faz um cálculo matemático básico", aliases=["calcular", "conta", "resolver_conta"])
    @app_commands.describe(conta="Coloque a conta que será feita (Ex.: 12*3)")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def calc(self, ctx, *, conta: str):
        try:
            if not re.match(r"^[0-9+\-*/().\s]+$", conta):
                return await ctx.reply("❌ A conta contém caracteres inválidos!")
            resultado = eval(conta, {"__builtins__": None}, {})
            await ctx.reply(f"🧮 Resultado: `{resultado}`")
        except:
            await ctx.reply("❌ Erro ao calcular. Verifique se a conta está correta.")

    @commands.hybrid_command(name="solve", description="「 Utilitário 」Resolve equação simples com X (ex: 2x+4=10)", aliases=["equação", "resolver_equação"])
    @app_commands.describe(equacao="Coloque a equação a ser solucionada (Ex.:2x+4=10)")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def solve(self, ctx, equacao: str):
        try:
            equacao = equacao.replace(" ", "").lower()
            match = re.match(r"([+-]?\d*)x([+-]\d+)?=(\d+)", equacao)
            if not match:
                return await ctx.reply("❌ Formato inválido! Use algo como `2x+4=10` ou `x-5=20`.")
            a_val, b_val, c_val = match.groups()
            if a_val in ("", "+"): a = 1
            elif a_val == "-": a = -1
            else: a = int(a_val)
            b = int(b_val) if b_val else 0
            c = int(c_val)
            x = (c - b) / a
            await ctx.reply(f"📐 Resultado: **x = `{x}`**")
        except ZeroDivisionError:
            await ctx.reply("❌ Impossível dividir por zero!")
        except:
            await ctx.reply("❌ Não consegui resolver essa equação.")

    @commands.hybrid_command(name="coinflip", description="「 Utilitário 」Jogue cara ou coroa", aliases=["cf", "moeda", "girar_moeda"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def coinflip(self, ctx):
        resultado = random.choice(["cara", "coroa"])
        emoji = "🙂" if resultado == "cara" else "🦅"
        embed = discord.Embed(
            title="🪙 Coinflip",
            description=f"A moeda girou e... **{resultado.upper()}** {emoji}!",
            color=discord.Color.blue()
        )
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="8ball", description="「 Utilitário 」Faça uma pergunta para a bola mágica", aliases=["bola_mágica"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(pergunta="Escolha uma pergunta aleatória como 'Eu estou vivo?'")
    async def eightball(self, ctx, *, pergunta: str):
        respostas = [
            "🔮 Sim.", "🔮 Não.", "🔮 Talvez.", "🔮 Com certeza.",
            "🔮 Muito improvável.", "🔮 Pergunte novamente mais tarde.",
            "🔮 Eu diria que sim.", "🔮 Melhor não contar com isso."
        ]
        embed = discord.Embed(
            title="🎱 Bola Mágica",
            description=f"**Pergunta:** {pergunta}\n**Resposta:** {random.choice(respostas)}",
            color=discord.Color.purple()
        )
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="afk", description="「 Utilitário 」Entrar em modo AFK", aliases=["offline", "off"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(motivo="Diga-me o motivo de você estar ausente")
    async def afk(self, ctx, *, motivo="Ausente"):
        await afk_users.update_one(
            {"user_id": ctx.author.id},
            {"$set": {"motivo": motivo, "timestamp": int(time.time())}},
            upsert=True
        )
        await ctx.reply(f"😴 {ctx.author.mention} entrou em AFK: **{motivo}**")

    @commands.hybrid_command(name="lembrete", description="「 Utilitário 」Criar um lembrete", aliases=["post_it", "criar_lembrete"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(tempo="Tempo (ex: 10s, 5m, 1h)", mensagem="O lembrete")
    async def lembrete(self, ctx, tempo: str, *, mensagem: str):
        segundos = parse_tempo(tempo)
        if segundos <= 0:
            return await ctx.reply("❌ Tempo inválido! Use `10s`, `5m`, `1h`.")
        await ctx.reply(f"⏰ Lembrete definido para daqui a `{tempo}`!")
        await asyncio.sleep(segundos)
        try:
            await ctx.author.send(f"🔔 **Lembrete:** {mensagem}")
        except:
            await ctx.send(f"{ctx.author.mention}, 🔔 **Lembrete:** {mensagem}")

    @commands.hybrid_command(name="eco", description="「 Utilitário 」O bot repete o que você digitar", aliases=["say", "msg", "echo"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(mensagem="O texto que o bot deve repetir")
    async def echo(self, ctx: commands.Context, *, mensagem: str):
        if ctx.interaction is None:
            try:
                await ctx.message.delete()
            except discord.Forbidden:
                pass
        await ctx.send(f"{mensagem}.\n*mensagem enviada por **{ctx.author.mention}**.*")


    # =========================
    # GRUPO: MENSAGEM (clipboard)
    # =========================

    @commands.hybrid_group(
        name="mensagem",
        description="「 Utilitário 」Salve e recupere textos com um nome",
        aliases=["msg_save", "snippet"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def mensagem(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📋 Comandos de Mensagem",
            description=(
                "`/mensagem copiar <nome> <texto>` — Salva um texto com um nome\n"
                "`/mensagem colar <nome>` — Recupera e envia o texto salvo\n"
                "`/mensagem lista` — Lista todos os seus textos salvos\n"
                "`/mensagem apagar <nome>` — Apaga um texto salvo\n"
            ),
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @mensagem.command(name="copiar", description="「 Utilitário 」Salva um texto com um nome para usar depois", aliases=["save", "salvar", "guardar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome para identificar o texto (ex: apresentacao)", texto="O texto que será salvo")
    async def mensagem_copiar(self, ctx: commands.Context, nome: str, *, texto: str):
        nome = nome.lower().strip()
        if len(nome) > 40:
            return await ctx.reply("❌ O nome pode ter no máximo **40 caracteres**.", ephemeral=True)
        if len(texto) > 1900:
            return await ctx.reply("❌ O texto pode ter no máximo **1900 caracteres**.", ephemeral=True)

        limite = 20 if await is_premium(ctx.author.id) else 10
        total = await snippets.count_documents({"user_id": ctx.author.id})
        existing = await snippets.find_one({"user_id": ctx.author.id, "nome": nome})

        if not existing and total >= limite:
            extra = "" if limite == 20 else " Tenha **Premium** para subir o limite para **20**."
            return await ctx.reply(f"❌ Você já tem **{limite} textos** salvos. Apague algum com `/mensagem apagar`.{extra}", ephemeral=True)

        await snippets.update_one(
            {"user_id": ctx.author.id, "nome": nome},
            {"$set": {"texto": texto, "atualizado_em": int(time.time())}},
            upsert=True
        )

        acao = "atualizado" if existing else "salvo"
        embed = discord.Embed(
            title=f"✅ Texto {acao}!",
            description=f"**Nome:** `{nome}`\n**Tamanho:** {len(texto)} caracteres",
            color=discord.Color.green()
        )
        embed.set_footer(text=f"Use /mensagem colar {nome} para recuperar.")
        await ctx.reply(embed=embed, mention_author=False)

    @mensagem.command(name="colar", description="「 Utilitário 」Recupera e envia um texto salvo pelo nome", aliases=["get", "pegar", "paste"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do texto salvo")
    async def mensagem_colar(self, ctx: commands.Context, nome: str):
        nome = nome.lower().strip()
        doc = await snippets.find_one({"user_id": ctx.author.id, "nome": nome})

        if not doc:
            return await ctx.reply(
                f"❌ Nenhum texto salvo com o nome **`{nome}`**.\n"
                f"Use `/mensagem lista` para ver seus textos.",
                ephemeral=True
            )

        await ctx.reply(doc["texto"], mention_author=False)

    @mensagem.command(name="lista", description="「 Utilitário 」Lista todos os seus textos salvos", aliases=["list", "ver", "meus"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def mensagem_lista(self, ctx: commands.Context):
        cursor = snippets.find({"user_id": ctx.author.id}).sort("atualizado_em", -1)
        docs = await cursor.to_list(length=20)

        if not docs:
            return await ctx.reply("📭 Você não tem nenhum texto salvo ainda.\nUse `/mensagem copiar <nome> <texto>` para começar.", mention_author=False)

        linhas = []
        for doc in docs:
            preview = doc["texto"][:40].replace("\n", " ")
            if len(doc["texto"]) > 40:
                preview += "…"
            linhas.append(f"`{doc['nome']}` — {preview}")

        limite = 20 if await is_premium(ctx.author.id) else 10
        embed = discord.Embed(
            title=f"📋 Seus textos salvos ({len(docs)}/{limite})",
            description="\n".join(linhas),
            color=discord.Color.blurple()
        )
        embed.set_footer(text="Use /mensagem colar <nome> para recuperar um texto.")
        await ctx.reply(embed=embed, mention_author=False)

    @mensagem.command(name="apagar", description="「 Utilitário 」Apaga um texto salvo pelo nome", aliases=["delete", "deletar", "remover", "rm"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do texto a apagar")
    async def mensagem_apagar(self, ctx: commands.Context, nome: str):
        nome = nome.lower().strip()
        result = await snippets.delete_one({"user_id": ctx.author.id, "nome": nome})

        if result.deleted_count == 0:
            return await ctx.reply(f"❌ Nenhum texto com o nome **`{nome}`** encontrado.", ephemeral=True)

        await ctx.reply(f"🗑️ Texto **`{nome}`** apagado com sucesso.", mention_author=False)


async def setup(bot):
    await bot.add_cog(Utilidades(bot))
