"""Payload de slash commands: compat x discord.py 2.7.1 (mesmo código-fonte de cog nos dois)."""
import asyncio, enum, json, sys, typing
sys.path.insert(0, ".")
import discord
from discord import app_commands as dac
from crystalgateway.compat import app_commands as cac
from crystalgateway.compat import models as cm, canais as cc, ui as cui

FONTE = '''
class Cor(enum.Enum):
    azul = "a"
    vermelho = "v"
class Cog:
    g = AC.Group(name="aniversário", description="Aniv", guild_only=True)
    sub = AC.Group(name="cfg", description="Config", guild_only=True)
    @g.command(name="ver", description="Ver")
    @AC.describe(membro="Quem", n="Qtd", cor="Cor", txt="t", canal="c", cargo="r", anexo="a", f="f", b="bb")
    @AC.choices(cor=[AC.Choice(name="Azul", value="azul"), AC.Choice(name="Vermelho", value="vm")])
    async def ver(self, interaction, membro: MEMBER, n: AC.Range[int, 1, 10], cor: str, txt: str = "x", canal: TEXTCH = None, cargo: ROLE = None, anexo: ATT = None, f: float = 1.0, b: bool = False): pass
    @AC.command(name="solo", description="Solo")
    @AC.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @AC.checks.has_permissions(manage_guild=True)
    @AC.guild_only()
    async def solo(self, interaction, u: USER, o: str = None, r: AC.Range[str, 2, 5] = "ab", fl: AC.Range[float, 0.5, 2.5] = 1.0): pass
    @AC.command(name="enum", description="E")
    @AC.rename(valor="value")
    async def en(self, interaction, valor: Cor, lit: typing.Literal["x", "y"], opt: typing.Optional[MEMBER] = None, voz: VOICECH = None): pass
    @AC.command(name="ac", description="A")
    async def ac(self, interaction, busca: str): pass
    @ac.autocomplete("busca")
    async def ac_busca(self, interaction, current): return []
    @AC.command(name="perm", description="P")
    @AC.default_permissions(manage_guild=True)
    @AC.allowed_installs(guilds=True, users=False)
    async def perm(self, interaction): pass
'''
def montar(AC, d, extra):
    ns = dict(enum=enum, typing=typing, AC=AC, **extra)
    exec(FONTE, ns); return ns["Cog"]
dpy = montar(dac, discord, dict(MEMBER=discord.Member, USER=discord.User, ROLE=discord.Role, ATT=discord.Attachment, TEXTCH=discord.TextChannel, VOICECH=discord.VoiceChannel))
mine = montar(cac, None, dict(MEMBER=cm.Member, USER=cm.User, ROLE=cm.Role, ATT=cm.Attachment, TEXTCH=cc.TextChannel, VOICECH=cc.VoiceChannel))
def cmds(C, AC):
    out = {}
    for n in ("g", "sub"): out[n] = getattr(C, n)
    for n in ("solo", "en", "ac", "perm"): out[n] = getattr(C, n)
    return out
TREE = dac.CommandTree(discord.Client(intents=discord.Intents.none()))
ok = fail = 0
for nome, (a, b) in {n: (cmds(mine, cac)[n], cmds(dpy, dac)[n]) for n in cmds(mine, cac)}.items():
    da, db = a.to_dict(None), b.to_dict(TREE)
    if nome == "sub": da.pop("options", None); db.pop("options", None)
    if da == db: ok += 1
    else:
        fail += 1; print("FALHOU", nome)
        for k in sorted(set(da) | set(db)):
            if da.get(k) != db.get(k): print("  ", k, "\n    compat:", json.dumps(da.get(k), ensure_ascii=False), "\n    dpy   :", json.dumps(db.get(k), ensure_ascii=False))

# ---------- híbridos: o payload de /vip, /soma, /dm precisa ser idêntico
from discord.ext import commands as dcm
from crystalgateway.compat import commands as ccm
HFONTE = '''
class H:
    @HY.hybrid_group(name="vip", description="Prem", aliases=["premium"], invoke_without_command=True)
    @AC.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def vip(self, ctx): pass
    @vip.command(name="status", description="St", aliases=["ver"])
    @AC.describe(alvo="Quem")
    async def vip_status(self, ctx, alvo: MEMBER = None, *, texto: str = "a"): pass
    @vip.group(name="servidor", description="Srv", invoke_without_command=True)
    @HY.guild_only()
    async def vip_srv(self, ctx): pass
    @vip_srv.command(name="ativar", description="At")
    async def vip_srv_ativar(self, ctx, n: AC.Range[int, 1, 5], cor: typing.Literal["a", "b"] = "a"): pass
    @HY.hybrid_command(name="soma", description="Soma")
    @AC.describe(a="A")
    @AC.choices(b=[AC.Choice(name="um", value=1)])
    async def soma(self, ctx, a: int, b: int = 10, flag: bool = False): pass
    @HY.hybrid_command(name="semdesc")
    @HY.guild_only()
    async def semdesc(self, ctx, canal: TEXTCH = None): pass
'''
def hmontar(HY, AC, extra):
    ns = dict(typing=typing, HY=HY, AC=AC, **extra); exec(HFONTE, ns); return ns["H"]
hd = hmontar(dcm, dac, dict(MEMBER=discord.Member, TEXTCH=discord.TextChannel))
hm = hmontar(ccm, cac, dict(MEMBER=cm.Member, TEXTCH=cc.TextChannel))
for n in ("vip", "soma", "semdesc"):
    da, db = getattr(hm, n).app_command.to_dict(None), getattr(hd, n).app_command.to_dict(TREE)
    if da == db: ok += 1
    else:
        fail += 1; print("FALHOU hybrid", n)
        for k in sorted(set(da) | set(db)):
            if da.get(k) != db.get(k): print("  ", k, "\n    compat:", json.dumps(da.get(k), ensure_ascii=False), "\n    dpy   :", json.dumps(db.get(k), ensure_ascii=False))
print(f"{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
