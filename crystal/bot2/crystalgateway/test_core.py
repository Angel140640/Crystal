import asyncio, json, sys, zlib
sys.path.insert(0, ".")
import aiohttp
from aiohttp import web
from crystalgateway.core import CrystalClient, intents_de, GatewayFatal
assert "discord" not in sys.modules, "core importou discord.py!"

S = {"hb": 0, "ids": [], "res": [], "conns": [], "ack": True, "fatal": False}
USER = {"id": "100", "username": "crystal"}
async def ws_handler(req):
    ws = web.WebSocketResponse(); await ws.prepare(req); S["conns"].append(ws)
    z = zlib.compressobj(); seq = [0]
    async def send(op, d=None, t=None):
        s = None
        if t: seq[0] += 1; s = seq[0]
        raw = json.dumps({"op": op, "d": d, "t": t, "s": s}).encode()
        await ws.send_bytes(z.compress(raw) + z.flush(zlib.Z_SYNC_FLUSH))
    ws.send_ev = send
    await send(10, {"heartbeat_interval": 200})
    async for m in ws:
        if m.type != aiohttp.WSMsgType.TEXT: continue
        p = json.loads(m.data)
        if p["op"] == 1:
            S["hb"] += 1
            if S["ack"]: await send(11)
        elif p["op"] == 2:
            S["ids"].append(p["d"])
            if S["fatal"]: await ws.close(code=4004); return ws
            await send(0, {"user": USER, "guilds": [{"id": "200", "unavailable": True}], "session_id": "s1",
                           "resume_gateway_url": f"ws://127.0.0.1:{PORT}"}, "READY")
            await send(0, {"id": "200", "name": "Srv", "owner_id": "1", "members": [USER]*50, "presences": [1]*50,
                           "emojis": [1]*20, "channels": [{"id": "300", "type": 0, "name": "geral", "topic": "x"*500}],
                           "roles": [{"id": "200", "name": "@everyone", "permissions": "0", "position": 0}]}, "GUILD_CREATE")
            await send(0, {"id": "1"}, "TYPING_START")
            await send(0, {"id": "7", "content": "oi"}, "MESSAGE_CREATE")
        elif p["op"] == 6:
            S["res"].append(p["d"]); await send(0, {}, "RESUMED"); await send(0, {"id": "8", "content": "pós"}, "MESSAGE_CREATE")
    return ws
async def esperar(cond, t=6):
    for _ in range(int(t*50)):
        if cond(): return True
        await asyncio.sleep(0.02)
    return False
async def main():
    global PORT
    app = web.Application(); app.router.add_get("/", ws_handler)
    r = web.AppRunner(app); await r.setup(); site = web.TCPSite(r, "127.0.0.1", 0); await site.start()
    PORT = site._server.sockets[0].getsockname()[1]
    c = CrystalClient("TOKEN-SECRETO", intents_de("guilds", "guild_messages", "message_content"),
                      gateway_url=f"ws://127.0.0.1:{PORT}", log=lambda *a: print(*a))
    got = []
    @c.on("MESSAGE_CREATE")
    async def _(d, sid): got.append(d["content"])
    @c.on("BOOM")
    def _b(d, sid): raise RuntimeError("x")
    t = asyncio.create_task(c.start())
    ok = lambda n, v: print(("PASS " if v else "FAIL ") + n)
    ok("identify+ready+msg", await esperar(lambda: "oi" in got))
    ok("identify sem token no repr", "TOKEN" not in repr(c) and "TOKEN" not in repr(c.shards[0]) and "TOKEN" not in repr(c.rest))
    ok("TYPING_START descartado", c.metrics.ev_descartados == 1)
    g = c.guilds.get(200)
    ok("cache enxuto (sem members/presences/emojis)", g and "members" not in g and "presences" not in g and len(g["channels"]) == 1 and "topic" not in g["channels"][0])
    ok("shard no identify", S["ids"][0]["shard"] == [0, 1] and S["ids"][0]["intents"] == intents_de("guilds","guild_messages","message_content"))
    ok("heartbeat+latência", await esperar(lambda: S["hb"] >= 3) and c.latencia == c.latencia)
    # queda de rede -> RESUME
    await S["conns"][-1].close(code=1006)
    ok("RESUME após queda", await esperar(lambda: len(S["res"]) == 1 and "pós" in got) and S["res"][0]["session_id"] == "s1" and len(S["ids"]) == 1)
    # RECONNECT do servidor
    await S["conns"][-1].send_ev(7)
    ok("RECONNECT -> RESUME", await esperar(lambda: len(S["res"]) == 2))
    # zumbi: sem ACK
    S["ack"] = False; n = len(S["res"])
    ok("zumbi -> RESUME", await esperar(lambda: len(S["res"]) > n, 8) and c.metrics.ws_zumbis >= 1)
    S["ack"] = True
    # INVALID_SESSION(false) -> novo IDENTIFY
    await esperar(lambda: S["conns"][-1].closed is False)
    ni = len(S["ids"]); await S["conns"][-1].send_ev(9, False)
    ok("INVALID_SESSION -> IDENTIFY", await esperar(lambda: len(S["ids"]) > ni, 10))
    await c.close(); t.cancel()
    # erro fatal 4004
    S["fatal"] = True
    c2 = CrystalClient("x", 1, gateway_url=f"ws://127.0.0.1:{PORT}", log=lambda *a: None)
    try: await asyncio.wait_for(c2.start(), 10); ok("fatal 4004", False)
    except GatewayFatal: ok("fatal 4004 -> GatewayFatal", True)
    await r.cleanup()
asyncio.run(main())
