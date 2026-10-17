"""
Crystal — serviço BOT
Processo isolado que roda apenas o discord.py. Não sobe Flask nem porta HTTP.
Publica seu estado (guilds, comandos, status) no MongoDB para os serviços
`api` e `site` consumirem sem precisar de acesso direto ao gateway do Discord.
"""
import os
import asyncio
import time

import discord
import aiohttp
from discord.ext import commands, tasks
from dotenv import load_dotenv

from utils.db import prefixes, shards, bot_status
from utils.shard_account import create_shard_stats

load_dotenv()

INSTANCE_ID = os.getenv("INSTANCE_ID", "default")
OWNER_ID = 1415163300546875492
DEFAULT_PREFIX = "*"

intents = discord.Intents.default()
intents.guilds = True          # Já vem True por padrão
intents.members = True         # Privilegiada
intents.presences = False       # Privilegiada
intents.message_content = True
# Privilegiada

COGS_VISIVEIS = {
    "Economia":                 ("💎", "Economia"),
    "CrystalCoin":              ("🪙", "CrystalCoin"),
    "Bolsa":                    ("📊", "Bolsa de Valores"),
    "Bingo":                    ("🎱", "Bingo"),
    "Moderação":                ("🛡️", "Moderação"),
    "Perfil":                   ("👤", "Perfil"),
    "Prefixo":                  ("⚙️", "Configurações", "Servidor"),
    "Tickets":                  ("🎫", "Tickets"),
    "Utilidades":               ("🔧", "Utilidades"),
    "Vip":                      ("💎", "Premium"),
    "XP":                       ("⭐", "Sistema de XP"),
    "Entrada":                  ("👋", "Boas-vindas"),
    "Diversão":                 ("🎭", "Diversão", "Diversao"),
    "Casamento":                ("💍", "Casamento"),
    "Gerenciamento de Cargos":  ("🎭", "Cargos"),
    "MensagensAuto":            ("📨", "Msgs Automáticas"),
    "Cassino":                  ("🎰", "Cassino"),
    "Parcerias":                ("🤝", "Parcerias"),
    "IAModeracao":              ("🤖", "IA Moderação"),
    "Eventos":                  ("📅", "Eventos"),
    "Sapinho":                  ("🐸", "Tamagotchi"),
    "Memes":                    ("😂", "Memes", "Memes2"),
    "Counting":                 ("🔢", "Contador"),
    "TopGGRewards":             ("⬆️", "Top.gg"),
    "Sorteios":                 ("🎉", "Sorteios"),
    "Starboard":                ("🌟", "Starboard"),
    "Birthday":                 ("🎂", "Aniversários"),
    "Create":                   ("🎨", "Criação"),
    "IAChat":                   ("🧠", "IA Chat"),
    "Temps":                    ("⏳", "Temporários"),
    "YoutubeNotify":            ("📺", "YouTube"),
}


async def get_prefix(bot, message):
    if not message.guild:
        return DEFAULT_PREFIX
    data = await prefixes.find_one({"guild_id": message.guild.id})
    if data:
        return data.get("prefix", DEFAULT_PREFIX)
    return DEFAULT_PREFIX


bot = commands.AutoShardedBot(
    command_prefix=get_prefix,
    intents=intents,
    help_command=None,
    shard_count=4,
    shard_ids=[0, 1]
)

bot.shard_stats = create_shard_stats(bot)

def _cmd_flags(cmd) -> tuple[bool, bool]:
    checks_src = " ".join(getattr(c, "__qualname__", str(c)) for c in getattr(cmd, "checks", []))
    admin = "admin" in checks_src.lower() or "has_permissions" in checks_src.lower()
    premium = "premium" in checks_src.lower()
    return admin, premium


def _serialize_command(cmd, prefix: str = "") -> dict:
    aliases = list(cmd.aliases or [])
    nome = f"{prefix}{cmd.name}" if prefix else cmd.name
    usage = f"/{nome}"
    if getattr(cmd, "signature", ""):
        usage += f" {cmd.signature}"
    admin, premium = _cmd_flags(cmd)
    desc = cmd.description or "Sem descrição."
    if "」" in desc:
        desc = desc.split("」", 1)[-1].strip()
    return {
        "name": nome,
        "description": desc,
        "aliases": aliases,
        "usage": usage,
        "admin": admin,
        "premium": premium,
        "cog": cmd.cog_name or "Outros",
    }


def _categoria_de(cog_name: str):
    """
    Resolve o nome real de uma cog para a chave "visível" correspondente em
    COGS_VISIVEIS. Suporta cogs "apelidadas": uma entrada tipo
    ("😂", "Memes", "Memes2") diz que comandos da cog Memes2 caem na mesma
    categoria "Memes". Retorna None se a cog não deve aparecer no site.
    """
    if cog_name in COGS_VISIVEIS:
        return cog_name
    for chave, valor in COGS_VISIVEIS.items():
        if cog_name in valor[2:]:
            return chave
    return None


def _build_commands_payload() -> list[dict]:
    """
    Varre bot.commands e monta a lista "achatada" de comandos que o site
    exibe. Precisa ser recursivo: comandos podem ter subcomandos, e um
    subcomando pode ser ele mesmo um grupo com subcomandos (ex: /sapinho
    acao brincar). Se parar em 1 nível, grupos aninhados como esse contam
    como 1 comando só em vez dos N que realmente têm.
    """
    payload = []

    def _visitar(cmd, categoria, prefixo=""):
        if hasattr(cmd, "commands") and cmd.commands:
            for sub in sorted(cmd.commands, key=lambda c: c.name):
                _visitar(sub, categoria, prefixo=f"{prefixo}{cmd.name} ")
        else:
            serializado = _serialize_command(cmd, prefix=prefixo)
            # Normaliza pra chave "visível" (ex: cog Memes2 -> categoria "Memes"),
            # senão o site não acha essa chave em categorias_visiveis.
            serializado["cog"] = categoria
            payload.append(serializado)

    for cmd in sorted(bot.commands, key=lambda c: c.name):
        cog_name = cmd.cog_name or "Outros"
        categoria = _categoria_de(cog_name)
        if categoria is None:
            continue
        _visitar(cmd, categoria)

    return payload


async def publish_status():
    """Grava o estado atual do bot no Mongo (lido pela API)."""
    guilds_payload = [
        {
            "id": str(g.id),
            "name": g.name,
            "icon_url": str(g.icon.url) if g.icon else None,
            "member_count": g.member_count,
        }
        for g in bot.guilds
    ]
    # Antes isso era chamado duas vezes (uma pra "commands", outra pra
    # "commands_count") — refazia toda a varredura de bot.commands à toa
    # a cada 30s. Agora computa uma vez só.
    commands_payload = _build_commands_payload()
    await bot_status.update_one(
        {"_id": f"status:{INSTANCE_ID}"},
        {"$set": {
            "ready": bot.is_ready(),
            "users": len(bot.users),
            "servers": len(bot.guilds),
            "guild_ids": [str(g.id) for g in bot.guilds],
            "guilds": guilds_payload,
            "commands": commands_payload,
            "commands_count": len(commands_payload),
            "categorias_visiveis": {k: [v[0], v[1]] for k, v in COGS_VISIVEIS.items()},
            "updated_at": time.time(),
        }},
        upsert=True,
    )


@tasks.loop(seconds=30)
async def status_publisher():
    try:
        await publish_status()
    except Exception as e:
        print(f"⚠️ Erro ao publicar status no Mongo: {e}")


async def ensure_indexes():
    """
    Cria (ou confirma) os índices usados pelas queries mais frequentes.
    Sem índice, cada find_one/count_documents vira um collection scan —
    fica cada vez mais lento conforme o Mongo cresce. `create_index` é
    idempotente (não recria se já existir), então é seguro rodar sempre.
    """
    from utils.db import (
        users, economy, config_servidores, snippets, ticket_config,
        custom_commands, cassino_stats, tickets_db, afk_users, prefixes, sapinhos,
        logs, known_users, banned_users, banned_servers, devs,
    )
    try:
        await asyncio.gather(
            users.create_index("user_id", unique=True),
            economy.create_index("user_id", unique=True),
            config_servidores.create_index("guild_id", unique=True),
            snippets.create_index([("user_id", 1), ("nome", 1)], unique=True),
            ticket_config.create_index("guild_id", unique=True),
            custom_commands.create_index([("guild_id", 1), ("name", 1)], unique=True),
            cassino_stats.create_index([("user_id", 1), ("game", 1)], unique=True),
            tickets_db.create_index("channel_id"),
            afk_users.create_index("user_id", unique=True),
            prefixes.create_index("guild_id", unique=True),
            sapinhos.create_index("user_id", unique=True),
            # Usados pelo painel admin.crystalbot.xyz
            logs.create_index([("timestamp", -1)]),
            logs.create_index([("tipo", 1), ("timestamp", -1)]),
            logs.create_index("guild_id"),
            logs.create_index("user_id"),
            known_users.create_index("user_id", unique=True),
            known_users.create_index("username"),
            banned_users.create_index("user_id", unique=True),
            banned_servers.create_index("server_id", unique=True),
            devs.create_index("user_id", unique=True),
        )
    except Exception as e:
        print(f"⚠️ Erro ao criar índices do Mongo: {e}")


@bot.event
async def on_ready():
    if not hasattr(bot, "_shard_stats_started"):
        bot._shard_stats_started = True
        bot.shard_stats.start()

    # bot.tree.sync() bate na API REST do Discord e está sujeito a
    # rate-limit — sincronizar de novo em TODO on_ready (que dispara em
    # cada reconexão de shard, não só no boot) gera latência/uso de rate
    # limit desnecessário. Agora só sincroniza uma vez por processo.
    if not hasattr(bot, "_synced_once"):
        bot._synced_once = True
        try:
            await bot.tree.sync()
        except Exception as e:
            print(f"Erro ao syncar slash commands: {e}")
        await ensure_indexes()

    await publish_status()

    if not status_publisher.is_running():
        status_publisher.start()

    print(f"Crystal ligada como {bot.user}")


@bot.event
async def on_guild_join(guild):
    await publish_status()


@bot.event
async def on_guild_remove(guild):  await publish_status()


async def load_cogs():
    """
    Suporta dois formatos, para permitir migração gradual:
      1) Pacote novo:  cogs/economia/cog.py   → carregado como cogs.economia.cog
         (o próprio cog.py importa seus arquivos de subcomando irmãos antes
         de registrar o Cog — ver economia/cog.py como referência)
      2) Arquivo solto: cogs/prefix.py        → carregado como cogs.prefix
    """
    for base in ("./cogs", "./desenvolvimento"):
        for raiz, pastas, arquivos in os.walk(base):
            if "__pycache__" in raiz:
                continue

            pacote = raiz.strip("./").replace("/", ".").replace("\\", ".")

            if "cog.py" in arquivos:
                # Formato novo: só cog.py é uma extension; os demais .py da
                # pasta são módulos de subcomando importados por ele mesmo.
                modulo = f"{pacote}.cog"
                try:
                    await bot.load_extension(modulo)
                    print(f"✅ Cog (pacote) carregada: {modulo}")
                except Exception as e:
                    print(f"❌ Erro em {modulo}: {e}")
                continue

            if raiz not in ("./cogs", "cogs", "./desenvolvimento", "desenvolvimento"):
                # Pasta sem cog.py que não é a raiz: não é um pacote de cog
                # reconhecido — ignora (evita tentar carregar módulos soltos
                # de apoio como extension).
                continue

            for filename in arquivos:
                if filename.endswith(".py") and filename != "__init__.py":
                    modulo = f"{pacote}.{filename[:-3]}"
                    try:
                        await bot.load_extension(modulo)
                        print(f"✅ Cog carregada: {modulo}")
                    except Exception as e:
                        print(f"❌ Erro em {modulo}: {e}")

async def main():
    async with aiohttp.ClientSession() as session:
        bot.session = session
        async with bot:
            await load_cogs()
            print(len(bot.commands))
            await bot.start(os.getenv("TOKEN"))


if __name__ == "__main__":
    asyncio.run(main())
"""
Crystal — serviço BOT
Processo isolado que roda apenas o discord.py. Não sobe Flask nem porta HTTP.
Publica seu estado (guilds, comandos, status) no MongoDB para os serviços
`api` e `site` consumirem sem precisar de acesso direto ao gateway do Discord.
"""
import os
import asyncio
import time

import discord
import aiohttp
from discord.ext import commands, tasks
from dotenv import load_dotenv

from utils.db import prefixes, shards, bot_status
from utils.shard_account import create_shard_stats

load_dotenv()

INSTANCE_ID = os.getenv("INSTANCE_ID", "default")
OWNER_ID = 1415163300546875492
DEFAULT_PREFIX = "*"

intents = discord.Intents.default()
intents.guilds = True          # Já vem True por padrão
intents.members = True         # Privilegiada
intents.presences = False       # Privilegiada
intents.message_content = True
# Privilegiada

COGS_VISIVEIS = {
    "Economia":                 ("💎", "Economia"),
    "CrystalCoin":              ("🪙", "CrystalCoin"),
    "Bolsa":                    ("📊", "Bolsa de Valores"),
    "Bingo":                    ("🎱", "Bingo"),
    "Moderação":                ("🛡️", "Moderação"),
    "Perfil":                   ("👤", "Perfil"),
    "Prefixo":                  ("⚙️", "Configurações", "Servidor"),
    "Tickets":                  ("🎫", "Tickets"),
    "Utilidades":               ("🔧", "Utilidades"),
    "Vip":                      ("💎", "Premium"),
    "XP":                       ("⭐", "Sistema de XP"),
    "Entrada":                  ("👋", "Boas-vindas"),
    "Diversão":                 ("🎭", "Diversão", "Diversao"),
    "Casamento":                ("💍", "Casamento"),
    "Gerenciamento de Cargos":  ("🎭", "Cargos"),
    "MensagensAuto":            ("📨", "Msgs Automáticas"),
    "Cassino":                  ("🎰", "Cassino"),
    "Parcerias":                ("🤝", "Parcerias"),
    "IAModeracao":              ("🤖", "IA Moderação"),
    "Eventos":                  ("📅", "Eventos"),
    "Sapinho":                  ("🐸", "Tamagotchi"),
    "Memes":                    ("😂", "Memes", "Memes2"),
    "Counting":                 ("🔢", "Contador"),
    "TopGGRewards":             ("⬆️", "Top.gg"),
    "Sorteios":                 ("🎉", "Sorteios"),
    "Starboard":                ("🌟", "Starboard"),
    "Birthday":                 ("🎂", "Aniversários"),
    "Create":                   ("🎨", "Criação"),
    "IAChat":                   ("🧠", "IA Chat"),
    "Temps":                    ("⏳", "Temporários"),
    "YoutubeNotify":            ("📺", "YouTube"),
}


async def get_prefix(bot, message):
    if not message.guild:
        return DEFAULT_PREFIX
    data = await prefixes.find_one({"guild_id": message.guild.id})
    if data:
        return data.get("prefix", DEFAULT_PREFIX)
    return DEFAULT_PREFIX


bot = commands.AutoShardedBot(
    command_prefix=get_prefix,
    intents=intents,
    help_command=None,
    shard_count=4,
    shard_ids=[0, 1]
)

bot.shard_stats = create_shard_stats(bot)

def _cmd_flags(cmd) -> tuple[bool, bool]:
    checks_src = " ".join(getattr(c, "__qualname__", str(c)) for c in getattr(cmd, "checks", []))
    admin = "admin" in checks_src.lower() or "has_permissions" in checks_src.lower()
    premium = "premium" in checks_src.lower()
    return admin, premium


def _serialize_command(cmd, prefix: str = "") -> dict:
    aliases = list(cmd.aliases or [])
    nome = f"{prefix}{cmd.name}" if prefix else cmd.name
    usage = f"/{nome}"
    if getattr(cmd, "signature", ""):
        usage += f" {cmd.signature}"
    admin, premium = _cmd_flags(cmd)
    desc = cmd.description or "Sem descrição."
    if "」" in desc:
        desc = desc.split("」", 1)[-1].strip()
    return {
        "name": nome,
        "description": desc,
        "aliases": aliases,
        "usage": usage,
        "admin": admin,
        "premium": premium,
        "cog": cmd.cog_name or "Outros",
    }


def _categoria_de(cog_name: str):
    """
    Resolve o nome real de uma cog para a chave "visível" correspondente em
    COGS_VISIVEIS. Suporta cogs "apelidadas": uma entrada tipo
    ("😂", "Memes", "Memes2") diz que comandos da cog Memes2 caem na mesma
    categoria "Memes". Retorna None se a cog não deve aparecer no site.
    """
    if cog_name in COGS_VISIVEIS:
        return cog_name
    for chave, valor in COGS_VISIVEIS.items():
        if cog_name in valor[2:]:
            return chave
    return None


def _build_commands_payload() -> list[dict]:
    """
    Varre bot.commands e monta a lista "achatada" de comandos que o site
    exibe. Precisa ser recursivo: comandos podem ter subcomandos, e um
    subcomando pode ser ele mesmo um grupo com subcomandos (ex: /sapinho
    acao brincar). Se parar em 1 nível, grupos aninhados como esse contam
    como 1 comando só em vez dos N que realmente têm.
    """
    payload = []

    def _visitar(cmd, categoria, prefixo=""):
        if hasattr(cmd, "commands") and cmd.commands:
            for sub in sorted(cmd.commands, key=lambda c: c.name):
                _visitar(sub, categoria, prefixo=f"{prefixo}{cmd.name} ")
        else:
            serializado = _serialize_command(cmd, prefix=prefixo)
            # Normaliza pra chave "visível" (ex: cog Memes2 -> categoria "Memes"),
            # senão o site não acha essa chave em categorias_visiveis.
            serializado["cog"] = categoria
            payload.append(serializado)

    for cmd in sorted(bot.commands, key=lambda c: c.name):
        cog_name = cmd.cog_name or "Outros"
        categoria = _categoria_de(cog_name)
        if categoria is None:
            continue
        _visitar(cmd, categoria)

    return payload


async def publish_status():
    """Grava o estado atual do bot no Mongo (lido pela API)."""
    guilds_payload = [
        {
            "id": str(g.id),
            "name": g.name,
            "icon_url": str(g.icon.url) if g.icon else None,
            "member_count": g.member_count,
        }
        for g in bot.guilds
    ]
    # Antes isso era chamado duas vezes (uma pra "commands", outra pra
    # "commands_count") — refazia toda a varredura de bot.commands à toa
    # a cada 30s. Agora computa uma vez só.
    commands_payload = _build_commands_payload()
    await bot_status.update_one(
        {"_id": f"status:{INSTANCE_ID}"},
        {"$set": {
            "ready": bot.is_ready(),
            "users": len(bot.users),
            "servers": len(bot.guilds),
            "guild_ids": [str(g.id) for g in bot.guilds],
            "guilds": guilds_payload,
            "commands": commands_payload,
            "commands_count": len(commands_payload),
            "categorias_visiveis": {k: [v[0], v[1]] for k, v in COGS_VISIVEIS.items()},
            "updated_at": time.time(),
        }},
        upsert=True,
    )


@tasks.loop(seconds=30)
async def status_publisher():
    try:
        await publish_status()
    except Exception as e:
        print(f"⚠️ Erro ao publicar status no Mongo: {e}")


async def ensure_indexes():
    """
    Cria (ou confirma) os índices usados pelas queries mais frequentes.
    Sem índice, cada find_one/count_documents vira um collection scan —
    fica cada vez mais lento conforme o Mongo cresce. `create_index` é
    idempotente (não recria se já existir), então é seguro rodar sempre.
    """
    from utils.db import (
        users, economy, config_servidores, snippets, ticket_config,
        custom_commands, cassino_stats, tickets_db, afk_users, prefixes, sapinhos,
        logs, known_users, banned_users, banned_servers, devs,
    )
    try:
        await asyncio.gather(
            users.create_index("user_id", unique=True),
            economy.create_index("user_id", unique=True),
            config_servidores.create_index("guild_id", unique=True),
            snippets.create_index([("user_id", 1), ("nome", 1)], unique=True),
            ticket_config.create_index("guild_id", unique=True),
            custom_commands.create_index([("guild_id", 1), ("name", 1)], unique=True),
            cassino_stats.create_index([("user_id", 1), ("game", 1)], unique=True),
            tickets_db.create_index("channel_id"),
            afk_users.create_index("user_id", unique=True),
            prefixes.create_index("guild_id", unique=True),
            sapinhos.create_index("user_id", unique=True),
            # Usados pelo painel admin.crystalbot.xyz
            logs.create_index([("timestamp", -1)]),
            logs.create_index([("tipo", 1), ("timestamp", -1)]),
            logs.create_index("guild_id"),
            logs.create_index("user_id"),
            known_users.create_index("user_id", unique=True),
            known_users.create_index("username"),
            banned_users.create_index("user_id", unique=True),
            banned_servers.create_index("server_id", unique=True),
            devs.create_index("user_id", unique=True),
        )
    except Exception as e:
        print(f"⚠️ Erro ao criar índices do Mongo: {e}")


@bot.event
async def on_ready():
    if not hasattr(bot, "_shard_stats_started"):
        bot._shard_stats_started = True
        bot.shard_stats.start()

    # bot.tree.sync() bate na API REST do Discord e está sujeito a
    # rate-limit — sincronizar de novo em TODO on_ready (que dispara em
    # cada reconexão de shard, não só no boot) gera latência/uso de rate
    # limit desnecessário. Agora só sincroniza uma vez por processo.
    if not hasattr(bot, "_synced_once"):
        bot._synced_once = True
        try:
            await bot.tree.sync()
        except Exception as e:
            print(f"Erro ao syncar slash commands: {e}")
        await ensure_indexes()

    await publish_status()

    if not status_publisher.is_running():
        status_publisher.start()

    print(f"Crystal ligada como {bot.user}")


@bot.event
async def on_guild_join(guild):
    await publish_status()


@bot.event
async def on_guild_remove(guild):  await publish_status()


async def load_cogs():
    """
    Suporta dois formatos, para permitir migração gradual:
      1) Pacote novo:  cogs/economia/cog.py   → carregado como cogs.economia.cog
         (o próprio cog.py importa seus arquivos de subcomando irmãos antes
         de registrar o Cog — ver economia/cog.py como referência)
      2) Arquivo solto: cogs/prefix.py        → carregado como cogs.prefix
    """
    for base in ("./cogs", "./desenvolvimento"):
        for raiz, pastas, arquivos in os.walk(base):
            if "__pycache__" in raiz:
                continue

            pacote = raiz.strip("./").replace("/", ".").replace("\\", ".")

            if "cog.py" in arquivos:
                # Formato novo: só cog.py é uma extension; os demais .py da
                # pasta são módulos de subcomando importados por ele mesmo.
                modulo = f"{pacote}.cog"
                try:
                    await bot.load_extension(modulo)
                    print(f"✅ Cog (pacote) carregada: {modulo}")
                except Exception as e:
                    print(f"❌ Erro em {modulo}: {e}")
                continue

            if raiz not in ("./cogs", "cogs", "./desenvolvimento", "desenvolvimento"):
                # Pasta sem cog.py que não é a raiz: não é um pacote de cog
                # reconhecido — ignora (evita tentar carregar módulos soltos
                # de apoio como extension).
                continue

            for filename in arquivos:
                if filename.endswith(".py") and filename != "__init__.py":
                    modulo = f"{pacote}.{filename[:-3]}"
                    try:
                        await bot.load_extension(modulo)
                        print(f"✅ Cog carregada: {modulo}")
                    except Exception as e:
                        print(f"❌ Erro em {modulo}: {e}")

async def main():
    async with aiohttp.ClientSession() as session:
        bot.session = session
        async with bot:
            await load_cogs()
            print(len(bot.commands))
            await bot.start(os.getenv("TOKEN"))


if __name__ == "__main__":
    asyncio.run(main())
