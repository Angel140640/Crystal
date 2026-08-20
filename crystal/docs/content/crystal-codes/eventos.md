---
title: "Crystal Codes — Eventos"
description: "Referência completa de todos os eventos que uma Faceta pode escutar com 'quando', com os parâmetros disponíveis em cada um."
---

# ⚡ Eventos

Um evento é declarado dentro de uma [Faceta](/docs/crystal-codes/facetas)
com `quando nome_do_evento(parametros) { ... }`. Assim que o evento
acontecer no seu servidor, o bloco roda — recebendo os dados do que
aconteceu prontos pra usar.

```cc
quando membro_entrou(membro) {
    enviar(canal: "#geral", texto: "Bem-vindo(a), {membro.mencao}!")
}
```

## 👤 Membros

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `membro_entrou` | `membro` | alguém entra no servidor |
| `membro_saiu` | `membro` | alguém sai (ou é removido) do servidor |
| `membro_banido` | `membro, motivo` | um membro é banido |
| `membro_desbanido` | `membro` | um banimento é revertido |
| `membro_mutado` | `membro, duracao, motivo` | um timeout/mute é aplicado |
| `membro_desmutado` | `membro` | um timeout/mute termina ou é removido |
| `membro_atualizado` | `membro, mudancas` | apelido, avatar de servidor ou status muda |
| `membro_subiu_nivel` | `membro, nivel` | o sistema de XP sobe o nível de alguém |
| `aniversario_de_entrada` | `membro, anos` | se completam X anos desde que o membro entrou |

## 💬 Mensagens e reações

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `mensagem_enviada` | `mensagem` | qualquer mensagem é enviada num canal de texto |
| `mensagem_editada` | `mensagem, texto_antigo` | uma mensagem é editada |
| `mensagem_apagada` | `mensagem` | uma mensagem é apagada |
| `reacao_adicionada` | `reacao, membro` | alguém reage a uma mensagem |
| `reacao_removida` | `reacao, membro` | alguém remove uma reação |

## 🎭 Cargos e canais

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `cargo_adicionado` | `membro, cargo` | um cargo é atribuído a alguém |
| `cargo_removido` | `membro, cargo` | um cargo é retirado de alguém |
| `cargo_criado` | `cargo` | um cargo novo é criado no servidor |
| `cargo_apagado` | `cargo` | um cargo é excluído |
| `canal_criado` | `canal` | um canal novo é criado |
| `canal_apagado` | `canal` | um canal é excluído |
| `canal_atualizado` | `canal, mudancas` | nome, tópico ou permissões de um canal mudam |
| `emoji_adicionado` | `emoji` | um emoji personalizado é adicionado ao servidor |
| `thread_criada` | `thread` | uma thread é criada em algum canal |

## 🔊 Voz

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `voz_entrou` | `membro, canal` | alguém entra num canal de voz |
| `voz_saiu` | `membro, canal` | alguém sai de um canal de voz |
| `voz_mudou` | `membro, canal_antigo, canal_novo` | alguém troca de canal de voz |

## 🎫 Tickets

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `ticket_aberto` | `ticket` | um novo ticket é criado |
| `ticket_reivindicado` | `ticket, staff` | um membro da staff assume o ticket |
| `ticket_fechado` | `ticket, fechado_por` | um ticket é encerrado |

## ⭐ XP, economia e loja

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `xp_ganho` | `membro, quantidade` | um membro ganha XP por atividade |
| `moedas_recebidas` | `membro, quantidade, origem` | um membro recebe moedas (daily, comando, etc.) |
| `item_comprado` | `membro, item` | alguém compra um item na loja |

## 🤝 Parcerias, sorteios e comunidade

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `parceria_publicada` | `parceria` | uma parceria é publicada no canal configurado |
| `sorteio_iniciado` | `sorteio` | um sorteio começa |
| `sorteio_finalizado` | `sorteio, vencedor` | um sorteio termina e sorteia um vencedor |
| `boost_iniciado` | `membro` | um membro impulsiona (boost) o servidor |
| `boost_removido` | `membro` | um boost é removido |

## 🖥️ Servidor e comandos

| Evento | Parâmetro | Dispara quando |
|---|---|---|
| `servidor_atualizado` | `mudancas` | nome, ícone ou nível de boost do servidor mudam |
| `comando_usado` | `ctx` | qualquer comando da Crystal (nativo ou personalizado) é executado |

## Combinando eventos com condições

Nada impede que dentro de um `quando` você use `se` pra só agir em
determinadas situações:

```cc
quando mensagem_enviada(mensagem) {
    se contem_link(mensagem.texto) e nao tem_cargo(mensagem.autor, "Confiável") entao
        apagar_mensagem(mensagem)
        enviar_dm(mensagem.autor, texto: "Links só são permitidos pra membros confiáveis.")
    fim
}
```

## Próximo passo

Veja a lista de tudo que dá pra chamar dentro de um evento ou comando em
[Funções nativas](/docs/crystal-codes/funcoes).
