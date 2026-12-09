---
title: "Crystal Codes — Comandos personalizados"
description: "Como criar comandos de prefixo com lógica própria dentro de um Módulo da Crystal Codes."
---

# ⌨️ Comandos personalizados

Além de escutar eventos, um [Módulo](/docs/crystal-codes/modulos) pode
registrar **comandos de prefixo** (ex.: `*comando`, usando o mesmo prefixo
já configurado pro bot no servidor) com o bloco `comando`.

```cc
modulo "utilidades" {
    autorizacao: TOKEN

    comando "avatar" {
        descricao: "Mostra o avatar de um membro"
        permissao: qualquer

        parametro membro {
            tipo: membro
            obrigatorio: falso
            descricao: "De quem você quer ver o avatar (padrão: você mesmo)"
        }

        executar(ctx, membro) {
            var alvo = membro
            se alvo == nulo entao
                alvo = ctx.autor
            fim

            var embed = criar_embed(titulo: "Avatar de {alvo.tag}", imagem: alvo.avatar)
            enviar_embed(canal: ctx.canal, embed: embed)
        }
    }
}
```

## Estrutura de um `comando`

| Campo | Obrigatório | Descrição |
|---|---|---|
| `descricao` | sim | Texto livre, só pra documentação (aparece nos Logs). |
| `permissao` | não | `qualquer` (padrão), `moderador` ou `administrador`. |
| `parametro <nome> { }` | não (0 ou mais) | Um bloco por parâmetro que o comando aceita. |
| `executar(ctx, ...)` | sim | O código que roda quando o comando é usado. Os nomes depois de `ctx` precisam bater com os nomes dos `parametro` declarados, na mesma ordem. |

## Tipos de parâmetro

| Tipo | Exemplo de valor recebido |
|---|---|
| `texto` | `"qualquer coisa que a pessoa digitar"` |
| `numero` | `10`, `3.5` |
| `membro` | objeto de membro do servidor |
| `cargo` | objeto de cargo |
| `canal` | objeto de canal |
| `booleano` | `verdadeiro` / `falso` |

```cc
parametro dias {
    tipo: numero
    obrigatorio: verdadeiro
    descricao: "Quantos dias de histórico apagar"
}
```

## O objeto `ctx`

Todo bloco `executar` recebe `ctx` como primeiro parâmetro — o "contexto"
de quem usou o comando:

| Campo | Descrição |
|---|---|
| `ctx.autor` | membro que usou o comando |
| `ctx.canal` | canal onde o comando foi usado |
| `ctx.servidor` | servidor onde o comando foi usado |

## Permissões

```cc
comando "limpar" {
    descricao: "Apaga as últimas N mensagens do canal"
    permissao: moderador

    parametro quantidade {
        tipo: numero
        obrigatorio: verdadeiro
    }

    executar(ctx, quantidade) {
        se quantidade > 100 entao
            responder(ctx, texto: "❌ Máximo de 100 mensagens por vez.")
        senao
            limpar_canal(ctx.canal, quantidade)
            responder(ctx, texto: "🧹 {quantidade} mensagens apagadas.")
        fim
    }
}
```

Se `permissao` não for `qualquer`, a Crystal já barra automaticamente quem
não tem o cargo/permissão necessária no Discord — você não precisa checar
isso manualmente dentro do `executar`.

## Nomes de comando

- Precisam ser únicos **dentro do servidor** — se dois arquivos `.cc`
  tentarem registrar o mesmo nome, o segundo é ignorado silenciosamente.
- Minúsculas, sem espaço (use `-`).
- Não pode ser o nome de um comando nativo do bot (ex.: `ban`, `ping`) —
  nesse caso o comando nativo sempre tem prioridade e o seu Módulo nunca é
  chamado por esse nome.
- Se você também usa **Comandos Personalizados** clássicos da dashboard
  (fora da Crystal Codes) com o mesmo nome de um comando de um Módulo, os
  dois respondem — evite repetir nomes entre os dois sistemas.

## Próximo passo

Veja como declarar e usar variáveis com mais detalhe, e a lista de
placeholders prontos, em
[Variáveis e placeholders](/docs/crystal-codes/variaveis).
