# Crystal Metrics

Os processos instâncias `INSTANCE=1` (crystal) e `INSTANCE=2` (arcane) agora coletam métricas agregadas a cada 60 segundos.

- `rss_mb`: memória residente atual do processo (RSS), quando o sistema permite medir.
- `cpu_percent`: estimativa de CPU consumida no intervalo desde a amostra anterior; pode ultrapassar 100% em processos multithread.
- `gateway_events_total`: payloads recebidos pelo evento `on_socket_response` do discord.py.
- `dispatch_events_total`: payloads que contêm um tipo de dispatch (`t`).
- `uptime_seconds` e `pid`: identificação da amostra.

As amostras são gravadas na coleção usada por `bot_status`, nos documentos
`metrics:crystal` e `metrics:arcane` (conforme `INSTANCE_ID`). O monitor não
armazena conteúdo de mensagens nem payloads completos.

A medição usa `psutil` se já estiver instalado; caso contrário, tenta `/proc/self/status`
no Linux. Em sistemas sem essas fontes, `rss_mb` pode ser `null`. Nenhuma dependência
nova é obrigatória.

## Limitações

Estas métricas estabelecem um baseline, mas não instrumentam individualmente cada cog,
consulta Mongo ou operação HTTP. `gateway_events_total` conta payloads observados pelo
evento público do discord.py, não pacotes de rede brutos. Instale `psutil` opcionalmente
se desejar medições portáveis mais consistentes.
