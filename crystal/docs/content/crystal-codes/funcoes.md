---
title: "Crystal Codes — Funções nativas"
description: "Referência completa das funções prontas da Crystal Codes: mensagens, cargos, moderação, economia, tickets, embeds e utilitárias."
---

# 📦 Funções nativas

Funções nativas são chamadas direto pelo nome, com parâmetros nomeados
(`parametro: valor`) quando fizer sentido. Você usa elas dentro de
`quando ... { }` ou `executar(ctx, ...) { }`.

## 💬 Mensagens

| Função | Descrição |
|---|---|
| `enviar(canal:, texto:)` → mensagem | Envia uma mensagem de texto no canal informado e devolve a mensagem enviada (pra usar em `reagir`, `apagar_mensagem`...). O `canal` pode ser um canal (`ticket.canal`, `ctx.canal`), o próprio `ticket`, um ID, uma menção (`"<#123>"`) ou um nome (`"#geral"` — acento e maiúscula não importam). |
| `enviar_embed(canal:, embed:)` → mensagem | Envia um embed — veja [`criar_embed`](#embeds) — e devolve a mensagem enviada. |
| `enviar_dm(membro, texto:)` | Envia uma mensagem privada para o membro. |
| `responder(ctx, texto:)` | Responde no contexto de um comando (evento `comando_usado` ou bloco `executar`). |
| `reagir(mensagem, emoji)` | O bot reage na mensagem com o emoji (ex.: `reagir(msg, "🎁")`). |
| `apagar_mensagem(mensagem)` | Apaga a mensagem informada. |
| `fixar_mensagem(mensagem)` | Fixa a mensagem no canal. |
| `contem_link(texto)` → booleano | Verifica se um texto contém URL. |
| `contem_palavra(texto, lista)` → booleano | Verifica se o texto contém alguma palavra da lista. |

## Embeds

```cc
var embed = criar_embed(
    titulo: "Bem-vindo(a)!",
    descricao: "Leia as regras em #regras antes de participar.",
    cor: "#8B5CF6",
    imagem: membro.avatar,
    rodape: "Servidor: {servidor.nome}"
)
enviar_embed(canal: "#geral", embed: embed)
```

| Função | Descrição |
|---|---|
| `criar_embed(titulo:, descricao:, cor:, imagem:, rodape:)` | Cria um objeto de embed (todos os campos são opcionais). |
| `adicionar_campo(embed, nome:, valor:, inline:)` | Adiciona um campo ao embed. |

## 🎭 Cargos

| Função | Descrição |
|---|---|
| `dar_cargo(membro, cargo:)` | Adiciona um cargo (por nome ou ID) ao membro. |
| `remover_cargo(membro, cargo:)` | Remove um cargo do membro. |
| `tem_cargo(membro, cargo)` → booleano | Verifica se o membro possui o cargo. |
| `criar_cargo(nome:, cor:)` | Cria um cargo novo no servidor. |

## 🛡️ Moderação

| Função | Descrição |
|---|---|
| `banir(membro, motivo:, apagar_mensagens_dias:)` | Bane o membro. |
| `expulsar(membro, motivo:)` | Expulsa (kick) o membro. |
| `mutar(membro, duracao:, motivo:)` | Aplica timeout — duração em minutos. |
| `desmutar(membro)` | Remove o timeout. |
| `avisar(membro, motivo:)` | Registra um aviso no histórico de moderação padrão da Crystal. |
| `conta_criada_ha_menos_de(membro, dias:)` → booleano | Idade da conta do Discord (não do servidor). |
| `idade_conta(membro)` → número | Idade da conta em dias. |

## 🎫 Tickets

| Função | Descrição |
|---|---|
| `abrir_ticket(membro, motivo:)` | Cria um ticket manualmente. |
| `fechar_ticket(ticket, motivo:)` | Encerra um ticket. |
| `adicionar_ao_ticket(ticket, membro)` | Dá acesso a mais alguém no ticket. |
| `enviar_ticket(ticket, texto:)` | Manda uma mensagem de texto no canal do ticket (atalho de `enviar(canal: ticket.canal, ...)`). |
| `enviar_embed_ticket(ticket, embed:)` | Manda um embed no canal do ticket. |
| `tickets_abertos()` → lista | Retorna a lista de tickets abertos no servidor (objetos `ticket`). |
| `nomes_canais_tickets_abertos()` → lista | Retorna só os nomes dos canais de cada ticket aberto no servidor. |

## 👍 Reações

| Função | Descrição |
|---|---|
| `quem_reagiu(canal, mensagem_id, emoji: opcional)` → lista de `membro` | Quem reagiu a uma mensagem. Só funciona em mensagens que o **bot enviou** ou nas quais o **bot também reagiu** — não dá pra ler as reações de uma mensagem qualquer de outra pessoa. Se `emoji` não for informado, retorna quem reagiu com qualquer emoji. |

```cc
comando "quem-topou" {
    descricao: "Lista quem reagiu com ✅ na mensagem do evento"
    permissao: moderador

    parametro mensagem_id { tipo: texto obrigatorio: verdadeiro }

    executar(ctx, mensagem_id) {
        var participantes = quem_reagiu(ctx.canal, mensagem_id, "✅")
        responder(ctx, texto: "{participantes.tamanho} pessoa(s) confirmaram presença.")
    }
}
```

## ⭐ XP e economia

| Função | Descrição |
|---|---|
| `somar_xp(membro, quantidade)` | Adiciona XP ao membro. |
| `nivel_xp(membro)` → número | Nível atual do membro. |
| `dar_moedas(membro, quantidade)` | Adiciona moedas ao saldo do membro. |
| `remover_moedas(membro, quantidade)` → booleano | Remove moedas (retorna `falso` se saldo insuficiente). |
| `saldo(membro)` → número | Saldo atual de moedas. |

## 🎲 Sorteios e utilidades aleatórias

| Função | Descrição |
|---|---|
| `criar_sorteio(canal:, titulo:, duracao:, vencedores:)` | Inicia um sorteio. |
| `sortear(lista)` | Retorna um item aleatório da lista. |
| `numero_aleatorio(min, max)` → número | Número inteiro aleatório entre `min` e `max`. |

## ⏱️ Tempo e controle

| Função | Descrição |
|---|---|
| `esperar(segundos)` | Pausa a execução do Módulo por N segundos (respeitando o limite de tempo total do evento). |
| `agora()` → texto | Data e hora atual, no fuso do servidor. |
| `agora_segundos()` → número | Segundos desde 1970 (UTC). Use pra somar/comparar tempo, ex.: guardar numa `var global` "só pode de novo depois de X". Ao contrário de `esperar`/`agendar`, sobrevive a reinício do bot. |
| `agendar(em:, executar:)` | Agenda uma lapidação (`lapidar`) pra rodar depois de um tempo, mesmo após o evento atual terminar. |

```cc
lapidar lembrete_ticket(ticket) {
    se ticket.aberto entao
        enviar(canal: ticket.canal, texto: "⏰ Esse ticket ainda está aberto — alguém pode ajudar?")
    fim
}

quando ticket_aberto(ticket) {
    agendar(em: "30m", executar: lembrete_ticket(ticket))
}
```

## 📋 Registro e depuração

| Função | Descrição |
|---|---|
| `registrar_log(texto)` | Escreve uma linha no **Console** do painel e no canal de logs do servidor, marcada com o nome do Módulo. |

## Próximo passo

Veja como usar tudo isso pra criar comandos de prefixo em
[Comandos personalizados](/docs/crystal-codes/comandos).
