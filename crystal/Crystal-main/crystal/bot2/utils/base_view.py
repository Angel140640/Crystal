"""
View base reutilizável.

Qualquer View do bot que herdar disso ganha de graça:
1. Quando o tempo dela acaba (timeout), os botões/menus da mensagem
   original são desativados silenciosamente (sem editar o conteúdo nem
   mandar mensagem nenhuma — só fica com aparência de "desligado"). O
   aviso de "essa interação expirou" só aparece depois, ephemeral, se
   alguém realmente clicar num botão morto (isso é feito globalmente
   em cogs/error_handler.py, não aqui).
2. Se o callback de um botão/select/modal quebrar, mostra a mesma
   mensagem de erro padronizada (com código) que os comandos normais
   mostram, em vez de nada acontecer ou o Discord mostrar erro cru.

Uso: troque `class MinhaView(discord.ui.View):` por
`class MinhaView(CrystalView):`. Se sua view sobrescreve
`interaction_check`, chame `await super().interaction_check(interaction)`
no começo dela pra continuar capturando a mensagem original.

Se a view for enviada via `interaction.response.edit_message(view=...)`
(substituindo uma view em uma mensagem já existente), o discord.py não
associa a mensagem automaticamente — nesse caso, define manualmente
antes de editar: `view.message = interaction.message`.
"""
import discord

from utils.erros import registrar, mensagem_usuario


class CrystalView(discord.ui.View):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.message: discord.Message = getattr(self, "message", None)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.message is None:
            self.message = interaction.message
        return True

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True

        if self.message is None:
            return

        try:
            # Só desativa os componentes — sem editar content/embed, sem
            # avisar nada. O aviso de expiração só aparece se alguém de
            # fato clicar depois (ephemeral, tratado no error_handler.py).
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass  # mensagem já apagada, sem permissão pra editar, etc.

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        local = f"componente '{getattr(item, 'custom_id', None) or item.__class__.__name__}'"
        codigo, incidente = await registrar(
            interaction.client,
            local,
            error,
            extra={"user_id": interaction.user.id, "guild_id": interaction.guild_id},
        )
        texto = mensagem_usuario(codigo, incidente)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(texto, ephemeral=True)
            else:
                await interaction.response.send_message(texto, ephemeral=True)
        except discord.HTTPException:
            pass
