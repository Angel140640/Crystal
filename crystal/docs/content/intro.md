---
title: Introdução
description: Comece por aqui — o que é a Crystal e como navegar pela documentação.
---

# Bem-vindo à documentação da Crystal 💎

A **Crystal** é um bot multifuncional para Discord com economia, moderação,
tickets, sistema de XP, IA de moderação e muito mais. Esta documentação está
dividida em duas partes:

## 📘 Documentação de uso

Guias práticos para quem administra ou usa a Crystal no seu servidor —
como configurar cada sistema, quais comandos existem e como tirar o
máximo proveito do bot. Comece pelos guias no menu ao lado:

- **[Economia](/docs/economia)** — carteira, `/rubis`, `/daily` e o cassino
- **[Moderação](/docs/moderacao)** — `/ban`, `/mute`, `/warn` e logs
- **[Tickets](/docs/tickets)** — atendimento organizado por canais privados
- **[Sistema de XP](/docs/xp)** — níveis, ranking e cargos por nível
- **[Dashboard](/docs/dashboard)** — onde configurar autorole, logs, starboard, backups, mensagens automáticas e mais
- **[Crystal Codes](/docs/crystal-codes)** — scripts em português, com painel estilo console

> Esta documentação cobre uma seleção dos sistemas da Crystal, com foco em
> profundidade e clareza. Novos guias são adicionados aos poucos.

## 🛠️ Documentação para desenvolvedores

Se você quer **integrar** com a Crystal — puxar dados do bot pro seu próprio
site, bot ou aplicativo — a seção **[Devs](/docs/devs)** documenta a API
pública REST, autenticada por uma **Crystal Key** pessoal.

```bash
curl https://api.crystalbot.xyz/v1/stats \
  -H "Authorization: Bearer SUA_CRYSTAL_KEY"
```

Gere sua chave gratuitamente em **[Crystal Keys](/keys)**, logando com sua
conta do Discord.

## Precisa de ajuda?

Entre no nosso [servidor de suporte](https://discord.gg/jDnAzZhtDx) — a
comunidade e a equipe estão sempre por lá.
