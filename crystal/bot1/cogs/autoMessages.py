
import discord
from discord.ext import commands, tasks
from discord import app_commands
from utils.db import MensagemRepository
import asyncio
import datetime
from utils.ban_decorator import not_banned
from utils.vip_decorator import is_server_premium
from utils.base_view import CrystalView

MAX_MENSAGENS_AUTO_FREE = 5
MAX_MENSAGENS_AUTO_PREMIUM = 15

# ==========================================================
# MIXIN
# ==========================================================

class LoopMensagensMixin:

    @tasks.loop(minutes=1)
    async def loop_mensagens(self):
        mensagens = await MensagemRepository.listar_ativas()

        for mensagem in mensagens:
            agora = discord.utils.utcnow()
            ultimo_envio = mensagem.get("ultimo_envio")
            intervalo = mensagem.get("intervalo", 60)

            if ultimo_envio:
                try:
                    ultimo = datetime.datetime.fromisoformat(str(ultimo_envio))
                    if ultimo.tzinfo is None:
                        ultimo = ultimo.replace(tzinfo=datetime.timezone.utc)
                    
                    diff = (agora - ultimo).total_seconds() / 60
                    if diff < intervalo:
                        continue
                except Exception:
                    pass

            guild = self.bot.get_guild(mensagem.get("guild_id"))
            if not guild:
                continue

            canal_id = mensagem.get("canal_id")
            if not canal_id:
                continue

            canal = guild.get_channel(canal_id)
            if not canal:
                continue

            cor_hex = mensagem.get("cor")
            cor = discord.Color.blurple()
            if cor_hex:
                try:
                    cor = discord.Color.from_str(cor_hex)
                except ValueError:
                    pass

            embed = discord.Embed(
                title=mensagem["nome"],
                description=mensagem.get("conteudo", "Sem conteúdo."),
                color=cor
            )

            try:
                await canal.send(embed=embed)
            except Exception as e:
                print(f"Erro ao enviar mensagem automática: {e}")
                continue

            await MensagemRepository.atualizar(
                mensagem["guild_id"],
                mensagem["nome"],
                {"ultimo_envio": agora.isoformat()}
            )


# ==========================================================
# VIEW DE SETUP
# ==========================================================

class MensagemSetupView(CrystalView):

    def __init__(self, user, guild, mensagens):
        super().__init__(timeout=120)
        self.user = user
        self.guild = guild
        self.mensagens = mensagens

        if mensagens:
            select = discord.ui.Select(
                placeholder="Selecione uma mensagem para configurar...",
                options=[
                    discord.SelectOption(
                        label=m["nome"][:100],
                        value=m["nome"],
                        description=f"{'🟢 Ativa' if m.get('ativo') else '🔴 Inativa'} - {m.get('intervalo')}min"
                    )
                    for m in mensagens[:25]
                ]
            )
            select.callback = self.select_callback
            self.add_item(select)

    @discord.ui.button(label="Nova Mensagem", style=discord.ButtonStyle.green, emoji="➕")
    async def nova_callback(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.user:
            return await interaction.response.send_message("❌ Não é sua sessão.", ephemeral=True)

        await interaction.response.send_modal(NovaMensagemModal(self.user, self.guild))

    async def select_callback(self, interaction: discord.Interaction):
        if interaction.user != self.user:
            return await interaction.response.send_message("❌ Não é sua sessão.", ephemeral=True)

        nome = interaction.data["values"][0]
        view = await ConfigurarMensagemView.create(self.user, self.guild, nome)
        
        embed = discord.Embed(
            title=f"⚙️ Configurando: {nome}",
            description="Escolha uma ação abaixo para esta mensagem.",
            color=discord.Color.blue()
        )
        await interaction.response.edit_message(embed=embed, view=view)

    @classmethod
    async def create(cls, user, guild):
        mensagens = await MensagemRepository.listar(guild.id)
        return cls(user, guild, mensagens)


# ==========================================================
# MODAL DE NOVA MENSAGEM
# ==========================================================

class NovaMensagemModal(discord.ui.Modal, title="Nova Mensagem Automática"):

    nome = discord.ui.TextInput(
        label="Nome",
        placeholder="Ex: Boas-vindas",
        max_length=100
    )

    conteudo = discord.ui.TextInput(
        label="Conteúdo",
        style=discord.TextStyle.paragraph,
        placeholder="Texto da mensagem...",
        max_length=2000
    )

    intervalo = discord.ui.TextInput(
        label="Intervalo (em minutos)",
        placeholder="Ex: 60",
        max_length=5,
        default="60"
    )

    canal_id = discord.ui.TextInput(
        label="ID do Canal",
        placeholder="Ex: 1234567890123456789",
        max_length=20
    )

    cor = discord.ui.TextInput(
        label="Cor (Hex, opcional)",
        placeholder="Ex: #5865F2",
        required=False,
        max_length=7
    )

    def __init__(self, user, guild):
        super().__init__()
        self.user = user
        self.guild = guild

    async def on_submit(self, interaction: discord.Interaction):
        try:
            intervalo_int = int(self.intervalo.value)
            if intervalo_int < 1: raise ValueError
        except ValueError:
            return await interaction.response.send_message("❌ Intervalo inválido (mínimo 1 minuto).", ephemeral=True)

        try:
            canal_id_int = int(self.canal_id.value)
        except ValueError:
            return await interaction.response.send_message("❌ ID do canal inválido.", ephemeral=True)

        premium = await is_server_premium(self.guild.id)
        limite = MAX_MENSAGENS_AUTO_PREMIUM if premium else MAX_MENSAGENS_AUTO_FREE
        total = len(await MensagemRepository.listar(self.guild.id))
        if total >= limite:
            dica = "" if premium else f" Ative o **Premium de Servidor** (`/vip servidor ativar`) para subir o limite para **{MAX_MENSAGENS_AUTO_PREMIUM}**."
            return await interaction.response.send_message(
                f"❌ Este servidor já tem **{limite} mensagens automáticas** (limite atual).{dica}",
                ephemeral=True,
            )

        await MensagemRepository.criar(
            self.guild.id,
            {
                "nome": self.nome.value,
                "conteudo": self.conteudo.value,
                "intervalo": intervalo_int,
                "canal_id": canal_id_int,
                "cor": self.cor.value or None,
                "ativo": False,
                "ultimo_envio": None
            }
        )

        view = await MensagemSetupView.create(self.user, self.guild)
        embed = discord.Embed(title="📨 Mensagens Automáticas", description="Mensagem criada com sucesso! Selecione-a abaixo para ativar.", color=discord.Color.green())
        await interaction.response.edit_message(embed=embed, view=view)


# ==========================================================
# VIEW DE CONFIGURAÇÃO DE MENSAGEM
# ==========================================================

class ConfigurarMensagemView(CrystalView):

    def __init__(self, user, guild, data):
        super().__init__(timeout=120)
        self.user = user
        self.guild = guild
        self.data = data
        self.nome = data["nome"]
        self.ativo = data.get("ativo", False)

        # Botão Toggle
        btn_toggle = discord.ui.Button(
            label="Desativar" if self.ativo else "Ativar",
            style=discord.ButtonStyle.red if self.ativo else discord.ButtonStyle.green,
            emoji="🔄"
        )
        btn_toggle.callback = self.toggle_callback
        self.add_item(btn_toggle)

        # Botão Deletar
        btn_deletar = discord.ui.Button(label="Deletar", style=discord.ButtonStyle.danger, emoji="🗑️")
        btn_deletar.callback = self.deletar_callback
        self.add_item(btn_deletar)

        # Botão Voltar
        btn_voltar = discord.ui.Button(label="Voltar", style=discord.ButtonStyle.grey, emoji="◀️")
        btn_voltar.callback = self.voltar_callback
        self.add_item(btn_voltar)

    async def toggle_callback(self, interaction: discord.Interaction):
        if interaction.user != self.user: return
        await MensagemRepository.atualizar(self.guild.id, self.nome, {"ativo": not self.ativo})
        view = await ConfigurarMensagemView.create(self.user, self.guild, self.nome)
        await interaction.response.edit_message(view=view)

    async def deletar_callback(self, interaction: discord.Interaction):
        if interaction.user != self.user: return
        await MensagemRepository.deletar(self.guild.id, self.nome)
        view = await MensagemSetupView.create(self.user, self.guild)
        await interaction.response.edit_message(embed=None, view=view)

    async def voltar_callback(self, interaction: discord.Interaction):
        if interaction.user != self.user: return
        view = await MensagemSetupView.create(self.user, self.guild)
        await interaction.response.edit_message(embed=None, view=view)

    @classmethod
    async def create(cls, user, guild, nome):
        data = await MensagemRepository.buscar(guild.id, nome)
        return cls(user, guild, data)


# ==========================================================
# COG
# ==========================================================

class MensagensAuto(commands.Cog, LoopMensagensMixin):

    def __init__(self, bot):
        self.bot = bot
        self.loop_mensagens.start()

    def cog_unload(self):
        self.loop_mensagens.cancel()

    @commands.hybrid_group(
        name="autom",
        description="「 Mensagens 」Comandos de mensagens automáticas",
        aliases=["automsg", "am"],
        invoke_without_command=True
    )
    @commands.has_permissions(manage_channels=True)
    @not_banned()
    async def autom(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📨 Mensagens Automáticas",
            description=(
                "`/autom configurar` — Abrir painel de configuração\n"
                "`/autom teste <nome>` — Testar uma mensagem\n"
                "`/autom lista` — Listar todas as mensagens\n"
                "`/autom remover <nome>` — Remover uma mensagem\n"
                "`/autom ativar <nome>` — Ativar uma mensagem\n"
                "`/autom desativar <nome>` — Desativar uma mensagem\n"
            ),
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @autom.command(name="configurar", description="「 Mensagens 」Configurar mensagens automáticas")
    @commands.has_permissions(manage_channels=True)
    @not_banned()
    async def autom_configurar(self, ctx: commands.Context):
        view = await MensagemSetupView.create(ctx.author, ctx.guild)
        embed = discord.Embed(
            title="📨 Painel de Mensagens Automáticas",
            description="Gerencie suas mensagens periódicas abaixo.",
            color=discord.Color.blurple()
        )
        if ctx.interaction:
            await ctx.interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        else:
            await ctx.reply(embed=embed, view=view)

    @autom.command(name="teste", description="「 Mensagens 」Testar uma mensagem automática")
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(nome="Nome da mensagem a ser testada")
    @not_banned()
    async def autom_teste(self, ctx: commands.Context, *, nome: str):
        data = await MensagemRepository.buscar(ctx.guild.id, nome)
        if not data:
            return await ctx.reply("❌ Mensagem não encontrada.")

        cor = discord.Color.blurple()
        if data.get("cor"):
            try: cor = discord.Color.from_str(data["cor"])
            except: pass

        embed = discord.Embed(
            title=data["nome"],
            description=data.get("conteudo", "Sem conteúdo."),
            color=cor
        )
        await ctx.reply(embed=embed)

    @autom.command(name="lista", description="「 Mensagens 」Lista as mensagens automáticas")
    @commands.has_permissions(manage_channels=True)
    @not_banned()
    async def autom_lista(self, ctx: commands.Context):
        mensagens = await MensagemRepository.listar(ctx.guild.id)
        if not mensagens:
            return await ctx.reply("❌ Nenhuma mensagem cadastrada.")

        texto = []
        for m in mensagens:
            status = "🟢" if m.get("ativo") else "🔴"
            texto.append(f"{status} **{m['nome']}** (Canal: <#{m.get('canal_id')}>)")

        premium = await is_server_premium(ctx.guild.id)
        limite = MAX_MENSAGENS_AUTO_PREMIUM if premium else MAX_MENSAGENS_AUTO_FREE
        embed = discord.Embed(
            title=f"📋 Mensagens Automáticas ({len(mensagens)}/{limite})",
            description="\n".join(texto),
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed)

    @autom.command(name="remover", description="「 Mensagens 」Remove uma mensagem automática")
    @commands.has_permissions(manage_channels=True)
    @not_banned() 
    async def autom_remover(self, ctx: commands.Context, *, nome: str):
        data = await MensagemRepository.buscar(ctx.guild.id, nome)
        if not data:
            return await ctx.reply("❌ Mensagem não encontrada.")
        await MensagemRepository.deletar(ctx.guild.id, nome)
        await ctx.reply(f"✅ Mensagem `{nome}` removida.")

    @autom.command(name="ativar", description="「 Mensagens 」Ativa uma mensagem automática")
    @commands.has_permissions(manage_channels=True)
    @not_banned()
    async def autom_ativar(self, ctx: commands.Context, *, nome: str):
        data = await MensagemRepository.buscar(ctx.guild.id, nome)
        if not data:
            return await ctx.reply("❌ Mensagem não encontrada.")
        await MensagemRepository.atualizar(ctx.guild.id, nome, {"ativo": True})
        await ctx.reply(f"✅ Mensagem `{nome}` ativada.")

    @autom.command(name="desativar", description="「 Mensagens 」Desativa uma mensagem automática")
    @commands.has_permissions(manage_channels=True)
    @not_banned()
    async def autom_desativar(self, ctx: commands.Context, *, nome: str):
        data = await MensagemRepository.buscar(ctx.guild.id, nome)
        if not data:
            return await ctx.reply("❌ Mensagem não encontrada.")
        await MensagemRepository.atualizar(ctx.guild.id, nome, {"ativo": False})
        await ctx.reply(f"✅ Mensagem `{nome}` desativada.")

async def setup(bot):
    await bot.add_cog(MensagensAuto(bot))
