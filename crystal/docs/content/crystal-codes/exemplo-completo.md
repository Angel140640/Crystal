---
title: "Crystal Codes — Exemplo completo"
description: "Um arquivo .cc completo combinando eventos, comando de prefixo, variável global e lapidações, pronto pra copiar e adaptar."
---

# 🧪 Exemplo completo

Um arquivo `.cc` único, `sistema-de-suporte.cc`, combinando vários Módulos,
um comando, uma variável global e uma lapidação reutilizável. Copie, adapte
os nomes de canais/cargos pro seu servidor, e suba na aba **Crystal Codes →
Arquivos** do [Painel](/docs/crystal-codes/painel) no Dashboard.

```cc
// sistema-de-suporte.cc
// Dá as boas-vindas, cuida de tickets e mede quantos foram atendidos.

var global tickets_atendidos_no_mes = 0

lapidar avisar_staff(ticket) {
    enviar(canal: "#staff-suporte", texto: "🎫 Novo ticket de {ticket.autor} — assunto: {ticket.assunto}")
}

modulo "boas_vindas" {
    autorizacao: TOKEN
    descricao: "Recebe novos membros e explica como pedir suporte"

    quando membro_entrou(membro) {
        dar_cargo(membro, cargo: "Não Verificado")

        var embed = criar_embed(
            titulo: "Bem-vindo(a) a {membro.mencao}!",
            descricao: "Leia #regras e depois abra um ticket em #suporte se precisar de ajuda.",
            cor: "#8B5CF6"
        )
        enviar_embed(canal: "#geral", embed: embed)
    }
}

modulo "suporte" {
    autorizacao: TOKEN
    descricao: "Acompanha o ciclo de vida dos tickets"
    prioridade: 5

    quando ticket_aberto(ticket) {
        avisar_staff(ticket)
        agendar(em: "1h", executar: lembrar_ticket_aberto(ticket))
    }

    lapidar lembrar_ticket_aberto(ticket) {
        se ticket.aberto entao
            enviar(canal: ticket.canal, texto: "⏰ Esse ticket está aberto há 1 hora — alguém da staff pode dar uma olhada?")
        fim
    }

    quando ticket_fechado(ticket, fechado_por) {
        tickets_atendidos_no_mes = tickets_atendidos_no_mes + 1
        registrar_log("Ticket #{ticket.numero} fechado por {fechado_por.tag}")
    }

    comando "tickets-do-mes" {
        descricao: "Mostra quantos tickets foram atendidos este mês"
        permissao: moderador

        executar(ctx) {
            responder(ctx, texto: "📊 {tickets_atendidos_no_mes} tickets atendidos este mês.")
        }
    }
}
```

## O que esse arquivo faz

1. **`boas_vindas`** dá um cargo temporário e manda um embed explicando o
   fluxo de suporte pra quem acabou de entrar.
2. **`suporte`** avisa a staff assim que um ticket é aberto, agenda um
   lembrete pra 1 hora depois caso ainda esteja aberto, conta quantos
   tickets foram fechados no mês (guardado numa `var global`, então o
   contador não zera se o bot reiniciar) e expõe isso num comando de
   prefixo `*tickets-do-mes` restrito a moderadores.
3. A `lapidar avisar_staff` é compartilhada fora dos Módulos — nesse caso
   ela é declarada no nível do arquivo, então tanto `boas_vindas` quanto
   `suporte` poderiam chamá-la (aqui só `suporte` usa).

## Testando antes de valer

Recomendado: gere um segundo token só de `testes`, suba esse mesmo arquivo
com nomes de canal/cargo de um servidor de testes seu, e só depois copie
pro arquivo do servidor principal — trocando os nomes de canal/cargo pelos
reais.

## Voltando ao início

Se quiser revisar algum conceito, volte pra
[Visão geral](/docs/crystal-codes) ou pra
[Sintaxe da linguagem](/docs/crystal-codes/sintaxe).
