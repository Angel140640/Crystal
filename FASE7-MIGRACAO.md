# Fase 7 — Migração inicial das Cogs

Esta entrega inicia a migração real das Cogs, sem alterar as Cogs originais que
continuam executadas pelo `discord.py`.

## Migrada nesta entrega

- `crystal/bot1/cogs_gateway/display_name.py`
- `crystal/bot2/cogs_gateway/display_name.py`

A Cog `ProfileDecorator` foi reescrita para usar o `DiscordREST` do
`crystal_gateway`, mantendo os IDs de fonte/efeito/cores e o endpoint
`PATCH /guilds/{guild_id}/members/@me`. Ela também usa o ciclo de vida `cog_load`
/`cog_unload` e o evento `on_guild_join` do framework novo.

## Como carregar para teste

O framework novo ainda não substitui os processos de produção. Com o diretório
do bot no `PYTHONPATH`, carregue a extensão `cogs_gateway.display_name` em uma
instância `CrystalBot` que já tenha `rest` configurado.

## Ainda não migrado

As Cogs originais em `cogs/` e `desenvolvimento/` foram preservadas sem
modificações. O `app.py` atual continua sendo o inicializador `discord.py`.
Não remova `discord.py` nem troque o inicializador nesta etapa.

A próxima leva deve migrar Cogs simples de tarefas/eventos e, em seguida,
comandos e componentes mais complexos. Cada Cog só deve ser marcada como
migrada após testes de comportamento e integração.
