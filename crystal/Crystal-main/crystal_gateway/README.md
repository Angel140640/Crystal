# Crystal Gateway (experimental)

Pacote independente do `discord.py` para experimentar comunicação com o Discord Gateway v10.

## Estado

Esta é uma base experimental, não um substituto pronto para produção nem uma API compatível
com discord.py. Implementa descoberta de gateway, Identify, Heartbeat/ACK, Resume, sequência,
reconexão com backoff e encaminhamento de dispatches sem cache automático de guilds/membros.

Limitações atuais: um shard por instância; sem compressão zlib-stream; sem coordenação global
de Identify/session-start-limit entre processos; não implementa REST geral nem modelos de alto
nível, comandos, Views, Modals ou Interactions. Não conecte o token de produção em paralelo
com os bots atuais. Teste com uma aplicação/bot de teste e respeite os limites oficiais.

## Instalação

```bash
python -m pip install -e .
```

## Exemplo

```python
import asyncio
import os
from crystal_gateway import CrystalGatewayClient

async def on_event(name, data):
    print("Evento:", name)  # não imprima dados sensíveis em produção

async def main():
    client = CrystalGatewayClient(
        token=os.environ["DISCORD_BOT_TOKEN"],
        intents=1,  # GUILDS; habilite apenas os intents realmente necessários
        on_event=on_event,
    )
    try:
        await client.start()
    finally:
        await client.close()

asyncio.run(main())
```

`intents` é o bitmask oficial do Discord. Intents privilegiados também precisam estar
habilitados no Developer Portal e aprovados quando aplicável.

Documentação: https://discord.com/developers/docs/events/gateway
