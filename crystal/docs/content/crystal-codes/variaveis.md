---
title: "Crystal Codes — Variáveis e placeholders"
description: "Variáveis locais, globais e a lista de placeholders de texto disponíveis na Crystal Codes."
---

# 🔤 Variáveis e placeholders

## Variáveis locais

Vivem só durante a execução de um evento ou comando — depois disso, somem:

```cc
quando membro_entrou(membro) {
    var mensagem = "Bem-vindo(a), {membro.mencao}!"
    enviar(canal: "#geral", texto: mensagem)
}
```

## Variáveis globais

Persistem entre execuções (e entre reinícios do bot), isoladas por
servidor. Precisam ser declaradas uma vez, fora dos blocos `quando`/
`comando`, com `var global`:

```cc
var global convites_hoje = 0

quando membro_entrou(membro) {
    convites_hoje = convites_hoje + 1
}

comando "convites-hoje" {
    descricao: "Mostra quantos membros entraram hoje"
    executar(ctx) {
        responder(ctx, texto: "📈 {convites_hoje} entradas hoje.")
    }
}
```

## Placeholders de texto

Dentro de qualquer texto entre aspas, `{expressao}` é substituído pelo
valor correspondente. Funciona com variáveis, campos de objetos de evento e
chamadas de função:

```cc
enviar(canal: "#geral", texto: "{membro.mencao} entrou! Agora somos {servidor.membros} membros.")
```

### Membro

| Placeholder | Valor |
|---|---|
| `{membro.mencao}` | menção clicável (`@Nome`) |
| `{membro.nome}` | nome de exibição no servidor |
| `{membro.tag}` | `usuario#0000` |
| `{membro.id}` | ID do Discord |
| `{membro.avatar}` | URL do avatar |
| `{membro.cargos}` | lista de cargos do membro |

### Servidor

| Placeholder | Valor |
|---|---|
| `{servidor.nome}` | nome do servidor |
| `{servidor.membros}` | contagem atual de membros |
| `{servidor.dono}` | menção do dono do servidor |
| `{servidor.icone}` | URL do ícone do servidor |

### Canal

| Placeholder | Valor |
|---|---|
| `{canal.nome}` | nome do canal |
| `{canal.mencao}` | menção clicável do canal (`#nome`) |

### Ticket

| Placeholder | Valor |
|---|---|
| `{ticket.numero}` | número sequencial do ticket |
| `{ticket.autor}` | nome de quem abriu o ticket (use `{ticket.autor.mencao}` pra mencionar) |
| `{ticket.assunto}` | assunto/motivo informado na abertura (`{ticket.motivo}` é a mesma coisa) |
| `{ticket.canal}` | o canal do ticket — também serve em `enviar(canal: ticket.canal, ...)`; `{ticket.canal.mencao}` vira um link clicável |
| `{ticket.staff}` | membro da staff que assumiu o ticket (`nulo` se ninguém assumiu) |
| `{ticket.aberto}` | `verdadeiro` enquanto o ticket não foi fechado |
| `{ticket.id}` | ID do canal do ticket |

### Mensagem

Vem nos eventos `mensagem_enviada`, `mensagem_apagada` e é o que `enviar`
devolve.

| Placeholder | Valor |
|---|---|
| `{mensagem.texto}` | conteúdo da mensagem |
| `{mensagem.autor}` | membro que enviou (use `{mensagem.autor.mencao}`) |
| `{mensagem.canal}` | canal onde foi enviada |
| `{mensagem.id}` | ID da mensagem |
| `{mensagem.link}` | link direto pra mensagem |

### Reação

No evento `reacao_adicionada(reacao, membro)`:

| Placeholder | Valor |
|---|---|
| `{reacao.emoji}` | o emoji usado |
| `{reacao.mensagem_id}` | ID da mensagem reagida (texto) |
| `{reacao.canal}` | canal da mensagem |

## Comparando com `nulo`

Parâmetros opcionais (de comandos, ou campos que podem não existir num
evento) vêm como `nulo` quando ausentes:

```cc
se membro == nulo entao
    responder(ctx, texto: "Você precisa informar um membro.")
fim
```

## Boas práticas

- Prefira `var global` só pra contadores/estados que realmente precisam
  sobreviver — cada variável global ocupa espaço dentro do limite de
  armazenamento do servidor.
- Nomeie variáveis em português, minúsculo, com `_` separando palavras
  (`total_avisos`, não `TotalAvisos`).

## Próximo passo

Veja tudo isso junto, num script real e completo, em
[Exemplo completo](/docs/crystal-codes/exemplo-completo).
