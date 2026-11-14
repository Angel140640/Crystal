---
title: Tickets
description: Sistema de atendimento por canais privados.
---

# 🎫 Tickets

O sistema de tickets cria canais privados para atendimento — suporte,
denúncias, dúvidas — entre um membro e a equipe (staff) do servidor.

## Configuração (pela dashboard)

Tudo é configurado em **[dashboard](https://site.crystalbot.xyz/dashboard) → Tickets**:
categoria, cargo de staff, canal de logs e o **painel** (título, descrição,
cor, botões ou menu suspenso). Use o botão de envio da aba para publicar o painel no canal
escolhido — não há mais `/ticket painel`, `/ticket setup` etc.

Se um painel antigo parar de responder, use o menu de contexto
**Corrigir Painel** (botão direito na mensagem do painel → Apps).

## Dentro de um ticket

| Comando | O que faz |
|---|---|
| `/ticket criar` | Abre um ticket manualmente (sem passar pelo painel) |
| `/ticket claim` | A staff assume a responsabilidade pelo atendimento |
| `/ticket adicionar <membro>` | Adiciona alguém à conversa |
| `/ticket remover <membro>` | Remove alguém da conversa |
| `/ticket renomear <nome>` | Renomeia o canal do ticket |
| `/ticket transcript` | Gera um histórico completo da conversa |
| `/ticket fechar` | Fecha e arquiva o ticket |

Ao fechar, o transcript é automaticamente enviado para o canal de logs
configurado, preservando o histórico mesmo depois do canal ser apagado.

## Quem pode o quê

- **Claim e fechar:** apenas quem tem um dos **cargos de staff** configurados
  na dashboard (o autor do ticket não fecha o próprio ticket). Se nenhum
  cargo de staff estiver configurado, vale a permissão de Administrador.
- Ao abrir o ticket, o bot menciona o autor **e os cargos de staff** na
  mensagem inicial.
