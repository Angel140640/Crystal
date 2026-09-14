---
title: "Crystal Codes — Sintaxe da linguagem"
description: "Tipos, operadores, condicionais, laços e comentários da linguagem Crystal Codes."
---

# ✍️ Sintaxe da linguagem

A Crystal Codes usa palavras-chave em português. Blocos são sempre abertos
com `{` e fechados com `}` — exceto o `se`, que usa `entao` / `senao` /
`fim` (fica mais fácil de ler em voz alta).

## Comentários

```cc
// isso é um comentário de uma linha

/*
   isso é um comentário
   de várias linhas
*/
```

## Tipos de dado

| Tipo | Exemplo | Observação |
|---|---|---|
| Texto | `"olá"` | sempre entre aspas duplas |
| Número | `10`, `3.5` | inteiro ou decimal |
| Booleano | `verdadeiro`, `falso` | |
| Lista | `[1, 2, 3]` | pode misturar tipos |
| Nulo | `nulo` | ausência de valor |
| Objeto de evento | `membro`, `ticket`, `ctx`... | vem pronto nos parâmetros de eventos/comandos |

## Variáveis

```cc
var nome = "Crystal"
var contador = 0
var ativo = verdadeiro

contador = contador + 1
```

Por padrão, uma `var` vive só durante a execução daquele evento (some
depois). Pra guardar um valor que sobrevive entre execuções — e até entre
reinícios do bot — use `var global`:

```cc
var global total_boas_vindas = 0

quando membro_entrou(membro) {
    total_boas_vindas = total_boas_vindas + 1
}
```

Cada variável `global` é isolada por servidor: dois servidores usando o
mesmo Módulo nunca compartilham o mesmo valor.

## Operadores

```cc
// aritméticos
+  -  *  /  %

// comparação
==  !=  >  <  >=  <=

// lógicos
e   ou   nao
```

```cc
se idade_conta(membro) < 7 e nao tem_cargo(membro, "Verificado") entao
    enviar(canal: "#geral", texto: "⚠️ Conta nova sem verificação.")
fim
```

## Condicionais

```cc
se nivel_xp(membro) >= 10 entao
    dar_cargo(membro, cargo: "Membro Ativo")
senao se nivel_xp(membro) >= 5 entao
    dar_cargo(membro, cargo: "Participante")
senao
    enviar(canal: "#geral", texto: "Continue interagindo pra subir de nível!")
fim
```

## Laços

```cc
// repetir um número fixo de vezes
repetir 3 vezes {
    enviar(canal: "#anuncios", texto: "🔔 Lembrete!")
}

// percorrer uma lista
para cada cargo em membro.cargos {
    enviar(canal: "#logs", texto: "Cargo: {cargo.nome}")
}

// enquanto uma condição for verdadeira
var tentativas = 0
enquanto tentativas < 3 {
    tentativas = tentativas + 1
}
```

Por segurança, todo laço tem um limite interno de iterações e cada evento
tem um limite de tempo de execução — se um script entrar em loop infinito
ou demorar demais, ele é interrompido automaticamente.

## Funções reutilizáveis: `lapidar`

Quando um pedaço de lógica se repete em vários lugares do seu Módulo, você
pode "lapidar" ele — ou seja, transformar num bloco reutilizável com nome e
parâmetros, parecido com uma função:

```cc
lapidar boas_vindas_padrao(membro, cargo_inicial) {
    dar_cargo(membro, cargo: cargo_inicial)
    enviar(canal: "#geral", texto: "Bem-vindo(a), {membro.mencao}!")
    devolver verdadeiro
}

modulo "entrada" {
    autorizacao: TOKEN

    quando membro_entrou(membro) {
        lapidar boas_vindas_padrao(membro, "Novato")
    }
}
```

`devolver` encerra a lapidação e retorna um valor pra quem chamou (opcional
— se não usar, o retorno é `nulo`).

## Próximo passo

Veja como organizar tudo isso dentro de [Módulos](/docs/crystal-codes/modulos),
o sistema de módulos da Crystal Codes.
