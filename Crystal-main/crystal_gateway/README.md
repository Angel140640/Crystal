# Crystal Gateway

Biblioteca independente para comunicação com o Discord Gateway v10. O objetivo é substituir
progressivamente a camada `discord.py` do Crystal, sem prometer compatibilidade automática.

## Implementado nesta fase

- Gateway v10 com `Identify`, `Resume`, `Heartbeat` e `Heartbeat ACK`.
- `zlib-stream` persistente para frames binários.
- Reconexão com backoff e tratamento dos principais close codes.
- Leitura de `session_start_limit` na descoberta do Gateway.
- `IdentifyCoordinator` com reserva multiprocesso por arquivo (Linux/Termux), compartilhada
  entre Bot 1 e Bot 2 no mesmo dispositivo.
- `ShardManager` para iniciar e encerrar um conjunto de shards por processo.
- Encaminhamento assíncrono dos eventos Gateway sem dependência de `discord.py`.

## Ainda não implementado

Esta versão ainda **não** substitui `discord.py` em produção. Ainda faltam REST completo,
rate limits REST, modelos/cache de Guild/Member/Message, sistema de eventos de alto nível,
comandos prefixados e slash, permissões, extensões/tarefas, e componentes de interação
(Views, Buttons, Selects e Modals). As Cogs atuais não devem ser conectadas diretamente ainda.

## Instalação no projeto

```bash
cd ~/Crystal/Crystal-main/crystal_gateway
python -m pip install -e .
```

## Coordenação dos quatro shards em dois processos

Os dois processos precisam apontar para o **mesmo arquivo** `identify_state.json` e usar o
mesmo token. O arquivo guarda somente a agenda/contadores de Identify, nunca o token.

Bot 1:

```python
manager = ShardManager(
    token=TOKEN,
    intents=INTENTS,
    on_event=on_gateway_event,
    shard_ids=[0, 1],
    shard_count=4,
    identify_coordinator=IdentifyCoordinator(
        "~/.crystal/identify_state.json", max_concurrency=1
    ),
)
```

Bot 2 usa a mesma configuração, mudando apenas `shard_ids=[2, 3]`.

> O caminho `~` deve ser expandido com `Path(...).expanduser()` antes de criar o
> `IdentifyCoordinator`. Exemplo completo:

```python
from pathlib import Path
from crystal_gateway import IdentifyCoordinator, ShardManager

coordinator = IdentifyCoordinator(
    Path("~/.crystal/identify_state.json").expanduser(),
    max_concurrency=1,  # atualizado pela resposta /gateway/bot
)
manager = ShardManager(
    token=TOKEN,
    intents=INTENTS,
    on_event=on_gateway_event,
    shard_ids=[0, 1],  # [2, 3] no segundo processo
    shard_count=4,
    identify_coordinator=coordinator,
)
await manager.start()
try:
    await manager.wait()
finally:
    await manager.close()
```

A coordenação por arquivo funciona para processos no mesmo host Linux/Termux. Se os bots
forem executados em máquinas diferentes, será necessário trocar por um coordenador distribuído.

## Testes

```bash
python -m unittest discover -s tests -v
```

Intents privilegiados precisam estar habilitados no Developer Portal. Não rode a nova conexão
com o mesmo token em paralelo aos bots atuais: primeiro valide em uma aplicação de teste.

Documentação oficial: https://discord.com/developers/docs/events/gateway

## Fase 2 — REST inicial

A camada `DiscordREST` fornece uma interface HTTP assíncrona independente de `discord.py`:

- Autenticação de bot e `User-Agent`.
- Métodos `get`, `post`, `put`, `patch`, `delete` e `request`.
- Normalização de rotas e associação aos buckets informados pelo Discord.
- Espera por limites por bucket e pelo limite global.
- Retentativa de `429` respeitando `retry_after` e tratamento de erros HTTP tipados.
- Retentativas limitadas para falhas de transporte/timeout.

Exemplo:

```python
from crystal_gateway import DiscordREST

async with DiscordREST(TOKEN) as rest:
    me = await rest.get("/users/@me")
    print(me["username"])
```

Esta ainda é a base REST genérica. Os métodos de domínio (enviar mensagem, editar canal,
banir membro etc.), upload multipart, modelos tipados e cache serão implementados em etapas
seguintes. Não conecte as Cogs atuais ainda.

### Testes

Use ambos os comandos a partir de `crystal_gateway/`:

```bash
python -m unittest discover -s tests -v
python -m pytest -q
```

A pasta `tests` agora é um pacote Python para que o `unittest` faça a descoberta de forma
consistente. A suíte desta entrega contém testes de compressão, coordenação de Identify,
validação de shards, autenticação REST, erros HTTP, buckets e retentativa de rate limit.

## Fase 3 — modelos, estado e eventos

A Fase 3 adiciona a primeira camada de estado de alto nível, ainda sem tentar
reproduzir toda a API de `discord.py`:

- Modelos independentes: `User`, `Member`, `Guild`, `Role`, `Channel`,
  `Message` e `Attachment`.
- `ConnectionState` processa `READY`, eventos de guild, canais, cargos,
  membros, mensagens e atualização do usuário atual.
- Cache limitado de mensagens (`message_cache_size`) e caches de guilds,
  canais e usuários.
- `EventDispatcher` fornece `add_listener`, `remove_listener`, `dispatch` e
  `wait_for` assíncronos.
- `Channel.send`, `Message.reply`, `Message.edit` e `Message.delete` usam o
  `DiscordREST` associado ao estado.

Exemplo de integração do callback do Gateway:

```python
from crystal_gateway import ConnectionState, EventDispatcher, ShardManager

state = ConnectionState(message_cache_size=1000)
events = state.dispatcher

async def on_message(message):
    print(message.author, message.content)

events.add_listener(on_message, "on_message_create")

async def gateway_event(shard_id, event_name, payload):
    await state.process(event_name, payload)
```

O exemplo mostra apenas o encaixe do estado no callback. Para enviar mensagens,
crie `DiscordREST` e passe-o a `ConnectionState(rest=rest)`. Esta etapa ainda
não implementa permissões completas, intents/cache de membros completo,
threads, voz, componentes/interactions, comandos nem compatibilidade integral
com as Cogs existentes.

### Testes

Execute a partir desta pasta:

```bash
python -m unittest discover -s tests -v
```


## Fase 4 — framework de comandos prefixados

A versão 0.4 adiciona uma base independente de `discord.py` para comandos prefixados:

- `CrystalBot`, `Cog` e `GroupCog`;
- decorators `@command`, `@group`, `@check`, `@has_permissions`, `@is_owner` e `@cooldown`;
- `Context` com `send` e `reply`;
- grupos e subcomandos;
- carregamento, descarregamento e recarga de extensões com `setup(bot)`;
- listeners, `wait_for` e `wait_until_ready`;
- tarefas periódicas com `@loop`;
- despacho de `MESSAGE_CREATE` para o parser de prefixo.

Exemplo mínimo:

```python
from crystal_gateway import CrystalBot, Cog, command

bot = CrystalBot(command_prefix="!", intents=3276799)

class Geral(Cog):
    @command()
    async def ping(self, ctx):
        await ctx.send("Pong!")

async def setup(bot):
    await bot.add_cog(Geral())
```

O framework ainda não é compatível com a API inteira de `discord.ext.commands`: conversores avançados, argumentos tipados, hybrid commands, slash commands, autocomplete, permissões por overwrite de canal e componentes de interação permanecem para fases seguintes. `has_permissions` usa o conjunto de permissões dos cargos em nível de servidor e ainda não calcula overwrites de canal.

Para executar o bot, carregue as extensões antes de `await bot.start(TOKEN)`. O método `start` mantém o Gateway ativo até o encerramento. Não use o mesmo token simultaneamente na implementação antiga e na nova.


## Fase 5 — Slash Commands e Interactions

A base inicial da Fase 5 adiciona `Interaction`, ciclo de resposta (reply/defer),
followups e uma árvore de application commands. Exemplo:

```python
from crystal_gateway import CrystalBot, app_command

bot = CrystalBot(command_prefix="!", intents=YOUR_INTENTS)

@bot.event
async def on_ready():
    # Sincronize uma vez após validar a aplicação; comandos globais podem demorar
    # para propagar. Para desenvolvimento, prefira sync(guild_id=...).
    await bot.tree.sync(guild_id=YOUR_TEST_GUILD_ID)

@bot.tree.command(name="ping", description="Verifica a latência")
async def ping(interaction):
    await interaction.response.send_message("Pong!")

# Ou use @app_command em métodos de Cogs e registre via bot.tree.add_command(...)
```

`Interaction.response` oferece `send_message`, `defer` e `edit_message`.
`Interaction` oferece `edit_original_response`, `original_response`,
`delete_original_response` e `followup.send`.

Limitações desta etapa: opções simples (`str`, `int`, `bool`, `float`); não há ainda
autocomplete, grupos/subcomandos de application commands, resolved data completo,
permissões dinâmicas, context-menu commands ou componentes completos (Buttons,
Selects, Modals). Não trate esta fase como pronta para produção.
