"""Comandos (prefixo, híbridos, grupos, slash) ponta a ponta no Bot compatível, sem discord.py."""
import asyncio, json, sys, zlib
sys.path.insert(0, ".")
import aiohttp
from aiohttp import web
from crystalgateway import compat as C
from crystalgateway.compat import commands, app_commands, ui
from crystalgateway.compat.bot import Bot
from crystalgateway.compat.cog import Cog
assert "discord" not in sys.modules

REQ = []; CONNS = []
USER = {"id": "100", "username": "crystal", "bot": True}
ANA = {"id": "555", "username": "ana", "global_name": "Ana", "discriminator": "0"}
BOB = {"id": "666000000000000000", "username": "bob", "discriminator": "0"}
GID, CID = "200", "300"
def J(d, s=200): return web.Response(body=json.dumps(d).encode(), status=s, content_type="application/json")
async def ws_handler(req):
    ws = web.WebSocketResponse(); await ws.prepare(req); CONNS.append(ws); z = zlib.compressobj(); seq = [0]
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
            await send(0, {"id": GID, "name": "Srv", "owner_id": "1", "member_count": 3, "members": [
                {"user": ANA, "roles": ["201"], "nick": None}, {"user": BOB, "roles": []}, {"user": USER, "roles": []}],
                "channels": [{"id": CID, "type": 0, "name": "geral"}],
                "roles": [{"id": GID, "name": "@everyone", "permissions": "1024"}, {"id": "201", "name": "mod", "permissions": "32", "position": 1}]}, "GUILD_CREATE")
    return ws
async def rest_any(req):
    body = None
    if req.method in ("POST", "PATCH", "PUT") and req.can_read_body and req.content_type == "application/json": body = await req.json()
    REQ.append((req.method, req.path, body))
    if req.path.endswith("/callback"): return web.Response(status=204)
    if req.method == "PUT" and "/commands" in req.path: return J([{"id": "1", "name": c["name"]} for c in body])
    if "/messages" in req.path or "/webhooks/" in req.path: return J({"id": "900", "channel_id": CID, "guild_id": GID, "content": (body or {}).get("content", ""), "author": USER})
    return J({})
async def esperar(c, t=4):
    for _ in range(int(t * 100)):
        if c(): return True
        await asyncio.sleep(0.01)
    return False
ok = fail = 0
def chk(n, v):
    global ok, fail
    if v: ok += 1
    else: fail += 1; print("FAIL", n)
PORT = 0
def msgs(): return [r[2]["content"] for r in REQ if r[0] == "POST" and r[1].endswith("/channels/300/messages") and r[2]]
def cb(): return [r[2] for r in REQ if r[1].endswith("/callback")]

class Cmds(Cog):
    def __init__(s, b): s.b = b
    @commands.hybrid_group(name="vip", description="Prem", aliases=["premium"], invoke_without_command=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def vip(self, ctx): await ctx.reply("grupo vip", mention_author=False)
    @vip.command(name="status", description="St", aliases=["ver"])
    @commands.guild_only()
    async def vip_status(self, ctx, alvo: C.Member = None, *, texto: str = "padrao"):
        await ctx.reply(f"status {alvo.id if alvo else None} {texto}", mention_author=False)
    @vip.group(name="servidor", description="Srv", invoke_without_command=True)
    async def vip_srv(self, ctx): await ctx.reply("srv")
    @vip_srv.command(name="ativar", description="At")
    @commands.has_permissions(manage_guild=True)
    async def vip_srv_ativar(self, ctx): await ctx.reply("ativado")
    @commands.hybrid_command(name="soma", description="Soma")
    async def soma(self, ctx, a: int, b: int = 10, flag: bool = False): await ctx.send(f"{a + b} {flag}")
    @commands.command(name="eco", aliases=["e"])
    async def eco(self, ctx, *palavras: str): await ctx.send("|".join(palavras))
    @commands.hybrid_command(name="cd", description="CD")
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def cd(self, ctx): await ctx.send("ok cd")
    @commands.command(name="boom")
    async def boom(self, ctx): raise RuntimeError("estourou")
    @commands.command(name="dono")
    @commands.is_owner()
    async def dono(self, ctx): await ctx.send("dono")
    @app_commands.command(name="slash", description="puro")
    @app_commands.describe(u="usuário", n="n")
    async def slash(self, interaction, u: C.User, n: app_commands.Range[int, 1, 5], t: str = "x"):
        await interaction.response.send_message(f"slash {u.id} {n} {t}", ephemeral=True)
    @slash.autocomplete("t")
    async def slash_ac(self, interaction, current): return [app_commands.Choice(name=f"{current}!", value=current)]
    @commands.Cog.listener()
    async def on_command_error(self, ctx, error): self.b.erros.append(error)

async def main():
    global PORT
    app = web.Application(); app.router.add_get("/", ws_handler); app.router.add_route("*", "/{tail:.*}", rest_any)
    r = web.AppRunner(app); await r.setup(); site = web.TCPSite(r, "127.0.0.1", 0); await site.start()
    PORT = site._server.sockets[0].getsockname()[1]
    it = C.Intents.default(); it.members = True; it.message_content = True
    bot = Bot(command_prefix="*", intents=it, shard_count=1, shard_ids=[0], owner_id=1)
    bot._url_overrides = {"gateway_url": f"ws://127.0.0.1:{PORT}", "rest_base": f"http://127.0.0.1:{PORT}"}
    bot.erros = []
    await bot.add_cog(Cmds(bot))
    t = asyncio.create_task(bot.start("T")); await bot.wait_until_ready(); await asyncio.sleep(0.1)
    ws = CONNS[-1]; n = [100]
    async def diz(txt, autor=ANA, roles=("201",)):
        n[0] += 1
        await ws.ev(0, {"id": str(n[0]), "channel_id": CID, "guild_id": GID, "content": txt, "author": autor, "member": {"roles": list(roles)}, "attachments": [], "embeds": [], "mentions": [], "mention_roles": [], "timestamp": "2024-01-01T00:00:00+00:00", "type": 0}, "MESSAGE_CREATE")
    # --- prefixo
    await diz("*vip"); chk("grupo sem sub", await esperar(lambda: "grupo vip" in msgs()))
    await diz("*vip status <@666000000000000000> olá mundo"); chk("sub + membro + consume-rest", await esperar(lambda: "status 666000000000000000 olá mundo" in msgs()))
    await diz("*premium ver"); chk("alias de grupo + alias de sub, default", await esperar(lambda: "status None padrao" in msgs()))
    await diz("*soma 5"); chk("hybrid prefixo int + default", await esperar(lambda: "15 False" in msgs()))
    await diz("*soma 5 6 sim"); chk("bool", await esperar(lambda: "11 True" in msgs()))
    await diz('*eco a "b c" d'); chk("aspas + varargs", await esperar(lambda: "a|b c|d" in msgs()))
    await diz("*e x"); chk("alias de comando", await esperar(lambda: "x" in msgs()))
    await diz("*vip servidor ativar"); chk("subgrupo + has_permissions (ana é mod)", await esperar(lambda: "ativado" in msgs()))
    await diz("*vip servidor ativar", autor=BOB, roles=()); chk("has_permissions nega bob", await esperar(lambda: any(isinstance(e, commands.MissingPermissions) for e in bot.erros)))
    await diz("*soma abc"); chk("BadArgument int", await esperar(lambda: any(isinstance(e, commands.BadArgument) for e in bot.erros)))
    await diz("*soma"); chk("MissingRequiredArgument", await esperar(lambda: any(isinstance(e, commands.MissingRequiredArgument) for e in bot.erros)))
    await diz("*naoexiste"); chk("CommandNotFound", await esperar(lambda: any(isinstance(e, commands.CommandNotFound) for e in bot.erros)))
    await diz("*boom"); chk("CommandInvokeError.original", await esperar(lambda: any(isinstance(e, commands.CommandInvokeError) and isinstance(e.original, RuntimeError) for e in bot.erros)))
    await diz("*dono", autor=ANA); chk("is_owner nega", await esperar(lambda: any(isinstance(e, commands.NotOwner) for e in bot.erros)))
    await diz("*cd"); await diz("*cd"); chk("cooldown (1 uso passa, 2º bloqueia)", await esperar(lambda: msgs().count("ok cd") == 1 and any(isinstance(e, commands.CommandOnCooldown) for e in bot.erros)))
    await diz("olá sem prefixo"); await asyncio.sleep(0.1); chk("mensagem normal não vira erro de comando", not any(getattr(e, "args", [""])[0].startswith('Comando "olá') for e in bot.erros))
    # get_context().valid
    from crystalgateway.compat.models import Message
    ctxv = await bot.get_context(Message(state=bot, channel=bot.get_channel(300), data={"id": "1", "channel_id": CID, "guild_id": GID, "content": "*soma 1", "author": ANA, "attachments": [], "embeds": [], "mentions": [], "mention_roles": [], "type": 0}))
    chk("ctx.valid", ctxv.valid and ctxv.command.name == "soma")
    # --- sync
    res = await bot.tree.sync(); put = [r for r in REQ if r[0] == "PUT" and r[1].endswith("/applications/9/commands")]
    nomes = sorted(c["name"] for c in put[-1][2]); chk("sync envia só comandos de barra", nomes == ["cd", "slash", "soma", "vip"])
    vip = next(c for c in put[-1][2] if c["name"] == "vip")
    chk("hybrid group -> subcomandos e subgrupos", [o["name"] for o in vip["options"]] == ["status", "servidor"] and vip["options"][1]["type"] == 2 and vip["options"][1]["options"][0]["name"] == "ativar")
    chk("allowed_contexts do hybrid_group", vip["contexts"] == [0, 1, 2])
    # --- interação: hybrid via slash
    k = [200]
    def slash(nome, opts, user=ANA, roles=("201",), sub=None, tipo=2, resolved=None):
        k[0] += 1
        return {"id": str(k[0]), "token": f"tk{k[0]}", "application_id": "9", "type": tipo, "guild_id": GID, "channel_id": CID,
                "data": {"id": "1", "name": nome, "type": 1, "options": opts, **({"resolved": resolved} if resolved else {})},
                "member": {"user": user, "roles": list(roles), "permissions": "32"}}
    await ws.ev(0, slash("soma", [{"name": "a", "type": 4, "value": 7}]), "INTERACTION_CREATE")
    chk("hybrid via slash responde", await esperar(lambda: any(c["data"]["content"] == "17 False" for c in cb() if c["type"] == 4)))
    await ws.ev(0, slash("vip", [{"name": "status", "type": 1, "options": [{"name": "alvo", "type": 6, "value": "666000000000000000"}, {"name": "texto", "type": 3, "value": "oi"}]}], resolved={"users": {"666000000000000000": BOB}, "members": {"666000000000000000": {"roles": []}}}), "INTERACTION_CREATE")
    chk("hybrid group sub via slash + usuário resolvido", await esperar(lambda: any(c["data"].get("content") == "status 666000000000000000 oi" for c in cb())))
    await ws.ev(0, slash("vip", [{"name": "servidor", "type": 2, "options": [{"name": "ativar", "type": 1}]}], user=BOB, roles=()), "INTERACTION_CREATE")
    chk("subgrupo via slash + MissingPermissions vai pra on_command_error", await esperar(lambda: sum(isinstance(e, commands.MissingPermissions) for e in bot.erros) >= 2))
    # --- slash puro com Range, resolved e erro de tree
    await ws.ev(0, slash("slash", [{"name": "u", "type": 6, "value": "666000000000000000"}, {"name": "n", "type": 4, "value": 3}], resolved={"users": {"666000000000000000": BOB}}), "INTERACTION_CREATE")
    chk("slash puro", await esperar(lambda: any(c["data"].get("content") == "slash 666000000000000000 3 x" and c["data"]["flags"] == 64 for c in cb())))
    # autocomplete
    await ws.ev(0, slash("slash", [{"name": "u", "type": 6, "value": "666000000000000000"}, {"name": "n", "type": 4, "value": 3}, {"name": "t", "type": 3, "value": "ab", "focused": True}], tipo=4), "INTERACTION_CREATE")
    chk("autocomplete", await esperar(lambda: any(c["type"] == 8 and c["data"]["choices"] == [{"name": "ab!", "value": "ab"}] for c in cb())))
    errs = []
    bot.tree.on_error = lambda i, e: errs.append(e) or asyncio.sleep(0)
    await ws.ev(0, slash("nao_existe", []), "INTERACTION_CREATE")
    chk("comando desconhecido -> tree.on_error", await esperar(lambda: any(isinstance(e, app_commands.CommandNotFound) for e in errs)))
    await bot.close(); t.cancel(); await r.cleanup()
asyncio.run(main())
print(f"{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
