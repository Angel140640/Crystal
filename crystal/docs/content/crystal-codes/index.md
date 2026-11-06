---
title: "Crystal Codes — Visão geral"
description: "Conheça a Crystal Codes, a linguagem de scripting em português para criar automações e comandos personalizados na Crystal."
---

# 💠 Crystal Codes

**Crystal Codes** é a linguagem de scripting da Crystal: uma linguagem em
**português**, feita do zero para uma única finalidade — deixar você criar
funções para o seu servidor de Discord sem precisar programar em Python,
JavaScript ou qualquer outra linguagem "de verdade".

Se você já mexeu em blocos de automação (tipo Zapier) ou já tentou escrever
um bot e travou na primeira `SyntaxError`, a Crystal Codes foi pensada pra
você. A ideia é simples: **quando alguma coisa acontecer no seu servidor,
rode este código.**

```cc
modulo "boas_vindas_extra" {
    autorizacao: TOKEN
    descricao: "Dá um cargo temporário pra quem acabou de entrar"

    quando membro_entrou(membro) {
        dar_cargo(membro, cargo: "Novato")
        enviar(canal: "#geral", texto: "Seja bem-vindo(a), {membro.mencao}! 🎉")
    }
}
```

Esse trecho já é um arquivo `.cc` completo e válido. Salve como
`boas-vindas-extra.cc`, suba ele na aba **Arquivos** do [Painel](/docs/crystal-codes/painel)
no Dashboard do seu servidor, gere um **token** na aba **Tokens**, clique em
**Iniciar** — e pronto, está rodando.

## Por que "Codes" e não só "Crystal Script"?

Porque cada arquivo `.cc` guarda um ou mais **Módulos** — o nosso sistema de
módulos, parecido com o conceito de *cogs* que devs de bots em Python
conhecem, mas desenhado pra ser lido por qualquer pessoa. Cada Módulo é uma
responsabilidade isolada (boas-vindas, moderação extra, um mini-jogo, o que
for), que liga e desliga sozinha sem bagunçar o resto — e só roda se
declarar `autorizacao: TOKEN`. Veja mais em [Módulos](/docs/crystal-codes/modulos).

## O que dá pra fazer

- Reagir a **eventos** do servidor: entrada/saída de membros, mensagens,
  reações, tickets, cargos, canais, voz, XP, parcerias e mais — veja a lista
  completa em [Eventos](/docs/crystal-codes/eventos).
- Criar **comandos personalizados de prefixo** (ex.: `*algumacoisa`) com sua
  própria lógica — veja [Comandos personalizados](/docs/crystal-codes/comandos).
- Usar **funções nativas** prontas pra mandar mensagem, criar embed, dar/
  remover cargo, mutar, banir, somar XP, dar moeda, sortear, esperar um
  tempo, e dezenas de outras — veja [Funções nativas](/docs/crystal-codes/funcoes).
- Guardar e ler **variáveis** (inclusive persistentes, que sobrevivem a um
  restart do bot) e usar **placeholders** como `{membro.mencao}` ou
  `{servidor.membros}` — veja [Variáveis e placeholders](/docs/crystal-codes/variaveis).

## O que a Crystal Codes não é

Ela não substitui a API pública da Crystal (veja
[documentação para desenvolvedores](/docs/devs)) — aquela é feita pra quem
já sabe programar e quer integrar sistemas externos com HTTP. A Crystal
Codes é o caminho pra quem **não** quer sair do Discord pra criar uma
automação: tudo roda dentro do próprio bot, isolado por servidor, sem
precisar hospedar nada.

Por segurança, cada arquivo `.cc` roda num ambiente restrito: sem acesso a
rede externa, sem acesso a arquivos do sistema, com limites de tempo de
execução por evento. Se um script tentar passar desses limites, ele é
interrompido e o erro aparece no **Console** do painel (e no canal de logs, se configurado).

## Próximo passo

Continue em [Começando](/docs/crystal-codes/comecando) pra gerar seu
primeiro token e subir seu primeiro arquivo `.cc`.
