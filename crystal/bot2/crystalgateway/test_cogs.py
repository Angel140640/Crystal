"""Carrega TODAS as cogs reais sobre a camada Crystal (shim), sem discord.py nem Mongo reais. Lista quem falha."""
import asyncio, os, sys, traceback
sys.path.insert(0, ".")
os.environ.setdefault("MONGO_URI", "mongodb://127.0.0.1:1/x?serverSelectionTimeoutMS=100")
from crystalgateway.shim import ativar
assert ativar(True), "shim não instalou"
import discord
from discord.ext import commands
assert discord.__version__.endswith("-crystal")

async def main():
    it = discord.Intents.default(); it.members = True; it.message_content = True
    bot = commands.AutoShardedBot(command_prefix="*", intents=it, help_command=None, shard_count=4, shard_ids=[0, 1])
    import aiohttp
    falhas, ok = [], []
    for base in ("./cogs", "./desenvolvimento"):
        for raiz, pastas, arquivos in os.walk(base):
            if "__pycache__" in raiz: continue
            pacote = raiz.strip("./").replace("/", ".")
            alvos = []
            if "cog.py" in arquivos: alvos = [f"{pacote}.cog"]
            elif raiz in ("./cogs", "./desenvolvimento"): alvos = [f"{pacote}.{f[:-3]}" for f in arquivos if f.endswith(".py") and f != "__init__.py"]
            for m in alvos:
                try:
                    await bot.load_extension(m); ok.append(m)
                except Exception as e:
                    falhas.append((m, e, traceback.format_exc()))
    print(f"carregadas: {len(ok)}  falhas: {len(falhas)}  comandos prefixo: {len(bot.commands)}  slash raiz: {len(bot.tree.get_commands())}")
    for m, e, tb in falhas:
        print("\n==", m, "->", type(e).__name__, str(e)[:200]); print("\n".join(tb.strip().splitlines()[-4:]))
    return bot
asyncio.run(main())
