---
title: Economia
description: Rubis, carteira, daily e o cassino da Crystal.
---

# 💎 Economia

O sistema de economia da Crystal gira em torno dos **Rubis**, a moeda do
bot. Você ganha Rubis trabalhando, resgatando recompensas diárias e
apostando no cassino — e pode gastá-los na [loja](https://site.crystalbot.xyz/loja)
ou trocar com outros membros.

## Ver sua carteira

```
/rubis atm [membro]
```

Mostra o saldo de Rubis seu ou de outro membro. Aliases: `saldo`, `bal`,
`carteira`, `wallet`.

## Ganhar Rubis trabalhando

```
/rubis trabalhar
```

Minera Rubis com um cooldown de 24 horas. Aliases: `work`, `trampo`, `wrk`.
Usuários **Premium** recebem um bônus de 50% na recompensa.

## Transferir Rubis

```
/rubis pagar <membro> <valor>
```

Envia Rubis para outro membro do servidor. Pede confirmação antes de
concluir a transferência. Aliases: `pay`, `transferir`, `enviar`.

## Ranking

```
/rubis rank [local|global]
```

Mostra os 50 usuários com mais Rubis — do servidor atual (`local`, padrão)
ou de todos os servidores onde a Crystal está (`global`). Gera uma imagem
com o pódio dos primeiros colocados.

## Recompensa diária

```
/daily resgatar
```

Direciona você para a página de **[Daily](https://site.crystalbot.xyz/daily)**
no site, onde a recompensa é resgatada com verificação anti-bot. A
recompensa cresce com o seu **streak** (dias seguidos resgatando), até um
bônus máximo de 50%.

- `/daily notificacoes` — ativa/desativa um lembrete por DM quando o daily
  libera de novo
- `/daily weekly` — recompensa semanal maior, exclusiva para usuários
  **Premium**

## Cassino 🎰

Todos os jogos de cassino apostam Rubis da sua carteira. A casa retém 10%
do lucro em vitórias.

| Comando | O que faz |
|---|---|
| `/cassino blackjack <aposta>` | Partida de Blackjack contra o bot |
| `/cassino coinflipbet <aposta>` | Cara ou coroa |
| `/cassino mines <aposta> [minas]` | Campo minado — revele diamantes, evite as minas |
| `/cassino slot <aposta>` | Caça-níquel |

Cada jogo tem um comando `...stats` correspondente (ex: `/cassino
blackjackstats`) para ver suas estatísticas pessoais naquele jogo.

> ⚠️ Jogue com responsabilidade — Rubis não têm valor monetário real e o
> cassino existe apenas como entretenimento dentro do servidor.
