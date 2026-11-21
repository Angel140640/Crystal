import discord
from discord.ext import commands
import random
from discord import app_commands
from utils.ban_decorator import not_banned
from utils.db import get_ship_rate


class Diversão(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def run_rp_logic(self, ctx: commands.Context, target: discord.Member, action_verb: str, gif_list: list):
        if target.id == ctx.author.id:
            return await ctx.send(f"Ei {ctx.author.mention}, você não pode fazer isso consigo mesmo! Marque alguém.", ephemeral=True)

        gif_url = random.choice(gif_list)

        embed = discord.Embed(
            description=f"{ctx.author.mention} {action_verb} {target.mention}!",
            color=discord.Color.from_rgb(255, 105, 180)
        )
        embed.set_image(url=gif_url)

        await ctx.send(content=target.mention, embed=embed)

    # =========================
    # SHIP (standalone)
    # =========================
    @commands.hybrid_command(name="ship", description="「 Diversão 」Calcula o amor entre duas pessoas!", aliases=["sh", "shippar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario1="Primeiro usuário", usuario2="Segundo usuário (opcional)")
    async def ship(self, ctx: commands.Context, usuario1: discord.User, usuario2: discord.User = None):
        usuario2 = usuario2 or ctx.author

        ids = sorted([usuario1.id, usuario2.id])
        ship_id = f"{ids[0]}_{ids[1]}"

        data = await get_ship_rate.find_one({"ship_id": ship_id})

        if data:
            percent = data["percent"]
        else:
            percent = random.randint(0, 100)
            await get_ship_rate.insert_one({
                "ship_id": ship_id,
                "percent": percent
            })

        progresso = int(percent / 10)
        barra_str = "❤️" * progresso + "🖤" * (10 - progresso)

        if percent < 25:
            msg = "💔 Que pena... nem amizade rola."
        elif percent < 50:
            msg = "😐 Talvez como amigos?"
        elif percent < 75:
            msg = "👀 Tem um clima rolando..."
        elif percent < 90:
            msg = "💖 Um casal perfeito!"
        else:
            msg = "🔥 FOGO NO PARQUINHO! Casem logo!"

        embed = discord.Embed(
            title="💞 Teste de Afinidade",
            description=f"**{usuario1.display_name}** + **{usuario2.display_name}**\n\n**{percent}%** [{barra_str}]\n\n*{msg}*",
            color=discord.Color.fuchsia()
        )
        await ctx.send(embed=embed)

    # =========================
    # CANTADA (standalone)
    # =========================
    @commands.hybrid_command(name="cantada", description="「 Diversão 」Envia uma cantada para um membro.")
    @app_commands.describe(usuario="O alvo da cantada")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def cantada(self, ctx, usuario: discord.User):
        cantadas = [
            f"Ei {usuario.mention}, você não é Wi-Fi, mas sinto uma forte conexão.",
            f"Ei {usuario.mention}, me chama de Google e diz que eu sou tudo o que você procura.",
            f"Ei {usuario.mention}, você não é um tênis, mas eu me amarro em você.",
            f"Ei {usuario.mention}, você não é gravidade, mas me sinto atraído por você.",
            f"Ei {usuario.mention}, você tem um mapa? É que eu me perdi no brilho dos seus olhos.",
            f"Ei {usuario.mention}, se cada vez que eu pensasse em você um pedacinho de mim sumisse… Epa, cadê eu?",
            f"Ei {usuario.mention}, não importa o resultado do jogo, seu sorriso já fez uma goleada no meu coração!",
            f"Ei {usuario.mention}, desejo pra você tudo de bom e de melhor nessa vida: eu.",
            f"Ei {usuario.mention}, você pode me trazer um curativo? É que eu ralei meu joelho caindo de amores por você.",
            f"Ei {usuario.mention}, onde eu deixo o meu currículo pra ser o amor da sua vida?",
            f"Ei {usuario.mention}, estudos mostram que 'agente' junto é erro de gramática, e a gente separado só pode ser um erro do destino. Vamos ficar juntos, bebê!"
        ]
        await ctx.send(random.choice(cantadas))

    # =========================
    # GRUPO: ROLEPLAY
    # =========================
    @commands.hybrid_group(
        name="roleplay",
        description="「 Diversão 」Comandos de roleplay",
        aliases=["rp"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def roleplay(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🎭 Comandos de Roleplay",
            description=(
                "`/roleplay abracar` — Dê um abraço em alguém\n"
                "`/roleplay beijar` — Dê um beijo em alguém\n"
                "`/roleplay cafune` — Faça um cafuné\n"
                "`/roleplay bater` — Dê um tapa em alguém\n"
                "`/roleplay atacar` — Ataque alguém\n"
                "`/roleplay tocaaqui` — Mande um high-five\n"
            ),
            color=discord.Color.from_rgb(255, 105, 180)
        )
        await ctx.reply(embed=embed, mention_author=False)

    @roleplay.command(name="abracar", description="「 Diversão 」Dê um abraço em alguém", aliases=["abraco", "abr", "hug"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario="Quem você quer abraçar?")
    async def rp_abracar(self, ctx: commands.Context, usuario: discord.User):
        gifs = [
            "https://media.tenor.com/8dbY7S_6S64AAAAC/alice-vt.gif",
            "https://i.imgur.com/r9aU2xv.gif"
        ]
        await self.run_rp_logic(ctx, usuario, "deu um abraço em", gifs)

    @roleplay.command(name="beijar", description="「 Diversão 」Dê um beijo em alguém", aliases=["beijo", "bj", "kiss"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario="Quem você quer beijar?")
    async def rp_beijar(self, ctx: commands.Context, usuario: discord.User):
        gifs = ["https://i.imgur.com/lmYid9n.gif", "https://i.imgur.com/i0I99v8.gif"]
        await self.run_rp_logic(ctx, usuario, "beijou", gifs)

    @roleplay.command(name="cafune", description="「 Diversão 」Faça um cafuné", aliases=["cfn", "headpat"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario="Quem vai receber o cafuné?")
    async def rp_cafune(self, ctx: commands.Context, usuario: discord.User):
        gifs = ["https://i.imgur.com/098M3S3.gif"]
        await self.run_rp_logic(ctx, usuario, "fez cafuné em", gifs)

    @roleplay.command(name="bater", description="「 Diversão 」Dê um tapa em alguém", aliases=["bofetada", "btr", "slap"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario="Quem vai levar o tapa?")
    async def rp_bater(self, ctx: commands.Context, usuario: discord.User):
        gifs = ["https://i.imgur.com/m1Sl93h.gif"]
        await self.run_rp_logic(ctx, usuario, "deu um tapa em", gifs)

    @roleplay.command(name="atacar", description="「 Diversão 」Ataque alguém!", aliases=["atq", "atk", "attack"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario="Quem você vai atacar?")
    async def rp_atacar(self, ctx: commands.Context, usuario: discord.User):
        gifs = ["https://i.imgur.com/9vDAnmC.gif"]
        await self.run_rp_logic(ctx, usuario, "atacou", gifs)

    @roleplay.command(name="tocaaqui", description="「 Diversão 」Manda um high-five", aliases=["bate_aqui", "highfive", "toca"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(usuario="Com quem você quer bater na mão?")
    async def rp_tocaaqui(self, ctx: commands.Context, usuario: discord.User):
        gifs = ["https://i.imgur.com/v67399X.gif"]
        await self.run_rp_logic(ctx, usuario, "mandou um toca aqui para", gifs)


async def setup(bot: commands.Bot):
    await bot.add_cog(Diversão(bot))
