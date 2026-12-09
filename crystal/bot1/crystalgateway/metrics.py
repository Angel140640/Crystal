"""
Métricas do Crystal Gateway: RAM, CPU, eventos, latência, HTTP, conexões e
objetos em cache. `snapshot()` devolve um dict simples (vai pro Mongo e pro
comando *gateway); `save_baseline()/compare()` comparam antes × depois.
"""
import json
import os
import threading
import time


def rss_mb() -> float:
    """RAM residente do processo (MB). Usa /proc (Linux/Android); sem dependências."""
    try:
        with open("/proc/self/status") as f:
            for linha in f:
                if linha.startswith("VmRSS:"):
                    return int(linha.split()[1]) / 1024
    except OSError:
        pass
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:
        return 0.0


class Metrics:
    def __init__(self):
        self.inicio = time.time()
        # gateway
        self.ev_recebidos = 0
        self.ev_processados = 0
        self.ev_descartados = 0
        self.ws_conexoes = 0       # sockets abertos desde o boot
        self.ws_resumes = 0        # sessões retomadas (RESUMED)
        self.ws_zumbis = 0         # heartbeat sem ACK -> reconexão
        self.heartbeats = 0
        self.fallbacks = 0         # quedas pro gateway padrão do discord.py
        # http
        self.http_discordpy = 0    # requisições feitas pelo bot.http do discord.py
        self.http_crystal = 0      # requisições do CrystalREST
        self.http_cache_hits = 0
        self.http_429 = 0
        # cpu
        self._cpu_t = time.process_time()
        self._cpu_w = time.monotonic()

    def cpu_percent(self) -> float:
        """% de CPU do processo desde a última chamada."""
        t, w = time.process_time(), time.monotonic()
        dt, dw = t - self._cpu_t, w - self._cpu_w
        self._cpu_t, self._cpu_w = t, w
        return round(100 * dt / dw, 1) if dw > 0 else 0.0

    def snapshot(self, bot=None, extra_caches=()) -> dict:
        s = {
            "ts": time.time(),
            "uptime_s": int(time.time() - self.inicio),
            "ram_mb": round(rss_mb(), 1),
            "cpu_pct": self.cpu_percent(),
            "threads": threading.active_count(),
            "eventos": {
                "recebidos": self.ev_recebidos,
                "processados": self.ev_processados,
                "descartados": self.ev_descartados,
            },
            "ws": {
                "conexoes": self.ws_conexoes,
                "resumes": self.ws_resumes,
                "zumbis": self.ws_zumbis,
                "heartbeats": self.heartbeats,
                "fallbacks": self.fallbacks,
            },
            "http": {
                "discordpy": self.http_discordpy,
                "crystal": self.http_crystal,
                "cache_hits": self.http_cache_hits,
                "rate_limit_429": self.http_429,
            },
            "cache_proprio": {c.nome: c.stats() for c in extra_caches},
        }
        if bot is not None:
            try:
                st = bot._connection
                s["latencia_ms"] = {
                    str(sid): (round(lat * 1000) if lat == lat and lat != float("inf") else None)
                    for sid, lat in bot.latencies
                }
                s["ws"]["abertos"] = sum(1 for sh in bot.shards.values() if not sh.is_closed())
                s["cache_discordpy"] = {
                    "guilds": len(bot.guilds),
                    "canais": sum(len(g.channels) for g in bot.guilds),
                    "membros": sum(len(g._members) for g in bot.guilds),
                    "usuarios": len(st._users),
                    "mensagens": len(bot.cached_messages),
                    "emojis": len(bot.emojis),
                }
            except Exception:
                pass
        return s


def baseline_path(instance: str) -> str:
    return os.getenv("CRYSTAL_GATEWAY_BASELINE") or f"crystalgateway_baseline.{instance}.json"


def save_baseline(snap: dict, instance: str) -> str:
    p = baseline_path(instance)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    return p


def load_baseline(instance: str) -> dict | None:
    try:
        with open(baseline_path(instance), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _delta(novo, velho, unidade="") -> str:
    if velho in (None, 0) or novo is None:
        return f"{novo}{unidade}"
    d = (novo - velho) / velho * 100
    return f"{novo}{unidade} ({d:+.0f}% vs {velho}{unidade})"


def compare(now: dict, base: dict) -> list[str]:
    """Linhas legíveis comparando o snapshot atual com o baseline salvo."""
    linhas = [
        f"RAM: {_delta(now['ram_mb'], base.get('ram_mb'), ' MB')}",
        f"CPU: {_delta(now['cpu_pct'], base.get('cpu_pct'), '%')}",
        f"Threads: {_delta(now['threads'], base.get('threads'))}",
    ]
    cn, cb = now.get("cache_discordpy", {}), base.get("cache_discordpy", {})
    for k in ("guilds", "membros", "usuarios", "mensagens", "canais", "emojis"):
        if k in cn:
            linhas.append(f"{k}: {_delta(cn[k], cb.get(k))}")
    lat_n = [v for v in now.get("latencia_ms", {}).values() if v is not None]
    lat_b = [v for v in base.get("latencia_ms", {}).values() if v is not None]
    if lat_n:
        linhas.append(f"Latência média: {_delta(round(sum(lat_n)/len(lat_n)), round(sum(lat_b)/len(lat_b)) if lat_b else None, ' ms')}")
    return linhas
