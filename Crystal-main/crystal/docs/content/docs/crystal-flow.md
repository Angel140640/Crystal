---
title: Crystal Flow (blocos)
description: Monte automações arrastando blocos, no estilo Scratch — "se isso acontece, o bot faz aquilo" — com mais de 350 blocos.
---

# 🧱 Crystal Flow

O **Crystal Flow** é o irmão visual da [Crystal Codes](/docs/crystal-codes): em vez de escrever código, você **encaixa blocos** — igualzinho ao Scratch. A ideia é simples:

> **Quando** algo acontece (um membro entra, alguém manda mensagem, chega 20h…) → **o bot faz** o que você montou.

Tudo é feito no painel, na aba **🧱 Crystal Flow (Blocos)**. Nada de código, nada de token.

## Primeiros passos

1. Abra a [dashboard](https://crystalbot.xyz/dashboard), escolha o servidor e entre em **Crystal Flow (Blocos)**.
2. Clique em **📚 Exemplos…** (Boas-vindas, Anti-link, Comando, Cargo por botão…) ou comece do zero com **➕ Novo**.
3. Arraste um bloco de **⚡ Eventos** (de formato "chapéu") e encaixe blocos de ação embaixo dele.
4. **💾 Salvar** (ou `Ctrl+S`) e **▶ Ligar**. Pronto — o bot recarrega em segundos.

> 💡 Use a caixa **🔎 Buscar bloco** para achar qualquer coisa (ex.: `banir`, `cargo`, `xp`, `embed`).
> Cada servidor pode ter até **10 projetos**, e você pode **exportar/importar** em `.json`.

## Categorias de blocos

| Categoria | O que tem |
|---|---|
| ⚡ **Eventos** | Membro entrou/saiu/foi banido/timeout/apelido/cargo/boost · mensagens (texto, canal, menção, anexo, editada, apagada) · comandos · reações · voz · canais, cargos, tópicos, convites · tickets · subiu de nível · botão/menu/formulário · tempo (a cada N min, todo dia às HH:MM, toda semana) · sinais |
| 📡 **Dados do evento** | Membro, canal, cargo, texto, argumentos do comando, emoji, nível, valor do menu, campos do formulário… |
| 🔁 **Controle** | se/senão, repetir, para cada item, enquanto, esperar, "daqui a N segundos", cooldown, parar, sinais, chance %, tentar/erro, parar/pular |
| 🧩 **Funções** | Crie suas próprias funções com argumentos e valor de retorno |
| ➕ **Operadores** | Contas, comparações, e/ou/não, aleatório, arredondar, limitar… |
| 🔤 **Texto** | Juntar, cortar, trocar, maiúsculas, regex, tem link/convite?, % de caps, contar emojis… |
| 📋 **Listas** | Criar, adicionar, remover, ordenar, embaralhar, sortear, juntar… |
| 📦 **Variáveis** | Variáveis do fluxo, temporárias, **do servidor (persistentes)** e **por membro** (pontos, avisos próprios…) |
| ⏰ **Tempo** | Agora (Brasília), duração formatada, dia da semana, timestamp do Discord… |
| 💬 **Mensagens** | Enviar, responder, DM, embed, botões, menu de seleção, formulário, webhook, editar, apagar, reagir, fixar, limpar, criar tópico… |
| 👤 **Membros** | Banir, expulsar, timeout, avisar, apelido, cargos, mover/desconectar da voz… e dezenas de consultas (idade da conta, cargos, é bot?, tem permissão?…) |
| 🎭 **Cargos** | Criar, editar, apagar, permissões, listar membros… |
| 📁 **Canais** | Criar, renomear, trancar, esconder, modo lento, permissões, clonar, mover… |
| 🖥️ **Servidor** | Nome, membros, boosts, convite, prefixo… |
| ⭐ **XP e Economia** | Ler/dar/tirar XP, nível, ranking, saldo, transferir moedas (usa o mesmo XP e a mesma Crystal Coin do bot) |
| 🌐 **Web e IA** | Requisição GET/POST, ler JSON, **perguntar à IA** (Premium de Servidor) |

## Escrevendo textos com `{placeholders}`

Dentro de qualquer texto você pode usar:

| | |
|---|---|
| `{membro}` `{membro.nome}` `{membro.id}` `{membro.tag}` `{membro.avatar}` | Quem causou o evento |
| `{canal}` `{canal.nome}` `{canal.id}` | Canal do evento |
| `{servidor}` `{servidor.membros}` `{servidor.id}` | Servidor |
| `{mensagem}` `{mensagem.id}` `{mensagem.link}` | Mensagem do evento |
| `{cargo}` `{cargo.nome}` · `{motivo}` · `{nivel}` · `{args}` · `{emoji}` · `{dados}` · `{opcao}` · `{ticket}` · `{convite}` | Dados de outros eventos |
| `{hora}` `{data}` | Horário de Brasília |
| `{minhavariavel}` | Qualquer variável do servidor ou temporária |

Onde um bloco pede **membro, canal ou cargo**, você pode colocar a **menção, o ID ou o nome**. **Vazio = o do evento** (ex.: "enviar mensagem" com canal vazio responde no canal onde tudo aconteceu).

## Botões, menus e formulários

1. Use um bloco **enviar mensagem com botão** e escolha um **id** (ex.: `pegar-cargo`).
2. Crie um evento **quando o botão `pegar-cargo` for clicado** e coloque as ações embaixo.
3. Use **responder ao clique** para falar com quem clicou (só para a pessoa ou para todos).

Formulários funcionam igual: **abrir formulário** dentro de um clique → evento **quando o formulário for enviado** → bloco **resposta nº N do formulário**.

## Limites de segurança

Para ninguém travar o bot (nem sem querer), cada execução tem limites:

- até **4000 passos**, **30 minutos** de duração e **80 ações no Discord**;
- cada "esperar" vai até **10 min**; até **30 tarefas** "daqui a N segundos" ao mesmo tempo;
- funções chamando funções: máx. **20** níveis; sinais encadeados: máx. **4**;
- até **8 execuções simultâneas** e **40 eventos por 10 s** por servidor (o resto é ignorado e avisado no console);
- requisições web: **5 por execução**, só portas 80/443, **sem acesso a redes internas**;
- bloco de IA: **6 perguntas por minuto** por servidor.

O bot só faz o que o **cargo dele** permite — se faltar permissão, o erro aparece no **console** do painel.

## Console

Logo abaixo do editor, o console mostra carregamentos, erros ("o Discord recusou…", "membro não encontrado…") e tudo que você mandar com o bloco **registrar no console do Flow**. Ele atualiza sozinho a cada 4 segundos.

## Crystal Flow × Crystal Codes

Os dois convivem sem problema no mesmo servidor. Use **Flow** pra montar rápido e sem código; use **Codes** quando quiser lógica escrita com mais controle. Se os dois responderem ao mesmo comando, os dois executam — escolha um só pra cada comando.
