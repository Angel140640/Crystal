
## Fase 6 — componentes de interface

A versão 0.6 adiciona os modelos iniciais `View`, `Button`, `Select`, `SelectOption`,
`Modal` e `TextInput`. `InteractionResponse.send_message(..., view=...)`,
`edit_message(..., view=...)`, `Interaction.edit_original_response(..., view=...)`
e `InteractionResponse.send_modal(...)` serializam os payloads da API.

`View.dispatch(interaction)` e `Modal.dispatch(interaction)` permitem despachar
callbacks quando a aplicação recebe os eventos correspondentes. O registro
persistente/global de Views e o roteamento automático dos eventos do Gateway
continuam pendentes; esta fase ainda não é substituta completa de `discord.ui`.
