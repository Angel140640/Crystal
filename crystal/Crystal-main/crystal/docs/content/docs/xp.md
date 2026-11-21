---
title: Sistema de XP
description: Níveis, ranking e cargos por nível.
---

# ⭐ Sistema de XP

Membros ganham XP automaticamente ao enviar mensagens (com um pequeno
cooldown anti-spam), sobem de nível e podem receber cargos como
recompensa.

## Ver seu nível

```
/xp ver [membro]
```

Mostra o nível atual, XP acumulado e uma barra de progresso até o próximo
nível. Aliases: `show`, `status`, `level`.

## Ranking do servidor

```
/xp rank
```

Gera uma imagem com os 50 membros com mais XP do servidor, em páginas de
5 em 5 com botões de navegação. Aliases: `leaderboard`, `top`, `ranking`.

## Cargos por nível (admin)

```
/xp cargo <nível> <cargo>
```

Define um cargo que é entregue automaticamente quando um membro atinge
determinado nível. Requer **Administrador**. Também dá para gerenciar tudo
na **[dashboard](https://site.crystalbot.xyz/dashboard)**, em **Sistema de
XP → Cargos por Nível** (adicione várias faixas de uma vez).

## Editar XP manualmente (admin)

```
/xp editar <membro> <adicionar|remover|definir> <quantidade>
```

Ajusta o XP de um membro manualmente — útil para corrigir situações ou
premiar eventos especiais.

## Mensagem de level up

Por padrão, a Crystal avisa no próprio canal quando alguém sobe de nível.
Pela **[dashboard](https://site.crystalbot.xyz/dashboard)**, na aba
**Sistema de XP**, você pode:

- Escolher um canal específico para os avisos de level up
- Personalizar a mensagem (texto, embed, ou os dois)
- Usar variáveis como `{user}`, `{level}` e `{guild}` no texto
