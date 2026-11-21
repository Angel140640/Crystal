---
title: "Crystal Codes — Módulos"
description: "O sistema de módulos da Crystal Codes: como organizar eventos e comandos em Módulos independentes, do jeito que cogs organizam um bot em Python."
---

# 🧩 Módulos

Quem já programou um bot em Python conhece o conceito de **cog**: um jeito
de dividir o código do bot em pedaços independentes, cada um cuidando de
uma responsabilidade (moderação, economia, boas-vindas...). Na Crystal
Codes, esse conceito existe com o nome de **Módulo**.

Cada arquivo `.cc` pode conter **um ou mais Módulos**. Cada Módulo agrupa:

- **Eventos** (`quando ...`) que ele escuta;
- **Comandos** (`comando ...`) que ele registra;
- **Variáveis globais** que só ele usa;
- **Lapidações** (`lapidar ...`) auxiliares.

Todo Módulo **precisa** declarar `autorizacao: TOKEN` logo no início do
bloco — é obrigatório, sem exceção. Um Módulo sem essa linha (ou com
qualquer valor diferente de `TOKEN`) é ignorado na hora de compilar o
arquivo, e aparece como um aviso no **Console** do painel e no canal de logs do servidor —
mas isso não derruba o resto do arquivo, só aquele Módulo específico fica
de fora.

```cc
modulo "moderacao_extra" {
    autorizacao: TOKEN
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

## Por que agrupar em Módulos (e não só jogar tudo solto)?

1. **Isolamento de erro**: se um Módulo tiver um bug e for interrompido
   pelo limite de execução, os outros Módulos do mesmo arquivo — e dos
   outros arquivos — continuam rodando normalmente.
2. **Organização**: um Módulo por assunto (`boas_vindas.cc`,
   `moderacao_extra.cc`, `eventos_sazonais.cc`...) deixa fácil achar o que
   você quer editar depois.
3. **Liga/desliga por arquivo**: você pode apagar um arquivo `.cc` na aba
   de Arquivos — isso equivale a desativar só aquele(s) Módulo(s), sem
   precisar desligar a Crystal Codes inteira.

## Metadados de um Módulo

Dentro do bloco `modulo "nome" { ... }`, antes de eventos/comandos, você
pode declarar:

| Campo | Obrigatório | Descrição |
|---|---|---|
| `autorizacao` | **sim** | Precisa ser exatamente `TOKEN`. Sem essa linha, o Módulo inteiro é ignorado. |
| `descricao` | não | Texto livre, só pra documentação — aparece nos Logs quando o Módulo é carregado. |
| `autor` | não | Texto livre. |
| `prioridade` | não | Número (padrão `0`). Módulos com prioridade maior rodam antes dos outros no mesmo evento, quando vários escutam o mesmo evento ao mesmo tempo. |

```cc
modulo "anti_spam_leve" {
    autorizacao: TOKEN
    descricao: "Camada extra de anti-spam, roda antes de tudo"
    prioridade: 10

    quando mensagem_enviada(mensagem) {
        // ...
    }
}
```

## Vários Módulos no mesmo arquivo

Não tem problema nenhum colocar mais de um `modulo { }` no mesmo `.cc` —
use isso quando os Módulos forem pequenos e estiverem relacionados. Cada
um precisa da sua própria linha `autorizacao: TOKEN`:

```cc
modulo "sorteio_boas_vindas" {
    autorizacao: TOKEN

    quando membro_entrou(membro) {
        adicionar_participante_sorteio("sorteio-de-boas-vindas", membro)
    }
}

modulo "sorteio_logs" {
    autorizacao: TOKEN

    quando sorteio_finalizado(sorteio, vencedor) {
        enviar(canal: "#logs", texto: "🎉 {vencedor.mencao} venceu \"{sorteio.titulo}\"!")
    }
}
```

## Próximo passo

Veja a lista completa do que dá pra escutar em
[Eventos](/docs/crystal-codes/eventos).
