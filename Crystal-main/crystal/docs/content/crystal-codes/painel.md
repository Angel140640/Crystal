---
title: "Crystal Codes — Painel"
description: "O painel estilo console da Crystal Codes: iniciar, reiniciar, parar, console, arquivos, tokens e variáveis."
---

# 🖥️ O Painel da Crystal Codes

Na dashboard do servidor, a seção **💠 Crystal Codes (Painel)** funciona
como o painel de um servidor de jogos: um só lugar para ligar, desligar e
acompanhar seus scripts.

## Topo: estado e botões

| Botão | O que faz |
|---|---|
| **Iniciar** | Liga a Crystal Codes no servidor e carrega todos os arquivos `.cc` na hora |
| **Reiniciar** | Descarta o cache, relê os arquivos e variáveis e recompila |
| **Parar** | Desliga a execução — nenhum script roda até você iniciar de novo |

O indicador mostra **Em execução** (verde), **Processando…** (amarelo) ou
**Parado** (cinza). Abaixo ficam os cartões de estatística: arquivos,
tokens ativos, variáveis globais, eventos e erros das últimas 24 h e há
quanto tempo o programa foi carregado.

> Salvar um arquivo já recarrega sozinho em até ~45 s. Use **Reiniciar**
> quando quiser aplicar imediatamente.

## Aba Console

Mostra, em tempo real (atualiza a cada 4 s):

- `▶` o carregamento do programa (quantos módulos, comandos e eventos);
- `⚡` cada evento que disparou um módulo (no máximo uma linha a cada 10 s
  por módulo, para não encher o console);
- as linhas escritas com `registrar_log(...)`;
- `❌` erros de sintaxe e de execução, com arquivo e linha.

Cores: verde = ok, azul = informação, amarelo = aviso, vermelho = erro.
O console guarda as últimas ~300 linhas. **Validar arquivos** compila tudo
sem aplicar e mostra os erros — ótimo antes de reiniciar. **Limpar console**
apaga o histórico.

> Os `registrar_log` também continuam indo para o canal de logs do servidor,
> se houver um configurado na seção **Logs**.

## Aba Arquivos

Criar e editar arquivos `.cc` no navegador, **upload de `.zip`** e **baixar
`.zip`**. Até 25 arquivos por servidor.

## Aba Tokens

Gera o token que autoriza os módulos (`autorizacao: TOKEN`). Até 5 ativos
por servidor; o valor aparece **uma única vez**.

## Aba Variáveis

Lista as `var global` que seus scripts salvaram. Você pode **editar** um
valor (texto, número, `true`/`false` ou lista em JSON como `[1,2,3]`) ou
**apagar** para voltar ao valor padrão. Ao salvar, o servidor é recarregado
automaticamente para o script enxergar o novo valor.

## Fluxo recomendado

1. **Arquivos** → escreva ou envie seus `.cc`.
2. **Tokens** → gere um token (uma vez).
3. **Console** → **Validar arquivos** e corrija o que aparecer.
4. **Iniciar** → confira no Console a linha `▶ Programa carregado`.
5. Provoque o evento e acompanhe o `⚡` no Console.
