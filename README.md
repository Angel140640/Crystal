# Deploy — Crystal (VPS)

## 1. Coloca o código no lugar certo

```bash
sudo mv crystal /opt/crystal
sudo chown -R root:root /opt/crystal
```

Estrutura final:

```
/opt/crystal/
├── bot/     # o bot Discord (discord.py, sem porta HTTP)
├── api/     # api.crystalbot.xyz  (porta 3000)
├── site/    # site.crystalbot.xyz (porta 8000)
├── admin/   # admin.crystalbot.xyz (porta 8002) — painel restrito a devs
└── docs/    # docs.crystalbot.xyz (porta 3001)
```

Cada pasta tem seu próprio `requirements.txt` e `.env` — instala as dependências
de cada um separado (de preferência em venvs separadas):

```bash
cd /opt/crystal/bot  && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd /opt/crystal/api  && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd /opt/crystal/site && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd /opt/crystal/admin && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd /opt/crystal/docs && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Se for usar venv, troca o `ExecStart` dos `.service` (pasta `system-configs/systemd/`)
de `/usr/bin/python3` pra `/opt/crystal/<pasta>/.venv/bin/python3`.

## 2. systemd

```bash
sudo cp system-configs/systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now crystal-bot crystal-api crystal-site crystal-admin crystal-docs
sudo systemctl status crystal-bot crystal-api crystal-site crystal-admin crystal-docs
```

Logs de cada um: `journalctl -u crystal-api -f` (troca o nome do serviço).

## 3. Nginx

```bash
sudo cp system-configs/nginx/*.conf /etc/nginx/sites-available/
sudo ln -s /etc/nginx/sites-available/site.crystalbot.xyz.conf /etc/nginx/sites-enabled/
sudo ln -s /etc/nginx/sites-available/bot.crystalbot.xyz.conf  /etc/nginx/sites-enabled/
sudo ln -s /etc/nginx/sites-available/api.crystalbot.xyz.conf  /etc/nginx/sites-enabled/
sudo ln -s /etc/nginx/sites-available/admin.crystalbot.xyz.conf /etc/nginx/sites-enabled/
sudo ln -s /etc/nginx/sites-available/docs.crystalbot.xyz.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

Os configs aqui são só HTTP (porta 80), pra validar que o proxy_pass tá
batendo certo primeiro. Depois de confirmar que cada domínio responde,
roda o Certbot pra HTTPS:

```bash
sudo certbot --nginx -d site.crystalbot.xyz -d bot.crystalbot.xyz -d api.crystalbot.xyz -d admin.crystalbot.xyz -d docs.crystalbot.xyz
```

(o Certbot reescreve os `.conf` sozinho pra adicionar o `listen 443 ssl` e o redirect de 80 → 443)

## Observações

- **`bot/`** não sobe servidor HTTP nenhum (é só o processo do discord.py) — a porta
  2052 do seu diagrama deve ser algo externo a esse código (painel/API do Pterodactyl,
  se for o caso). Se `bot.crystalbot.xyz` não responder nada, é esperado — só ajusta
  o proxy pra apontar pro que realmente escuta ali.
- Os `.env` de cada pasta vieram junto (são os originais que você me mandou) — confere
  se os valores (Mongo URI, tokens, etc.) ainda são os que você quer usar em produção
  antes de subir os serviços.
- **`admin/`** é o painel interno (visão geral, logs, banimentos, economia, VIPs e
  lista de servidores). Login via Discord OAuth, mas só quem estiver cadastrado na
  collection `devs` (`*cmdadmin devs add <id>`, no bot) passa da tela de login — os
  outros caem em "Acesso negado". Precisa do mesmo `CLIENT_ID` e `INTERNAL_API_KEY`
  do `site`/`api`, e de `https://admin.crystalbot.xyz/callback` cadastrado como
  Redirect URI no app do Discord Developer Portal.
- `EnvironmentFile=` nos `.service` já aponta pro `.env` de cada pasta — não precisa
  duplicar variável nenhuma no systemd.
