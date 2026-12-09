"""
Crystal Gateway — comandos de diagnóstico (somente devs).

  *gateway status     RAM/CPU/latência/eventos do processo atual
  *gateway baseline   salva o estado atual (rode ainda no discord.py)
  *gateway comparar   compara o estado atual com o baseline salvo

Funciona nos dois modos (discord.py e Crystal Gateway). Nunca mostra o token.
"""
import os

import discord
from discord.ext import commands

from utils.db import devs
from crystalgateway.metrics import Metrics, compare, load_baseline, save_baseline

INSTANCE_ID = os.getenv("INSTANCE_ID", "default")


class CrystalGateway(commands.Cog, name="CrystalGateway"):
    def __init__(self, bot):
        self.bot = bot
        self._m = Metrics()  # usado no modo discord.py (no modo Crystal usa bot.metrics)

    def _modo(self) -> str:
        return "Crystal Gateway" if getattr(discord, "__version__", "").endswith("-crystal") else "discord.py"

    def _snap(self) -> dict:
        m = getattr(self.bot, "metrics", None)
        if m is not None:
            return m.snapshot()
        return self._m.snapshot(self.bot)

    async def cog_check(self, ctx) -> bool:
        return bool(await devs.find_one({"user_id": ctx.author.id}))

    @commands.group(name="gateway", invoke_without_command=True)
    async def gateway(self, ctx):
        await ctx.send("Use `gateway status`, `gateway baseline` ou `gateway comparar`.")

    @gateway.command(name="status")
    async def status(self, ctx):
        s = self._snap()
        ev, ws, http = s.get("eventos", {}), s.get("ws", {}), s.get("http", {})
        linhas = [
            f"**Modo:** {self._modo()} · **Instância:** `{INSTANCE_ID}`",
            f"**RAM:** {s['ram_mb']} MB · **CPU:** {s['cpu_pct']}% · **Threads:** {s['threads']}",
            f"**Uptime:** {s['uptime_s'] // 60} min · **Guilds:** {len(self.bot.guilds)}",
            f"**Eventos:** {ev.get('processados', 0)} proc. / {ev.get('descartados', 0)} descartados",
            f"**WS:** conexões {ws.get('conexoes', 0)} · resumes {ws.get('resumes', 0)} · zumbis {ws.get('zumbis', 0)}",
            f"**HTTP:** 429={http.get('rate_limit_429', 0)} · cache hits={http.get('cache_hits', 0)}",
        ]
        lat = s.get("latencia_ms")
        if lat:
            linhas.append("**Latência (ms):** " + ", ".join(f"shard {k}: {v}" for k, v in lat.items()))
        await ctx.send("\n".join(linhas))

    @gateway.command(name="baseline")
    async def baseline(self, ctx):
        p = save_baseline(self._snap(), INSTANCE_ID)
        await ctx.send(f"Baseline salvo (`{p}`) no modo **{self._modo()}**. "
                       "Troque o modo, reinicie, espere uns minutos e use `gateway comparar`.")

    @gateway.command(name="comparar")
    async def comparar(self, ctx):
        base = load_baseline(INSTANCE_ID)
        if not base:
            return await ctx.send("Sem baseline. Rode `gateway baseline` antes.")
        await ctx.send("```\n" + "\n".join(compare(self._snap(), base)) + "\n```")


async def setup(bot):
    await bot.add_cog(CrystalGateway(bot))
