from utils.db import perfil, economy, titulos_loja
import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageChops
import aiohttp
import io
import random
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from discord import app_commands

TITULOS_FIXOS = [
    {"nome": "Dono do pedaco", "preco": 3000, "chance": 3},
    {"nome": "Mestre do desastre", "preco": 3000, "chance": 3},
    {"nome": "Eu sou a Lei", "preco": 3000, "chance": 3},
    {"nome": "ABU", "preco": 3000, "chance": 3},
    {"nome": "RAWR", "preco": 3000, "chance": 3},
    {"nome": "So na boa UwU", "preco": 3000, "chance": 3},
    {"nome": "Sangue de Jesus tem PODEEEEEER", "preco": 3000, "chance": 3},
    {"nome": "Absolute Cinema", "preco": 3000, "chance": 3},
    {"nome": "Bug no Sistema", "preco": 3000, "chance": 3},
    {"nome": "Programador", "preco": 3000, "chance": 3},
    {"nome": "Seloko num compensa", "preco": 3000, "chance": 3},
    {"nome": "Um soco so", "preco": 3000, "chance": 3},
    {"nome": "Complo puque quis", "preco": 3000, "chance": 3},
    {"nome": "La ele", "preco": 3000, "chance": 3},
    {"nome": "Inimigo da Lógica", "preco": 3000, "chance": 3},
    {"nome": "Vai na fe", "preco": 3000, "chance": 3},
    {"nome": "NOOOOSSSAAAA", "preco": 3000, "chance": 3},
    {"nome": "Ze da manga", "preco": 3000, "chance": 3},
    {"nome": "Dinossauro, RAAAAAAAAAAAAWR", "preco": 3000, "chance": 3},
    {"nome": "Chapeu de palha", "preco": 3000, "chance": 3},
    {"nome": "Dark", "preco": 5000, "chance": 5.71},
    {"nome": "Angel", "preco": 5000, "chance": 5.71},
    {"nome": "Player", "preco": 5000, "chance": 5.71},
    {"nome": "Nyc", "preco": 5000, "chance": 5.71},
    {"nome": "nubio", "preco": 5000, "chance": 5.71},
    {"nome": "Desconhecido", "preco": 5000, "chance": 5.71},
    {"nome": "arc4NG3Lane", "preco": 5000, "chance": 5.71},
    {"nome": "Premium", "preco": 1, "chance": 0},
    {"nome": "Desenvolvedor da Crystal", "preco": 1, "chance": 0},
    {"nome": "Papai", "preco": 1, "chance": 0},
]

for i in range(1, 20):
    TITULOS_FIXOS.append({"nome": f"title-{i}", "preco": 3000, "chance": 3})

for i in range(20, 27):
    TITULOS_FIXOS.append({"nome": f"title-{i}", "preco": 5000, "chance": 5.71})

for i in range(27, 30):
    TITULOS_FIXOS.append({"nome": f"title-{i}", "preco": 5000, "chance": 0})


async def gerar_loja_rotativa():
    candidatos = []
    pesos = []

    for titulo in TITULOS_FIXOS:
        if titulo["chance"] > 0:
            candidatos.append(titulo)
            pesos.append(titulo["chance"])

    if not candidatos:
        return []

    escolhidos = random.choices(candidatos, weights=pesos, k=5)
    resultado = []
    nomes_vistos = set()

    for t in escolhidos:
        if t["nome"] not in nomes_vistos:
            nomes_vistos.add(t["nome"])
            estoque_data = await titulos_loja.find_one({"nome": t["nome"]})

            if not estoque_data:
                await titulos_loja.insert_one({"nome": t["nome"], "estoque": 5})
                estoque = 5
            else:
                estoque = estoque_data["estoque"]

            if estoque > 0:
                resultado.append({"nome": t["nome"], "preco": t["preco"], "estoque": estoque})

    return resultado


class LojaView(CrystalView):
    def __init__(self, ctx, titulos):
        super().__init__(timeout=60)
        self.ctx = ctx
        self.titulos = titulos
        self.pagina = 0
        self.por_pagina = 5

    async def gerar_embed(self):
        inicio = self.pagina * self.por_pagina
        fim = inicio + self.por_pagina
        pagina_titulos = self.titulos[inicio:fim]

        user_data = await economy.find_one({"user_id": self.ctx.author.id})
        wallet = user_data.get("wallet", 0) if user_data else 0

        embed = discord.Embed(
            title="🛒 Loja Rotativa de Títulos",
            description=f"💎 Sua carteira: **{wallet:,} Rubis**",
            color=discord.Color.purple()
        )

        for titulo in pagina_titulos:
            embed.add_field(
                name=f"🏷️ {titulo['nome']}",
                value=f"💰 Preço: **{titulo['preco']:,}** Rubis\n📦 Estoque: **{titulo['estoque']}**",
                inline=False
            )

        total_pages = max(1, (len(self.titulos) + self.por_pagina - 1) // self.por_pagina)
        embed.set_footer(text=f"Página {self.pagina + 1}/{total_pages} • Use /titulo comprar <nome> para comprar")
        return embed

    @discord.ui.button(label="⬅️ Anterior", style=discord.ButtonStyle.grey)
    async def anterior(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)
        if self.pagina > 0:
            self.pagina -= 1
            embed = await self.gerar_embed()
            await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Próxima ➡️", style=discord.ButtonStyle.grey)
    async def proximo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)
        if (self.pagina + 1) * self.por_pagina < len(self.titulos):
            self.pagina += 1
            embed = await self.gerar_embed()
            await interaction.response.edit_message(embed=embed, view=self)


class Perfil(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # =========================
    # GRUPO: PERFIL
    # =========================
    @commands.hybrid_group(
        name="perfil",
        description="「 Perfil 」Comandos de perfil",
        aliases=["profile", "prf", "pfl"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Usuário de quem você deseja ver o perfil!")
    async def perfil_group(self, ctx: commands.Context, membro: discord.User = None):
        await self.perfil_ver(ctx, membro=membro)

    @perfil_group.command(name="ver", description="「 Perfil 」Veja o seu perfil!", aliases=["show", "mostrar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Usuário de quem você deseja ver o perfil!")
    async def perfil_ver(self, ctx: commands.Context, membro: discord.User = None):
        # 1. Garante o autor se ninguém for mencionado
        membro = membro or ctx.author

        # 2. Se estiver em um servidor, tenta converter o User para Member para pegar cargos
        if ctx.guild and isinstance(membro, discord.User):
            # Tenta buscar o membro dentro do servidor atual
            membro_guild = ctx.guild.get_member(membro.id) or await ctx.guild.fetch_member(membro.id).catch(lambda _: None)
            if membro_guild:
                membro = membro_guild

        # 3. Trata o guild_id para evitar o erro em DMs
        guild_id = ctx.guild.id if ctx.guild else None

        # Busca no banco de dados (ajuste se seu banco exigir guild_id obrigatório)
        data = await perfil.find_one({"guild_id": guild_id, "user_id": membro.id}) if guild_id else None

        bio = data.get("bio", "Use `/perfil sobremim` para definir uma bio.") if data else "Use `/perfil sobremim` para definir uma bio."
        titulo_equipado = data.get("titulo", "Nenhum") if data else "Nenhum"

        # 4. Define a cor com segurança (se for Member e tiver cargo, usa a cor. Se for DM ou User, usa azul)
        if hasattr(membro, "top_role") and membro.top_role.color.value != 0:
            cor_membro = membro.top_role.color
        else:
            cor_membro = discord.Color.blue()
            
        rgb = cor_membro.to_rgb()

        try:
            cristal = Image.open("images/crystal.png").convert("RGBA")
            overlay = Image.new("RGBA", cristal.size, rgb + (255,))
            cristal_colorido = ImageChops.multiply(cristal, overlay)

            buffer = io.BytesIO()
            cristal_colorido.save(buffer, format="PNG")
            buffer.seek(0)
            file = discord.File(buffer, filename="cristal_perfil.png")

        except FileNotFoundError:
            return await ctx.reply("❌ Erro: O arquivo `crystal.png` não foi encontrado.")
        except Exception as e:
            return await ctx.reply(f"❌ Erro ao processar imagem: `{e}`")

        embed = discord.Embed(
            title=f"👤 Perfil de {membro.name}",
            description=f"{bio}\n\n**🏆 Título Equipado:** `{titulo_equipado}`",
            color=cor_membro
        )
        
        if membro.display_avatar:
            embed.set_thumbnail(url=membro.display_avatar.url)

        embed.set_image(url="attachment://cristal_perfil.png")
        embed.set_footer(text=f"ID do usuário: {membro.id}")

        await ctx.reply(file=file, embed=embed)

    @perfil_group.command(name="sobremim", description="「 Perfil 」Altere o texto no seu perfil", aliases=["bio", "sb", "about"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(bio="Escolha o texto no seu 'perfil' (máx. 200 caracteres)")
    async def perfil_sobremim(self, ctx, *, bio: str):
        if len(bio) > 200:
            return await ctx.reply("❌ Máximo 200 caracteres.")
        await perfil.update_one(
            {"guild_id": ctx.guild.id, "user_id": ctx.author.id},
            {"$set": {"bio": bio}},
            upsert=True
        )
        await ctx.reply("✅ Bio atualizada!")

    # =========================
    # GRUPO: TITULO
    # =========================
    @commands.hybrid_group(
        name="titulo",
        description="「 Perfil 」Comandos de título",
        aliases=["title", "titulos"],
        invoke_without_command=True
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def titulo(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🏷️ Comandos de Título",
            description=(
                "`/titulo loja` — Ver a loja de títulos\n"
                "`/titulo comprar <nome>` — Comprar um título\n"
                "`/titulo equipar <nome>` — Equipar um título\n"
            ),
            color=discord.Color.purple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @titulo.command(name="loja", description="「 Perfil 」Veja a loja de Títulos", aliases=["store", "shop", "ver"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def titulo_loja(self, ctx):
        titulos = await gerar_loja_rotativa()
        if not titulos:
            return await ctx.reply("❌ Nenhum título disponível no momento.")
        view = LojaView(ctx, titulos)
        embed = await view.gerar_embed()
        await ctx.reply(embed=embed, view=view)

    @titulo.command(name="comprar", description="「 Perfil 」Compre o título disponível na Loja!", aliases=["buy", "pagar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do título a ser comprado")
    async def titulo_comprar(self, ctx, *, nome: str):
        titulo_base = next((t for t in TITULOS_FIXOS if t["nome"] == nome), None)
        if not titulo_base:
            return await ctx.reply("❌ Esse título não existe.")

        estoque_data = await titulos_loja.find_one({"nome": nome})
        if not estoque_data or estoque_data["estoque"] <= 0:
            return await ctx.reply("❌ Esse título está esgotado ou não está na loja no momento.")

        user_data = await economy.find_one({"user_id": ctx.author.id})
        if not user_data or user_data.get("wallet", 0) < titulo_base["preco"]:
            return await ctx.reply(f"❌ Dinheiro insuficiente. Você precisa de **{titulo_base['preco']:,}** 💎 Rubis.")

        perfil_data = await perfil.find_one({"guild_id": ctx.guild.id, "user_id": ctx.author.id})
        if perfil_data and nome in perfil_data.get("titulos_desbloqueados", []):
            return await ctx.reply("❌ Você já possui esse título.")

        await economy.update_one({"user_id": ctx.author.id}, {"$inc": {"wallet": -titulo_base["preco"]}})
        await titulos_loja.update_one({"nome": nome}, {"$inc": {"estoque": -1}})
        await perfil.update_one(
            {"guild_id": ctx.guild.id, "user_id": ctx.author.id},
            {"$addToSet": {"titulos_desbloqueados": nome}},
            upsert=True
        )
        await ctx.reply(f"✅ Você comprou o título **{nome}**! Use `/titulo equipar {nome}` para equipá-lo.")

    @titulo.command(name="equipar", description="「 Perfil 」Equipe os seus títulos disponíveis", aliases=["equip", "usar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do título que você quer equipar")
    async def titulo_equipar(self, ctx, *, nome: str):
        data = await perfil.find_one({"guild_id": ctx.guild.id, "user_id": ctx.author.id})
        if not data or "titulos_desbloqueados" not in data:
            return await ctx.reply("❌ Você não possui títulos. Compre um com `/titulo comprar`!")
        if nome not in data["titulos_desbloqueados"]:
            return await ctx.reply("❌ Você não possui este título.")
        await perfil.update_one(
            {"guild_id": ctx.guild.id, "user_id": ctx.author.id},
            {"$set": {"titulo": nome}}
        )
        await ctx.reply(f"✅ Título **{nome}** equipado com sucesso!")


async def setup(bot):
    await bot.add_cog(Perfil(bot))
