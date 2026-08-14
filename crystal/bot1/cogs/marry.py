import discord
from discord.ext import commands
from discord import app_commands
from typing import Optional
from datetime import datetime
from utils.db import cartinhas, casamentos
from utils.ban_decorator import not_banned


class Casamento(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # =========================
    # GRUPO: CASAMENTO
    # =========================
    @commands.hybrid_group(
        name="casamento",
        description="「 Casamento 」Comandos de casamento",
        aliases=["marry", "amor", "love"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def casamento(self, ctx: commands.Context):
        embed = discord.Embed(
            title="💍 Comandos de Casamento",
            description=(
                "`/casamento cartinha` — Envie uma cartinha de amor\n"
                "`/casamento pedir` — Peça alguém em casamento\n"
                "`/casamento aceitar` — Aceite um pedido de casamento\n"
                "`/casamento divorciar` — Termine seu casamento\n"
                "`/casamento info` — Veja seu status amoroso\n"
            ),
            color=discord.Color.from_rgb(255, 105, 180)
        )
        await ctx.reply(embed=embed, mention_author=False)

    @casamento.command(name="cartinha", description="「 Casamento 」Envia uma cartinha de amor para alguém")
    @app_commands.describe(
        usuario="O usuário que vai receber a cartinha de amor",
        cartinha="A mensagem de amor que você quer enviar",
        anonimo="Defina se o envio será anônimo ou não (Padrão: True)"
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def casamento_cartinha(
        self,
        ctx: commands.Context,
        usuario: discord.User,
        *,
        cartinha: str,
        anonimo: Optional[bool] = True
    ):
        if usuario.id == ctx.author.id:
            return await ctx.send("❌ Você não pode enviar uma cartinha para si mesmo!", ephemeral=True)
        if usuario.bot:
            return await ctx.send("❌ Bots não têm sentimentos... Envie para um usuário real!", ephemeral=True)

        embed = discord.Embed(
            title="💖 Uma Cartinha de Amor Chegou!",
            description=cartinha,
            color=discord.Color.from_rgb(255, 105, 180)
        )
        embed.set_thumbnail(url="https://i.imgur.com/7S8YgO0.png")

        if anonimo:
            embed.set_footer(text="Enviado por: Alguém anônimo 🤫")
        else:
            embed.set_footer(text=f"Enviado por: {ctx.author.display_name} ✨", icon_url=ctx.author.display_avatar.url)

        try:
            await usuario.send(embed=embed)

            await cartinhas.insert_one({
                "remetente_id": ctx.author.id,
                "destinatario_id": usuario.id,
                "mensagem": cartinha,
                "anonimo": anonimo,
                "data_envio": datetime.utcnow()
            })

            await ctx.send("💌 Sua cartinha foi enviada com sucesso!", ephemeral=True)
        except discord.Forbidden:
            await ctx.send("❌ Não consegui enviar. O usuário está com as DMs fechadas!", ephemeral=True)

    @casamento.command(name="pedir", description="「 Casamento 」Peça o amor da sua vida em casamento!")
    @app_commands.describe(usuario="Quem você deseja pedir em casamento?")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def casamento_pedir(self, ctx: commands.Context, usuario: discord.User):
        if usuario.id == ctx.author.id:
            return await ctx.send("❌ Você não pode se casar consigo mesmo!", ephemeral=True)
        if usuario.bot:
            return await ctx.send("❌ Você não pode se casar com um bot!", ephemeral=True)

        ja_casado = await casamentos.find_one({
            "$or": [{"user1_id": ctx.author.id}, {"user2_id": ctx.author.id}]
        })
        if ja_casado:
            return await ctx.send("❌ Você já está casado! Divorcie-se primeiro.", ephemeral=True)

        alvo_casado = await casamentos.find_one({
            "$or": [{"user1_id": usuario.id}, {"user2_id": usuario.id}]
        })
        if alvo_casado:
            return await ctx.send(f"❌ {usuario.mention} já está casado(a) com outra pessoa!", ephemeral=True)

        await casamentos.update_one(
            {"user1_id": ctx.author.id},
            {"$set": {"proposta_para": usuario.id, "data_proposta": datetime.utcnow()}},
            upsert=True
        )

        embed = discord.Embed(
            title="💍 Pedido de Casamento!",
            description=f"{usuario.mention}, você aceita se casar com {ctx.author.mention}?\n\nUse `/casamento aceitar` para dizer SIM!",
            color=discord.Color.gold()
        )
        await ctx.send(content=usuario.mention, embed=embed)

    @casamento.command(name="aceitar", description="「 Casamento 」Aceite o pedido de casamento que lhe foi feito.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def casamento_aceitar(self, ctx: commands.Context):
        proposta = await casamentos.find_one({"proposta_para": ctx.author.id})

        if not proposta:
            return await ctx.send("❌ Ninguém te pediu em casamento recentemente.", ephemeral=True)

        user1_id = proposta["user1_id"]
        user1 = ctx.guild.get_member(user1_id) or await self.bot.fetch_user(user1_id)

        await casamentos.update_one(
            {"user1_id": user1_id},
            {
                "$set": {
                    "user2_id": ctx.author.id,
                    "data_casamento": datetime.utcnow()
                },
                "$unset": {"proposta_para": "", "data_proposta": ""}
            }
        )

        embed = discord.Embed(
            title="🎉 VIVAM OS NOIVOS! 🎉",
            description=f"💖 {user1.mention} e {ctx.author.mention} agora estão oficialmente **casados**!",
            color=discord.Color.green()
        )
        embed.set_image(url="https://i.imgur.com/B9OOnOo.gif")
        await ctx.send(embed=embed)

    @casamento.command(name="divorciar", description="「 Casamento 」Termine o seu casamento atual.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def casamento_divorciar(self, ctx: commands.Context):
        casamento = await casamentos.find_one({
            "$or": [{"user1_id": ctx.author.id}, {"user2_id": ctx.author.id}]
        })

        if not casamento or "user2_id" not in casamento:
            return await ctx.send("❌ Você não está casado com ninguém atualmente.", ephemeral=True)

        parceiro_id = casamento["user2_id"] if casamento["user1_id"] == ctx.author.id else casamento["user1_id"]
        parceiro = ctx.guild.get_member(parceiro_id) or await self.bot.fetch_user(parceiro_id)

        await casamentos.delete_one({"_id": casamento["_id"]})

        embed = discord.Embed(
            title="💔 Fim da Linha...",
            description=f"O casamento entre {ctx.author.mention} e {parceiro.mention} chegou ao fim. O amor às vezes acaba... 😢",
            color=discord.Color.red()
        )
        await ctx.send(embed=embed)

    @casamento.command(name="info", description="「 Casamento 」Veja o seu status amoroso ou o de outro usuário.")
    @app_commands.describe(usuario="Usuário para checar o perfil (Opcional)")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def casamento_info(self, ctx: commands.Context, usuario: Optional[discord.User] = None):
        alvo = usuario or ctx.author

        casamento = await casamentos.find_one({
            "$or": [{"user1_id": alvo.id}, {"user2_id": alvo.id}]
        })

        cartinhas_enviadas = await cartinhas.count_documents({"remetente_id": alvo.id})
        cartinhas_recebidas = await cartinhas.count_documents({"destinatario_id": alvo.id})

        embed = discord.Embed(
            title=f"💓 Perfil Amoroso de {alvo.display_name}",
            color=discord.Color.purple()
        )
        embed.set_thumbnail(url=alvo.display_avatar.url)

        if casamento and "user2_id" in casamento:
            parceiro_id = casamento["user2_id"] if casamento["user1_id"] == alvo.id else casamento["user1_id"]
            parceiro = ctx.guild.get_member(parceiro_id) or await self.bot.fetch_user(parceiro_id)

            data_casorio = casamento["data_casamento"].strftime("%d/%m/%Y")
            embed.add_field(name="💍 Status", value=f"Casado(a) com {parceiro.mention}", inline=False)
            embed.add_field(name="📅 Casados desde", value=data_casorio, inline=True)
        else:
            embed.add_field(name="💍 Status", value="Solteiro(a) e na pista! 👀", inline=False)

        embed.add_field(name="💌 Cartinhas Enviadas", value=f"`{cartinhas_enviadas}`", inline=True)
        embed.add_field(name="📥 Cartinhas Recebidas", value=f"`{cartinhas_recebidas}`", inline=True)

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Casamento(bot))
