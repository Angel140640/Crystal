---
title: "Crystal Codes — Facetas (módulos)"
description: "O sistema de módulos da Crystal Codes: como organizar eventos e comandos em Facetas independentes, do jeito que cogs organizam um bot em Python."
---

# 🧩 Facetas (módulos)

Quem já programou um bot em Python conhece o conceito de **cog**: um jeito
de dividir o código do bot em pedaços independentes, cada um cuidando de
uma responsabilidade (moderação, economia, boas-vindas...). Na Crystal
Codes, esse conceito existe com o nome de **Faceta** — porque um cristal
não é uma pedra lisa: ele é feito de várias faces lapidadas, cada uma
refletindo luz de um jeito diferente, mas todas fazendo parte da mesma
pedra.

Cada arquivo `.cc` pode conter **uma ou mais Facetas**. Cada Faceta agrupa:

- **Eventos** (`quando ...`) que ela escuta;
- **Comandos** (`comando ...`) que ela registra;
- **Variáveis globais** que só ela usa;
- **Lapidações** (`lapidar ...`) auxiliares.

```cc
faceta "moderacao_extra" {
    descricao: "Ações extras de moderação além do padrão da Crystal"
    autor: "Equipe do servidor"

    quando membro_entrou(membro) {
        se conta_criada_ha_menos_de(membro, dias: 7) entao
            enviar(canal: "#mod-log", texto: "⚠️ {membro.mencao} criou a conta há menos de 7 dias.")
        fim
    }

    quando ticket_aberto(ticket) {
        dar_cargo(ticket.autor, cargo: "Aguardando Suporte")
    }

    comando "avisar" {
        descricao: "Envia um aviso formal para um membro"
        permissao: administrador

        executar(ctx, membro, motivo) {
            enviar_dm(membro, texto: "Você recebeu um aviso em {ctx.servidor.nome}: {motivo}")
            responder(ctx, texto: "✅ Aviso enviado para {membro.mencao}.")
        }
    }
}
```

## Por que agrupar em Facetas (e não só jogar tudo solto)?

1. **Isolamento de erro**: se uma Faceta tiver um bug e for interrompida
   pelo limite de execução, as outras Facetas do mesmo arquivo — e dos
   outros arquivos — continuam rodando normalmente.
2. **Organização**: uma Faceta por assunto (`boas_vindas.cc`,
   `moderacao_extra.cc`, `eventos_sazonais.cc`...) deixa fácil achar o que
   você quer editar depois.
3. **Liga/desliga por arquivo**: você pode apagar ou renomear um arquivo
   `.cc` (ex: `boas_vindas.cc` → `boas_vindas.cc.bak` não é suportado
   diretamente pela extensão, mas apagar o arquivo na aba de Arquivos
   equivale a desativar só aquela Faceta, sem precisar desligar a Crystal
   Codes inteira).

## Metadados de uma Faceta

Dentro do bloco `faceta "nome" { ... }`, antes de eventos/comandos, você
pode declarar:

| Campo | Obrigatório | Descrição |
|---|---|---|
| `descricao` | não | Texto livre, só pra documentação — aparece nos Logs quando a Faceta é carregada. |
| `autor` | não | Texto livre. |
| `prioridade` | não | Número (padrão `0`). Facetas com prioridade maior rodam antes das outras no mesmo evento, quando várias escutam o mesmo evento ao mesmo tempo. |

```cc
faceta "anti_spam_leve" {
    descricao: "Camada extra de anti-spam, roda antes de tudo"
    prioridade: 10

    quando mensagem_enviada(mensagem) {
        // ...
    }
}
```

## Várias Facetas no mesmo arquivo

Não tem problema nenhum colocar mais de uma `faceta { }` no mesmo `.cc` —
use isso quando as Facetas forem pequenas e estiverem relacionadas:

```cc
faceta "sorteio_boas_vindas" {
    quando membro_entrou(membro) {
        adicionar_participante_sorteio("sorteio-de-boas-vindas", membro)
    }
}

faceta "sorteio_logs" {
    quando sorteio_finalizado(sorteio, vencedor) {
        enviar(canal: "#logs", texto: "🎉 {vencedor.mencao} venceu \"{sorteio.titulo}\"!")
    }
}
```

## Próximo passo

Veja a lista completa do que dá pra escutar em
[Eventos](/docs/crystal-codes/eventos).
