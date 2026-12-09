"""Bot compatível ponta a ponta contra um gateway+REST falsos (sem discord.py e sem Discord real)."""
import asyncio, json, sys, zlib
sys.path.insert(0, ".")
import aiohttp
from aiohttp import web
from crystalgateway import compat as C
from crystalgateway.compat.bot import Bot
from crystalgateway.compat.cog import Cog, listener
from crystalgateway.compat import tasks, ui
assert "discord" not in sys.modules, "importou discord.py"

REQ = []; CONNS = []
USER = {"id": "100", "username": "crystal", "bot": True}
ANA = {"id": "555", "username": "ana", "global_name": "Ana", "avatar": None, "discriminator": "0"}
GID, CID, VID = "200", "300", "301"
def J(d, s=200): return web.Response(body=json.dumps(d).encode(), status=s, content_type="application/json")

async def ws_handler(req):
    ws = web.WebSocketResponse(); await ws.prepare(req); CONNS.append(ws)
    z = zlib.compressobj(); seq = [0]
    async def send(op, d=None, t=None):
        s = None
        if t: seq[0] += 1; s = seq[0]
        await ws.send_bytes(z.compress(json.dumps({"op": op, "d": d, "t": t, "s": s}).encode()) + z.flush(zlib.Z_SYNC_FLUSH))
    ws.ev = send
    await send(10, {"heartbeat_interval": 5000})
    async for m in ws:
        if m.type != aiohttp.WSMsgType.TEXT: continue
        p = json.loads(m.data)
        if p["op"] == 1: await send(11)
        elif p["op"] == 2:
            await send(0, {"user": USER, "application": {"id": "9"}, "guilds": [{"id": GID, "unavailable": True}], "session_id": "s", "resume_gateway_url": f"ws://127.0.0.1:{PORT}"}, "READY")
            await send(0, {"id": GID, "name": "Srv", "owner_id": "1", "member_count": 51, "members": [{"user": ANA, "roles": ["201"], "nick": "Aninha", "joined_at": "2024-01-01T00:00:00+00:00", "deaf": False, "mute": False}] + [{"user": {"id": str(1000 + i), "username": f"u{i}"}, "roles": [], "deaf": False, "mute": False, "x": "y" * 200} for i in range(50)],
                           "presences": [1] * 50, "emojis": [], "voice_states": [],
                           "channels": [{"id": CID, "type": 0, "name": "geral"}, {"id": VID, "type": 2, "name": "voz"}],
                           "roles": [{"id": GID, "name": "@everyone", "permissions": "1024"}, {"id": "201", "name": "vip", "permissions": "2048", "position": 1}]}, "GUILD_CREATE")
    return ws
async def rest_any(req):
    body = None
    ct = req.content_type
    if req.method in ("POST", "PATCH", "PUT"):
        body = await (req.json() if ct == "application/json" else req.read()) if req.can_read_body else None
    REQ.append((req.method, req.path, body))
    if req.path.endswith("/callback") or req.method in ("DELETE", "PUT"): return web.Response(status=204)
    if "/webhooks/" in req.path or "/messages" in req.path:
        return J({"id": "900", "channel_id": CID, "guild_id": GID, "content": (body or {}).get("content", ""), "author": USER})
    return J({})
async def esperar(c, t=5):
    for _ in range(int(t * 100)):
        if c(): return True
        await asyncio.sleep(0.01)
    return False
ok = fail = 0
def chk(n, v):
    global ok, fail
    if v: ok += 1; print("PASS", n)
    else: fail += 1; print("FAIL", n)
PORT = 0
async def main():
    global PORT
    app = web.Application(); app.router.add_get("/", ws_handler); app.router.add_route("*", "/{tail:.*}", rest_any)
    r = web.AppRunner(app); await r.setup(); site = web.TCPSite(r, "127.0.0.1", 0); await site.start()
    PORT = site._server.sockets[0].getsockname()[1]
    it = C.Intents.default(); it.members = True; it.message_content = True
    bot = Bot(command_prefix="*", intents=it, shard_count=1, shard_ids=[0])
    bot._url_overrides = {"gateway_url": f"ws://127.0.0.1:{PORT}", "rest_base": f"http://127.0.0.1:{PORT}"}
    got = {"msg": [], "upd": [], "voz": [], "del": [], "join": [], "ready": 0, "cog": [], "inter": []}
    class Meu(Cog):
        def __init__(s, b): s.b = b; s.n = 0
        @listener()
        async def on_message(s, m): got["cog"].append(m.content)
        @tasks.loop(seconds=0.05)
        async def tick(s): s.n += 1
        async def cog_load(s): s.tick.start()
        async def cog_unload(s): s.tick.cancel()
    @bot.event
    async def on_ready(): got["ready"] += 1
    @bot.event
    async def on_message(m): got["msg"].append(m)
    @bot.event
    async def on_member_update(a, b): got["upd"].append((a, b))
    @bot.event
    async def on_voice_state_update(m, a, b): got["voz"].append((m, a, b))
    @bot.event
    async def on_message_delete(m): got["del"].append(m)
    @bot.event
    async def on_member_join(m): got["join"].append(m)
    await bot.add_cog(Meu(bot))
    t = asyncio.create_task(bot.start("TOKEN-SECRETO"))
    chk("on_ready", await esperar(lambda: got["ready"] == 1))
    g = bot.get_guild(200)
    chk("guild no cache", g is not None and g.name == "Srv" and g.get_channel(300).name == "geral")
    chk("membros compactos (51 raw, 0 objetos)", len(g._raw) == 51 and len(g._membros) == 0)
    chk("raw sem campos inúteis", "x" not in g._raw[1000] and "deaf" not in g._raw[555])
    m = g.get_member(555)
    chk("get_member materializa", m is not None and m.nick == "Aninha" and m.display_name == "Aninha" and [r.name for r in m.roles] == ["@everyone", "vip"])
    chk("guild_permissions via cargos", m.guild_permissions.send_messages and m.guild_permissions.view_channel)
    ws = CONNS[-1]
    await ws.ev(0, {"id": "1", "channel_id": CID, "guild_id": GID, "content": "olá", "author": ANA, "member": {"roles": ["201"], "nick": "Aninha"}, "attachments": [], "embeds": [], "mentions": [], "mention_roles": [], "timestamp": "2024-01-01T00:00:00+00:00", "type": 0}, "MESSAGE_CREATE")
    chk("on_message (event + cog listener)", await esperar(lambda: got["msg"] and got["cog"]) and got["msg"][0].content == "olá" and got["msg"][0].author.display_name == "Aninha" and got["msg"][0].channel.name == "geral")
    # wait_for
    fut = asyncio.create_task(bot.wait_for("message", check=lambda mm: mm.content == "alvo", timeout=3))
    await asyncio.sleep(0.05)
    await ws.ev(0, {"id": "2", "channel_id": CID, "guild_id": GID, "content": "alvo", "author": ANA, "attachments": [], "embeds": [], "mentions": [], "mention_roles": [], "timestamp": "2024-01-01T00:00:00+00:00", "type": 0}, "MESSAGE_CREATE")
    chk("wait_for", (await fut).content == "alvo")
    # member_update com before/after
    await ws.ev(0, {"guild_id": GID, "user": ANA, "roles": [], "nick": "Ana"}, "GUILD_MEMBER_UPDATE")
    chk("on_member_update before/after", await esperar(lambda: got["upd"]) and got["upd"][0][0].nick == "Aninha" and got["upd"][0][1].nick == "Ana" and len(got["upd"][0][0].roles) == 2 and len(got["upd"][0][1].roles) == 1)
    # voz
    await ws.ev(0, {"guild_id": GID, "user_id": "555", "channel_id": VID, "member": {"user": ANA, "roles": []}, "session_id": "x"}, "VOICE_STATE_UPDATE")
    chk("voice entrou", await esperar(lambda: got["voz"]) and got["voz"][0][1].channel is None and got["voz"][0][2].channel.id == 301)
    chk("VoiceChannel.members", [x.id for x in g.get_channel(301).members] == [555])
    await ws.ev(0, {"guild_id": GID, "user_id": "555", "channel_id": None, "member": {"user": ANA, "roles": []}, "session_id": "x"}, "VOICE_STATE_UPDATE")
    chk("voice saiu", await esperar(lambda: len(got["voz"]) == 2) and got["voz"][1][1].channel.id == 301 and got["voz"][1][2].channel is None)
    # message delete com conteúdo em cache
    await ws.ev(0, {"id": "1", "channel_id": CID, "guild_id": GID}, "MESSAGE_DELETE")
    chk("message_delete traz conteúdo", await esperar(lambda: got["del"]) and got["del"][0].content == "olá" and got["del"][0].author.id == 555)
    # member join / remove
    await ws.ev(0, {"guild_id": GID, "user": {"id": "777", "username": "novo"}, "roles": [], "joined_at": "2024-01-01T00:00:00+00:00"}, "GUILD_MEMBER_ADD")
    chk("member_join", await esperar(lambda: got["join"]) and got["join"][0].name == "novo" and g.member_count == 52)
    # evento descartado: TYPING_START não chega ao bot
    before = bot.metrics.ev_descartados
    await ws.ev(0, {"user_id": "555"}, "TYPING_START"); await asyncio.sleep(0.1)
    chk("TYPING_START descartado no shard", bot.metrics.ev_descartados == before + 1)
    # view: botão
    cliques = []
    class V(ui.View):
        @ui.button(label="ok", custom_id="ok")
        async def ok(self, i, b): cliques.append(i.user.id); await i.response.send_message("clicou", ephemeral=True)
    v = V(timeout=None); bot.add_view(v)
    inter = {"id": "50", "token": "tok", "application_id": "9", "type": 3, "guild_id": GID, "channel_id": CID, "data": {"custom_id": "ok", "component_type": 2},
             "member": {"user": ANA, "roles": ["201"], "permissions": "2048"}, "message": {"id": "900", "channel_id": CID, "content": "x", "author": USER}}
    await ws.ev(0, inter, "INTERACTION_CREATE")
    chk("clique em botão -> callback da view", await esperar(lambda: cliques == [555]))
    chk("response.send_message -> /callback", await esperar(lambda: any(r[1] == "/api/v10/interactions/50/tok/callback" or r[1].endswith("/interactions/50/tok/callback") for r in REQ)))
    cb = [r for r in REQ if r[1].endswith("/interactions/50/tok/callback")][0][2]
    chk("payload callback efêmero", cb["type"] == 4 and cb["data"]["content"] == "clicou" and cb["data"]["flags"] == 64)
    # modal
    got_modal = []
    class M(ui.Modal, title="T"):
        nome = ui.TextInput(label="n", custom_id="n")
        async def on_submit(s, i): got_modal.append(s.nome.value); await i.response.defer()
    mod = M(custom_id="mm"); bot._registrar_modal(mod)
    await ws.ev(0, {"id": "51", "token": "t2", "application_id": "9", "type": 5, "guild_id": GID, "channel_id": CID, "data": {"custom_id": "mm", "components": [{"type": 1, "components": [{"custom_id": "n", "value": "Zé"}]}]}, "member": {"user": ANA, "roles": []}}, "INTERACTION_CREATE")
    chk("modal submit", await esperar(lambda: got_modal == ["Zé"]))
    # envio de mensagem pelo canal
    msg = await g.get_channel(300).send("oi do bot")
    chk("channel.send", msg.id == 900 and any(r[0] == "POST" and r[1].endswith("/channels/300/messages") for r in REQ))
    cog = bot.get_cog("Meu"); chk("tasks.loop rodando na cog", await esperar(lambda: cog.n >= 3))
    # token nunca em repr / métricas
    chk("token não vaza", "TOKEN-SECRETO" not in repr(bot._core) and "TOKEN-SECRETO" not in json.dumps(bot.metrics.snapshot(), default=str))
    await bot.close(); t.cancel(); await r.cleanup()
asyncio.run(main())
print(f"{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
