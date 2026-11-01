"""
Cog: Memes com Pillow
Grupo: /memes <subcomando> [@membro]
"""

import asyncio
import io
import math
import random

import aiohttp
import discord
from discord.ext import commands
from discord import app_commands
from PIL import (
    Image, ImageChops, ImageDraw, ImageEnhance,
    ImageFilter, ImageFont, ImageOps,
)

from utils.ban_decorator import not_banned

# ─────────────────────────────────────────────────────────────────────────────
# UTILITÁRIOS INTERNOS
# ─────────────────────────────────────────────────────────────────────────────

_FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
]

def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _FONT_PATHS:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


async def _avatar(member: discord.Member | discord.User, size: int = 256) -> Image.Image:
    """Baixa e retorna o avatar como Image RGBA."""
    url = member.display_avatar.replace(size=size).url
    async with aiohttp.ClientSession() as s:
        async with s.get(url) as r:
            data = await r.read()
    def _abrir():
        return Image.open(io.BytesIO(data)).convert("RGBA").resize((size, size), Image.LANCZOS)
    return await asyncio.to_thread(_abrir)


def _file(img: Image.Image, name: str = "meme.png") -> discord.File:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return discord.File(buf, filename=name)


def _circle_mask(size: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    return mask


def _circle_crop(img: Image.Image) -> Image.Image:
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, mask=_circle_mask(min(img.size)))
    return out


def _text_center(draw: ImageDraw.Draw, text: str, y: int, width: int,
                 font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
                 fill: tuple, stroke: tuple | None = None, stroke_width: int = 3) -> None:
    """Escreve texto centralizado com stroke opcional."""
    bbox = draw.textbbox((0, 0), text, font=font)
    x = (width - (bbox[2] - bbox[0])) // 2
    if stroke:
        draw.text((x, y), text, font=font, fill=stroke, stroke_width=stroke_width, stroke_fill=stroke)
    draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke or fill)


# ─────────────────────────────────────────────────────────────────────────────
# EFEITOS
# ─────────────────────────────────────────────────────────────────────────────

def _efeito_tomate(av: Image.Image) -> Image.Image:
    """Desenha um tomate voando na foto do membro."""
    canvas = av.copy()
    d = ImageDraw.Draw(canvas)
    # corpo do tomate (círculo vermelho)
    cx, cy, r = 180, 60, 55
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(210, 30, 30, 230))
    # brilho
    d.ellipse((cx - 18, cy - 22, cx, cy - 8), fill=(255, 120, 120, 160))
    # folhas verdes (triângulos)
    folhas = [
        [(cx - 10, cy - r), (cx - 35, cy - r - 28), (cx + 5, cy - r - 10)],
        [(cx + 10, cy - r), (cx + 38, cy - r - 24), (cx - 5, cy - r - 8)],
        [(cx, cy - r), (cx + 5, cy - r - 32), (cx - 12, cy - r - 6)],
    ]
    for f in folhas:
        d.polygon(f, fill=(30, 140, 30, 220))
    # cabo
    d.line([(cx, cy - r - 6), (cx + 3, cy - r - 22)], fill=(60, 100, 20, 200), width=4)
    # respingos
    for _ in range(18):
        sx = random.randint(0, 255)
        sy = random.randint(0, 255)
        sr = random.randint(2, 8)
        d.ellipse((sx, sy, sx + sr, sy + sr), fill=(200, 20, 20, random.randint(120, 200)))
    return canvas


def _efeito_pixelado(av: Image.Image, bloco: int = 16) -> Image.Image:
    """Pixeliza o avatar."""
    mini = av.resize((av.width // bloco, av.height // bloco), Image.NEAREST)
    return mini.resize(av.size, Image.NEAREST)


def _efeito_deepfry(av: Image.Image) -> Image.Image:
    """Deep fry: supersharp, supersaturado, com ruído e artefatos JPEG."""
    img = av.convert("RGB")
    img = ImageEnhance.Sharpness(img).enhance(15.0)
    img = ImageEnhance.Color(img).enhance(6.0)
    img = ImageEnhance.Contrast(img).enhance(3.5)
    img = ImageEnhance.Brightness(img).enhance(1.4)
    # Artefatos JPEG
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=3)
    buf.seek(0)
    img = Image.open(buf).convert("RGBA")
    # Ruído aleatório
    noise = Image.new("RGBA", img.size)
    nd = ImageDraw.Draw(noise)
    for _ in range(800):
        x, y = random.randrange(img.width), random.randrange(img.height)
        c = random.randint(180, 255)
        nd.point((x, y), fill=(c, c, 0, random.randint(80, 180)))
    return Image.alpha_composite(img.convert("RGBA"), noise)



def _efeito_rip(av: Image.Image) -> Image.Image:
    """Cria uma lápide com o avatar."""
    W, H = 320, 400
    canvas = Image.new("RGBA", (W, H), (34, 85, 34, 255))  # grama
    d = ImageDraw.Draw(canvas)
    # pedra
    d.rectangle((60, 30, 260, 310), fill=(150, 150, 158), outline=(80, 80, 88), width=3)
    d.ellipse((60, 10, 260, 80), fill=(150, 150, 158), outline=(80, 80, 88), width=3)
    # cruzes decorativas
    for x in (80, 240):
        d.line([(x, 40), (x, 80)], fill=(100, 100, 108), width=3)
        d.line([(x - 12, 60), (x + 12, 60)], fill=(100, 100, 108), width=3)
    # avatar circular na pedra
    av_small = av.resize((110, 110), Image.LANCZOS)
    av_circ  = _circle_crop(av_small)
    canvas.paste(av_circ, (105, 80), av_circ)
    # texto
    f_rip  = _font(38)
    f_nome = _font(18)
    _text_center(d, "R.I.P.", 200, W, f_rip, fill=(60, 60, 65))
    _text_center(d, "Descanse em Paz", 248, W, f_nome, fill=(80, 80, 85))
    _text_center(d, "2025 — ∞", 272, W, f_nome, fill=(80, 80, 85))
    # grama na base
    for i in range(0, W, 8):
        h_g = random.randint(12, 28)
        d.polygon([(i, H), (i + 4, H - h_g), (i + 8, H)], fill=(20, 110, 20))
    return canvas


def _efeito_cadeia(av: Image.Image) -> Image.Image:
    """Grades de cadeia sobre o avatar."""
    img = av.copy()
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    barra_w = 18
    gap = 48
    for x in range(0, img.width + gap, gap):
        d.rectangle((x, 0, x + barra_w, img.height), fill=(40, 40, 40, 210))
    # barra horizontal topo e base
    d.rectangle((0, 0, img.width, 14), fill=(30, 30, 30, 230))
    d.rectangle((0, img.height - 14, img.width, img.height), fill=(30, 30, 30, 230))
    img = Image.alpha_composite(img, overlay)
    d2 = ImageDraw.Draw(img)
    f = _font(22)
    _text_center(d2, "🔒 PRESO", 218, img.width, f, fill=(255, 255, 0, 220), stroke=(0, 0, 0), stroke_width=3)
    return img


def _efeito_espelho(av: Image.Image) -> Image.Image:
    """Espelha o avatar horizontalmente."""
    metade = av.crop((0, 0, av.width // 2, av.height))
    espelho = metade.transpose(Image.FLIP_LEFT_RIGHT)
    resultado = av.copy()
    resultado.paste(metade, (0, 0))
    resultado.paste(espelho, (av.width // 2, 0))
    return resultado


def _efeito_negativo(av: Image.Image) -> Image.Image:
    """Inverte as cores do avatar."""
    r, g, b, a = av.split()
    rgb = Image.merge("RGB", (r, g, b))
    inv = ImageOps.invert(rgb)
    ir, ig, ib = inv.split()
    return Image.merge("RGBA", (ir, ig, ib, a))


def _efeito_old(av: Image.Image) -> Image.Image:
    """Efeito vintage/sépia com vinheta."""
    gray = ImageOps.grayscale(av.convert("RGB"))
    sepia = Image.new("RGB", gray.size)
    for y in range(gray.height):
        for x in range(gray.width):
            v = gray.getpixel((x, y))
            sepia.putpixel((x, y), (
                min(255, int(v * 1.08)),
                min(255, int(v * 0.85)),
                min(255, int(v * 0.60)),
            ))
    sepia = sepia.filter(ImageFilter.GaussianBlur(0.8))
    # ruído de grão
    noise = Image.new("L", sepia.size)
    for y in range(sepia.height):
        for x in range(sepia.width):
            noise.putpixel((x, y), random.randint(0, 30))
    # vinheta
    vig = Image.new("L", sepia.size, 255)
    dv  = ImageDraw.Draw(vig)
    cx, cy = sepia.width // 2, sepia.height // 2
    for i in range(80):
        t = int(i * 3)
        dv.ellipse((i, i, sepia.width - i, sepia.height - i), outline=t)
    sepia_rgba = sepia.convert("RGBA")
    vig_rgba   = Image.new("RGBA", sepia.size, 0)
    vig_rgba.paste(sepia_rgba, mask=vig)
    # overlay amarelado
    tone = Image.new("RGBA", sepia.size, (180, 130, 60, 40))
    return Image.alpha_composite(sepia_rgba, tone)


def _efeito_poster(av: Image.Image, nome: str) -> Image.Image:
    """Cria um cartaz de PROCURADO."""
    W, H = 340, 480
    canvas = Image.new("RGBA", (W, H), (210, 175, 100, 255))
    d = ImageDraw.Draw(canvas)
    # bordas decorativas
    for i, cor in enumerate([(160, 120, 50), (130, 90, 30), (100, 65, 20)]):
        d.rectangle((i * 5, i * 5, W - i * 5, H - i * 5), outline=cor, width=3)
    # "PROCURADO"
    f_title = _font(42)
    _text_center(d, "PROCURADO", 18, W, f_title, fill=(140, 20, 20))
    # foto
    av_r = av.resize((200, 200), Image.LANCZOS).convert("RGBA")
    gray = ImageOps.grayscale(av_r.convert("RGB")).convert("RGBA")
    canvas.paste(gray, (70, 80), gray)
    d.rectangle((68, 78, 270, 282), outline=(80, 60, 20), width=3)
    # nome
    f_nome = _font(24)
    nome_exib = (nome[:18] + "…") if len(nome) > 18 else nome
    _text_center(d, nome_exib, 295, W, f_nome, fill=(80, 40, 10))
    # recompensa
    f_rec = _font(20)
    _text_center(d, "RECOMPENSA", 330, W, f_rec, fill=(130, 20, 20))
    f_dinheiro = _font(32)
    _text_center(d, "R$ 999.999,99", 355, W, f_dinheiro, fill=(20, 100, 20))
    # vivo ou morto
    f_small = _font(17)
    _text_center(d, "— VIVO OU MORTO —", 400, W, f_small, fill=(120, 40, 10))
    # estrelas
    for x in (40, W - 40):
        d.polygon([
            (x, 430), (x + 8, 450), (x + 28, 450),
            (x + 12, 463), (x + 18, 483), (x, 470),
            (x - 18, 483), (x - 12, 463), (x - 28, 450),
            (x - 8, 450),
        ], fill=(160, 120, 20))
    return canvas


def _efeito_hacker(av: Image.Image) -> Image.Image:
    """Matrix / hacker: verde com código caindo."""
    # Fundo preto
    canvas = Image.new("RGBA", (av.width, av.height + 60), (0, 0, 0, 255))
    # Avatar com tint verde
    av_rgb = av.convert("RGB")
    r, g, b = av_rgb.split()
    zeros   = Image.new("L", av.size, 0)
    green   = Image.merge("RGB", (zeros, g, zeros))
    tint    = Image.blend(av_rgb, green, 0.65).convert("RGBA")
    canvas.paste(tint, (0, 0), tint)
    d = ImageDraw.Draw(canvas)
    # Chuva de chars
    chars = "01アイウエオカキクケコ{}[]<>/\\|"
    f_code = _font(13)
    for _ in range(80):
        ch = random.choice(chars)
        x  = random.randint(0, av.width - 14)
        y  = random.randint(0, av.height + 40)
        alpha = random.randint(120, 255)
        d.text((x, y), ch, font=f_code,
               fill=(0, random.randint(180, 255), 0, alpha))
    # Borda verde
    d.rectangle((0, 0, av.width - 1, av.height + 59), outline=(0, 255, 60), width=2)
    # Texto inferior
    f_msg = _font(18)
    _text_center(d, "▶ ACESSO CONCEDIDO", av.height + 18, av.width, f_msg,
                 fill=(0, 255, 80), stroke=(0, 80, 0), stroke_width=2)
    return canvas


def _efeito_glitch(av: Image.Image) -> Image.Image:
    """Efeito glitch RGB shift + faixas aleatórias."""
    img  = av.convert("RGB")
    r, g, b = img.split()
    desl = 12
    r = ImageChops.offset(r, desl, 0)
    b = ImageChops.offset(b, -desl, 0)
    glitch = Image.merge("RGB", (r, g, b)).convert("RGBA")
    # Faixas de glitch
    d = ImageDraw.Draw(glitch)
    for _ in range(random.randint(6, 14)):
        y   = random.randint(0, glitch.height - 1)
        h   = random.randint(2, 10)
        slc = av.crop((0, y, av.width, min(y + h, av.height)))
        off = random.randint(-30, 30)
        glitch.paste(slc, (off, y), slc)
    return glitch


def _efeito_blur(av: Image.Image) -> Image.Image:
    """Blur pesado estilo espião."""
    img = av.copy()
    for _ in range(6):
        img = img.filter(ImageFilter.GaussianBlur(4))
    d = ImageDraw.Draw(img)
    f = _font(26)
    _text_center(d, "🕵️ IDENTIDADE", 100, img.width, f,
                 fill=(255, 255, 255, 220), stroke=(0, 0, 0), stroke_width=4)
    _text_center(d, "PROTEGIDA", 132, img.width, f,
                 fill=(255, 255, 255, 220), stroke=(0, 0, 0), stroke_width=4)
    return img


def _efeito_arcoiris(av: Image.Image) -> Image.Image:
    """Overlay de arco-íris horizontal sobre o avatar."""
    rainbow = Image.new("RGBA", av.size)
    d = ImageDraw.Draw(rainbow)
    cores = [
        (255, 0,   0,   70),
        (255, 127, 0,   70),
        (255, 255, 0,   70),
        (0,   200, 0,   70),
        (0,   0,   255, 70),
        (75,  0,   130, 70),
        (148, 0,   211, 70),
    ]
    fh = av.height / len(cores)
    for i, cor in enumerate(cores):
        d.rectangle((0, int(i * fh), av.width, int((i + 1) * fh)), fill=cor)
    return Image.alpha_composite(av.copy(), rainbow)


def _efeito_cinza(av: Image.Image) -> Image.Image:
    """Escala de cinza."""
    gray = ImageOps.grayscale(av.convert("RGB"))
    return gray.convert("RGBA")


def _efeito_policia(av: Image.Image, nome: str) -> Image.Image:
    """Foto policial estilo mugshot."""
    W, H = 340, 420
    canvas = Image.new("RGBA", (W, H), (220, 220, 225, 255))
    d = ImageDraw.Draw(canvas)
    # Fundo cinza azulado
    d.rectangle((0, 0, W, H), fill=(210, 215, 225))
    # Régua lateral
    for i in range(0, H, 20):
        cor = (160, 165, 175) if (i // 20) % 2 == 0 else (180, 185, 195)
        d.rectangle((0, i, 30, i + 20), fill=cor)
        d.text((5, i + 2), str(i // 20 + 1), font=_font(11), fill=(80, 80, 90))
    # Avatar
    av_r = av.resize((220, 220), Image.LANCZOS)
    canvas.paste(av_r, (60, 50), av_r)
    d.rectangle((58, 48, 280, 270), outline=(80, 80, 90), width=2)
    # Plaquinha
    placa_y = 285
    d.rectangle((20, placa_y, W - 20, placa_y + 60), fill=(30, 30, 35), outline=(60, 60, 65), width=2)
    f_placa = _font(14)
    nome_exib = (nome[:22] + "…") if len(nome) > 22 else nome
    _text_center(d, nome_exib.upper(), placa_y + 6, W, f_placa, fill=(255, 255, 255))
    _text_center(d, "DELEGACIA CRYSTAL  •  #001337", placa_y + 28, W, f_placa, fill=(180, 180, 200))
    _text_center(d, "SEM DIREITO A FIANÇA", placa_y + 46, W, _font(12), fill=(200, 80, 80))
    # Título
    _text_center(d, "⚖  SUSPEITO  ⚖", 10, W, _font(22), fill=(20, 20, 100))
    return canvas


def _efeito_queimado(av: Image.Image) -> Image.Image:
    """Fogo na parte inferior do avatar."""
    img = av.copy()
    H, W = img.height, img.width
    fire = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(fire)
    # Chamas em formas de triângulos/elipses
    for _ in range(60):
        fx  = random.randint(0, W)
        fh  = random.randint(30, 100)
        fw  = random.randint(14, 45)
        fy  = random.randint(H - fh - 20, H)
        # Gradiente simples: base laranja, ponta amarela
        alpha = random.randint(140, 220)
        d.ellipse((fx - fw, fy, fx + fw, H + 10), fill=(255, random.randint(60, 130), 0, alpha))
    # Camada amarelada no topo das chamas
    for _ in range(30):
        fx = random.randint(0, W)
        fh = random.randint(10, 50)
        fw = random.randint(6, 20)
        fy = random.randint(H - fh - 60, H - fh)
        d.ellipse((fx - fw, fy, fx + fw, fy + fh), fill=(255, 230, 0, random.randint(100, 180)))
    img = Image.alpha_composite(img, fire)
    # Fumaça no topo
    smoke = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(smoke)
    for _ in range(20):
        sx = random.randint(0, W)
        sr = random.randint(15, 40)
        ds.ellipse((sx - sr, 0, sx + sr, sr * 2), fill=(60, 60, 60, random.randint(40, 100)))
    return Image.alpha_composite(img, smoke)


def _efeito_moldura(av: Image.Image) -> Image.Image:
    """Moldura dourada ornamentada."""
    borda = 28
    W, H  = av.width + borda * 2, av.height + borda * 2
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # Fundo da moldura
    d = ImageDraw.Draw(canvas)
    cores_ouro = [(218, 165, 32), (255, 215, 0), (184, 134, 11), (255, 223, 100)]
    for i, cor in enumerate(cores_ouro):
        d.rectangle((i * 5, i * 5, W - i * 5 - 1, H - i * 5 - 1), outline=cor, width=4)
    # Cantos ornamentados
    r = 22
    for cx, cy in [(r, r), (W - r, r), (r, H - r), (W - r, H - r)]:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(218, 165, 32), outline=(255, 215, 0), width=3)
        d.ellipse((cx - r//2, cy - r//2, cx + r//2, cy + r//2), fill=(255, 240, 100))
    # Colar avatar
    canvas.paste(av, (borda, borda), av)
    return canvas


def _efeito_bobao(av: Image.Image) -> Image.Image:
    """Chapéu de idiota + texto ridículo."""
    img = av.copy()
    d = ImageDraw.Draw(img)
    W = img.width
    # Chapéu de dunce
    pts = [(W // 2, 4), (W // 2 - 55, 115), (W // 2 + 55, 115)]
    d.polygon(pts, fill=(255, 215, 0, 220), outline=(180, 140, 0), width=3)
    # Faixas no chapéu
    for i, cor in [(0.3, (255, 80, 80)), (0.6, (80, 80, 255))]:
        y = int(4 + i * 111)
        pts_faixa = [
            (W // 2 - int(55 * i), y),
            (W // 2 + int(55 * i), y),
            (W // 2 + int(55 * (i + 0.3)), y + 20),
            (W // 2 - int(55 * (i + 0.3)), y + 20),
        ]
        d.polygon(pts_faixa, fill=cor + (180,))
    # Estrela no topo
    d.polygon([
        (W // 2, 0), (W // 2 + 7, 14), (W // 2 + 22, 14),
        (W // 2 + 10, 22), (W // 2 + 15, 36),
        (W // 2, 28), (W // 2 - 15, 36),
        (W // 2 - 10, 22), (W // 2 - 22, 14), (W // 2 - 7, 14),
    ], fill=(255, 50, 50, 220))
    # Texto
    frases = ["BOIOLA", "IDIOTA", "ZOQUETE", "PALHAÇO", "PANACA", "BABÃO"]
    f = _font(28)
    _text_center(d, random.choice(frases), 215, W, f,
                 fill=(255, 30, 30, 230), stroke=(0, 0, 0), stroke_width=4)
    return img


def _efeito_nuclear(av: Image.Image) -> Image.Image:
    """Aviso de radiação nuclear sobre o avatar."""
    img = av.copy()
    # Tint verde radioativo
    overlay = Image.new("RGBA", img.size, (0, 200, 0, 60))
    img = Image.alpha_composite(img, overlay)
    d = ImageDraw.Draw(img)
    W, H = img.size
    # Símbolo de radiação desenhado manualmente com arcos
    cx, cy, r = W // 2, H // 2 - 10, 48
    # Círculo central
    d.ellipse((cx - 10, cy - 10, cx + 10, cy + 10), fill=(255, 220, 0, 220))
    # 3 setores
    for ang in range(0, 360, 120):
        d.pieslice(
            (cx - r, cy - r, cx + r, cy + r),
            start=ang + 30, end=ang + 90,
            fill=(255, 220, 0, 200),
        )
    # Anel externo
    d.ellipse((cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8),
              outline=(255, 220, 0, 200), width=5)
    # Textos
    f_warn = _font(26)
    _text_center(d, "⚠ RADIAÇÃO", H - 60, W, f_warn,
                 fill=(255, 230, 0, 230), stroke=(0, 80, 0), stroke_width=4)
    _text_center(d, "ZONA CONTAMINADA", H - 30, W, _font(16),
                 fill=(200, 255, 0, 220), stroke=(0, 60, 0), stroke_width=3)
    return img


def _efeito_perturbado(av: Image.Image) -> Image.Image:
    """Distorção tipo olhos no fundo (creepy)."""
    img = av.copy()
    # Olhos vermelhos flutuantes
    d = ImageDraw.Draw(img)
    for _ in range(random.randint(4, 8)):
        ex = random.randint(20, img.width - 40)
        ey = random.randint(20, img.height - 40)
        rw, rh = random.randint(12, 28), random.randint(8, 18)
        d.ellipse((ex, ey, ex + rw * 2, ey + rh * 2), fill=(255, 0, 0, 180))
        d.ellipse((ex + rw // 2, ey + rh // 2, ex + 3 * rw // 2, ey + 3 * rh // 2),
                  fill=(0, 0, 0, 200))
    # Texto
    f = _font(22)
    _text_center(d, "ele te vê", img.height - 40, img.width, f,
                 fill=(200, 0, 0, 220), stroke=(0, 0, 0), stroke_width=3)
    return img


def _efeito_patrao(av: Image.Image, nome: str) -> Image.Image:
    """Placa de 'O CHEFE' com gravata."""
    img = av.copy()
    d = ImageDraw.Draw(img)
    W, H = img.size
    # Gravata (triângulos)
    gravata_cor = (180, 20, 20, 220)
    d.polygon([(W//2 - 18, H - 90), (W//2 + 18, H - 90),
               (W//2 + 10, H - 50), (W//2, H - 10), (W//2 - 10, H - 50)],
              fill=gravata_cor)
    d.polygon([(W//2 - 18, H - 90), (W//2 + 18, H - 90), (W//2, H - 70)],
              fill=(120, 10, 10, 220))
    # Plaquinha de nome
    bx1, by1, bx2, by2 = 10, H - 50, W - 10, H - 5
    d.rectangle((bx1, by1, bx2, by2), fill=(20, 20, 60, 200), outline=(100, 100, 200), width=2)
    nome_exib = (nome[:18] + "…") if len(nome) > 18 else nome
    _text_center(d, f"👔 {nome_exib}", by1 + 8, W, _font(18),
                 fill=(255, 215, 0), stroke=(0, 0, 0), stroke_width=2)
    # Coroa no topo
    crown_pts = [
        (W//2 - 50, 30), (W//2 - 50, 5),
        (W//2 - 25, 22), (W//2, 2),
        (W//2 + 25, 22), (W//2 + 50, 5),
        (W//2 + 50, 30),
    ]
    d.polygon(crown_pts, fill=(255, 215, 0, 220), outline=(200, 160, 0), width=2)
    # Joias na coroa
    for jx in (W//2 - 50, W//2 - 25, W//2, W//2 + 25, W//2 + 50):
        d.ellipse((jx - 5, 22, jx + 5, 32), fill=(200, 0, 50, 220))
    return img


# ─────────────────────────────────────────────────────────────────────────────
# COG
# ─────────────────────────────────────────────────────────────────────────────

class Memes(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── Grupo ────────────────────────────────────────────────────────────────

    @commands.hybrid_group(
        name="memes",
        description="「 Memes 」Cria memes com o avatar dos membros.",
        invoke_without_command=True,
        with_app_command=True,
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def memes(self, ctx: commands.Context):
        comandos = (
            "`/memes tomate`      — Joga um tomate\n"
            "`/memes pixelado`    — Pixeliza o avatar\n"
            "`/memes deepfry`     — Deep fry level 9000\n"
            "`/memes rip`         — Descanse em paz\n"
            "`/memes cadeia`      — Foi preso 🔒\n"
            "`/memes espelho`     — Reflexo espelhado\n"
            "`/memes negativo`    — Negativo de foto\n"
            "`/memes old`         — Efeito vintage sépia\n"
            "`/memes poster`      — Cartaz de PROCURADO\n"
            "`/memes hacker`      — Matrix hacker 💻\n"
            "`/memes glitch`      — Glitch no sistema\n"
            "`/memes blur`        — Identidade protegida\n"
            "`/memes arcoiris`    — Arco-íris 🌈\n"
            "`/memes cinza`       — Escala de cinza\n"
            "`/memes policia`     — Mugshot policial\n"
            "`/memes queimado`    — Tá pegando fogo 🔥\n"
            "`/memes moldura`     — Moldura dourada 🖼️\n"
            "`/memes bobao`       — Chapéu de idiota\n"
            "`/memes nuclear`     — Zona radioativa ☢️\n"
            "`/memes perturbado`  — Modo creepy 👁️\n"
            "`/memes patrao`      — É o chefe 👔\n"
        )
        embed = discord.Embed(
            title="🎭 Memes disponíveis",
            description=comandos,
            color=0xFF6B35,
        )
        embed.set_footer(text="Use: /memes <nome> [@membro]")
        await ctx.reply(embed=embed, ephemeral=True)

    # ── Decorator de resposta rápida ─────────────────────────────────────────

    async def _responder(self, ctx: commands.Context,
                         membro: discord.Member,
                         nome_cmd: str,
                         img: Image.Image) -> None:
        f = await asyncio.to_thread(_file, img, f"{nome_cmd}.png")
        embed = discord.Embed(color=0xFF6B35)
        embed.set_image(url=f"attachment://{nome_cmd}.png")
        embed.set_footer(text=f"Solicitado por {ctx.author.display_name} • /memes {nome_cmd}")
        await ctx.reply(embed=embed, file=f)

    # ─────────────────────────────────────────────────────────────────────────
    # COMANDOS
    # ─────────────────────────────────────────────────────────────────────────

    @memes.command(name="tomate", description="「 Memes 」Joga um tomate na foto de perfil do membro.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_tomate(self, ctx: commands.Context, membro: discord.User| None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_tomate, av)
        await self._responder(ctx, alvo, "tomate", img)

    @memes.command(name="pixelado", description="「 Memes 」Pixeliza o avatar do membro.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_pixelado(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_pixelado, av)
        await self._responder(ctx, alvo, "pixelado", img)

    @memes.command(name="deepfry", description="「 Memes 」Deep fry nível 9000 no avatar.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_deepfry(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_deepfry, av)
        await self._responder(ctx, alvo, "deepfry", img)

    @memes.command(name="rip", description="「 Memes 」Cria uma lápide com o avatar do membro.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_rip(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_rip, av)
        await self._responder(ctx, alvo, "rip", img)

    @memes.command(name="cadeia", description="「 Memes 」Coloca o membro atrás das grades.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_cadeia(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_cadeia, av)
        await self._responder(ctx, alvo, "cadeia", img)

    @memes.command(name="espelho", description="「 Memes 」Espelha o avatar horizontalmente.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_espelho(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_espelho, av)
        await self._responder(ctx, alvo, "espelho", img)

    @memes.command(name="negativo", description="「 Memes 」Inverte as cores do avatar.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_negativo(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_negativo, av)
        await self._responder(ctx, alvo, "negativo", img)

    @memes.command(name="old", description="「 Memes 」Efeito vintage sépia no avatar.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_old(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_old, av)
        await self._responder(ctx, alvo, "old", img)

    @memes.command(name="poster", description="「 Memes 」Cria um cartaz de PROCURADO com o membro.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_poster(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_poster, av, alvo.display_name)
        await self._responder(ctx, alvo, "poster", img)

    @memes.command(name="hacker", description="「 Memes 」Matrix hacker mode ativado 💻")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_hacker(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_hacker, av)
        await self._responder(ctx, alvo, "hacker", img)

    @memes.command(name="glitch", description="「 Memes 」Aplica efeito glitch no avatar.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_glitch(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_glitch, av)
        await self._responder(ctx, alvo, "glitch", img)

    @memes.command(name="blur", description="「 Memes 」Esconde a identidade do membro com blur.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_blur(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_blur, av)
        await self._responder(ctx, alvo, "blur", img)

    @memes.command(name="arcoiris", description="「 Memes 」Overlay de arco-íris no avatar 🌈")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_arcoiris(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_arcoiris, av)
        await self._responder(ctx, alvo, "arcoiris", img)

    @memes.command(name="cinza", description="「 Memes 」Deixa o avatar em escala de cinza.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_cinza(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_cinza, av)
        await self._responder(ctx, alvo, "cinza", img)

    @memes.command(name="policia", description="「 Memes 」Foto policial do membro (mugshot).")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_policia(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_policia, av, alvo.display_name)
        await self._responder(ctx, alvo, "policia", img)

    @memes.command(name="queimado", description="「 Memes 」O membro está pegando fogo 🔥")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_queimado(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_queimado, av)
        await self._responder(ctx, alvo, "queimado", img)

    @memes.command(name="moldura", description="「 Memes 」Coloca uma moldura dourada no avatar.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_moldura(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_moldura, av)
        await self._responder(ctx, alvo, "moldura", img)

    @memes.command(name="bobao", description="「 Memes 」Coloca um chapéu de idiota no membro.")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_bobao(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_bobao, av)
        await self._responder(ctx, alvo, "bobao", img)

    @memes.command(name="nuclear", description="「 Memes 」O membro é radioativo ☢️")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_nuclear(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_nuclear, av)
        await self._responder(ctx, alvo, "nuclear", img)

    @memes.command(name="perturbado", description="「 Memes 」Modo creepy ativado 👁️")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_perturbado(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_perturbado, av)
        await self._responder(ctx, alvo, "perturbado", img)

    @memes.command(name="patrao", description="「 Memes 」O membro é O CHEFE aqui 👔")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro alvo (padrão: você mesmo)")
    async def memes_patrao(self, ctx: commands.Context, membro: discord.User | None = None):
        await ctx.defer()
        alvo = membro or ctx.author
        av   = await _avatar(alvo)
        img  = await asyncio.to_thread(_efeito_patrao, av, alvo.display_name)
        await self._responder(ctx, alvo, "patrao", img)


# ─────────────────────────────────────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────────────────────────────────────

async def setup(bot: commands.Bot):
    await bot.add_cog(Memes(bot))
