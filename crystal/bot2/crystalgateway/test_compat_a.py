"""Teste diferencial: compat (sem discord.py) x discord.py 2.7.1 real."""
import datetime, sys
sys.path.insert(0, ".")
from crystalgateway import compat as C
import discord

ok = fail = 0
def eq(nome, a, b):
    global ok, fail
    if a == b: ok += 1
    else: fail += 1; print("FALHOU", nome, "\n  compat:", a, "\n  dpy   :", b)

for n in dir(discord.Colour):
    if n.startswith("_") or n in ("from_rgb","from_hsv","from_str","random","r","g","b","to_rgb","value"): continue
    f = getattr(discord.Colour, n)
    if callable(f):
        try: ref = f().value
        except Exception: continue
        eq("Colour."+n, getattr(C.Colour, n)().value, ref)
eq("from_str #", C.Color.from_str("#a1b2c3").value, discord.Color.from_str("#a1b2c3").value)
eq("from_str 0x", C.Color.from_str("0xa1b2c3").value, discord.Color.from_str("0xa1b2c3").value)
eq("from_str rgb", C.Color.from_str("rgb(1, 2, 3)").value, discord.Color.from_str("rgb(1, 2, 3)").value)
eq("from_rgb", C.Color.from_rgb(9, 8, 7).value, discord.Color.from_rgb(9, 8, 7).value)
eq("str", str(C.Color(0xabc)), str(discord.Color(0xabc)))

def build(M):
    e = M.Embed(title="T", description="D", color=M.Color.green(), url="http://x", timestamp=datetime.datetime(2024,1,2,3,4,5,tzinfo=datetime.timezone.utc))
    e.add_field(name="a", value=1).add_field(name="b", value="2", inline=False)
    e.set_footer(text="f", icon_url="http://i"); e.set_thumbnail(url="http://t"); e.set_image(url="http://im")
    e.set_author(name="au", icon_url="http://ai")
    e.set_field_at(0, name="a2", value="v", inline=False); e.insert_field_at(1, name="ins", value="x")
    return e
class D:  # adaptador p/ chamar discord.Color.green sem ()
    Embed = discord.Embed
    class Color: green = staticmethod(lambda: discord.Color.green())
class Cc:
    Embed = C.Embed
    class Color: green = staticmethod(lambda: C.Color.green())
a, b = build(Cc), build(D)
eq("Embed.to_dict", a.to_dict(), b.to_dict())
eq("Embed.copy", a.copy().to_dict(), b.copy().to_dict())
eq("Embed len", len(a), len(b))
eq("from_dict", C.Embed.from_dict(b.to_dict()).to_dict(), discord.Embed.from_dict(b.to_dict()).to_dict())
eq("vazio", C.Embed().to_dict(), discord.Embed().to_dict())
eq("bool", bool(C.Embed()), bool(discord.Embed()))
eq("cor int", C.Embed(color=5).to_dict(), discord.Embed(color=5).to_dict())
for e in (C.Embed(), discord.Embed()):
    e.add_field(name="x", value="y"); e.clear_fields()
eq("fields acessores", [(f.name, f.value, f.inline) for f in a.fields], [(f.name, f.value, f.inline) for f in b.fields])
eq("footer.text", a.footer.text, b.footer.text)
for nm, kw in [("none", {}), ("all", None), ("users", dict(users=[discord.Object(5)], replied_user=False)), ("ev", dict(everyone=True))]:
    if kw is None: eq("AM all", C.AllowedMentions.all().to_dict(), discord.AllowedMentions.all().to_dict()); continue
    ckw = {k: ([C.Object(5)] if k == "users" else v) for k, v in kw.items()}
    eq("AM "+nm, C.AllowedMentions(**ckw).to_dict(), discord.AllowedMentions(**kw).to_dict())
eq("AM none", C.AllowedMentions.none().to_dict(), discord.AllowedMentions.none().to_dict())
t = datetime.datetime(2024, 5, 6, 7, 8, 9, tzinfo=datetime.timezone.utc)
for s in (None, "R", "F", "d"):
    eq("format_dt "+str(s), C.utils.format_dt(t, s), discord.utils.format_dt(t, s))
eq("snowflake", C.utils.snowflake_time(175928847299117063), discord.utils.snowflake_time(175928847299117063))
eq("Object.created_at", C.Object(175928847299117063).created_at, discord.Object(175928847299117063).created_at)
class X: 
    def __init__(s, n, i): s.name, s.id = n, i
L = [X("a", 1), X("b", 2)]
eq("utils.get", C.utils.get(L, name="b").id, discord.utils.get(L, name="b").id)
eq("ButtonStyle", {n: C.ButtonStyle[n].value for n in ("primary","secondary","success","danger","link","blurple","grey","gray","green","red")},
   {n: discord.ButtonStyle[n].value for n in ("primary","secondary","success","danger","link","blurple","grey","gray","green","red")})
eq("TextStyle", C.TextStyle.paragraph.value, discord.TextStyle.paragraph.value)
for n in ("text","voice","category","news","forum","stage_voice","public_thread"):
    eq("ChannelType."+n, C.ChannelType[n].value, discord.ChannelType[n].value)
print(f"{ok} ok, {fail} falhas")
sys.exit(1 if fail else 0)
