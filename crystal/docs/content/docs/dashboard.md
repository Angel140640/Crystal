---
title: Dashboard (configuração)
description: O que se configura pela dashboard em vez de comandos — passo a passo.
---

# 🖥️ Dashboard — onde configurar a Crystal

A maior parte da configuração da Crystal fica na **[dashboard](https://site.crystalbot.xyz/dashboard)**:
é mais rápido, mais visual e mostra tudo de uma vez. Os comandos de barra
ficam só para o **uso do dia a dia** (`/ticket claim`, `/ban`, `/daily`...).

Para abrir: entre na dashboard, escolha o servidor e use o menu ☰ para
trocar de seção. Você precisa ser administrador do servidor.

| Seção | O que você configura | Comando que foi substituído |
|---|---|---|
| **Tickets** | Painel, categoria, cargo de staff, canal de logs | `/ticket painel`, `setup`, `setstaff`, `setlogs`, `setcategoria` |
| **Mensagens automáticas** | Mensagens recorrentes em **texto**, **embed** ou **ambos**, com botão de teste | `/automsg ...` |
| **Autorole** | Cargo dado automaticamente a quem entra | `/autorole ...` |
| **Logs** | Canal de logs e **quais categorias** de log ficam ativas (mensagens, membros, cargos, canais, voz, moderação...) | `/mod logs ...` |
| **Parcerias** | Canal de parcerias e, na mesma seção, o canal de **logs de parceria** | `/parceria configurar`, `ativar`, `desativar` |
| **IA Moderação** | IA de moderação, punições, conta nova e canais armadilha | `/iamod ativar`, `desativar`, `configurar`, `armadilha` |
| **Proteções** | **Antispam**, **Antiraid** (com lockdown manual), **Antinuke** e **Antilink**, cada um em seu cartão | `/iamod antispam`, `antiraid`, `antinuke` |
| **Starboard** | Canal, emoji (inclusive customizado) e mínimo de reações | `/starboard ...` |
| **Servidor** | **Eventos** do bot e **Backups** (criar, restaurar, excluir) | `/servidor eventos`, `/servidor backup` |
| **Sistema de XP** | Mensagem de level up e **cargos por nível** | `/xp cargo` |
| **Crystal Codes** | Painel estilo console para ligar, reiniciar e monitorar seus scripts | — veja [Painel](/docs/crystal-codes/painel) |

## Mensagens automáticas

1. Abra **Mensagens automáticas** → **Nova mensagem**.
2. Escolha o canal, o intervalo e o **modo**: *texto*, *embed* ou *ambos*
   (texto simples + embed na mesma mensagem).
3. Clique em **Testar** para o bot enviar uma amostra na hora.
4. Salve. Use o interruptor da mensagem para pausar sem apagar.

Limite: **5** mensagens por servidor (**15** com Premium de Servidor).

## Logs por categoria

Em **Logs**, marque só as categorias que você quer receber. O canal é um só;
o que muda é *o que* chega nele. Desmarcar uma categoria não apaga nada, só
deixa de enviar.

## Backups do servidor

Em **Servidor → Backups**:

- **Criar** tira um retrato da estrutura (categorias, canais, cargos).
  Limite: **1** backup (**3** com Premium de Servidor).
- **Restaurar** apaga a estrutura atual e recria a do backup. Por segurança,
  é preciso **digitar o nome do backup** para confirmar, e um backup
  automático do estado atual é salvo antes.
- O bot executa o pedido em poucos segundos. Ele precisa estar online e no
  servidor — se não responder em ~90 s, a dashboard avisa.

> Backups guardam **estrutura**, não mensagens nem membros.

## Proteções

A seção **Proteções** reúne quatro sistemas independentes (cada um com seu
botão Salvar):

- **Antispam** — flood, mensagens repetidas e menções em massa.
- **Antiraid** — muitas entradas em pouco tempo; punição + **lockdown**.
  Os botões *Lockdown agora* e *Encerrar lockdown* ficam no próprio cartão.
- **Antinuke** — exclusão/criação em massa de canais e cargos, bans e kicks.
  Tem lista de confiança (IDs que nunca são punidos).
- **Antilink** — apaga links de quem não tem *Gerenciar Servidor*. Funciona
  mesmo com a IA de moderação desligada.

A **análise por IA** de cada proteção é exclusiva do Premium de Servidor;
as regras funcionam normalmente sem ela.
