"""
Handler global de erros.

Pega qualquer falha em qualquer comando — prefixo, híbrido ou barra —
em qualquer cog do bot, e responde com uma mensagem padronizada com o
código do erro (ver utils/erros.py), em vez de deixar o Discord mostrar
um erro cru ou o bot simplesmente não responder nada.

Erros de botões/selects/modais são tratados à parte, pela CrystalView
em utils/base_view.py (cada View precisa herdar dela).
"""
import discord
from discord.ext import commands
from discord import app_commands

from utils.erros import registrar, mensagem_usuario


class ErrorHandler(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # Comandos de barra "puros" (não híbridos) não passam por
        # on_command_error — só pelo tree. Registra os dois caminhos.
        bot.tree.on_error = self.on_app_command_error

    async def _responder(self, destino, codigo: str, incidente: str):
        texto = mensagem_usuario(codigo, incidente)
        try:
            if isinstance(destino, discord.Interaction):
                if destino.response.is_done():
                    await destino.followup.send(texto, ephemeral=True)
                else:
                    await destino.response.send_message(texto, ephemeral=True)
            else:  # commands.Context
                await destino.reply(texto, mention_author=False)
        except discord.HTTPException:
            pass  # não tem mais nada a fazer se nem isso for possível

    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        # Comando digitado errado no prefixo não precisa virar um "erro"
        # visível — só ignora, como a maioria dos bots faz.
        if isinstance(error, commands.CommandNotFound):
            return

        # CommandInvokeError/HybridCommandError embrulham a exceção real —
        # desembrulha pra classificar certo.
        original = getattr(error, "original", error)

        codigo, incidente = await registrar(
            self.bot,
            f"comando '{ctx.command}'",
            original,
            extra={
                "user_id": ctx.author.id,
                "guild_id": ctx.guild.id if ctx.guild else None,
            },
        )
        await self._responder(ctx, codigo, incidente)

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        original = getattr(error, "original", error)
        nome = interaction.command.qualified_name if interaction.command else "desconhecido"

        codigo, incidente = await registrar(
            self.bot,
            f"comando de barra '/{nome}'",
            original,
            extra={
                "user_id": interaction.user.id,
                "guild_id": interaction.guild_id,
            },
        )
        await self._responder(interaction, codigo, incidente)


async def setup(bot):
    await bot.add_cog(ErrorHandler(bot))
