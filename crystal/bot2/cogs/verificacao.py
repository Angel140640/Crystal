"""
Cog: Verificação
Comandos: /verificação painel | ativar | desativar | status

Sistema de verificação estilo captcha. O servidor escolhe UM modo:

  • botao   — clique + mini-captcha de emoji (menos seguro, mais rápido)
  • palavra — código aleatório numa imagem com as letras distorcidas
  • app     — o membro autoriza o app da Crystal (OAuth2, scope `identify`)
              em <VERIFY_URL> (padrão: https://api.crystalbot.xyz/verify)

A mensagem do painel é um embed ou container (Components V2) e aceita o JSON
exportado pelo /criar embed e /criar container. Tudo fica na collection
`verificacao` (uma doc por servidor) — a dashboard e a API leem/escrevem a
mesma doc, então os dois lados ficam sincronizados.

Doc `verificacao`:
  guild_id, ativo, modo, canal_id, cargo_id, cargo_remover_id,
  mensagem {"tipo":"embed","embeds":[...]} | {"tipo":"container","containers":[...]},
  painel {"channel_id","message_id"}, total_verificados
"""

import asyncio
import io
import json
import os
import random
import time

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.db import verificacao

VERIFY_URL = os.getenv("VERIFY_URL", "https://api.crystalbot.xyz/verify")
COR = 0x5865F2

MODOS = {
    "botao":   ("🔘", "Botão",          "Clique + mini-captcha de emoji (menos seguro)"),
    "palavra": ("🔤", "Palavra-chave",  "Código aleatório em imagem com letras distorcidas"),
    "app":     ("🔗", "Aplicativo",     "Autorizar o app da Crystal no perfil (OAuth2)"),
}

MENSAGEM_PADRAO = {
    "tipo": "embed",
    "embeds": [{
        "title": "✅ Verificação",
        "description": "Clique no botão abaixo para se verificar e liberar o acesso ao servidor.",
        "color": "#5865F2",
    }],
}

MAX_TENTATIVAS = 3
EXPIRA_SEG = 180
COOLDOWN_SEG = 4

# (guild_id, user_id) -> {"codigo": str, "tentativas": int, "exp": float}
_DESAFIOS: dict = {}
_ULTIMO: dict = {}


# ─────────────────────────────────────────────────────────────────────────────
# Mensagem do painel (embed / container) — validação e payload REST
# ─────────────────────────────────────────────────────────────────────────────

def _cor_int(valor, fallback=COR) -> int:
    h = str(valor or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h, 16) if len(h) == 6 else fallback
    except ValueError:
        return fallback


def normalizar_mensagem(dados):
    """Aceita o JSON do /criar embed (`{"embeds":[...]}`), do /criar container
    (`{"containers":[...]}`) ou um embed solto. Retorna (mensagem, erro)."""
    if isinstance(dados, str):
        try:
            dados = json.loads(dados)
        except json.JSONDecodeError as e:
            return None, f"JSON inválido: {e}"
    if not isinstance(dados, dict):
        return None, "O JSON precisa ser um objeto."

    if isinstance(dados.get("containers"), list) and dados["containers"]:
        containers = []
        for c in dados["containers"][:3]:
            if not isinstance(c, dict):
                continue
            blocos = [b for b in (c.get("blocks") or []) if isinstance(b, dict)][:20]
            containers.append({"accent_color": c.get("accent_color", "#5865F2"), "blocks": blocos})
        if not containers:
            return None, "Nenhum container válido no JSON."
        return {"tipo": "container", "containers": containers}, None

    itens = dados.get("embeds") if isinstance(dados.get("embeds"), list) else None
    if itens is None and any(k in dados for k in ("title", "description", "fields", "image")):
        itens = [dados]
    if not itens:
        return None, "Não achei `embeds` nem `containers` nesse JSON."
    embeds = []
    for e in itens[:3]:
        if not isinstance(e, dict):
            continue
        embeds.append({
            "title": str(e.get("title", ""))[:256],
            "description": str(e.get("description", ""))[:4000],
            "color": e.get("color") or "#5865F2",
            "footer": str(e.get("footer", ""))[:2048],
            "footer_icon": str(e.get("footer_icon", "")),
            "thumbnail": str(e.get("thumbnail", "")),
            "image": str(e.get("image", "")),
            "author_name": str(e.get("author_name", ""))[:256],
            "author_icon": str(e.get("author_icon", "")),
            "fields": [f for f in (e.get("fields") or []) if isinstance(f, dict)][:25],
        })
    if not embeds:
        return None, "Nenhum embed válido no JSON."
    return {"tipo": "embed", "embeds": embeds}, None


def _embed_rest(e: dict) -> dict:
    out = {"color": _cor_int(e.get("color"))}
    if e.get("title"):
        out["title"] = e["title"][:256]
    if e.get("description"):
        out["description"] = e["description"][:4096]
    if e.get("footer"):
        out["footer"] = {"text": e["footer"][:2048], **({"icon_url": e["footer_icon"]} if e.get("footer_icon") else {})}
    if e.get("thumbnail"):
        out["thumbnail"] = {"url": e["thumbnail"]}
    if e.get("image"):
        out["image"] = {"url": e["image"]}
    if e.get("author_name"):
        out["author"] = {"name": e["author_name"][:256], **({"icon_url": e["author_icon"]} if e.get("author_icon") else {})}
    campos = []
    for f in (e.get("fields") or [])[:25]:
        campos.append({"name": (f.get("name") or "\u200b")[:256], "value": (f.get("value") or "\u200b")[:1024], "inline": bool(f.get("inline"))})
    if campos:
        out["fields"] = campos
    if len(out) == 1:
        out["description"] = "Clique no botão abaixo para se verificar."
    return out


def _bloco_rest(b: dict):
    t = b.get("tipo")
    if t == "texto" and b.get("conteudo"):
        return {"type": 10, "content": b["conteudo"][:4000]}
    if t == "imagem" and b.get("url"):
        return {"type": 12, "items": [{"media": {"url": b["url"]}}]}
    if t == "separador":
        return {"type": 14, "divider": bool(b.get("divisor", True)), "spacing": 2 if b.get("espaco") == "grande" else 1}
    return None


def _botao_rest(modo: str, guild_id: int) -> dict:
    if modo == "app":
        return {"type": 2, "style": 5, "label": "Verificar com o Discord", "emoji": {"name": "🔗"},
                "url": f"{VERIFY_URL}?guild={guild_id}"}
    return {"type": 2, "style": 3, "label": "Verificar", "emoji": {"name": "✅"}, "custom_id": f"verif:{guild_id}"}


def montar_payload(msg: dict, modo: str, guild_id: int) -> dict:
    """Corpo REST da mensagem do painel (já com o botão de verificação)."""
    linha = {"type": 1, "components": [_botao_rest(modo, guild_id)]}
    if (msg or {}).get("tipo") == "container":
        comps = []
        for i, c in enumerate(msg["containers"][:3]):
            filhos = [x for x in (_bloco_rest(b) for b in c.get("blocks", [])) if x]
            if not filhos:
                filhos = [{"type": 10, "content": "Clique no botão abaixo para se verificar."}]
            if i == 0:
                filhos.append(linha)
            comps.append({"type": 17, "accent_color": _cor_int(c.get("accent_color")), "components": filhos[:39]})
        return {"flags": 1 << 15, "components": comps}
    embeds = [_embed_rest(e) for e in (msg or MENSAGEM_PADRAO).get("embeds", [])[:3]]
    return {"embeds": embeds, "components": [linha]}


# ─────────────────────────────────────────────────────────────────────────────
# Captcha de imagem (letras distorcidas)
# ─────────────────────────────────────────────────────────────────────────────

_FONTES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
_ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem 0/O/1/I/L: menos confusão


def gerar_codigo(n: int = 5) -> str:
    return "".join(random.choice(_ALFABETO) for _ in range(n))


def _fonte(tam: int):
    random.shuffle(lst := list(_FONTES))
    for caminho in lst:
        try:
            return ImageFont.truetype(caminho, tam)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=tam)
    except TypeError:
        return ImageFont.load_default()


def gerar_captcha(codigo: str) -> io.BytesIO:
    """Desenha o código com rotação/tamanho/posição aleatórios, ondulação,
    linhas e ruído. (síncrono — rode em thread)"""
    W, H = 360, 120
    fundo = (random.randint(18, 40), random.randint(18, 40), random.randint(30, 60))
    img = Image.new("RGB", (W, H), fundo)
    d = ImageDraw.Draw(img)
    for _ in range(22):  # manchas de fundo
        x, y, r = random.randint(0, W), random.randint(0, H), random.randint(4, 16)
        c = tuple(min(255, v + random.randint(8, 22)) for v in fundo)
        d.ellipse((x - r, y - r, x + r, y + r), fill=c)

    passo = (W - 70) // len(codigo)
    for i, ch in enumerate(codigo):
        tam = random.randint(46, 58)
        fonte = _fonte(tam)
        camada = Image.new("RGBA", (tam + 30, tam + 30), (0, 0, 0, 0))
        cd = ImageDraw.Draw(camada)
        cor = (random.randint(170, 255), random.randint(170, 255), random.randint(120, 255), 255)
        cd.text((12, 4), ch, font=fonte, fill=cor)
        camada = camada.rotate(random.randint(-24, 24), resample=Image.BICUBIC, expand=True)
        x = 14 + i * passo + random.randint(-3, 3)
        y = random.randint(2, max(3, H - camada.height - 2))
        img.paste(camada, (x, y), camada)

    # ondulação vertical coluna a coluna
    amp, fase, freq = random.uniform(3, 6), random.uniform(0, 6.28), random.uniform(0.035, 0.07)
    import math
    saida = Image.new("RGB", (W, H), fundo)
    for x in range(W):
        dy = int(amp * math.sin(x * freq + fase))
        saida.paste(img.crop((x, 0, x + 1, H)), (x, dy))
    d = ImageDraw.Draw(saida)
    for _ in range(4):  # linhas cortando as letras
        d.line([(random.randint(0, W), random.randint(0, H)), (random.randint(0, W), random.randint(0, H))],
               fill=(random.randint(90, 170), random.randint(90, 170), random.randint(90, 170)), width=random.randint(1, 2))
    for _ in range(250):  # ruído
        d.point((random.randint(0, W - 1), random.randint(0, H - 1)),
                fill=(random.randint(80, 255), random.randint(80, 255), random.randint(80, 255)))
    saida = saida.filter(ImageFilter.GaussianBlur(0.6))
    buf = io.BytesIO()
    saida.save(buf, "PNG")
    buf.seek(0)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# Concluir verificação (dar/tirar cargos)
# ─────────────────────────────────────────────────────────────────────────────

async def _concluir(interaction: discord.Interaction, cfg: dict) -> str:
    """Dá o cargo de verificado. Retorna a mensagem pro usuário."""
    guild, member = interaction.guild, interaction.user
    role = guild.get_role(int(cfg.get("cargo_id") or 0))
    if role is None:
        return "❌ O cargo de verificado não existe mais. Avise a staff do servidor."
    try:
        await member.add_roles(role, reason="Crystal • verificação concluída")
        rem = guild.get_role(int(cfg.get("cargo_remover_id") or 0))
        if rem and rem in member.roles:
            await member.remove_roles(rem, reason="Crystal • verificação concluída")
    except discord.Forbidden:
        return "❌ Não consegui te dar o cargo (ele está acima do meu cargo ou me falta permissão). Avise a staff."
    except discord.HTTPException:
        return "❌ O Discord recusou a operação. Tente de novo em instantes."
    await verificacao.update_one({"guild_id": guild.id}, {"$inc": {"total_verificados": 1}})
    return f"✅ Verificação concluída! Você recebeu o cargo **{role.name}**."


# ─────────────────────────────────────────────────────────────────────────────
# Desafios (views efêmeras que o membro vê ao clicar em "Verificar")
# ─────────────────────────────────────────────────────────────────────────────

_EMOJIS = {"🍎": "maçã", "🍌": "banana", "🍇": "uvas", "🐶": "cachorro", "🐱": "gato",
           "🚗": "carro", "⭐": "estrela", "🌙": "lua", "🔥": "fogo", "⚽": "bola"}


class _BotaoEmoji(discord.ui.Button):
    def __init__(self, emoji: str, correto: bool, cfg: dict):
        super().__init__(emoji=emoji, style=discord.ButtonStyle.secondary)
        self.correto, self.cfg = correto, cfg

    async def callback(self, interaction: discord.Interaction):
        for item in self.view.children:
            item.disabled = True
        self.view.stop()
        if not self.correto:
            await interaction.response.edit_message(content="❌ Errou! Clique em **Verificar** de novo para tentar outra vez.", view=self.view)
            return
        texto = await _concluir(interaction, self.cfg)
        await interaction.response.edit_message(content=texto, view=self.view)


class DesafioBotaoView(CrystalView):
    def __init__(self, user_id: int, cfg: dict):
        super().__init__(timeout=EXPIRA_SEG)
        self.user_id = user_id
        escolhidos = random.sample(list(_EMOJIS), 4)
        self.alvo = random.choice(escolhidos)
        for e in escolhidos:
            self.add_item(_BotaoEmoji(e, e == self.alvo, cfg))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Esse desafio é de outra pessoa.", ephemeral=True)
            return False
        return True

    @property
    def pergunta(self) -> str:
        return f"🤖 **Prove que você é humano:** clique no emoji de **{_EMOJIS[self.alvo]}**."


class CodigoModal(discord.ui.Modal, title="🔐 Digite o código"):
    resposta = discord.ui.TextInput(label="Código da imagem", placeholder="Ex.: K7QPM", min_length=3, max_length=10)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg

    async def on_submit(self, interaction: discord.Interaction):
        chave = (interaction.guild_id, interaction.user.id)
        d = _DESAFIOS.get(chave)
        if not d or d["exp"] < time.time():
            _DESAFIOS.pop(chave, None)
            return await interaction.response.send_message("⌛ Esse desafio expirou. Clique em **Verificar** de novo.", ephemeral=True)
        if self.resposta.value.strip().upper().replace(" ", "") == d["codigo"]:
            _DESAFIOS.pop(chave, None)
            texto = await _concluir(interaction, self.cfg)
            return await interaction.response.send_message(texto, ephemeral=True)
        d["tentativas"] += 1
        restam = MAX_TENTATIVAS - d["tentativas"]
        if restam <= 0:
            _DESAFIOS.pop(chave, None)
            return await interaction.response.send_message("❌ Código errado. Acabaram as tentativas — clique em **Verificar** para receber um novo.", ephemeral=True)
        await interaction.response.send_message(f"❌ Código errado. Você ainda tem **{restam}** tentativa(s).", ephemeral=True)


class DesafioPalavraView(CrystalView):
    def __init__(self, user_id: int, cfg: dict):
        super().__init__(timeout=EXPIRA_SEG)
        self.user_id, self.cfg = user_id, cfg

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Esse desafio é de outra pessoa.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Digitar código", emoji="⌨️", style=discord.ButtonStyle.primary)
    async def digitar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CodigoModal(self.cfg))


# ─────────────────────────────────────────────────────────────────────────────
# Painel de configuração (/verificação painel)
# ─────────────────────────────────────────────────────────────────────────────

def _fmt_canal(guild, cid):
    return f"<#{cid}>" if cid else "*não definido*"


def _fmt_cargo(cid):
    return f"<@&{cid}>" if cid else "*não definido*"


def embed_status(cfg: dict, guild: discord.Guild) -> discord.Embed:
    modo = cfg.get("modo", "botao")
    emoji, nome, desc = MODOS.get(modo, MODOS["botao"])
    painel = cfg.get("painel") or {}
    e = discord.Embed(
        title="🛡️ Sistema de Verificação",
        description=f"**Status:** {'🟢 Ativado' if cfg.get('ativo') else '🔴 Desativado'}\n"
                    f"**Modo:** {emoji} {nome} — {desc}",
        color=COR if cfg.get("ativo") else 0x6B7280,
    )
    e.add_field(name="📍 Canal do painel", value=_fmt_canal(guild, cfg.get("canal_id")), inline=True)
    e.add_field(name="✅ Cargo ao verificar", value=_fmt_cargo(cfg.get("cargo_id")), inline=True)
    e.add_field(name="➖ Cargo removido", value=_fmt_cargo(cfg.get("cargo_remover_id")), inline=True)
    if painel.get("message_id") and painel.get("channel_id"):
        link = f"https://discord.com/channels/{guild.id}/{painel['channel_id']}/{painel['message_id']}"
        e.add_field(name="📨 Painel enviado", value=f"[Ir para a mensagem]({link})", inline=True)
    else:
        e.add_field(name="📨 Painel enviado", value="*ainda não enviado*", inline=True)
    e.add_field(name="👥 Verificados", value=f"{int(cfg.get('total_verificados') or 0):,}".replace(",", "."), inline=True)
    if modo == "app":
        e.add_field(name="🔗 Link do app", value=f"`{VERIFY_URL}?guild={guild.id}`", inline=False)
    e.set_footer(text="Configure abaixo e use 📤 Enviar painel para publicar/atualizar a mensagem.")
    return e


def _papel_ok(guild: discord.Guild, role: discord.Role):
    """None se o bot consegue gerenciar esse cargo; senão, o motivo."""
    if role.is_default():
        return "O cargo @everyone não pode ser usado."
    if role.managed:
        return "Esse cargo é gerenciado por uma integração/bot."
    if role >= guild.me.top_role:
        return "Esse cargo está acima (ou igual) ao meu cargo mais alto. Suba o cargo da Crystal acima dele."
    return None


class _ModoSelect(discord.ui.Select):
    def __init__(self, atual: str):
        super().__init__(
            placeholder="Modo de verificação",
            row=0,
            options=[discord.SelectOption(label=n, value=k, emoji=e, description=d[:100], default=(k == atual))
                     for k, (e, n, d) in MODOS.items()],
        )

    async def callback(self, interaction: discord.Interaction):
        await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"modo": self.values[0]}}, upsert=True)
        await self.view.atualizar(interaction)


class _CanalSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(placeholder="Canal onde o painel será enviado", row=1,
                         channel_types=[discord.ChannelType.text, discord.ChannelType.news])

    async def callback(self, interaction: discord.Interaction):
        await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"canal_id": self.values[0].id}}, upsert=True)
        await self.view.atualizar(interaction)


class _CargoSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="Cargo dado ao se verificar", row=2)

    async def callback(self, interaction: discord.Interaction):
        role = self.values[0]
        motivo = _papel_ok(interaction.guild, role)
        if motivo:
            return await interaction.response.send_message(f"❌ {motivo}", ephemeral=True)
        await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"cargo_id": role.id}}, upsert=True)
        await self.view.atualizar(interaction)


class _CargoRemoverSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="Cargo removido ao se verificar (opcional)", row=3, min_values=0, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        if not self.values:
            await verificacao.update_one({"guild_id": interaction.guild_id}, {"$unset": {"cargo_remover_id": ""}}, upsert=True)
        else:
            role = self.values[0]
            motivo = _papel_ok(interaction.guild, role)
            if motivo:
                return await interaction.response.send_message(f"❌ {motivo}", ephemeral=True)
            await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"cargo_remover_id": role.id}}, upsert=True)
        await self.view.atualizar(interaction)


class MensagemModal(discord.ui.Modal, title="📝 Mensagem do painel"):
    titulo = discord.ui.TextInput(label="Título", max_length=256, required=False)
    descricao = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=2000, required=False)
    cor = discord.ui.TextInput(label="Cor (hex)", placeholder="#5865F2", max_length=7, required=False)
    imagem = discord.ui.TextInput(label="Imagem (URL, opcional)", max_length=500, required=False)
    rodape = discord.ui.TextInput(label="Rodapé (opcional)", max_length=200, required=False)

    def __init__(self, painel: "PainelView", cfg: dict):
        super().__init__()
        self.painel = painel
        msg = cfg.get("mensagem") or MENSAGEM_PADRAO
        e = (msg.get("embeds") or [{}])[0] if msg.get("tipo") == "embed" else {}
        self.titulo.default = e.get("title", "")[:256] or None
        self.descricao.default = e.get("description", "")[:2000] or None
        self.cor.default = e.get("color", "#5865F2")
        self.imagem.default = e.get("image", "") or None
        self.rodape.default = e.get("footer", "") or None

    async def on_submit(self, interaction: discord.Interaction):
        img = self.imagem.value.strip()
        if img and not img.startswith(("http://", "https://")):
            return await interaction.response.send_message("❌ A imagem precisa ser uma URL http(s).", ephemeral=True)
        msg = {"tipo": "embed", "embeds": [{
            "title": self.titulo.value, "description": self.descricao.value,
            "color": self.cor.value.strip() or "#5865F2", "image": img, "footer": self.rodape.value,
        }]}
        await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"mensagem": msg}}, upsert=True)
        await self.painel.atualizar(interaction)


class JsonModal(discord.ui.Modal, title="📥 Importar JSON do /criar"):
    dados = discord.ui.TextInput(label="JSON de embed ou container", style=discord.TextStyle.paragraph, max_length=4000)

    def __init__(self, painel: "PainelView"):
        super().__init__()
        self.painel = painel

    async def on_submit(self, interaction: discord.Interaction):
        msg, erro = normalizar_mensagem(self.dados.value)
        if erro:
            return await interaction.response.send_message(f"❌ {erro}", ephemeral=True)
        await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"mensagem": msg}}, upsert=True)
        await self.painel.atualizar(interaction)


class PainelView(CrystalView):
    def __init__(self, cog: "Verificacao", owner_id: int, cfg: dict):
        super().__init__(timeout=900)
        self.cog, self.owner_id, self.cfg = cog, owner_id, cfg
        self.add_item(_ModoSelect(cfg.get("modo", "botao")))
        self.add_item(_CanalSelect())
        self.add_item(_CargoSelect())
        self.add_item(_CargoRemoverSelect())
        self._ajustar_toggle()

    def _ajustar_toggle(self):
        if self.cfg.get("ativo"):
            self.btn_toggle.label, self.btn_toggle.style, self.btn_toggle.emoji = "Desativar", discord.ButtonStyle.danger, "⏹️"
        else:
            self.btn_toggle.label, self.btn_toggle.style, self.btn_toggle.emoji = "Ativar", discord.ButtonStyle.success, "▶️"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usá-lo.", ephemeral=True)
            return False
        return await super().interaction_check(interaction)

    async def atualizar(self, interaction: discord.Interaction):
        self.cfg = await verificacao.find_one({"guild_id": interaction.guild_id}) or {}
        self.clear_items()
        self.add_item(_ModoSelect(self.cfg.get("modo", "botao")))
        self.add_item(_CanalSelect())
        self.add_item(_CargoSelect())
        self.add_item(_CargoRemoverSelect())
        for b in (self.btn_msg, self.btn_json, self.btn_toggle, self.btn_enviar):
            self.add_item(b)
        self._ajustar_toggle()
        self.message = interaction.message
        await interaction.response.edit_message(embed=embed_status(self.cfg, interaction.guild), view=self)

    @discord.ui.button(label="Mensagem", emoji="📝", style=discord.ButtonStyle.secondary, row=4)
    async def btn_msg(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(MensagemModal(self, self.cfg))

    @discord.ui.button(label="Importar JSON", emoji="📥", style=discord.ButtonStyle.secondary, row=4)
    async def btn_json(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(JsonModal(self))

    @discord.ui.button(label="Ativar", emoji="▶️", style=discord.ButtonStyle.success, row=4)
    async def btn_toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await verificacao.find_one({"guild_id": interaction.guild_id}) or {}
        if not cfg.get("ativo"):
            erro = self.cog.pode_ativar(interaction.guild, cfg)
            if erro:
                return await interaction.response.send_message(f"❌ {erro}", ephemeral=True)
        await verificacao.update_one({"guild_id": interaction.guild_id}, {"$set": {"ativo": not cfg.get("ativo")}}, upsert=True)
        await self.atualizar(interaction)

    @discord.ui.button(label="Enviar painel", emoji="📤", style=discord.ButtonStyle.primary, row=4)
    async def btn_enviar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        cfg = await verificacao.find_one({"guild_id": interaction.guild_id}) or {}
        ok, texto = await self.cog.enviar_painel(interaction.guild, cfg)
        await interaction.followup.send(("✅ " if ok else "❌ ") + texto, ephemeral=True)
        if ok:
            self.cfg = await verificacao.find_one({"guild_id": interaction.guild_id}) or {}
            try:
                await interaction.message.edit(embed=embed_status(self.cfg, interaction.guild), view=self)
            except discord.HTTPException:
                pass


# ─────────────────────────────────────────────────────────────────────────────
# Cog
# ─────────────────────────────────────────────────────────────────────────────

class Verificacao(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── helpers ──────────────────────────────────────────────────────────────

    def pode_ativar(self, guild: discord.Guild, cfg: dict):
        role = guild.get_role(int(cfg.get("cargo_id") or 0))
        if role is None:
            return "Defina o **cargo dado ao se verificar** antes de ativar."
        motivo = _papel_ok(guild, role)
        if motivo:
            return motivo
        if not guild.me.guild_permissions.manage_roles:
            return "Eu preciso da permissão **Gerenciar Cargos**."
        return None

    async def enviar_painel(self, guild: discord.Guild, cfg: dict):
        """Envia (ou atualiza) a mensagem do painel. Retorna (ok, texto)."""
        canal = guild.get_channel(int(cfg.get("canal_id") or 0))
        if canal is None:
            return False, "Escolha o **canal do painel** primeiro."
        perms = canal.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages):
            return False, f"Não tenho permissão para enviar mensagens em {canal.mention}."
        msg = cfg.get("mensagem") or MENSAGEM_PADRAO
        payload = montar_payload(msg, cfg.get("modo", "botao"), guild.id)
        antigo = cfg.get("painel") or {}
        novo = None
        try:
            if antigo.get("message_id") and antigo.get("channel_id") == canal.id:
                try:
                    corpo = dict(payload)
                    if "embeds" in corpo:
                        corpo.setdefault("content", None)
                    novo = await self.bot.http.request(
                        discord.http.Route("PATCH", "/channels/{c}/messages/{m}", c=canal.id, m=antigo["message_id"]), json=corpo)
                except discord.HTTPException:
                    novo = None
            if novo is None:
                novo = await self.bot.http.request(
                    discord.http.Route("POST", "/channels/{c}/messages", c=canal.id), json=payload)
                if antigo.get("message_id") and antigo.get("channel_id"):
                    try:
                        await self.bot.http.request(discord.http.Route(
                            "DELETE", "/channels/{c}/messages/{m}", c=antigo["channel_id"], m=antigo["message_id"]))
                    except discord.HTTPException:
                        pass
        except discord.HTTPException as e:
            return False, f"O Discord recusou o envio: {e.text[:150]}"
        await verificacao.update_one(
            {"guild_id": guild.id},
            {"$set": {"painel": {"channel_id": canal.id, "message_id": int(novo["id"])}}}, upsert=True)
        return True, f"Painel publicado em {canal.mention}."

    # ── grupo ────────────────────────────────────────────────────────────────

    @commands.hybrid_group(
        name="verificação",
        aliases=["verificacao", "verif"],
        description="「 Segurança 」Sistema de verificação de membros (estilo captcha).",
        invoke_without_command=True,
        with_app_command=True,
    )
    @not_banned()
    @commands.guild_only()
    async def verificacao_grupo(self, ctx: commands.Context):
        e = discord.Embed(
            title="🛡️ Verificação",
            description=(
                "`/verificação painel` — abre o painel de configuração\n"
                "`/verificação ativar` — ativa o sistema\n"
                "`/verificação desativar` — desativa o sistema\n"
                "`/verificação status` — mostra o estado atual"
            ),
            color=COR,
        )
        await ctx.reply(embed=e, ephemeral=True, mention_author=False)

    @verificacao_grupo.command(name="painel", description="「 Segurança 」Abre o painel de configuração da verificação.")
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def verificacao_painel(self, ctx: commands.Context):
        cfg = await verificacao.find_one({"guild_id": ctx.guild.id}) or {}
        view = PainelView(self, ctx.author.id, cfg)
        msg = await ctx.reply(embed=embed_status(cfg, ctx.guild), view=view, ephemeral=True, mention_author=False)
        try:
            view.message = msg
        except Exception:
            pass

    @verificacao_grupo.command(name="ativar", description="「 Segurança 」Ativa o sistema de verificação.")
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def verificacao_ativar(self, ctx: commands.Context):
        cfg = await verificacao.find_one({"guild_id": ctx.guild.id}) or {}
        if cfg.get("ativo"):
            return await ctx.reply("ℹ️ A verificação já está **ativada**.", ephemeral=True, mention_author=False)
        erro = self.pode_ativar(ctx.guild, cfg)
        if erro:
            return await ctx.reply(f"❌ {erro}\nUse `/verificação painel` para configurar.", ephemeral=True, mention_author=False)
        await verificacao.update_one({"guild_id": ctx.guild.id}, {"$set": {"ativo": True}}, upsert=True)
        aviso = "" if (cfg.get("painel") or {}).get("message_id") else "\n⚠️ O painel ainda não foi enviado — use `/verificação painel` → **📤 Enviar painel**."
        await ctx.reply(f"🟢 Verificação **ativada**.{aviso}", ephemeral=True, mention_author=False)

    @verificacao_grupo.command(name="desativar", description="「 Segurança 」Desativa o sistema de verificação.")
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def verificacao_desativar(self, ctx: commands.Context):
        cfg = await verificacao.find_one({"guild_id": ctx.guild.id}) or {}
        if not cfg.get("ativo"):
            return await ctx.reply("ℹ️ A verificação já está **desativada**.", ephemeral=True, mention_author=False)
        await verificacao.update_one({"guild_id": ctx.guild.id}, {"$set": {"ativo": False}})
        await ctx.reply("🔴 Verificação **desativada**. O painel continua no canal, mas os cliques serão recusados.", ephemeral=True, mention_author=False)

    @verificacao_grupo.command(name="status", description="「 Segurança 」Mostra o estado do sistema de verificação.")
    @not_banned()
    @commands.guild_only()
    async def verificacao_status(self, ctx: commands.Context):
        cfg = await verificacao.find_one({"guild_id": ctx.guild.id}) or {}
        await ctx.reply(embed=embed_status(cfg, ctx.guild), ephemeral=True, mention_author=False)

    # ── clique no botão "Verificar" do painel ────────────────────────────────

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type is not discord.InteractionType.component:
            return
        cid = (interaction.data or {}).get("custom_id", "")
        if not cid.startswith("verif:"):
            return
        try:
            await self._clique(interaction, int(cid.split(":", 1)[1]))
        except Exception as e:  # nunca deixar o clique sem resposta
            print(f"[verificacao] erro no clique: {e}")
            if not interaction.response.is_done():
                await interaction.response.send_message("❌ Algo deu errado. Tente novamente.", ephemeral=True)

    async def _clique(self, interaction: discord.Interaction, gid: int):
        if interaction.guild is None or interaction.guild.id != gid:
            return await interaction.response.send_message("❌ Painel inválido.", ephemeral=True)
        cfg = await verificacao.find_one({"guild_id": gid}) or {}
        if not cfg.get("ativo"):
            return await interaction.response.send_message("🔴 A verificação está desativada no momento.", ephemeral=True)
        role = interaction.guild.get_role(int(cfg.get("cargo_id") or 0))
        if role is None:
            return await interaction.response.send_message("❌ O cargo de verificado não está configurado. Avise a staff.", ephemeral=True)
        if role in interaction.user.roles:
            return await interaction.response.send_message("✅ Você já está verificado!", ephemeral=True)

        chave = (gid, interaction.user.id)
        agora = time.time()
        if agora - _ULTIMO.get(chave, 0) < COOLDOWN_SEG:
            return await interaction.response.send_message("⏳ Calma! Espere alguns segundos para tentar de novo.", ephemeral=True)
        _ULTIMO[chave] = agora
        if len(_ULTIMO) > 2000 or len(_DESAFIOS) > 2000:
            for k in [k for k, t in _ULTIMO.items() if agora - t > 60]:
                _ULTIMO.pop(k, None)
            for k in [k for k, d in _DESAFIOS.items() if d.get("exp", 0) < agora]:
                _DESAFIOS.pop(k, None)

        modo = cfg.get("modo", "botao")
        if modo == "palavra":
            codigo = gerar_codigo()
            _DESAFIOS[chave] = {"codigo": codigo, "tentativas": 0, "exp": agora + EXPIRA_SEG}
            await interaction.response.defer(ephemeral=True)
            buf = await asyncio.to_thread(gerar_captcha, codigo)
            arquivo = discord.File(buf, filename="captcha.png")
            await interaction.followup.send(
                "🔐 Digite o código que aparece na imagem (não diferencia maiúsculas). "
                f"Você tem **{MAX_TENTATIVAS} tentativas** e **{EXPIRA_SEG // 60} min**.",
                file=arquivo, view=DesafioPalavraView(interaction.user.id, cfg), ephemeral=True)
        elif modo == "app":
            await interaction.response.send_message(
                f"🔗 Neste servidor a verificação é pelo app: [clique aqui]({VERIFY_URL}?guild={gid}) e autorize.", ephemeral=True)
        else:
            view = DesafioBotaoView(interaction.user.id, cfg)
            await interaction.response.send_message(view.pergunta, view=view, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Verificacao(bot))
