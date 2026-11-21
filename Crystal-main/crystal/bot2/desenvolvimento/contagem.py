from utils.cache import cached_find_one, invalidate
import discord
from discord.ext import commands
from discord.ui import Button
from discord import app_commands
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.db import economy, counting_collection


class PayFineView(CrystalView):
    def __init__(self, author_id: int, guild_id: str, multa: int):
        super().__init__(timeout=30)
        self.author_id = author_id
        self.guild_id = guild_id
        self.multa = multa

    @discord.ui.button(label="Pagar Multa", style=discord.ButtonStyle.success, emoji="💎")
    async def pagar(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("❌ Só quem errou pode pagar.", ephemeral=True)

        user_data = await economy.find_one({"user_id": interaction.user.id})
        saldo = user_data.get("wallet", 0) if user_data else 0

        if saldo < self.multa:
            await counting_collection.update_one(
                {"guild_id": self.guild_id},
                {"$set": {"current_number": 0}},
            )
            for item in self.children:
                item.disabled = True  # type: ignore
            return await interaction.response.edit_message(
                content=(
                    "❌ Você não possui rubis suficientes para pagar a multa.\n"
                    "A contagem voltou para **0**."
                ),
                embed=None,
                view=self,
            )

        await economy.update_one(
            {"user_id": interaction.user.id},
            {"$inc": {"wallet": -self.multa}},
            upsert=True,
        )

        config = await counting_collection.find_one_and_update(
            {"guild_id": self.guild_id},
            {"$inc": {"fine": 100}},
            return_document=True,
        )
        numero_atual = config.get("current_number", 0) if config else 0

        for item in self.children:
            item.disabled = True  # type: ignore
        await interaction.response.edit_message(
            content=(
                f"✅ Multa paga com sucesso!\n"
                f"💎 -{self.multa:,} rubis\n\n"
                f"A contagem continua do número **{numero_atual}**."
            ).replace(",", "."),
            embed=None,
            view=self,
        )


class Counting(commands.Cog):
    """「 Contagem 」Sistema de contagem colaborativa com multa em Rubis por erro."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # =========================
    # GRUPO: CONTADOR
    # =========================
    @commands.hybrid_group(
        name="contador",
        description="「 Contagem 」Comandos do sistema de contagem",
        aliases=["contagem", "count", "counting"],
        invoke_without_command=True,
    )
    @not_banned()
    async def contador(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🔢 Sistema de Contagem",
            description=(
                "`/contador configurar <canal>` — Define o canal da contagem 🛡️\n"
                "`/contador info` — Mostra o estado atual da contagem\n"
                "`/contador alterar <numero>` — Ajusta o número atual 🛡️\n"
                "`/contador multa <valor>` — Define o valor da multa por erro 🛡️"
            ),
            color=discord.Color.blue(),
        )
        embed.set_footer(text="🛡️ = Requer permissão de Administrador")
        await ctx.reply(embed=embed, mention_author=False)

    @contador.command(name="configurar", description="「 Contagem 」Define o canal onde a contagem acontece", aliases=["setcount", "setup", "canal"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(canal="O canal de texto onde a contagem será feita")
    @not_banned()
    async def contador_configurar(self, ctx: commands.Context, canal: discord.TextChannel):
        guild_id = str(ctx.guild.id)

        await counting_collection.update_one(
            {"guild_id": guild_id},
            {"$set": {"channel_id": canal.id, "current_number": 0, "fine": 100}},
            upsert=True,
        )

        embed = discord.Embed(
            title="✅ Contagem configurada",
            description=f"O canal de contagem foi definido para {canal.mention}.\nA contagem começa em **1**!",
            color=discord.Color.green(),
        )
        await ctx.reply(embed=embed, mention_author=False)

    @contador.command(name="info", description="「 Contagem 」Mostra as informações da contagem atual", aliases=["countinfo", "ver", "status"])
    @not_banned()
    async def contador_info(self, ctx: commands.Context):
        guild_id = str(ctx.guild.id)
        data = await counting_collection.find_one({"guild_id": guild_id})

        if not data:
            return await ctx.reply(
                "❌ Nenhum canal de contagem configurado neste servidor.\nUse `/contador configurar <canal>` para começar.",
                mention_author=False,
            )

        canal = ctx.guild.get_channel(data["channel_id"])

        embed = discord.Embed(title="🔢 Sistema de Contagem", color=discord.Color.blue())
        embed.add_field(name="📺 Canal", value=canal.mention if canal else "*Canal deletado*", inline=False)
        embed.add_field(name="🔢 Número atual", value=f"`{data.get('current_number', 0)}`", inline=True)
        embed.add_field(name="💎 Multa", value=f"`{data.get('fine', 100)}` rubis", inline=True)
        await ctx.reply(embed=embed, mention_author=False)

    @contador.command(name="alterar", description="「 Contagem 」Altera manualmente o número atual da contagem", aliases=["setcontagem", "set"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(numero="O novo número atual da contagem")
    @not_banned()
    async def contador_alterar(self, ctx: commands.Context, numero: int):
        if numero < 0:
            return await ctx.reply("❌ O número não pode ser negativo.", mention_author=False)

        guild_id = str(ctx.guild.id)
        result = await counting_collection.update_one(
            {"guild_id": guild_id},
            {"$set": {"current_number": numero}},
        )

        if result.matched_count == 0:
            return await ctx.reply(
                "❌ Nenhuma contagem configurada neste servidor. Use `/contador configurar <canal>` primeiro.",
                mention_author=False,
            )

        await ctx.reply(f"✅ Contagem alterada para **{numero}**.", mention_author=False)

    @contador.command(name="multa", description="「 Contagem 」Define o valor da multa cobrada por erro", aliases=["setfine", "fine"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(valor="Novo valor da multa em rubis")
    @not_banned()
    async def contador_multa(self, ctx: commands.Context, valor: int):
        if valor < 0:
            return await ctx.reply("❌ O valor da multa não pode ser negativo.", mention_author=False)

        guild_id = str(ctx.guild.id)
        result = await counting_collection.update_one(
            {"guild_id": guild_id},
            {"$set": {"fine": valor}},
        )

        if result.matched_count == 0:
            return await ctx.reply(
                "❌ Nenhuma contagem configurada neste servidor. Use `/contador configurar <canal>` primeiro.",
                mention_author=False,
            )

        await ctx.reply(f"✅ Multa alterada para **{valor:,}** rubis.".replace(",", "."), mention_author=False)

    # =========================
    # LISTENER DE CONTAGEM
    # =========================
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        guild_id = str(message.guild.id)
        data = await cached_find_one(counting_collection, {"guild_id": guild_id}, ttl=5)
        if not data or message.channel.id != data.get("channel_id"):
            return

        conteudo = message.content.strip()
        if not conteudo.isdigit():
            try:
                await message.add_reaction("❌")
            except discord.HTTPException:
                pass
            return

        numero = int(conteudo)
        esperado = data.get("current_number", 0) + 1

        if numero == esperado:
            await counting_collection.update_one(
                {"guild_id": guild_id},
                {"$set": {"current_number": numero, "last_user": message.author.id}},
            )
            try:
                await message.add_reaction("✔️")
            except discord.HTTPException:
                pass
            return

        try:
            await message.add_reaction("❌")
        except discord.HTTPException:
            pass

        multa = data.get("fine", 100)

        embed = discord.Embed(
            title="🚨 Contagem Quebrada!",
            description=(
                f"{message.author.mention} errou a contagem.\n\n"
                f"🔢 Esperado: **{esperado}**\n"
                f"❌ Recebido: **{numero}**\n\n"
                f"💎 Multa: **{multa}** rubis\n\n"
                f"*Se não tiver saldo suficiente, a contagem volta para **0**.*"
            ),
            color=discord.Color.red(),
        )

        await message.reply(
            embed=embed,
            view=PayFineView(message.author.id, guild_id, multa),
            mention_author=False,
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Counting(bot))
