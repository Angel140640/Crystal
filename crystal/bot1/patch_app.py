#!/usr/bin/env python3
"""Aplica o patch do Crystal Gateway no app.py (idempotente, com backup).

Uso (dentro de bot1/ ou bot2/):   python3 patch_app.py app.py
Desfazer:                         cp app.py.bak_gateway app.py   (ou: CRYSTAL_GATEWAY=0)
"""
import shutil
import sys

MARCA = "# >>> crystalgateway"

BLOCO_TOPO = '''
# >>> crystalgateway (kill switch: CRYSTAL_GATEWAY=0 => discord.py normal)
# Tem que rodar ANTES de qualquer "import discord" (inclusive o dos utils).
try:
    from crystalgateway.shim import ativar as _ativar_gateway
    _GATEWAY_ON = _ativar_gateway()
except Exception as _e:  # qualquer falha => segue com o discord.py real
    print(f"[crystalgateway] indisponível ({type(_e).__name__}: {_e}); usando discord.py")
    _GATEWAY_ON = False
# <<< crystalgateway
'''

BLOCO_HELPERS = '''# >>> crystalgateway
def _contar_usuarios() -> int:
    """discord.py guarda a lista de users; o gateway enxuto não -> soma member_count."""
    try:
        n = len(bot.users)
        if n:
            return n
    except Exception:
        pass
    return sum((g.member_count or 0) for g in bot.guilds)


def _gateway_info() -> dict:
    """Métricas de RAM/CPU/gateway publicadas junto do status (comparar antes/depois)."""
    info = {"modo": "crystal" if _GATEWAY_ON else "discordpy"}
    try:
        from crystalgateway.metrics import rss_mb
        info["ram_mb"] = round(rss_mb(), 1)
        m = getattr(bot, "metrics", None)
        if m is not None:
            info.update(m.snapshot())
    except Exception as e:  # nunca derruba o publish_status
        info["erro"] = f"{type(e).__name__}: {e}"
    return info
# <<< crystalgateway


'''


def main(path):
    src = open(path, encoding="utf-8").read()
    if MARCA in src:
        print("já aplicado — nada a fazer")
        return 0
    trocas = [
        ("import time\n", "import time\n" + BLOCO_TOPO, 1),
        ("async def publish_status():", BLOCO_HELPERS + "async def publish_status():", 1),
        ('"users": len(bot.users),', '"users": _contar_usuarios(),', 1),
        ('"updated_at": time.time(),\n        }},',
         '"updated_at": time.time(),\n            "gateway": _gateway_info(),\n        }},', 1),
    ]
    for antigo, novo, n in trocas:
        if src.count(antigo) != n:
            print(f"ERRO: âncora não encontrada exatamente {n}x: {antigo!r} (arquivo diferente do esperado). Nada foi alterado.")
            return 1
        src = src.replace(antigo, novo, 1)
    shutil.copyfile(path, path + ".bak_gateway")
    open(path, "w", encoding="utf-8").write(src)
    print("ok — backup em", path + ".bak_gateway")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "app.py"))
