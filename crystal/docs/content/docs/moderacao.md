---
title: Moderação
description: Comandos de moderação, warns e logs.
---

# 🛡️ Moderação

Os comandos de moderação exigem as permissões correspondentes do Discord
(ex: `Banir Membros` para `/ban`) — a Crystal nunca dá acesso além do que o
próprio Discord já concede ao seu cargo.

## Logs de moderação (pela dashboard)

Em **[dashboard](https://site.crystalbot.xyz/dashboard) → Logs** você define
o canal e **quais categorias** de log recebe (mensagens, membros, cargos,
canais, voz, moderação...). Toda ação de moderação (ban, kick, mute) é
registrada com autor, alvo e motivo. Requer **Administrador**.

## Ações de moderação

| Comando | Permissão necessária | O que faz |
|---|---|---|
| `/ban <membro> <motivo>` | Banir Membros | Bane com confirmação por botão |
| `/unban <user_id>` | Banir Membros | Remove um banimento pelo ID |
| `/kick <membro> <motivo>` | Expulsar Membros | Expulsa do servidor |
| `/mute <membro> <tempo>` | Moderar Membros | Silencia por um tempo (ex: `10m`, `1h`, máx. 28 dias) |
| `/unmute <membro>` | Moderar Membros | Remove o silenciamento |
| `/clear <quantidade>` | Gerenciar Mensagens | Apaga de 1 a 100 mensagens do canal |
| `/slowmode <segundos>` | Gerenciar Canais | Define o modo lento (0 desativa) |
| `/lock` / `/unlock` | Gerenciar Canais | Tranca/destranca o canal atual |

## Sistema de avisos (warns)

```
/warn <membro> <motivo>
/warnlista <membro>
/unwarn <membro>
```

Cada `/warn` fica registrado com o motivo. `/warnlista` mostra o histórico
completo de um membro, e `/unwarn` remove o aviso mais recente.

## IA de Moderação

A Crystal também tem um moderador automático baseado em IA, que analisa
mensagens e aplica punições progressivas (mute → kick → ban) sem
intervenção manual. Ele é configurado inteiramente pela
**[dashboard](https://site.crystalbot.xyz/dashboard)**, na aba **IA
Moderação** — incluindo canais-armadilha, punição por conta muito nova e
bloqueio automático de links.
