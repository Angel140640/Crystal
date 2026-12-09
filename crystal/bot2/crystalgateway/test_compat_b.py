"""Teste diferencial dos componentes: compat.ui x discord.ui (2.7.1)."""
import asyncio, json, sys
sys.path.insert(0, ".")
from crystalgateway import compat as C
import discord
from discord import ui as D
ok = fail = 0
def eq(n, a, b):
    global ok, fail
    a, b = json.loads(json.dumps(a)), json.loads(json.dumps(b))
    if a == b: ok += 1
    else: fail += 1; print("FALHOU", n, "\n  compat:", a, "\n  dpy   :", b)

def pares():
    cs, ds = C.ui, D
    yield "btn", cs.Button(label="A", style=C.ButtonStyle.success, custom_id="x", emoji="🔥", disabled=True), D.Button(label="A", style=discord.ButtonStyle.success, custom_id="x", emoji="🔥", disabled=True)
    yield "btnurl", cs.Button(label="A", url="http://x"), D.Button(label="A", url="http://x")
    yield "btn_emoji_custom", cs.Button(label="A", custom_id="y", emoji="<a:foo:123>"), D.Button(label="A", custom_id="y", emoji="<a:foo:123>")
    o1 = [C.SelectOption(label="a", value="1", description="d", emoji="😀", default=True), C.SelectOption(label="b")]
    o2 = [discord.SelectOption(label="a", value="1", description="d", emoji="😀", default=True), discord.SelectOption(label="b")]
    yield "sel", cs.Select(custom_id="s", placeholder="p", min_values=1, max_values=2, options=o1), D.Select(custom_id="s", placeholder="p", min_values=1, max_values=2, options=o2)
    yield "chsel", cs.ChannelSelect(custom_id="c", channel_types=[C.ChannelType.text]), D.ChannelSelect(custom_id="c", channel_types=[discord.ChannelType.text])
    yield "rolesel", cs.RoleSelect(custom_id="r"), D.RoleSelect(custom_id="r")
    yield "usersel", cs.UserSelect(custom_id="u", placeholder="x"), D.UserSelect(custom_id="u", placeholder="x")
    yield "ti", cs.TextInput(label="L", custom_id="t", style=C.TextStyle.paragraph, placeholder="p", default="d", required=False, min_length=1, max_length=20), D.TextInput(label="L", custom_id="t", style=discord.TextStyle.paragraph, placeholder="p", default="d", required=False, min_length=1, max_length=20)
    yield "td", cs.TextDisplay("oi"), D.TextDisplay("oi")
    yield "sep", cs.Separator(visible=False, spacing=2), D.Separator(visible=False, spacing=discord.SeparatorSpacing.large)
    yield "sep2", cs.Separator(), D.Separator()
    yield "cont", cs.Container(cs.TextDisplay("a"), cs.Separator(), accent_color=C.Color.red(), spoiler=True), D.Container(D.TextDisplay("a"), D.Separator(), accent_color=discord.Color.red(), spoiler=True)
    yield "cont0", cs.Container(cs.TextDisplay("a")), D.Container(D.TextDisplay("a"))
    yield "row", cs.ActionRow(cs.Button(label="x", custom_id="b")), D.ActionRow(D.Button(label="x", custom_id="b"))
    yield "sec", cs.Section(cs.TextDisplay("a"), accessory=cs.Button(label="x", custom_id="b")), D.Section(D.TextDisplay("a"), accessory=D.Button(label="x", custom_id="b"))
    yield "sec_thumb", cs.Section(cs.TextDisplay("a"), accessory=cs.Thumbnail("http://t")), D.Section(D.TextDisplay("a"), accessory=D.Thumbnail("http://t"))
    yield "mg", cs.MediaGallery(C.MediaGalleryItem("http://a", description="d")), D.MediaGallery(discord.MediaGalleryItem("http://a", description="d"))

for n, a, b in pares():
    eq(n, a.to_component_dict(), b.to_component_dict())

async def main():
    class VC(C.ui.View):
        @C.ui.button(label="Um", custom_id="um", style=C.ButtonStyle.success)
        async def um(self, i, b): pass
        @C.ui.button(label="Dois", custom_id="dois")
        async def dois(self, i, b): pass
        @C.ui.select(cls=C.ui.ChannelSelect, custom_id="ch")
        async def ch(self, i, s): pass
    class VD(D.View):
        @D.button(label="Um", custom_id="um", style=discord.ButtonStyle.success)
        async def um(self, i, b): pass
        @D.button(label="Dois", custom_id="dois")
        async def dois(self, i, b): pass
        @D.select(cls=D.ChannelSelect, custom_id="ch")
        async def ch(self, i, s): pass
    a, b = VC(), VD()
    eq("view decorada", a.to_components(), b.to_components())
    a.add_item(C.ui.Button(label="x", custom_id="x", row=4)); b.add_item(D.Button(label="x", custom_id="x", row=4))
    eq("view row explícita", a.to_components(), b.to_components())
    eq("persistente", (VC(timeout=None).is_persistent(), VC().is_persistent()), (VD(timeout=None).is_persistent(), VD().is_persistent()))
    # LayoutView
    la = C.ui.LayoutView(); la.add_item(C.ui.TextDisplay("hi")); la.add_item(C.ui.Container(C.ui.TextDisplay("c")))
    lb = D.LayoutView(); lb.add_item(D.TextDisplay("hi")); lb.add_item(D.Container(D.TextDisplay("c")))
    eq("layoutview", la.to_components(), lb.to_components())
    # Modal (declarativo e por add_item)
    class MC(C.ui.Modal, title="T"):
        nome = C.ui.TextInput(label="Nome", custom_id="n")
        bio = C.ui.TextInput(label="Bio", custom_id="b", style=C.TextStyle.paragraph, required=False)
    class MD(D.Modal, title="T"):
        nome = D.TextInput(label="Nome", custom_id="n")
        bio = D.TextInput(label="Bio", custom_id="b", style=discord.TextStyle.paragraph, required=False)
    ma, mb = MC(custom_id="m"), MD(custom_id="m")
    eq("modal", ma.to_dict(), mb.to_dict())
    # despacho: clique chama callback com (interaction, item) e Select recebe values
    chamado = []
    class V2(C.ui.View):
        @C.ui.button(label="ok", custom_id="ok")
        async def ok(self, i, b): chamado.append(("btn", b.custom_id))
        async def interaction_check(self, i): return i.user != "bloqueado"
    class I:  # interação falsa
        def __init__(s, u="x", **d): s.user, s.data = u, d
    v = V2(timeout=0.2); it = v.get_item("ok")
    await v._despachar(it, I()); await v._despachar(it, I("bloqueado"))
    eq("despacho+interaction_check", chamado, [("btn", "ok")])
    # on_error quando callback falha
    erros = []
    class V3(C.ui.View):
        @C.ui.button(label="e", custom_id="e")
        async def e(self, i, b): raise RuntimeError("x")
        async def on_error(self, i, err, item): erros.append(str(err))
    v3 = V3(); await v3._despachar(v3.get_item("e"), I())
    eq("on_error", erros, ["x"])
    # timeout dispara on_timeout e libera wait()
    t = []
    class V4(C.ui.View):
        async def on_timeout(self): t.append(1)
    v4 = V4(timeout=0.15); r = await asyncio.wait_for(v4.wait(), 2)
    eq("timeout", (t, v4.is_finished()), ([1], True))
    # modal submit preenche values
    got = []
    class MS(C.ui.Modal, title="x"):
        a = C.ui.TextInput(label="a", custom_id="a")
        async def on_submit(self, i): got.append(self.a.value)
    ms = MS(); await ms._despachar_submit(I(components=[{"type": 1, "components": [{"custom_id": "a", "value": "olá"}]}]))
    eq("modal submit", got, ["olá"])
    # DynamicItem
    class Dyn(C.ui.DynamicItem, template=r"x:(?P<id>\d+)"):
        def __init__(s, id): super().__init__(C.ui.Button(label="d", custom_id=f"x:{id}")); s.id_ = id
        @classmethod
        async def from_custom_id(cls, i, item, m): return cls(int(m["id"]))
        async def callback(s, i): chamado.append(("dyn", s.id_))
    reg = C.ui.DynamicRegistro(); reg.add(Dyn)
    inst = await reg.resolver(I(custom_id="x:42", component_type=2))
    await inst.callback(I()); eq("dynamic", chamado[-1], ("dyn", 42))
    eq("dynamic miss", await reg.resolver(I(custom_id="y:1", component_type=2)), None)
asyncio.run(main())
print(f"{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
