import discord
from discord.ext import commands
from discord import app_commands
from datetime import timedelta
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
import re
from utils.db import mod_config, warns


class ConfirmView(CrystalView):
    def __init__(self):
        super().__init__(timeout=30)
        self.value = None

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.green, emoji="✅")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = True
        self.stop()
        await interaction.response.edit_message(content="✅ Confirmado.", view=None)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.red, emoji="❌")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = False
        self.stop()
        await interaction.response.edit_message(content="❌ Cancelado.", view=None)


class Moderação(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def send_log(self, guild, embed):
        data = await mod_config.find_one({"guild_id": guild.id})
        if data and "log_channel" in data:
            channel = guild.get_channel(data["log_channel"])
            if channel:
                await channel.send(embed=embed)

    @commands.hybrid_command(name="setlogs", description="「 Moderação 」Define canal de logs", aliases=["channel_logs", "canal_registros"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(canal="Selecione o canal em que os Logs serão registrados")
    async def setlogs(self, ctx: commands.Context, canal: discord.TextChannel):
        await mod_config.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"log_channel": canal.id}},
            upsert=True
        )
        embed = discord.Embed(
            title="✅ Canal de Logs Definido",
            description=f"Os logs de moderação serão enviados para {canal.mention}.",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @commands.hybrid_command(name="clear", description="「 Moderação 」Apagar mensagens", aliases=["cl_msg", "apagar", "apagar_mensagens"])
    @not_banned()
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(quantidade="Quantidade de mensagens que serão deletadas")
    async def clear(self, ctx: commands.Context, quantidade: int):
        if quantidade < 1 or quantidade > 100:
            return await ctx.reply("❌ Entre 1 e 100 mensagens.", ephemeral=True)
        await ctx.defer(ephemeral=True)
        deleted = await ctx.channel.purge(limit=quantidade)
        embed = discord.Embed(
            title="🧹 Mensagens Apagadas",
            description=f"**{len(deleted)}** mensagens foram removidas do canal.",
            color=discord.Color.blue()
        )
        await ctx.reply(embed=embed, ephemeral=True, delete_after=5)

    @commands.hybrid_command(name="ban", description="「 Moderação 」Banir membro", aliases=["hackban", "banir", "membro_banir"])
    @not_banned()
    @commands.has_permissions(ban_members=True)
    @app_commands.describe(membro="Usuário a ser banido!", motivo="Por quê você está banindo ele?")
    async def ban(self, ctx: commands.Context, membro: discord.Member, *, motivo: str):
        view = ConfirmView()
        msg = await ctx.reply(
            f"⚠️ Tem certeza que deseja banir {membro.mention}?\n**Motivo:** {motivo}",
            view=view, ephemeral=True
        )
        await view.wait()
        if view.value:
            await membro.ban(reason=motivo)
            embed = discord.Embed(title="🔨 Usuário Banido", color=discord.Color.red())
            embed.add_field(name="Usuário", value=f"{membro.mention} (`{membro.id}`)", inline=False)
            embed.add_field(name="Motivo", value=motivo, inline=False)
            embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
            embed.set_thumbnail(url=membro.display_avatar.url)
            embed.timestamp = discord.utils.utcnow()
            await self.send_log(ctx.guild, embed)
            await msg.edit(content="✅ Usuário banido com sucesso.", view=None)

    @commands.hybrid_command(name="unban", description="「 Moderação 」Desbanir usuário", aliases=["desbanir", "membro_desbanir"])
    @not_banned()
    @commands.has_permissions(ban_members=True)
    @app_commands.describe(user_id="ID do usuário a ser desbanido!")
    async def unban(self, ctx: commands.Context, user_id: int):
        user = await self.bot.fetch_user(user_id)
        await ctx.guild.unban(user)
        embed = discord.Embed(
            title="🔓 Usuário Desbanido",
            description=f"**{user}** (`{user.id}`) foi desbanido.",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="mute", description="「 Moderação 」Mutar membro", aliases=["mutar", "silenciar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(membro="Usuário a ser mutado", tempo="Tempo em que ele ficará mutado (ex: 10m, 1h)")
    async def mute(self, ctx: commands.Context, membro: discord.Member, tempo: str):
        unidades = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        match = re.match(r"(\d+)([smhd])", tempo.lower())
        if not match:
            return await ctx.reply("❌ Formato inválido! Use algo como `10s`, `5m` ou `1h`.")
        quantidade = int(match.group(1))
        unidade = match.group(2)
        segundos_totais = quantidade * unidades[unidade]
        if segundos_totais > 2419200:
            return await ctx.reply("❌ O tempo máximo de mute é de 28 dias.")
        duracao = timedelta(seconds=segundos_totais)
        await membro.timeout(duracao)
        embed = discord.Embed(title="🔇 Membro Silenciado", color=discord.Color.orange())
        embed.add_field(name="Usuário", value=membro.mention, inline=True)
        embed.add_field(name="Duração", value=f"**{tempo}**", inline=True)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        log_embed = embed.copy()
        log_embed.title = "🔇 Mute Aplicado"
        await self.send_log(ctx.guild, log_embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="unmute", description="「 Moderação 」Desmutar membro", aliases=["dessilênciar", "membro_dessilênciar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(membro="Usuário a ser desmutado")
    async def unmute(self, ctx: commands.Context, membro: discord.Member):
        await membro.timeout(None)
        embed = discord.Embed(
            title="🔊 Membro Desmutado",
            description=f"{membro.mention} pode falar novamente.",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="kick", description="「 Moderação 」Expulsar membro", aliases=["expulsar", "membro_expulsar"])
    @not_banned()
    @commands.has_permissions(kick_members=True)
    @app_commands.describe(membro="Usuário a ser expulso", motivo="Por quê você está expulsando ele?")
    async def kick(self, ctx: commands.Context, membro: discord.Member, *, motivo: str):
        await membro.kick(reason=motivo)
        embed = discord.Embed(title="👢 Usuário Expulso", color=discord.Color.orange())
        embed.add_field(name="Usuário", value=f"{membro.mention} (`{membro.id}`)", inline=False)
        embed.add_field(name="Motivo", value=motivo, inline=False)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, embed)
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="warn", description="「 Moderação 」Avisar membro", aliases=["avisar", "membro_avisar"])
    @not_banned()
    @app_commands.describe(membro="Usuário a ser avisado!", motivo="Por quê você está avisando ele?")
    async def warn(self, ctx: commands.Context, membro: discord.Member, *, motivo: str):
        await warns.update_one(
            {"guild_id": ctx.guild.id, "user_id": membro.id},
            {"$push": {"warns": motivo}},
            upsert=True
        )
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})
        total_warns = len(data.get("warns", [])) if data else 1
        embed = discord.Embed(title="⚠️ Aviso Aplicado", color=discord.Color.yellow())
        embed.add_field(name="Usuário", value=membro.mention, inline=True)
        embed.add_field(name="Total de Warns", value=f"**{total_warns}**", inline=True)
        embed.add_field(name="Motivo", value=motivo, inline=False)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="unwarn", description="「 Moderação 」Remover último warn", aliases=["remover_aviso", "desavisar", "membro_desavisar"])
    @not_banned()
    @app_commands.describe(membro="Usuário a ser desavisado!")
    async def unwarn(self, ctx: commands.Context, membro: discord.Member):
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})
        if data and data.get("warns"):
            data["warns"].pop()
            await warns.update_one({"_id": data["_id"]}, {"$set": {"warns": data["warns"]}})
            embed = discord.Embed(
                title="✅ Warn Removido",
                description=f"O último warn de {membro.mention} foi removido.\nWarns restantes: **{len(data['warns'])}**",
                color=discord.Color.green()
            )
            await ctx.reply(embed=embed)
        else:
            await ctx.reply(f"❌ {membro.mention} não possui warns.")

    @commands.hybrid_command(name="warnlista", description="「 Moderação 」Lista warns do usuário", aliases=["listwarn", "lista_avisos", "lista_warns"])
    @not_banned()
    @app_commands.describe(membro="Mostrar a lista do usuário")
    async def warnlista(self, ctx: commands.Context, membro: discord.Member):
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})
        embed = discord.Embed(title=f"📋 Warns de {membro.display_name}", color=discord.Color.yellow())
        embed.set_thumbnail(url=membro.display_avatar.url)
        if data and data.get("warns"):
            lista = "\n".join([f"`{i+1}.` {w}" for i, w in enumerate(data["warns"])])
            embed.description = lista
            embed.set_footer(text=f"Total: {len(data['warns'])} warn(s)")
        else:
            embed.description = f"{membro.mention} não possui warns."
            embed.color = discord.Color.green()
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="slowmode", description="「 Moderação 」Define o modo lento do canal", aliases=["modolento", "slow"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(tempo="Tempo em segundos (0 para desativar)")
    async def slowmode(self, ctx: commands.Context, tempo: int):
        if tempo < 0 or tempo > 21600:
            return await ctx.reply("❌ O tempo deve ser entre 0 e 21600 segundos (6 horas).", ephemeral=True)
        await ctx.channel.edit(slowmode_delay=tempo)
        if tempo == 0:
            await ctx.reply("✅ Modo lento desativado.")
        else:
            await ctx.reply(f"✅ Modo lento definido para `{tempo}` segundos.")

    @commands.hybrid_command(name="lock", description="「 Moderação 」Tranca o canal atual", aliases=["trancar"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    async def lock(self, ctx: commands.Context):
        overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
        if overwrite.send_messages is False:
            return await ctx.reply("❌ Este canal já está trancado.", ephemeral=True)
        overwrite.send_messages = False
        await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
        embed = discord.Embed(title="🔒 Canal Trancado", description="Este canal foi trancado por um moderador.", color=discord.Color.red())
        await ctx.reply(embed=embed)

    @commands.hybrid_command(name="unlock", description="「 Moderação 」Destranca o canal atual", aliases=["destrancar"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    async def unlock(self, ctx: commands.Context):
        overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
        if overwrite.send_messages is True or overwrite.send_messages is None:
            return await ctx.reply("❌ Este canal já está destrancado.", ephemeral=True)
        overwrite.send_messages = True
        await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
        embed = discord.Embed(title="🔓 Canal Destrancado", description="Este canal foi destrancado por um moderador.", color=discord.Color.green())
        await ctx.reply(embed=embed)


async def setup(bot):
    await bot.add_cog(Moderação(bot))
