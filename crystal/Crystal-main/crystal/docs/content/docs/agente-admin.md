---
title: Agente Admin (IA)
description: Um agente de IA para administradores que executa ações reais no servidor — banir, cargos, canais e Crystal Codes — com confirmação.
---

# 🛡️ Agente Admin (IA)

Pense no PowerShell normal versus o *prompt de comando como administrador*: o `/ia criar` conversa, o **Agente Admin** também **age**.

> 💎 Exclusivo de servidores com **Premium de Servidor** · só **administradores** usam.

## Comandos

| Comando | O que faz |
|---|---|
| `/iamod chat criar` | Cria seu canal privado com o agente (apagado após **15 min** sem mensagens) |
| `/iamod chat excluir` | Apaga o seu canal agora |
| `/iamod chat tools` | Lista o que o agente sabe fazer |

## Exemplos de pedidos

- *"Cria um cargo `/perm` vermelho com permissão de administrador"*
- *"Bane o @fulano por spam e apaga 1 dia de mensagens"*
- *"Muta o Fulano por 2 horas — flood no #geral"*
- *"Cria uma categoria Staff privada para o cargo Moderador"*
- *"Faz um .cc que dá boas-vindas e conta quantos membros entraram"*

## Como a segurança funciona

- O agente **propõe**; você **confirma nos botões** (só quem criou o canal clica). Nada muda antes disso.
- 🔴 **Destrutivas** (ban, kick, apagar cargo/canal, limpar mensagens, cargos com permissões perigosas, publicar `.cc`) sempre pedem confirmação. 🟡 As demais podem ser liberadas com **⚡ Executar e não perguntar mais** (vale só para aquele canal).
- **Hierarquia**: nunca age no dono, no bot, em você mesmo (punições) ou em cargos iguais/acima do seu ou do bot.
- Limites por pedido: 10 ações, no máximo 5 destrutivas.
- Se houver mais de um membro com o mesmo nome, o agente **pergunta** qual (por ID).
- Punições entram em `/mod punishment list`; tudo fica registrado e vai ao canal de logs de moderação.
- Premium e permissão de administrador são revalidados a cada mensagem.

## Crystal Codes pelo agente

Peça um sistema e o agente escreve o `.cc` completo (inclusive `var global`), **valida** o código e pergunta, **na mesma confirmação**:

1. **Publicar e reiniciar a Crystal Codes**
2. **Só publicar** (sem reiniciar)
3. **Cancelar**

O arquivo aparece em **Dashboard → Crystal Codes → Arquivos**, como se você mesmo tivesse criado, e a ação aparece no **Console**. Reiniciar só tem efeito se a Crystal Codes estiver ligada no servidor. Veja [Crystal Codes](/docs/crystal-codes).

## Requisitos

- O cargo do bot precisa estar **acima** dos cargos que ele vai gerenciar, com as permissões necessárias.
- O bot precisa da `GROQ_API_KEY` configurada.
