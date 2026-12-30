"""Teste do modelo: permissões (diferencial vs discord.py), payloads de envio e métodos REST (state falso)."""
import asyncio, json, random, sys
sys.path.insert(0, ".")
import discord
from discord.state import ConnectionState
from crystalgateway.compat.canais import Guild, TextChannel
from crystalgateway.compat.models import User, Member, Message
from crystalgateway.compat import mensagens, Embed, AllowedMentions, File
from crystalgateway.compat.permissions import Permissions
from crystalgateway.rest import RESTError

ok = fail = 0
def eq(n, a, b):
    global ok, fail
    if a == b: ok += 1
    else: fail += 1; print("FALHOU", n, "\n  compat:", a, "\n  dpy   :", b)

class FakeRest:
    def __init__(s): s.calls = []; s.resp = {}; s.erro = None
    async def request(s, metodo, caminho, **kw):
        s.calls.append((metodo, caminho, kw))
        if s.erro: raise s.erro
        return s.resp.get((metodo, caminho), {})
class FakeState:
    def __init__(s): s.rest = FakeRest(); s.user = None; s.allowed_mentions = None; s._views = []; s._guild = {}; s.delays = []
    def _user_de_payload(s, d): return User(state=s, data=d)
    def get_guild(s, i): return s._guild.get(i)
    def _invalidar_membro(s, g, u): pass
    def _limitar_membros(s, g): pass
    def _registrar_view(s, v, mid): s._views.append((v, mid))
    def _apagar_depois(s, m, t): s.delays.append((m.id, t))
    def _sessao(s): raise RuntimeError

# ---------- permissões: compat x discord.py com os MESMOS payloads
rnd = random.Random(7)
GID, N_ROLES = 1000, 6
def cenario():
    roles = [{"id": str(GID), "name": "@everyone", "permissions": str(rnd.choice([0, 1024, 1024 | 2048, 3072 | 65536])), "position": 0, "color": 0, "hoist": False, "managed": False, "mentionable": False}]
    for i in range(1, N_ROLES):
        roles.append({"id": str(GID + i), "name": f"r{i}", "permissions": str(rnd.choice([0, 2048, 1024, 8 if rnd.random() < .1 else 16, 8192, 65536, 3072])), "position": i, "color": 0, "hoist": False, "managed": False, "mentionable": False})
    uid = 5000
    ow = []
    for rid in [GID] + [GID + i for i in range(1, N_ROLES)]:
        if rnd.random() < .5: ow.append({"id": str(rid), "type": 0, "allow": str(rnd.choice([0, 2048, 1024])), "deny": str(rnd.choice([0, 2048, 1024, 65536]))})
    if rnd.random() < .5: ow.append({"id": str(uid), "type": 1, "allow": str(rnd.choice([0, 2048, 8192])), "deny": str(rnd.choice([0, 1024, 2048]))})
    member_roles = [str(GID + i) for i in range(1, N_ROLES) if rnd.random() < .4]
    owner = "5000" if rnd.random() < .05 else "9999"
    g = {"id": str(GID), "name": "G", "owner_id": owner, "roles": roles, "channels": [{"id": "300", "type": 0, "name": "c", "position": 0, "permission_overwrites": ow}],
         "emojis": [], "stickers": [], "features": []}
    m = {"user": {"id": str(uid), "username": "u", "discriminator": "0", "avatar": None}, "roles": member_roles, "joined_at": "2024-01-01T00:00:00+00:00", "deaf": False, "mute": False, "flags": 0}
    return g, m

class Intf: pass
def dpy_state():
    st = ConnectionState(dispatch=lambda *a: None, handlers={}, hooks={}, http=None, intents=discord.Intents.all())
    st.user = discord.ClientUser(state=st, data={"id": "1", "username": "b", "discriminator": "0", "avatar": None, "bot": True})
    return st

for i in range(300):
    g, m = cenario()
    gd = dict(g, member_count=1, large=False, premium_tier=0, verification_level=0, explicit_content_filter=0, default_message_notifications=0,
              afk_timeout=300, system_channel_flags=0, mfa_level=0, nsfw_level=0, preferred_locale="en", premium_subscription_count=0, voice_states=[], threads=[], presences=[], stage_instances=[], guild_scheduled_events=[], members=[m])
    for c in gd["channels"]: c.setdefault("nsfw", False)
    st = dpy_state(); dg = discord.Guild(data=gd, state=st); dm = dg.get_member(5000); dc = dg.get_channel(300)
    fs = FakeState(); cg = Guild(state=fs, data=g); cm = Member(guild=cg, data=m); cc = cg.get_channel(300)
    if dm is None: continue
    eq(f"guild_permissions#{i}", cm.guild_permissions.value, dm.guild_permissions.value)
    eq(f"permissions_for#{i}", cc.permissions_for(cm).value, dc.permissions_for(dm).value)
    eq(f"top_role#{i}", cm.top_role.id, dm.top_role.id)
    eq(f"roles#{i}", [r.id for r in cm.roles], [r.id for r in dm.roles])

# ---------- montar() x payload do discord.py (build_message)
fs = FakeState()
p, arq = mensagens.montar(fs, content="oi", embed=Embed(title="t"), view=None)
eq("montar básico", (p["content"], p["embeds"][0]["title"], p["components"]), ("oi", "t", []))
p, _ = mensagens.montar(fs, content="x", reference=type("M", (), {"to_reference": lambda s: {"message_id": "1"}})(), mention_author=False)
eq("reply sem ping", p["allowed_mentions"]["replied_user"] if "replied_user" in p["allowed_mentions"] else False, False)
p, _ = mensagens.montar(fs, content="x", allowed_mentions=AllowedMentions.none(), silent=True)
eq("silent flag", p["flags"], 1 << 12)
p, arq = mensagens.montar(fs, file=File(__import__("io").BytesIO(b"abc"), "a.txt"))
eq("anexos", (p["attachments"], len(arq)), ([{"id": 0, "filename": "a.txt"}], 1))
try: mensagens.montar(fs, embed=Embed(), embeds=[Embed()]); eq("embed+embeds", 0, 1)
except TypeError: eq("embed+embeds", 1, 1)
from crystalgateway.compat import ui
class LV(ui.LayoutView): pass
async def main():
    lv = LV(); lv.add_item(ui.TextDisplay("x"))
    p, _ = mensagens.montar(fs, view=lv); eq("layoutview flag V2", p["flags"], 1 << 15)
    # ---------- Canal.send / Message.edit / erros
    g, m = cenario()
    cg = Guild(state=fs, data=dict(g)); ch = cg.get_channel(300)
    fs.user = fs._user_de_payload({"id": "1", "username": "bot", "bot": True})
    fs.rest.resp[("POST", "/channels/300/messages")] = {"id": "77", "content": "oi", "channel_id": "300", "author": {"id": "1", "username": "bot"}}
    v = ui.View(); msg = await ch.send("oi", embed=Embed(title="e"), view=v, delete_after=5)
    eq("send chamou POST", fs.rest.calls[-1][:2], ("POST", "/channels/300/messages"))
    eq("send retornou Message", (type(msg).__name__, msg.id, msg.content), ("Message", 77, "oi"))
    eq("view registrada", fs._views[-1][1], 77); eq("delete_after agendado", fs.delays, [(77, 5)])
    fs.rest.resp[("PATCH", "/channels/300/messages/77")] = {"id": "77", "content": "novo", "channel_id": "300", "author": {"id": "1", "username": "bot"}}
    await msg.edit(content="novo"); eq("edit", (fs.rest.calls[-1][2]["json"], msg.content), ({"content": "novo"}, "novo"))
    await msg.edit(embed=None); eq("edit embed=None limpa", fs.rest.calls[-1][2]["json"], {"embeds": []})
    await msg.add_reaction("👍"); eq("reação unicode", fs.rest.calls[-1][1], "/channels/300/messages/77/reactions/%F0%9F%91%8D/@me")
    await msg.add_reaction("<:foo:123>"); eq("reação custom", fs.rest.calls[-1][1], "/channels/300/messages/77/reactions/foo:123/@me")
    await msg.reply("r"); eq("reply usa message_reference", fs.rest.calls[-1][2]["json"]["message_reference"]["message_id"], "77")
    fs.rest.erro = RESTError(403, "Missing Permissions", 50013)
    try: await msg.delete(); eq("403->Forbidden", 0, 1)
    except discord.Forbidden: eq("403->Forbidden", 0, 1)           # não deve ser a do discord.py
    except Exception as e: eq("403->Forbidden", type(e).__name__, "Forbidden")
    fs.rest.erro = RESTError(404, "Unknown Message", 10008)
    try: await msg.delete()
    except Exception as e: eq("404->NotFound", type(e).__name__, "NotFound")
    fs.rest.erro = None
    # ban/kick/add_roles
    cm = cg._guardar_membro(m); fs.rest.calls.clear()
    await cm.add_roles(cg.get_role(GID + 1), reason="x"); eq("add_roles PUT", fs.rest.calls[0][:2], ("PUT", f"/guilds/{GID}/members/5000/roles/{GID+1}"))
    eq("reason repassado", fs.rest.calls[0][2]["reason"], "x")
    await cm.ban(reason="r", delete_message_days=1); eq("ban", fs.rest.calls[-1][2]["json"], {"delete_message_seconds": 86400})
    eq("cache seletivo", len(cg.members), 1)
asyncio.run(main())
print(f"{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
