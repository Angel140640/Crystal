"""
Handler global de erros.

Pega qualquer falha em qualquer comando — prefixo, híbrido ou barra —
em qualquer cog do bot, e responde com uma mensagem padronizada com o
código do erro (ver utils/erros.py), em vez de deixar o Discord mostrar
um erro cru ou o bot simplesmente não responder nada.

Erros DENTRO do callback de um botão/select (uma exceção acontece
enquanto o bot está processando o clique) são tratados à parte, pela
CrystalView em utils/base_view.py (cada View precisa herdar dela).

Já esse arquivo aqui cobre outro caso, de forma global — sem precisar
que nenhuma View herde de nada: quando alguém clica num botão ou
seleciona uma opção e o bot simplesmente NÃO responde nada (a view
expirou e foi descartada da memória, o bot reiniciou e perdeu a view,
etc). Nesse caso o Discord mostra pro usuário aquele erro genérico de
"a interação falhou" / "o aplicativo não respondeu" — a gente intercepta
isso e manda a nossa própria mensagem no lugar.
"""
import asyncio

import discord
from discord.ext import commands
from discord import app_commands

from utils.erros import registrar, mensagem_usuario

# Quanto tempo esperar, depois de um clique em botão/select, antes de
# assumir que ninguém vai responder. Discord dá só 3s de prazo real;
# 2.5s deixa folga suficiente pra uma view normal responder primeiro,
# sem correr risco de a gente responder em cima de uma resposta válida.
ESPERA_FALLBACK_COMPONENTE = 2.5

MENSAGEM_INTERACAO_SUMIDA = (
    "⏰ **Essa interação expirou!** Execute o comando novamente."
)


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

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        """
        Dispara pra QUALQUER interação, mesmo as que nenhuma view vai
        pegar. Só nos importa clique em botão ou seleção de menu
        (discord.InteractionType.component cobre os dois).
        """
        if interaction.type is not discord.InteractionType.component:
            return

        await asyncio.sleep(ESPERA_FALLBACK_COMPONENTE)

        # Se algum código (View, callback, etc) já respondeu dentro do
        # prazo, não faz nada — isso aqui é só o plano B.
        if interaction.response.is_done():
            return

        try:
            await interaction.response.send_message(MENSAGEM_INTERACAO_SUMIDA, ephemeral=True)
        except discord.HTTPException:
            pass  # a interação pode já ter expirado de verdade nesse ponto


async def setup(bot):
    await bot.add_cog(ErrorHandler(bot))
