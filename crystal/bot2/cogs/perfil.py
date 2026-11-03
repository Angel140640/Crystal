# ==========================================================================
# ATENÇÃO: este cog espera as seguintes collections em utils/db.py
#   perfil, economy, titulos_loja  -> já existiam
#   reputacao                       -> PRECISA SER CRIADA (ex: reputacao = db["reputacao"])
#
# Estrutura esperada em "reputacao": um documento por reputação DADA
#   {"guild_id": int, "giver_id": int, "receiver_id": int, "timestamp": datetime}
#   (a reputação continua por servidor; o total mostrado no card do perfil
#   agora é GLOBAL, somando todos os servidores/clusters, já que o perfil
#   em si passou a ser único por usuário)
#
# IMPORTANTE - MIGRAÇÃO DE DADOS:
#   Antes desta mudança, a collection "perfil" usava a chave composta
#   {guild_id, user_id}. Um mesmo usuário pode ter VÁRIOS documentos
#   antigos (um por servidor em que usou /perfil). Agora as queries usam
#   só {user_id}, então find_one() vai pegar um desses documentos
#   "aleatoriamente" (o primeiro que o Mongo encontrar) e updates com
#   upsert podem acabar deixando duplicatas antigas órfãs no banco.
#   Rode uma migração pra mesclar/limpar os documentos antigos antes de
#   colocar isso em produção (posso te ajudar a escrever esse script).
#
# Banners: coloque os arquivos em images/banners/ (mesmos nomes do repositório):
#   CrystalEyes.png, Nahl'dWin.jpg, céu.jpg, dino.jpg, espaçoBlackHole.jpg, fundoJapão.jpg
# ==========================================================================

from utils.db import perfil, economy, titulos_loja, reputacao
from utils.http import sessao_http
import discord
from discord.ext import commands
from discord import app_commands
from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageOps
import asyncio
import aiohttp
import io
import random
from datetime import datetime, timezone, timedelta
from typing import Literal, Optional
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView

# =========================
# TÍTULOS (loja rotativa)
# =========================
TITULOS_FIXOS = [
    {"nome": "Dono do pedaco", "preco": 3000, "chance": 3},
    {"nome": "Mestre do desastre", "preco": 3000, "chance": 3},
    {"nome": "Eu sou a Lei", "preco": 3000, "chance": 3},
    {"nome": "ABU", "preco": 3000, "chance": 3},
    {"nome": "RAWR", "preco": 3000, "chance": 3},
    {"nome": "So na boa UwU", "preco": 3000, "chance": 3},
    {"nome": "Sangue de Jesus tem PODEEEEEER", "preco": 3000, "chance": 3},
    {"nome": "Absolute Cinema", "preco": 3000, "chance": 3},
    {"nome": "Bug no Sistema", "preco": 3000, "chance": 3},
    {"nome": "Programador", "preco": 3000, "chance": 3},
    {"nome": "Seloko num compensa", "preco": 3000, "chance": 3},
    {"nome": "Um soco so", "preco": 3000, "chance": 3},
    {"nome": "Complo puque quis", "preco": 3000, "chance": 3},
    {"nome": "La ele", "preco": 3000, "chance": 3},
    {"nome": "Inimigo da Lógica", "preco": 3000, "chance": 3},
    {"nome": "Vai na fe", "preco": 3000, "chance": 3},
    {"nome": "NOOOOSSSAAAA", "preco": 3000, "chance": 3},
    {"nome": "Ze da manga", "preco": 3000, "chance": 3},
    {"nome": "Dinossauro, RAAAAAAAAAAAAWR", "preco": 3000, "chance": 3},
    {"nome": "Chapeu de palha", "preco": 3000, "chance": 3},
    {"nome": "Dark", "preco": 5000, "chance": 5.71},
    {"nome": "Angel", "preco": 5000, "chance": 5.71},
    {"nome": "Player", "preco": 5000, "chance": 5.71},
    {"nome": "Nyc", "preco": 5000, "chance": 5.71},
    {"nome": "nubio", "preco": 5000, "chance": 5.71},
    {"nome": "Desconhecido", "preco": 5000, "chance": 5.71},
    {"nome": "arc4NG3Lane", "preco": 5000, "chance": 5.71},
    {"nome": "Premium", "preco": 1, "chance": 0},
    {"nome": "Desenvolvedor da Crystal", "preco": 1, "chance": 0},
    {"nome": "Papai", "preco": 1, "chance": 0},
]
# (removidos os placeholders "title-1"..."title-29": agora só existem os títulos
#  definidos explicitamente acima, então a lógica de compra/equipar nunca vai
#  mais aceitar um nome que não esteja de fato nessa lista)


async def gerar_loja_rotativa():
    candidatos = []
    pesos = []

    for titulo in TITULOS_FIXOS:
        if titulo["chance"] > 0:
            candidatos.append(titulo)
            pesos.append(titulo["chance"])

    if not candidatos:
        return []

    escolhidos = random.choices(candidatos, weights=pesos, k=5)
    resultado = []
    nomes_vistos = set()

    for t in escolhidos:
        if t["nome"] not in nomes_vistos:
            nomes_vistos.add(t["nome"])
            estoque_data = await titulos_loja.find_one({"nome": t["nome"]})

            if not estoque_data:
                await titulos_loja.insert_one({"nome": t["nome"], "estoque": 5})
                estoque = 5
            else:
                estoque = estoque_data["estoque"]

            if estoque > 0:
                resultado.append({"nome": t["nome"], "preco": t["preco"], "estoque": estoque})

    return resultado


class LojaView(CrystalView):
    def __init__(self, ctx, titulos):
        super().__init__(timeout=60)
        self.ctx = ctx
        self.titulos = titulos
        self.pagina = 0
        self.por_pagina = 5

    async def gerar_embed(self):
        inicio = self.pagina * self.por_pagina
        fim = inicio + self.por_pagina
        pagina_titulos = self.titulos[inicio:fim]

        user_data = await economy.find_one({"user_id": self.ctx.author.id})
        wallet = user_data.get("wallet", 0) if user_data else 0

        embed = discord.Embed(
            title="🛒 Loja Rotativa de Títulos",
            description=f"💎 Sua carteira: **{wallet:,} Rubis**",
            color=discord.Color.purple()
        )

        for titulo in pagina_titulos:
            embed.add_field(
                name=f"🏷️ {titulo['nome']}",
                value=f"💰 Preço: **{titulo['preco']:,}** Rubis\n📦 Estoque: **{titulo['estoque']}**",
                inline=False
            )

        total_pages = max(1, (len(self.titulos) + self.por_pagina - 1) // self.por_pagina)
        embed.set_footer(text=f"Página {self.pagina + 1}/{total_pages} • Use /titulo comprar <nome> para comprar")
        return embed

    @discord.ui.button(label="⬅️ Anterior", style=discord.ButtonStyle.grey)
    async def anterior(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)
        if self.pagina > 0:
            self.pagina -= 1
            embed = await self.gerar_embed()
            await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Próxima ➡️", style=discord.ButtonStyle.grey)
    async def proximo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)
        if (self.pagina + 1) * self.por_pagina < len(self.titulos):
            self.pagina += 1
            embed = await self.gerar_embed()
            await interaction.response.edit_message(embed=embed, view=self)


# =========================
# BANNERS (loja fixa)
# =========================
BANNER_DIR = "images/banners"
BANNER_PRECO = 20000

# "descricao" é o texto que aparece no embed da loja navegável. Ajuste
# o texto de cada um à vontade.
BANNERS_LOJA = [
    {"nome": "Olhos da Cristal", "arquivo": "CrystalEyes.png", "preco": BANNER_PRECO,
     "descricao": "Um par de olhos brilhando."},
    {"nome": "Nah, I'd Win", "arquivo": "NahI'dWin.jpg", "preco": BANNER_PRECO,
     "descricao": "Nah, i'd Win."},
    {"nome": "Céu", "arquivo": "céu.jpg", "preco": BANNER_PRECO,
     "descricao": "Um céu tranquilo pra deixar seu perfil mais leve."},
    {"nome": "Dino", "arquivo": "dino.jpg", "preco": BANNER_PRECO,
     "descricao": "Jogo do dinossauro, apenas"},
    {"nome": "Buraco Negro", "arquivo": "espaçoBlackHole.jpg", "preco": BANNER_PRECO,
     "descricao": "Uma linda imagem de um buraco negro."},
    {"nome": "Japão", "arquivo": "fundoJapão.jpg", "preco": BANNER_PRECO,
     "descricao": "Linda paisagem ao sol no Japão."},
    {"nome": "Windowns XP", "arquivo": "windowns_xp.jpg", "preco": BANNER_PRECO,
     "descricao": "Fundo do Windowns XP, nostágilco."},
    {"nome": "Cerejeira", "arquivo": "cerejeira.jpg", "preco": BANNER_PRECO,
     "descricao": "Uma linda paisagem de uma cerejeira."},
    {"nome": "Mahoraga", "arquivo": "mahoraga.jpg", "preco": BANNER_PRECO,
     "descricao": "Ele está se adaptando..."}

]


def buscar_banner_por_arquivo(arquivo: str):
    return next((b for b in BANNERS_LOJA if b["arquivo"] == arquivo), None)


def buscar_banner_por_nome(nome: str):
    return next((b for b in BANNERS_LOJA if b["nome"].lower() == nome.lower()), None)


def _carregar_fonte(tamanho: int, negrito: bool = False):
    return ImageFont.load_default_imagefont()


FONTE_ESCALA = 2


def _medir_texto(texto: str, fonte) -> float:
    return fonte.getlength(texto) * FONTE_ESCALA


def _desenhar_texto(canvas, pos, texto, fonte, fill):
    """Desenha a fonte bitmap antiga ampliada sem perder o visual pixelado."""
    bbox = fonte.getbbox(texto)

    largura = max(1, bbox[2] - bbox[0])
    altura = max(1, bbox[3] - bbox[1])

    temp = Image.new(
        "RGBA",
        (largura + 4, altura + 4),
        (0, 0, 0, 0)
    )

    temp_draw = ImageDraw.Draw(temp)

    temp_draw.text(
        (2 - bbox[0], 2 - bbox[1]),
        texto,
        font=fonte,
        fill=fill
    )

    temp = temp.resize(
        (temp.width * FONTE_ESCALA, temp.height * FONTE_ESCALA),
        Image.Resampling.NEAREST
    )

    canvas.alpha_composite(temp, pos)


async def _baixar_bytes(url: str) -> bytes:
    async with sessao_http() as session:
        async with session.get(url) as resp:
            return await resp.read()


def _avatar_circular_bytes(avatar_bytes: bytes, diametro: int, cor_borda: tuple, espessura_borda: int = 6) -> Image.Image:
    """Corta o avatar em círculo (sem distorcer) e adiciona uma borda colorida. (síncrono — rode em thread)"""
    avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
    avatar = ImageOps.fit(avatar, (diametro, diametro), Image.LANCZOS)

    mascara = Image.new("L", (diametro, diametro), 0)
    ImageDraw.Draw(mascara).ellipse((0, 0, diametro, diametro), fill=255)

    avatar_redondo = Image.new("RGBA", (diametro, diametro), (0, 0, 0, 0))
    avatar_redondo.paste(avatar, (0, 0), mascara)

    tam_final = diametro + espessura_borda * 2
    resultado = Image.new("RGBA", (tam_final, tam_final), (0, 0, 0, 0))
    ImageDraw.Draw(resultado).ellipse((0, 0, tam_final, tam_final), fill=cor_borda + (255,))
    resultado.paste(avatar_redondo, (espessura_borda, espessura_borda), avatar_redondo)
    return resultado


async def _baixar_avatar_circular(url: str, diametro: int, cor_borda: tuple, espessura_borda: int = 6) -> Image.Image:
    dados = await _baixar_bytes(url)
    return await asyncio.to_thread(_avatar_circular_bytes, dados, diametro, cor_borda, espessura_borda)


def _texto_seguro(texto: str) -> str:
    """A fonte bitmap antiga (load_default_imagefont) só suporta latin-1
    (256 caracteres). Emojis, ★, ✦ e outros símbolos fora desse conjunto
    são removidos aqui para não quebrar a geração do card. Acentos normais
    (á, é, ã, ç, í...) fazem parte do latin-1 e continuam intactos."""
    return texto.encode("latin-1", errors="ignore").decode("latin-1")

def _quebrar_texto(texto: str, fonte: ImageFont.ImageFont, largura_max: int, draw: ImageDraw.ImageDraw, max_linhas: int = 2) -> list:
    """Quebra o texto em linhas que cabem em largura_max pixels, sem esticar/cortar palavras ao meio."""
    palavras = texto.split()
    linhas, linha_atual = [], ""

    for palavra in palavras:
        teste = f"{linha_atual} {palavra}".strip()
        if _medir_texto(teste, fonte) <= largura_max:
            linha_atual = teste
        else:
            if linha_atual:
                linhas.append(linha_atual)
            linha_atual = palavra
        if len(linhas) == max_linhas:
            break

    if linha_atual and len(linhas) < max_linhas:
        linhas.append(linha_atual)

    if len(linhas) == max_linhas and _medir_texto(" ".join(palavras), fonte) > largura_max:
        ultima = linhas[-1]
        while _medir_texto(ultima + "...", fonte) > largura_max and len(ultima) > 1:
            ultima = ultima[:-1]
        linhas[-1] = ultima.rstrip() + "..."

    return linhas or [""]


async def gerar_card_perfil(membro, rgb: tuple, banner_arquivo: Optional[str], bio: str, titulo_equipado: str, total_reps: int) -> io.BytesIO:
    """Baixa o avatar (async) e desenha o card numa thread, para não travar o bot."""
    try:
        avatar_bytes = await _baixar_bytes(membro.display_avatar.url)
    except Exception:
        avatar_bytes = None
    nome = membro.display_name
    return await asyncio.to_thread(_renderizar_card_perfil, nome, avatar_bytes, rgb, banner_arquivo, bio, titulo_equipado, total_reps)


def _renderizar_card_perfil(nome_membro: str, avatar_bytes, rgb: tuple, banner_arquivo: Optional[str], bio: str, titulo_equipado: str, total_reps: int) -> io.BytesIO:
    """Monta o card de perfil inteiro (fundo, avatar, nome, título, bio, reputação) em UMA imagem 800x600,
    sem distorcer nenhuma camada. Nada disso vai em campos de embed — é tudo desenhado aqui."""
    CANVAS_W, CANVAS_H = 800, 600
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (20, 20, 24, 255))

    if banner_arquivo:
        # Um banner foi equipado: ele É o fundo. O cristal padrão vira só uma
        # marca-d'água pequena no canto, pra não "brigar" com o banner novo.
        try:
            banner = Image.open(f"{BANNER_DIR}/{banner_arquivo}").convert("RGBA")
            escala = max(CANVAS_W / banner.width, CANVAS_H / banner.height)
            novo_tam = (round(banner.width * escala), round(banner.height * escala))
            banner = banner.resize(novo_tam, Image.LANCZOS)
            esquerda = (banner.width - CANVAS_W) // 2
            topo = (banner.height - CANVAS_H) // 2
            banner = banner.crop((esquerda, topo, esquerda + CANVAS_W, topo + CANVAS_H))
            canvas.paste(banner, (0, 0))
        except (FileNotFoundError, OSError):
            banner_arquivo = None  # some com o fundo, cai pro caso "sem banner" abaixo

    if banner_arquivo:
        try:
            cristal = Image.open("images/crystal.png").convert("RGBA")
            overlay = Image.new("RGBA", cristal.size, rgb + (255,))
            cristal_colorido = ImageChops.multiply(cristal, overlay)
            cristal_colorido = ImageOps.contain(cristal_colorido, (130, 130))
            alpha = cristal_colorido.getchannel("A").point(lambda a: int(a * 0.55))
            cristal_colorido.putalpha(alpha)
            canvas.paste(cristal_colorido, (CANVAS_W - cristal_colorido.width - 24, 24), cristal_colorido)
        except (FileNotFoundError, OSError):
            pass
    else:
        # Sem banner equipado: usa o cristal colorido como peça central (visual padrão).
        try:
            cristal = Image.open("images/crystal.png").convert("RGBA")
            overlay = Image.new("RGBA", cristal.size, rgb + (255,))
            cristal_colorido = ImageChops.multiply(cristal, overlay)
            cristal_colorido = ImageOps.contain(cristal_colorido, (int(CANVAS_W * 0.55), int(CANVAS_H * 0.62)))
            pos_x = (CANVAS_W - cristal_colorido.width) // 2
            pos_y = 20
            canvas.paste(cristal_colorido, (pos_x, pos_y), cristal_colorido)
        except (FileNotFoundError, OSError):
            pass

    # ------- painel inferior semi-transparente com as infos do perfil -------
    PAINEL_ALTURA = 230
    painel = Image.new("RGBA", (CANVAS_W, PAINEL_ALTURA), (0, 0, 0, 165))
    canvas.alpha_composite(painel, (0, CANVAS_H - PAINEL_ALTURA))

    draw = ImageDraw.Draw(canvas)

    # badge de reputação no canto superior direito
    fonte_badge = _carregar_fonte(1, negrito=True)
    texto_badge = _texto_seguro(f"{total_reps} REPS")
    largura_badge = _medir_texto(texto_badge, fonte_badge) + 34
    draw.rounded_rectangle(
        (CANVAS_W - largura_badge - 20, 18, CANVAS_W - 20, 64),
        radius=20, fill=(0, 0, 0, 165)
    )
    _desenhar_texto(
        canvas,
        (int(CANVAS_W - largura_badge - 3), 29),
        texto_badge,
        fonte_badge,
        (255, 255, 255, 255)
    )

    # avatar circular "vazando" por cima do painel
    diametro_avatar = 150
    try:
        if avatar_bytes is None:
            raise ValueError('sem avatar')
        avatar_img = _avatar_circular_bytes(avatar_bytes, diametro_avatar, rgb)
        pos_avatar = (30, CANVAS_H - PAINEL_ALTURA - diametro_avatar // 2)
        canvas.alpha_composite(avatar_img, pos_avatar)
    except Exception:
        pos_avatar = (30, CANVAS_H - PAINEL_ALTURA - diametro_avatar // 2)

    texto_x = pos_avatar[0] + diametro_avatar + 40
    texto_largura_max = CANVAS_W - texto_x - 25

    fonte_nome = _carregar_fonte(1, negrito=True)
    fonte_titulo = _carregar_fonte(1)
    fonte_bio = _carregar_fonte(1)

    # Altura de uma linha renderizada com a fonte bitmap (já multiplicada pela
    # escala). Usamos isso pra espaçar tudo proporcional ao tamanho real do
    # texto, em vez de números fixos que sobravam demais com a fonte pequena.
    _bbox_linha = fonte_bio.getbbox("Ág")
    ALTURA_LINHA = (_bbox_linha[3] - _bbox_linha[1]) * FONTE_ESCALA

    y = CANVAS_H - PAINEL_ALTURA + 15
    _desenhar_texto(
        canvas,
        (texto_x, y),
        _texto_seguro(nome_membro),
        fonte_nome,
        (255, 255, 255, 255)
    )

    y += ALTURA_LINHA + 18
    _desenhar_texto(
        canvas,
        (texto_x, y),
        _texto_seguro(f"Título: {titulo_equipado}"),
        fonte_titulo,
        tuple(rgb) + (255,)
    )

    y += ALTURA_LINHA + 14
    for linha in _quebrar_texto(_texto_seguro(bio), fonte_bio, texto_largura_max, draw, max_linhas=3):
        _desenhar_texto(
            canvas,
            (texto_x, y),
            linha,
            fonte_bio,
            (220, 220, 220, 255)
        )
        y += ALTURA_LINHA + 8



    buffer = io.BytesIO()
    canvas.convert("RGB").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


class SobreMimModal(discord.ui.Modal, title="Alterar Sobre Mim"):
    bio_input = discord.ui.TextInput(
        label="Sobre mim",
        style=discord.TextStyle.paragraph,
        max_length=200,
        required=True,
        placeholder="Fale um pouco sobre você..."
    )

    def __init__(self):
        super().__init__()

    async def on_submit(self, interaction: discord.Interaction):
        await perfil.update_one(
            {"user_id": interaction.user.id},
            {"$set": {"bio": str(self.bio_input)}},
            upsert=True
        )
        await interaction.response.send_message(
            "✅ Bio atualizada! Use `/perfil ver` para conferir.", ephemeral=True
        )


class EquiparBackgroundSelect(discord.ui.Select):
    def __init__(self, membro_id: int, banners_possuidos: list):
        options = [discord.SelectOption(label="Nenhum (padrão)", value="none", emoji="🚫")]
        for arquivo in banners_possuidos:
            info = buscar_banner_por_arquivo(arquivo)
            nome = info["nome"] if info else arquivo
            options.append(discord.SelectOption(label=nome, value=arquivo, emoji="🖼️"))

        super().__init__(placeholder="Selecione um banner para equipar...", options=options[:25])
        self.membro_id = membro_id

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.membro_id:
            return await interaction.response.send_message("❌ Não é o seu perfil.", ephemeral=True)

        escolha = self.values[0]
        valor_salvo = None if escolha == "none" else escolha
        await perfil.update_one(
            {"user_id": self.membro_id},
            {"$set": {"banner_equipado": valor_salvo}},
            upsert=True
        )
        if valor_salvo is None:
            texto = "🚫 Background removido, voltando ao padrão."
        else:
            info = buscar_banner_por_arquivo(valor_salvo)
            texto = f"✅ Background **{info['nome'] if info else valor_salvo}** equipado! Use `/perfil ver` para conferir."
        await interaction.response.edit_message(content=texto, view=None)


class EquiparBackgroundView(CrystalView):
    def __init__(self, membro_id: int, banners_possuidos: list):
        super().__init__(timeout=60)
        self.add_item(EquiparBackgroundSelect(membro_id, banners_possuidos))


class BannerLojaView(CrystalView):
    """Loja de banners navegável: um banner por vez, com imagem, descrição
    e botões de Anterior / Comprar / Próximo."""

    def __init__(self, ctx):
        super().__init__(timeout=120)
        self.ctx = ctx
        self.indice = 0

    async def _estado_atual(self):
        banner = BANNERS_LOJA[self.indice]
        perfil_data = await perfil.find_one({"user_id": self.ctx.author.id})
        possuidos = perfil_data.get("banners_desbloqueados", []) if perfil_data else []
        ja_possui = banner["arquivo"] in possuidos

        user_data = await economy.find_one({"user_id": self.ctx.author.id})
        wallet = user_data.get("wallet", 0) if user_data else 0

        return banner, ja_possui, wallet

    async def gerar_embed_e_arquivo(self):
        banner, ja_possui, wallet = await self._estado_atual()

        if ja_possui:
            status = "✅ Você já possui este banner."
        else:
            status = f"💰 Preço: **{banner['preco']:,}** Rubis\n💎 Sua carteira: **{wallet:,}** Rubis"

        embed = discord.Embed(
            title=f"🖼️ {banner['nome']}",
            description=f"{banner['descricao']}\n\n{status}",
            color=discord.Color.purple()
        )
        embed.set_footer(text=f"Banner {self.indice + 1}/{len(BANNERS_LOJA)} • Use /banner equipar <nome> depois de comprar")

        arquivo = None
        try:
            arquivo = discord.File(f"{BANNER_DIR}/{banner['arquivo']}", filename=banner["arquivo"])
            embed.set_image(url=f"attachment://{banner['arquivo']}")
        except (FileNotFoundError, OSError):
            pass

        # Atualiza o botão de comprar de acordo com o banner atual
        self.comprar.disabled = ja_possui
        self.comprar.label = "✅ Adquirido" if ja_possui else f"Comprar ({banner['preco']:,})"

        return embed, arquivo

    async def _atualizar_mensagem(self, interaction: discord.Interaction):
        embed, arquivo = await self.gerar_embed_e_arquivo()
        if arquivo:
            await interaction.response.edit_message(embed=embed, attachments=[arquivo], view=self)
        else:
            await interaction.response.edit_message(embed=embed, attachments=[], view=self)

    @discord.ui.button(label="⬅️ Anterior", style=discord.ButtonStyle.grey)
    async def anterior(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)
        self.indice = (self.indice - 1) % len(BANNERS_LOJA)
        await self._atualizar_mensagem(interaction)

    @discord.ui.button(label="Comprar", style=discord.ButtonStyle.green)
    async def comprar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)

        banner_info, ja_possui, wallet = await self._estado_atual()

        if ja_possui:
            return await interaction.response.send_message("❌ Você já possui esse banner.", ephemeral=True)
        if wallet < banner_info["preco"]:
            return await interaction.response.send_message(
                f"❌ Rubis insuficientes. Você precisa de **{banner_info['preco']:,}** 💎 Rubis.", ephemeral=True
            )

        await economy.update_one({"user_id": interaction.user.id}, {"$inc": {"wallet": -banner_info["preco"]}})
        await perfil.update_one(
            {"user_id": interaction.user.id},
            {"$addToSet": {"banners_desbloqueados": banner_info["arquivo"]}},
            upsert=True
        )
        await interaction.response.send_message(
            f"✅ Banner **{banner_info['nome']}** comprado! Use `/banner equipar {banner_info['nome']}` para equipá-lo.",
            ephemeral=True
        )

        # Atualiza a mensagem original da loja (status do banner mudou)
        embed, arquivo = await self.gerar_embed_e_arquivo()
        if arquivo:
            await interaction.message.edit(embed=embed, attachments=[arquivo], view=self)
        else:
            await interaction.message.edit(embed=embed, attachments=[], view=self)

    @discord.ui.button(label="Próximo ➡️", style=discord.ButtonStyle.grey)
    async def proximo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.ctx.author:
            return await interaction.response.send_message("❌ Não é sua loja.", ephemeral=True)
        self.indice = (self.indice + 1) % len(BANNERS_LOJA)
        await self._atualizar_mensagem(interaction)


class PerfilView(CrystalView):
    """Botões de INTERAÇÃO do perfil (não são botões de link)."""

    def __init__(self, ctx, membro):
        super().__init__(timeout=90)
        self.ctx = ctx
        self.membro = membro

    async def _checar_dono(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.membro.id:
            await interaction.response.send_message("❌ Você só pode editar o seu próprio perfil.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Sobre Mim", emoji="📝", style=discord.ButtonStyle.grey)
    async def sobre_mim(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._checar_dono(interaction):
            return
        await interaction.response.send_modal(SobreMimModal())

    @discord.ui.button(label="Background", emoji="🖼️", style=discord.ButtonStyle.grey)
    async def background(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._checar_dono(interaction):
            return
        data = await perfil.find_one({"user_id": self.membro.id})
        banners_possuidos = data.get("banners_desbloqueados", []) if data else []
        if not banners_possuidos:
            return await interaction.response.send_message(
                "❌ Você ainda não possui nenhum banner. Use o botão **Loja de Banners** para comprar um!",
                ephemeral=True
            )
        view = EquiparBackgroundView(self.membro.id, banners_possuidos)
        await interaction.response.send_message("🖼️ Escolha o banner que deseja equipar:", view=view, ephemeral=True)

    @discord.ui.button(label="Loja de Banners", emoji="🛒", style=discord.ButtonStyle.blurple)
    async def loja_banners(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._checar_dono(interaction):
            return
        view = BannerLojaView(self.ctx)
        embed, arquivo = await view.gerar_embed_e_arquivo()
        if arquivo:
            await interaction.response.send_message(embed=embed, file=arquivo, view=view, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


REP_COOLDOWN_HORAS = 24


class Perfil(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # =========================
    # GRUPO: PERFIL
    # =========================
    @commands.hybrid_group(
        name="perfil",
        description="「 Perfil 」Comandos de perfil",
        aliases=["profile", "prf", "pfl"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Usuário de quem você deseja ver o perfil!")
    async def perfil_group(self, ctx: commands.Context, membro: discord.User = None):
        await self.perfil_ver(ctx, membro=membro)

    @perfil_group.command(name="ver", description="「 Perfil 」Veja o seu perfil!", aliases=["show", "mostrar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Usuário de quem você deseja ver o perfil!")
    async def perfil_ver(self, ctx: commands.Context, membro: discord.User = None):
        # 1. Garante o autor se ninguém for mencionado
        membro = membro or ctx.author

        # 2. Se estiver em um servidor, tenta converter o User para Member para pegar cargos
        if ctx.guild and isinstance(membro, discord.User):
            membro_guild = ctx.guild.get_member(membro.id) or await ctx.guild.fetch_member(membro.id).catch(lambda _: None)
            if membro_guild:
                membro = membro_guild

        # 3. Perfil agora é GLOBAL: uma única bio/título/banner por usuário,
        #    valendo em qualquer servidor ou em DM (igual Loritta).
        data = await perfil.find_one({"user_id": membro.id})

        bio = data.get("bio", "Use `/perfil sobremim` para definir uma bio.") if data else "Use `/perfil sobremim` para definir uma bio."
        titulo_equipado = data.get("titulo", "Nenhum") if data else "Nenhum"
        banner_equipado = data.get("banner_equipado") if data else None

        # 4. Define a cor com segurança
        if hasattr(membro, "top_role") and membro.top_role.color.value != 0:
            cor_membro = membro.top_role.color
        else:
            cor_membro = discord.Color.blue()

        rgb = cor_membro.to_rgb()

        # Reputação total GLOBAL (soma de todos os servidores/clusters),
        # pra bater com o perfil único do usuário.
        total_reps = await reputacao.count_documents({"receiver_id": membro.id})

        # Tudo (avatar, nome, título, bio, reputação e o fundo/banner) é desenhado
        # direto na imagem — não é mais um embed com campos + imagem solta.
        try:
            buffer = await gerar_card_perfil(membro, rgb, banner_equipado, bio, titulo_equipado, total_reps)
            file = discord.File(buffer, filename="perfil.png")
        except FileNotFoundError:
            return await ctx.reply("❌ Erro: O arquivo `crystal.png` não foi encontrado.")
        except Exception as e:
            return await ctx.reply(f"❌ Erro ao processar imagem: `{e}`")

        view = None
        if membro.id == ctx.author.id:
            view = PerfilView(ctx, membro)

        if view:
            await ctx.reply(file=file, view=view)
        else:
            await ctx.reply(file=file)

    @perfil_group.command(name="sobremim", description="「 Perfil 」Altere o texto no seu perfil", aliases=["bio", "sb", "about"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(bio="Escolha o texto no seu 'perfil' (máx. 200 caracteres)")
    async def perfil_sobremim(self, ctx, *, bio: str):
        if len(bio) > 200:
            return await ctx.reply("❌ Máximo 200 caracteres.")
        await perfil.update_one(
            {"user_id": ctx.author.id},
            {"$set": {"bio": bio}},
            upsert=True
        )
        await ctx.reply("✅ Bio atualizada!")

    # =========================
    # GRUPO: TITULO
    # =========================
    @commands.hybrid_group(
        name="titulo",
        description="「 Perfil 」Comandos de título",
        aliases=["title", "titulos"],
        invoke_without_command=True
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def titulo(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🏷️ Comandos de Título",
            description=(
                "`/titulo loja` — Ver a loja de títulos\n"
                "`/titulo comprar <nome>` — Comprar um título\n"
                "`/titulo equipar <nome>` — Equipar um título\n"
            ),
            color=discord.Color.purple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @titulo.command(name="loja", description="「 Perfil 」Veja a loja de Títulos", aliases=["store", "shop", "ver"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def titulo_loja(self, ctx):
        titulos = await gerar_loja_rotativa()
        if not titulos:
            return await ctx.reply("❌ Nenhum título disponível no momento.")
        view = LojaView(ctx, titulos)
        embed = await view.gerar_embed()
        await ctx.reply(embed=embed, view=view)

    @titulo.command(name="comprar", description="「 Perfil 」Compre o título disponível na Loja!", aliases=["buy", "pagar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do título a ser comprado")
    async def titulo_comprar(self, ctx, *, nome: str):
        titulo_base = next((t for t in TITULOS_FIXOS if t["nome"] == nome), None)
        if not titulo_base:
            return await ctx.reply("❌ Esse título não existe.")

        estoque_data = await titulos_loja.find_one({"nome": nome})
        if not estoque_data or estoque_data["estoque"] <= 0:
            return await ctx.reply("❌ Esse título está esgotado ou não está na loja no momento.")

        user_data = await economy.find_one({"user_id": ctx.author.id})
        if not user_data or user_data.get("wallet", 0) < titulo_base["preco"]:
            return await ctx.reply(f"❌ Dinheiro insuficiente. Você precisa de **{titulo_base['preco']:,}** 💎 Rubis.")

        perfil_data = await perfil.find_one({"user_id": ctx.author.id})
        if perfil_data and nome in perfil_data.get("titulos_desbloqueados", []):
            return await ctx.reply("❌ Você já possui esse título.")

        await economy.update_one({"user_id": ctx.author.id}, {"$inc": {"wallet": -titulo_base["preco"]}})
        await titulos_loja.update_one({"nome": nome}, {"$inc": {"estoque": -1}})
        await perfil.update_one(
            {"user_id": ctx.author.id},
            {"$addToSet": {"titulos_desbloqueados": nome}},
            upsert=True
        )
        await ctx.reply(f"✅ Você comprou o título **{nome}**! Use `/titulo equipar {nome}` para equipá-lo.")

    @titulo.command(name="equipar", description="「 Perfil 」Equipe os seus títulos disponíveis", aliases=["equip", "usar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do título que você quer equipar")
    async def titulo_equipar(self, ctx, *, nome: str):
        titulo_base = next((t for t in TITULOS_FIXOS if t["nome"] == nome), None)
        if not titulo_base:
            return await ctx.reply("❌ Esse título não existe.")

        data = await perfil.find_one({"user_id": ctx.author.id})
        if not data or "titulos_desbloqueados" not in data:
            return await ctx.reply("❌ Você não possui títulos. Compre um com `/titulo comprar`!")
        if nome not in data["titulos_desbloqueados"]:
            return await ctx.reply("❌ Você não possui este título.")
        await perfil.update_one(
            {"user_id": ctx.author.id},
            {"$set": {"titulo": nome}}
        )
        await ctx.reply(f"✅ Título **{nome}** equipado com sucesso!")

    # =========================
    # GRUPO: BANNER
    # =========================
    @commands.hybrid_group(
        name="banner",
        description="「 Perfil 」Comandos de banners/backgrounds",
        aliases=["background", "bg"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def banner(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🖼️ Comandos de Banner",
            description=(
                "`/banner loja` — Navegue pelos banners e compre pelo botão\n"
                "`/banner equipar <nome>` — Equipar um banner\n"
                "`/banner ver` — Veja seus banners\n"
            ),
            color=discord.Color.purple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @banner.command(name="loja", description="「 Perfil 」Veja a loja de banners", aliases=["store", "shop"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def banner_loja(self, ctx):
        view = BannerLojaView(ctx)
        embed, arquivo = await view.gerar_embed_e_arquivo()
        if arquivo:
            await ctx.reply(embed=embed, file=arquivo, view=view)
        else:
            await ctx.reply(embed=embed, view=view)

    @banner.command(name="equipar", description="「 Perfil 」Equipe um banner que você possui", aliases=["equip", "usar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(nome="Nome do banner que você quer equipar (ou 'nenhum' para remover)")
    async def banner_equipar(self, ctx, *, nome: str):
        if nome.lower() in ("nenhum", "remover", "none"):
            await perfil.update_one(
                {"user_id": ctx.author.id},
                {"$set": {"banner_equipado": None}},
                upsert=True
            )
            return await ctx.reply("🚫 Background removido, voltando ao padrão.")

        banner_info = buscar_banner_por_nome(nome)
        if not banner_info:
            return await ctx.reply("❌ Esse banner não existe.")

        data = await perfil.find_one({"user_id": ctx.author.id})
        possuidos = data.get("banners_desbloqueados", []) if data else []
        if banner_info["arquivo"] not in possuidos:
            return await ctx.reply("❌ Você não possui este banner. Compre com `/banner loja`!")

        await perfil.update_one(
            {"user_id": ctx.author.id},
            {"$set": {"banner_equipado": banner_info["arquivo"]}}
        )
        await ctx.reply(f"✅ Banner **{banner_info['nome']}** equipado com sucesso!")

    @banner.command(name="ver", description="「 Perfil 」Veja os banners que você possui", aliases=["show", "meus"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def banner_ver(self, ctx):
        data = await perfil.find_one({"user_id": ctx.author.id})
        possuidos = data.get("banners_desbloqueados", []) if data else []
        equipado = data.get("banner_equipado") if data else None

        if not possuidos:
            return await ctx.reply("❌ Você ainda não possui nenhum banner. Use `/banner loja` para comprar um!")

        linhas = []
        for arquivo in possuidos:
            info = buscar_banner_por_arquivo(arquivo)
            nome = info["nome"] if info else arquivo
            marcador = " ✅ *(equipado)*" if arquivo == equipado else ""
            linhas.append(f"🖼️ {nome}{marcador}")

        embed = discord.Embed(
            title=f"🖼️ Banners de {ctx.author.display_name}",
            description="\n".join(linhas),
            color=discord.Color.purple()
        )
        await ctx.reply(embed=embed)

    # =========================
    # GRUPO: REP (reputação)
    # =========================
    @commands.hybrid_group(
        name="rep",
        description="「 Perfil 」Sistema de reputação",
        aliases=["reputacao", "reputação"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def rep(self, ctx: commands.Context):
        embed = discord.Embed(
            title="👍 Comandos de Reputação",
            description=(
                "`/rep dar <membro>` — Dá uma reputação a alguém\n"
                "`/rep remover <membro>` — Remove uma reputação que você deu\n"
                "`/rep ver [membro]` — Veja quem deu reputação e o total\n"
                "`/rep rank [escopo]` — Ranking de reputação (global por padrão, ou local)\n"
            ),
            color=discord.Color.purple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @rep.command(name="dar", description="「 Perfil 」Dê uma reputação a um membro", aliases=["give", "add"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro que vai receber a reputação")
    async def rep_dar(self, ctx: commands.Context, membro: discord.User):
        if not ctx.guild:
            return await ctx.reply("❌ Esse comando só funciona em servidores.")
        if membro.id == ctx.author.id:
            return await ctx.reply("❌ Você não pode dar reputação a si mesmo.")
        if membro.bot:
            return await ctx.reply("❌ Você não pode dar reputação a um bot.")

        ultimo = await reputacao.find_one(
            {"guild_id": ctx.guild.id, "giver_id": ctx.author.id, "receiver_id": membro.id},
            sort=[("timestamp", -1)]
        )
        if ultimo:
            timestamp_salvo = ultimo["timestamp"]
            if timestamp_salvo.tzinfo is None:
                timestamp_salvo = timestamp_salvo.replace(tzinfo=timezone.utc)
            delta = datetime.now(timezone.utc) - timestamp_salvo
            if delta < timedelta(hours=REP_COOLDOWN_HORAS):
                restante = timedelta(hours=REP_COOLDOWN_HORAS) - delta
                horas = int(restante.total_seconds() // 3600)
                minutos = int((restante.total_seconds() % 3600) // 60)
                return await ctx.reply(
                    f"⏳ Você já deu reputação para {membro.mention} recentemente. "
                    f"Tente novamente em **{horas}h{minutos}min**."
                )

        await reputacao.insert_one({
            "guild_id": ctx.guild.id,
            "giver_id": ctx.author.id,
            "receiver_id": membro.id,
            "timestamp": datetime.now(timezone.utc)
        })
        total = await reputacao.count_documents({"receiver_id": membro.id})
        await ctx.reply(f"👍 Você deu uma reputação para {membro.mention}! Ele(a) agora tem **{total}** reputações no total.")

    @rep.command(name="remover", description="「 Perfil 」Remova uma reputação que você deu", aliases=["remove", "retirar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro de quem você quer remover a reputação dada")
    async def rep_remover(self, ctx: commands.Context, membro: discord.User):
        if not ctx.guild:
            return await ctx.reply("❌ Esse comando só funciona em servidores.")

        registro = await reputacao.find_one(
            {"guild_id": ctx.guild.id, "giver_id": ctx.author.id, "receiver_id": membro.id},
            sort=[("timestamp", -1)]
        )
        if not registro:
            return await ctx.reply(f"❌ Você não deu nenhuma reputação para {membro.mention}.")

        await reputacao.delete_one({"_id": registro["_id"]})
        total = await reputacao.count_documents({"receiver_id": membro.id})
        await ctx.reply(f"👎 Reputação removida de {membro.mention}. Ele(a) agora tem **{total}** reputações no total.")

    @rep.command(name="ver", description="「 Perfil 」Veja a reputação de um membro", aliases=["show", "info"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Membro que você quer ver a reputação (padrão: você)")
    async def rep_ver(self, ctx: commands.Context, membro: discord.User = None):
        membro = membro or ctx.author

        cursor = reputacao.find({"receiver_id": membro.id}).sort("timestamp", -1)
        registros = await cursor.to_list(length=None)
        total = len(registros)

        embed = discord.Embed(
            title=f"👍 Reputação de {membro.display_name}",
            description=f"Total (todos os servidores): **{total}** reputações",
            color=discord.Color.purple()
        )
        if membro.display_avatar:
            embed.set_thumbnail(url=membro.display_avatar.url)

        if registros:
            recentes = registros[:10]
            linhas = []
            for r in recentes:
                ts = r["timestamp"]
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                linhas.append(f"<@{r['giver_id']}> — <t:{int(ts.timestamp())}:R>")
            embed.add_field(name="Últimas reputações recebidas", value="\n".join(linhas), inline=False)
            if total > 10:
                embed.set_footer(text=f"Mostrando as 10 mais recentes de {total}.")
        else:
            embed.add_field(name="Últimas reputações recebidas", value="Nenhuma reputação ainda.", inline=False)

        await ctx.reply(embed=embed)

    @rep.command(name="rank", description="「 Perfil 」Ranking de reputação", aliases=["ranking", "top"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(escopo="Ranking global (todos os servidores, padrão) ou local (apenas este servidor)")
    async def rep_rank(self, ctx: commands.Context, escopo: Literal["global", "local"] = "global"):
        match_stage = {}
        if escopo == "local":
            if not ctx.guild:
                return await ctx.reply("❌ O ranking local só funciona dentro de um servidor.")
            match_stage["guild_id"] = ctx.guild.id

        pipeline = []
        if match_stage:
            pipeline.append({"$match": match_stage})
        pipeline += [
            {"$group": {"_id": "$receiver_id", "total": {"$sum": 1}}},
            {"$sort": {"total": -1}},
            {"$limit": 10},
        ]

        cursor = reputacao.aggregate(pipeline)
        resultados = await cursor.to_list(length=None)

        if not resultados:
            return await ctx.reply("❌ Ninguém tem reputação ainda.")

        emojis_pos = {0: "🥇", 1: "🥈", 2: "🥉"}
        linhas = []
        for i, r in enumerate(resultados):
            prefixo = emojis_pos.get(i, f"`#{i + 1}`")
            linhas.append(f"{prefixo} <@{r['_id']}> — **{r['total']}** reputações")

        embed = discord.Embed(
            title=f"🏆 Ranking de Reputação ({'Global' if escopo == 'global' else 'Local'})",
            description="\n".join(linhas),
            color=discord.Color.gold()
        )
        await ctx.reply(embed=embed)


async def setup(bot):
    await bot.add_cog(Perfil(bot))
