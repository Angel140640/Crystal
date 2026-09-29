"""
Cog: IA (canal privado de conversa com a IA)
Comandos: /ia criar | excluir | tools  (exclusivo de servidores com Premium de Servidor)

- /ia criar   → cria um canal privado (só o dono + o bot enxergam) pra conversar com a IA
- /ia excluir → apaga o canal; ele também é apagado sozinho após 10 min sem mensagens
- /ia tools   → mostra as ferramentas que a IA pode usar

Nada é salvo em banco: o histórico da conversa vive só na RAM enquanto o canal
existe (e some quando o canal é apagado ou o bot reinicia). O único "rastro" é
o tópico do canal (`crystal-ia:<id do dono>`), usado só pra o bot reencontrar
os canais depois de um restart e não deixar canal órfão pra trás.

Ferramentas (a IA escreve na resposta, o bot executa):
    {gerar-imagem <descrição>}
    {criar-codigo <arquivo.ext>}          (usa o bloco ``` da própria resposta)
    {enquete <pergunta | opção 1 | opção 2>}
    {gerar-qrcode <conteúdo>}             (link, Pix copia e cola, texto… qualquer coisa)
    {gerar-barcode <conteúdo>}            (Code 128; 44 dígitos = boleto em ITF)
    {pesquisar <texto>[link]}             (pesquisa na internet; [link] é opcional)

Pra adicionar uma ferramenta nova: escreva a função `_tool_xxx` e registre em TOOLS.
"""

import io
import os
import re
import json
import time
import asyncio
import unicodedata
import urllib.parse
from collections import deque
from datetime import timedelta

import aiohttp
import discord
from discord.ext import commands, tasks

from utils.ban_decorator import not_banned
from utils.vip_decorator import is_server_premium

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────

INATIVIDADE_SEGUNDOS = 10 * 60          # apaga o canal após 10 min sem mensagens
MAX_CANAIS_POR_SERVIDOR = 15            # trava de segurança contra spam de canais
MAX_HISTORICO = 16                      # mensagens (user+assistant) lembradas na RAM
MAX_FILA = 3                            # mensagens aguardando resposta por canal
MAX_TOOLS_POR_RESPOSTA = 4
TOPIC_PREFIX = "crystal-ia:"

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MODELO = "openai/gpt-oss-120b"

# Geração de imagem (Pollinations). Ajustável por .env sem mexer no código:
#   IA_IMAGE_URL=https://gen.pollinations.ai/image/{prompt}
#   POLLINATIONS_API_KEY=...   (opcional; enviado como ?key=)
IMAGE_URLS = [
    os.getenv("IA_IMAGE_URL") or "https://gen.pollinations.ai/image/{prompt}",
    "https://image.pollinations.ai/prompt/{prompt}",
]

TOOL_REGEX = re.compile(r"\{\s*([a-z][a-z0-9-]*)\s*<(.*?)>\s*(?:\[(.*?)\])?\s*\}", re.DOTALL | re.IGNORECASE)
URL_REGEX = re.compile(r"^https?://[^\s<>\[\]]{4,500}$", re.IGNORECASE)
CODE_BLOCK_REGEX = re.compile(r"```[ \t]*([\w+#.-]*)[ \t]*\n(.*?)```", re.DOTALL)

EXT_POR_LINGUAGEM = {
    "python": "py", "py": "py", "javascript": "js", "js": "js", "typescript": "ts", "ts": "ts",
    "html": "html", "css": "css", "json": "json", "java": "java", "c": "c", "cpp": "cpp",
    "c++": "cpp", "csharp": "cs", "c#": "cs", "go": "go", "rust": "rs", "php": "php",
    "bash": "sh", "sh": "sh", "sql": "sql", "yaml": "yml", "yml": "yml", "lua": "lua",
    "kotlin": "kt", "ruby": "rb", "markdown": "md", "md": "md",
}

MSG_SEM_PREMIUM = (
    "💎 A **Crystal IA** é exclusiva de servidores com **Premium de Servidor**.\n"
    "Um membro com Premium pessoal pode liberar este servidor com `/vip servidor ativar` "
    "ou pela aba **Premium** da dashboard."
)

SYSTEM_PROMPT = """Você é a IA da Crystal, um bot de Discord. Você está conversando em um canal privado com um único usuário.

Regras:
- Responda no idioma do usuário (padrão: português do Brasil), de forma clara e direta. Use markdown do Discord.
- Suas respostas devem ter no máximo ~1800 caracteres, a menos que o usuário peça algo longo (código, texto grande).
- Nunca use @everyone, @here nem mencione usuários/cargos.
- Você não guarda memória: esta conversa some quando o canal é apagado.

Regras para código:
- Por padrão, escreva código que roda em terminal (sem interface gráfica: nada de tkinter, PyQt etc.), a menos que o usuário peça explicitamente. O usuário pode estar rodando em Termux/Android.
- Nunca use eval() ou exec() em entrada de usuário, nem chame isso de "seguro". Para contas matemáticas, use um avaliador baseado em `ast` com operadores permitidos.
- Diga em uma linha como executar o código e quais dependências precisa instalar.

Ferramentas (você as usa escrevendo a tag NA RESPOSTA; o bot executa e remove a tag do texto):
- {gerar-imagem <descrição>} — gera uma imagem. Escreva a descrição detalhada e em inglês (dá melhor resultado). Não use os caracteres < ou > dentro da descrição.
  Exemplo: {gerar-imagem <a cute fluffy cat sitting on a windowsill, soft light, digital art>}
- {criar-codigo <nome-do-arquivo.ext>} — envia o código como arquivo anexado. Escreva o código em um bloco ``` normal na mesma resposta e coloque a tag no final; o bloco vai virar o arquivo (o k-ésimo bloco vai pro k-ésimo {criar-codigo}). Use quando o código for grande ou o usuário pedir um arquivo.
  Exemplo: {criar-codigo <bot.py>}
- {enquete <pergunta | opção 1 | opção 2 | ...>} — cria uma enquete (2 a 10 opções, separadas por |).
  Exemplo: {enquete <Melhor linguagem? | Python | JavaScript | Rust>}

- {gerar-qrcode <conteúdo>} — gera um QR Code de qualquer texto: link, Pix "copia e cola", Wi-Fi, etc. Copie o conteúdo EXATAMENTE como o usuário mandou, caractere por caractere, sem resumir nem alterar (um caractere errado invalida o código).
  Exemplo: {gerar-qrcode <https://exemplo.com/pagina>}
- {gerar-barcode <conteúdo>} — gera um código de barras (Code 128; número de 44 dígitos vira código de barras de boleto). Só ASCII, até 80 caracteres. Copie o conteúdo exatamente.
  Exemplo: {gerar-barcode <34191790010104351004791020150008291070026000>}
- {pesquisar <o que pesquisar>} ou {pesquisar <o que pesquisar>[https://link.com]} — pesquisa na internet e envia o resultado com fontes. O [link] é opcional: se o usuário mandou um link específico, coloque-o entre colchetes logo depois do >; se não, omita os colchetes. Use para notícias, fatos atuais, preços, documentação e tudo que você não sabe com certeza. Use no máximo uma pesquisa por resposta, não invente o resultado e não responda o conteúdo da pesquisa por conta própria: diga só uma frase curta (ex: "Pesquisando…") e deixe a tag fazer o trabalho.
  Exemplo: {pesquisar <cotação do dólar hoje>}

Só use uma ferramenta quando o usuário pedir ou quando for claramente o melhor jeito de atender. Depois da tag você pode acrescentar um comentário curto. Nunca explique a sintaxe das tags a menos que perguntem."""


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _slug(texto: str, limite: int = 20) -> str:
    base = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return base[:limite].strip("-")


def _nome_arquivo_seguro(nome: str, linguagem: str = "") -> str:
    nome = os.path.basename((nome or "").strip())
    nome = re.sub(r"[^A-Za-z0-9._-]", "_", nome)[:60].strip("._")
    if not nome:
        nome = "codigo"
    if "." not in nome:
        nome += "." + EXT_POR_LINGUAGEM.get((linguagem or "").lower(), "txt")
    return nome


def _dividir_mensagem(texto: str, limite: int = 1900) -> list[str]:
    """Quebra texto em pedaços <= limite, sem deixar um bloco ``` aberto no meio."""
    texto = texto.strip()
    if not texto:
        return []
    partes: list[str] = []
    dentro_bloco = False
    lang = ""
    atual = ""

    def fechar():
        nonlocal atual
        fim = "\n```" if dentro_bloco else ""
        partes.append((atual + fim).strip())
        atual = f"```{lang}\n" if dentro_bloco else ""

    for linha in texto.split("\n"):
        while len(linha) > limite:  # linha gigante sem quebra
            espaco = limite - len(atual) - 5
            if espaco <= 0:
                fechar()
                continue
            atual += linha[:espaco] + "\n"
            linha = linha[espaco:]
            fechar()
        if len(atual) + len(linha) + 5 > limite:
            fechar()
        atual += linha + "\n"
        if linha.strip().startswith("```"):
            if dentro_bloco:
                dentro_bloco = False
            else:
                dentro_bloco = True
                lang = linha.strip()[3:].strip()
    if atual.strip():
        partes.append(atual.strip())
    return [p for p in partes if p]


class Sessao:
    __slots__ = ("guild_id", "channel_id", "owner_id", "ultima", "historico", "lock", "fila")

    def __init__(self, guild_id: int, channel_id: int, owner_id: int):
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.owner_id = owner_id
        self.ultima = time.time()
        self.historico: deque = deque(maxlen=MAX_HISTORICO)
        self.lock = asyncio.Lock()
        self.fila = 0


# ─────────────────────────────────────────────────────────────────────────────
# CHAMADA À IA (Groq — mesma chave/modelo do iamod)
# ─────────────────────────────────────────────────────────────────────────────

async def _chamar_ia(mensagens: list[dict], extra: dict | None = None,
                     timeout: int = 60) -> tuple[str | None, str | None]:
    """Retorna (texto, None) ou (None, mensagem_de_erro_pro_usuario)."""
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return None, "❌ A IA não está configurada (falta `GROQ_API_KEY`)."

    payload = {
        "model": MODELO,
        "messages": mensagens,
        "temperature": 0.7,
        "max_tokens": 2048,
        "reasoning_effort": "low",
    }
    if extra:
        payload.update(extra)
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    for tentativa in range(2):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(GROQ_URL, json=payload, headers=headers,
                                        timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                    corpo = await resp.text()
                    if resp.status == 200:
                        try:
                            texto = json.loads(corpo)["choices"][0]["message"].get("content") or ""
                        except (json.JSONDecodeError, KeyError, IndexError):
                            return None, "❌ A IA respondeu em um formato inesperado."
                        texto = texto.strip()
                        if not texto:
                            return None, "❌ A IA não retornou resposta. Tente reformular."
                        return texto, None

                    print(f"[ia] Groq HTTP {resp.status}: {corpo[:500]}", flush=True)
                    if resp.status == 400 and "reasoning" in corpo.lower() and "reasoning_effort" in payload:
                        payload.pop("reasoning_effort")  # modelo/conta sem suporte → tenta sem
                        continue
                    if resp.status == 429:
                        return None, "⏳ A IA está sobrecarregada agora. Tente de novo em alguns instantes."
                    return None, f"❌ A IA respondeu com erro (HTTP {resp.status})."
        except asyncio.TimeoutError:
            return None, "⌛ A IA demorou demais para responder. Tente de novo."
        except Exception as e:
            print(f"[ia] erro ao chamar Groq: {e!r}", flush=True)
            return None, "❌ Não consegui falar com a IA agora."
    return None, "❌ Não consegui falar com a IA agora."


# ─────────────────────────────────────────────────────────────────────────────
# QR CODE / CÓDIGO DE BARRAS (gerados localmente, sem API externa)
# ─────────────────────────────────────────────────────────────────────────────

MAX_QR_CHARS = 2000
MAX_BARCODE_CHARS = 80

# Code 128: largura de cada elemento (barra, espaço, barra, ...), soma 11 módulos
_C128 = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 "
    "221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 "
    "221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 "
    "212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 "
    "231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 "
    "231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
    "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 "
    "112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
    "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
    "214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 "
    "114131 311141 411131 211412 211214 211232 2331112"
).split()

# Interleaved 2 of 5: n = estreito, w = largo
_ITF = ("nnwwn", "wnnnw", "nwnnw", "wwnnn", "nnwnw", "wnwnn", "nwwnn", "nnnww", "wnnwn", "nwnwn")


def _png_cinza(largura: int, altura: int, linha: bytes) -> bytes:
    """PNG 8-bit em tons de cinza com a mesma linha repetida `altura` vezes (sem Pillow)."""
    import struct
    import zlib

    def chunk(tipo: bytes, dados: bytes) -> bytes:
        corpo = tipo + dados
        return struct.pack(">I", len(dados)) + corpo + struct.pack(">I", zlib.crc32(corpo) & 0xFFFFFFFF)

    bruto = (b"\x00" + linha) * altura
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bruto, 9))
        + chunk(b"IEND", b"")
    )


def _code128_larguras(texto: str) -> list[int]:
    if texto.isdigit() and len(texto) % 2 == 0:            # subset C: 2 dígitos por símbolo
        codigos = [105] + [int(texto[i:i + 2]) for i in range(0, len(texto), 2)]
    else:                                                   # subset B: ASCII 32..126
        codigos = [104] + [ord(c) - 32 for c in texto]
    soma = codigos[0] + sum(c * i for i, c in enumerate(codigos[1:], start=1))
    codigos += [soma % 103, 106]
    return [int(d) for c in codigos for d in _C128[c]]


def _itf_larguras(digitos: str) -> list[int]:
    larg = [1, 1, 1, 1]                                      # start
    for i in range(0, len(digitos), 2):
        barras, espacos = _ITF[int(digitos[i])], _ITF[int(digitos[i + 1])]
        for b, e in zip(barras, espacos):
            larg += [3 if b == "w" else 1, 3 if e == "w" else 1]
    return larg + [3, 1, 1]                                  # stop


def gerar_barcode_png(texto: str) -> tuple[bytes, str]:
    """Retorna (png, tipo). Levanta ValueError com mensagem pro usuário."""
    if not texto:
        raise ValueError("Conteúdo vazio.")
    if len(texto) > MAX_BARCODE_CHARS:
        raise ValueError(f"Conteúdo grande demais pra um código de barras (máx. {MAX_BARCODE_CHARS} caracteres). "
                         "Use um QR Code para links longos.")
    if any(not (32 <= ord(c) <= 126) for c in texto):
        raise ValueError("Código de barras só aceita caracteres ASCII (sem acentos/emoji).")

    # Boleto/convênio (44 dígitos) usa ITF; o resto usa Code 128
    if texto.isdigit() and len(texto) == 44:
        larguras, tipo = _itf_larguras(texto), "ITF (boleto)"
    else:
        larguras, tipo = _code128_larguras(texto), "Code 128"

    quiet = 10
    modulos = quiet * 2 + sum(larguras)
    escala = max(1, min(4, 1800 // modulos))
    linha = bytearray([255] * (quiet * escala))
    for i, w in enumerate(larguras):
        linha += bytes([0 if i % 2 == 0 else 255]) * (w * escala)
    linha += bytes([255] * (quiet * escala))
    return _png_cinza(len(linha), 140, bytes(linha)), tipo


def gerar_qrcode_png(texto: str) -> bytes:
    if not texto:
        raise ValueError("Conteúdo vazio.")
    if len(texto) > MAX_QR_CHARS:
        raise ValueError(f"Conteúdo grande demais pra um QR Code (máx. {MAX_QR_CHARS} caracteres).")
    try:
        import segno
    except ImportError:
        raise ValueError("Falta instalar a biblioteca `segno` no servidor do bot (`pip install segno`).")
    try:
        qr = segno.make_qr(texto, error="m")
    except Exception:
        raise ValueError("Não consegui gerar um QR Code com esse conteúdo.")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=10, border=4)
    return buf.getvalue()


def _crc16_pix(dados: str) -> str:
    crc = 0xFFFF
    for b in dados.encode("utf-8"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _pix_valido(payload: str) -> bool:
    return (payload.startswith("000201") and len(payload) > 12 and payload[-8:-4] == "6304"
            and _crc16_pix(payload[:-4]) == payload[-4:].upper())




def _corrigir_pix(conteudo: str, texto_usuario: str) -> tuple[str, str | None]:
    """A IA pode errar 1 caractere ao copiar um Pix "copia e cola" (aí o banco recusa).
    Se o conteúdo parece Pix mas o CRC não bate, procura o original na mensagem do usuário.
    Retorna (conteudo, aviso|None)."""
    if not conteudo.startswith("000201") or _pix_valido(conteudo):
        return conteudo, None
    texto = texto_usuario or ""
    inicio = texto.find("000201")
    while inicio != -1:
        fim = texto.find("6304", inicio + 6)
        while fim != -1:
            candidato = texto[inicio:fim + 8]
            if _pix_valido(candidato):
                return candidato, None
            fim = texto.find("6304", fim + 1)
        inicio = texto.find("000201", inicio + 1)
    return conteudo, "⚠️ Esse código Pix parece estar incompleto ou alterado (o CRC não confere). Confira antes de pagar."


# ─────────────────────────────────────────────────────────────────────────────
# TOOLS — cada uma recebe (channel, argumento, contexto) e envia o resultado
# ─────────────────────────────────────────────────────────────────────────────

NO_MENTIONS = discord.AllowedMentions.none()


async def _tool_gerar_imagem(channel: discord.TextChannel, arg: str, ctx: dict):
    descricao = " ".join(arg.split())[:500]
    if not descricao:
        return await channel.send("❌ Descrição de imagem vazia.", allowed_mentions=NO_MENTIONS)

    prompt = urllib.parse.quote(descricao, safe="")
    params = "width=1024&height=1024&nologo=true&safe=true&model=flux"
    api_key = os.getenv("POLLINATIONS_API_KEY")
    if api_key:
        params += f"&key={urllib.parse.quote(api_key)}"

    async with channel.typing():
        for modelo_url in IMAGE_URLS:
            url = modelo_url.replace("{prompt}", prompt)
            url += ("&" if "?" in url else "?") + params
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.get(url, timeout=aiohttp.ClientTimeout(total=90)) as resp:
                        tipo = resp.headers.get("Content-Type", "")
                        if resp.status != 200 or not tipo.startswith("image/"):
                            print(f"[ia] imagem HTTP {resp.status} ({tipo}) em {modelo_url}", flush=True)
                            continue
                        dados = await resp.read()
            except Exception as e:
                print(f"[ia] falha ao gerar imagem em {modelo_url}: {e!r}", flush=True)
                continue

            if not dados or len(dados) > 24 * 1024 * 1024:
                continue
            ext = "png" if "png" in tipo else "webp" if "webp" in tipo else "jpg"
            return await channel.send(
                content=f"🎨 **{descricao[:200]}**",
                file=discord.File(io.BytesIO(dados), filename=f"imagem.{ext}"),
                allowed_mentions=NO_MENTIONS,
            )

    await channel.send("❌ Não consegui gerar a imagem agora. Tente de novo em instantes.",
                       allowed_mentions=NO_MENTIONS)


async def _tool_criar_codigo(channel: discord.TextChannel, arg: str, ctx: dict):
    blocos: list = ctx["blocos_codigo"]
    indice = ctx["indice_codigo"]
    ctx["indice_codigo"] += 1

    if indice >= len(blocos):
        return await channel.send(
            "❌ Pedi para criar um arquivo, mas nenhum bloco de código veio na resposta. Peça de novo.",
            allowed_mentions=NO_MENTIONS,
        )
    linguagem, codigo = blocos[indice]
    nome = _nome_arquivo_seguro(arg, linguagem)
    dados = codigo.strip("\n").encode("utf-8")
    if not dados:
        return await channel.send("❌ O código veio vazio.", allowed_mentions=NO_MENTIONS)
    if len(dados) > 8 * 1024 * 1024:
        return await channel.send("❌ Código grande demais pra anexar.", allowed_mentions=NO_MENTIONS)
    await channel.send(
        content=f"📄 `{nome}`",
        file=discord.File(io.BytesIO(dados), filename=nome),
        allowed_mentions=NO_MENTIONS,
    )


async def _tool_enquete(channel: discord.TextChannel, arg: str, ctx: dict):
    partes = [p.strip() for p in arg.split("|") if p.strip()]
    if len(partes) < 3:
        return await channel.send("❌ Enquete inválida (precisa de pergunta e ao menos 2 opções).",
                                  allowed_mentions=NO_MENTIONS)
    pergunta, opcoes = partes[0][:300], [o[:55] for o in partes[1:11]]

    if hasattr(discord, "Poll"):
        try:
            poll = discord.Poll(question=pergunta, duration=timedelta(hours=24))
            for o in opcoes:
                poll.add_answer(text=o)
            return await channel.send(poll=poll)
        except Exception as e:
            print(f"[ia] falha ao criar poll nativa: {e!r}", flush=True)

    # Fallback (discord.py antigo): embed + reações numeradas
    numeros = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    embed = discord.Embed(
        title=f"📊 {pergunta}",
        description="\n".join(f"{numeros[i]} {o}" for i, o in enumerate(opcoes)),
        color=0x5865F2,
    )
    msg = await channel.send(embed=embed)
    for i in range(len(opcoes)):
        await msg.add_reaction(numeros[i])


def _resumo_conteudo(conteudo: str, limite: int = 180) -> str:
    c = conteudo.replace("`", "'").replace("\n", " ")
    return c if len(c) <= limite else c[:limite] + "…"


async def _tool_gerar_qrcode(channel: discord.TextChannel, arg: str, ctx: dict):
    conteudo = arg.strip()
    conteudo, aviso = _corrigir_pix(conteudo, ctx.get("texto_usuario", ""))
    try:
        png = await asyncio.to_thread(gerar_qrcode_png, conteudo)
    except ValueError as e:
        return await channel.send(f"❌ {e}", allowed_mentions=NO_MENTIONS)
    texto = f"📱 **QR Code** de `{_resumo_conteudo(conteudo)}`"
    if aviso:
        texto += f"\n{aviso}"
    await channel.send(content=texto, file=discord.File(io.BytesIO(png), filename="qrcode.png"),
                       allowed_mentions=NO_MENTIONS)


async def _tool_gerar_barcode(channel: discord.TextChannel, arg: str, ctx: dict):
    conteudo = arg.strip()
    try:
        png, tipo = await asyncio.to_thread(gerar_barcode_png, conteudo)
    except ValueError as e:
        return await channel.send(f"❌ {e}", allowed_mentions=NO_MENTIONS)
    await channel.send(
        content=f"🏷️ **Código de barras** ({tipo}) de `{_resumo_conteudo(conteudo)}`",
        file=discord.File(io.BytesIO(png), filename="barcode.png"),
        allowed_mentions=NO_MENTIONS,
    )


PESQUISA_SYSTEM = (
    "Você é um assistente de pesquisa na internet. Use a ferramenta de busca para responder com informações "
    "atuais e confiáveis. Responda em português do Brasil, de forma objetiva e organizada, com no máximo "
    "~1500 caracteres. Não invente: se não achar, diga. Termine com até 5 fontes, uma por linha, no formato "
    "`• título — URL completa`."
)


async def _tool_pesquisar(channel: discord.TextChannel, arg: str, ctx: dict):
    consulta = " ".join(arg.split())[:300]
    if not consulta:
        return await channel.send("❌ Pesquisa vazia.", allowed_mentions=NO_MENTIONS)

    link = (ctx.get("extra") or "").strip()
    if link and not URL_REGEX.match(link):
        link = ""                                   # link inválido → pesquisa geral

    pedido = f"Pesquise na internet: {consulta}"
    if link:
        pedido += f"\n\nAbra e leia esta página e use-a como fonte principal: {link}"

    async with channel.typing():
        resposta, erro = await _chamar_ia(
            [{"role": "system", "content": PESQUISA_SYSTEM}, {"role": "user", "content": pedido}],
            extra={"tools": [{"type": "browser_search"}], "tool_choice": "required", "max_tokens": 3072},
            timeout=100,
        )
    if erro:
        return await channel.send(erro, allowed_mentions=NO_MENTIONS)

    embed = discord.Embed(title=f"🔎 {consulta[:240]}", description=resposta[:4000], color=0x5865F2)
    if link:
        embed.add_field(name="Link analisado", value=link[:1000], inline=False)
    embed.set_footer(text="Resultado de pesquisa na internet — confira as fontes")
    await channel.send(embed=embed, allowed_mentions=NO_MENTIONS)

    # a IA "lembra" o que foi pesquisado, pra perguntas de acompanhamento
    sessao = ctx.get("sessao")
    if sessao is not None:
        sessao.historico.append({"role": "assistant",
                                 "content": f"[Resultado da pesquisa \"{consulta}\"]\n{resposta[:1500]}"})


TOOLS = {
    "gerar-imagem": _tool_gerar_imagem,
    "criar-codigo": _tool_criar_codigo,
    "enquete": _tool_enquete,
    "gerar-qrcode": _tool_gerar_qrcode,
    "gerar-barcode": _tool_gerar_barcode,
    "pesquisar": _tool_pesquisar,
}

TOOLS_INFO = [
    ("🎨 Gerar imagem", "{gerar-imagem <um gato fofo>}",
     "Gera uma imagem a partir da descrição. Ex: “gera uma imagem de um dragão azul”."),
    ("📄 Criar código", "{criar-codigo <bot.py>}",
     "Manda o código da resposta como arquivo anexado. Ex: “faz um script python e me manda em arquivo”."),
    ("📊 Enquete", "{enquete <Pergunta | Opção 1 | Opção 2>}",
     "Cria uma enquete no canal (2 a 10 opções). Ex: “cria uma enquete de pizza x hambúrguer”."),
    ("📱 Gerar QR Code", "{gerar-qrcode <https://site.com>}",
     "QR Code de qualquer link ou texto (Pix copia e cola, Wi-Fi…). Ex: “faz um qrcode do meu pix: 0002…”."),
    ("🏷️ Gerar código de barras", "{gerar-barcode <123456789>}",
     "Código de barras (Code 128). Com 44 dígitos vira código de boleto (ITF). Máx. 80 caracteres, só ASCII."),
    ("🔎 Pesquisar na internet", "{pesquisar <texto>[link]}",
     "Pesquisa na web e responde com fontes. O `[link]` é opcional: se enviado, a página é usada como fonte principal. "
     "Ex: “pesquisa a cotação do dólar hoje”."),
]


# ─────────────────────────────────────────────────────────────────────────────
# COG
# ─────────────────────────────────────────────────────────────────────────────

class IAChat(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.sessoes: dict[int, Sessao] = {}   # channel_id -> Sessao (só RAM)

    async def cog_load(self):
        self.limpeza.start()

    async def cog_unload(self):
        self.limpeza.cancel()

    # ── ciclo de vida ────────────────────────────────────────────────────────

    def _restaurar_sessoes(self):
        """Reencontra canais de IA (pelo tópico) depois de um restart do bot."""
        for guild in self.bot.guilds:
            for ch in guild.text_channels:
                topico = ch.topic or ""
                if not topico.startswith(TOPIC_PREFIX) or ch.id in self.sessoes:
                    continue
                try:
                    owner_id = int(topico[len(TOPIC_PREFIX):].split()[0])
                except (ValueError, IndexError):
                    continue
                # recomeça o relógio: se ninguém falar, apaga em 10 min
                self.sessoes[ch.id] = Sessao(guild.id, ch.id, owner_id)

    @tasks.loop(seconds=30)
    async def limpeza(self):
        agora = time.time()
        for sessao in list(self.sessoes.values()):
            canal = self.bot.get_channel(sessao.channel_id)
            if canal is None:
                # Canal sumiu (apagado na mão). Se o servidor nem está em cache, mantém.
                if self.bot.get_guild(sessao.guild_id) is not None:
                    self.sessoes.pop(sessao.channel_id, None)
                continue

            if (agora - sessao.ultima) >= INATIVIDADE_SEGUNDOS and not sessao.lock.locked():
                self.sessoes.pop(sessao.channel_id, None)
                try:
                    await canal.delete(reason="Crystal IA: canal inativo por 10 minutos")
                except discord.HTTPException:
                    pass

    @limpeza.before_loop
    async def _antes_da_limpeza(self):
        await self.bot.wait_until_ready()
        self._restaurar_sessoes()

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        self.sessoes.pop(channel.id, None)

    def _sessao_do_usuario(self, guild_id: int, user_id: int) -> Sessao | None:
        for s in self.sessoes.values():
            if s.guild_id == guild_id and s.owner_id == user_id:
                return s
        return None

    # ── comandos ─────────────────────────────────────────────────────────────

    @commands.hybrid_group(
        name="ia",
        description="「 IA 」Converse com a IA em um canal privado.",
        invoke_without_command=True,
        with_app_command=True,
    )
    @not_banned()
    @commands.guild_only()
    async def ia(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🤖 Crystal IA",
            description=(
                "`/ia criar` — Cria um canal privado para conversar com a IA\n"
                "`/ia excluir` — Apaga o seu canal de IA\n"
                "`/ia tools` — Mostra as ferramentas da IA\n\n"
                "Canais sem mensagens por **10 minutos** são apagados automaticamente.\n\n"
                "💎 Recurso exclusivo de servidores com **Premium de Servidor**."
            ),
            color=0x5865F2,
        )
        await ctx.reply(embed=embed, ephemeral=True, mention_author=False)

    # /ia criar ---------------------------------------------------------------

    @ia.command(name="criar", description="「 IA 」Cria um canal privado para conversar com a IA.")
    @not_banned()
    @commands.guild_only()
    @commands.cooldown(1, 20, commands.BucketType.user)
    async def ia_criar(self, ctx: commands.Context):
        if not await is_server_premium(ctx.guild.id):
            return await ctx.reply(MSG_SEM_PREMIUM, ephemeral=True, mention_author=False)

        if not os.getenv("GROQ_API_KEY"):
            return await ctx.reply("❌ A IA não está configurada neste bot.", ephemeral=True, mention_author=False)

        guild, autor = ctx.guild, ctx.author

        existente = self._sessao_do_usuario(guild.id, autor.id)
        if existente:
            canal = guild.get_channel(existente.channel_id)
            if canal:
                return await ctx.reply(f"Você já tem um canal de IA: {canal.mention}\nUse `/ia excluir` para apagá-lo.",
                                       ephemeral=True, mention_author=False)
            self.sessoes.pop(existente.channel_id, None)

        if sum(1 for s in self.sessoes.values() if s.guild_id == guild.id) >= MAX_CANAIS_POR_SERVIDOR:
            return await ctx.reply("⚠️ Este servidor já atingiu o limite de canais de IA abertos. Tente mais tarde.",
                                   ephemeral=True, mention_author=False)

        await ctx.defer(ephemeral=True)

        acesso = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            autor: acesso,
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True,
                embed_links=True, attach_files=True, manage_channels=True, add_reactions=True,
            ),
        }
        nome = f"ia-{_slug(autor.display_name) or str(autor.id)[-4:]}"
        topico = f"{TOPIC_PREFIX}{autor.id} • Canal privado de IA — apagado após 10 min sem mensagens."

        canal = None
        categoria = getattr(ctx.channel, "category", None)
        for cat in ([categoria, None] if categoria else [None]):
            try:
                canal = await guild.create_text_channel(
                    nome, category=cat, overwrites=overwrites, topic=topico,
                    reason=f"Crystal IA: canal privado de {autor} ({autor.id})",
                )
                break
            except discord.Forbidden:
                continue
            except discord.HTTPException as e:
                return await ctx.reply(f"❌ Não consegui criar o canal: {e}", ephemeral=True, mention_author=False)

        if canal is None:
            return await ctx.reply("❌ Preciso da permissão **Gerenciar Canais** para criar o seu canal de IA.",
                                   ephemeral=True, mention_author=False)

        self.sessoes[canal.id] = Sessao(guild.id, canal.id, autor.id)

        embed = discord.Embed(
            title="🤖 Canal de IA",
            description=(
                f"Oi, {autor.mention}! Só **você** e eu enxergamos este canal. Escreva qualquer coisa e eu respondo.\n\n"
                "• Sem mensagens por **10 minutos** → o canal é apagado sozinho\n"
                "• Nada fica salvo: quando o canal fecha, a conversa some\n"
                "• `/ia tools` mostra o que eu sei fazer (imagens, códigos, enquetes…)\n"
                "• `/ia excluir` apaga o canal agora"
            ),
            color=0x5865F2,
        )
        await canal.send(content=autor.mention, embed=embed,
                         allowed_mentions=discord.AllowedMentions(users=[autor]))
        await ctx.reply(f"✅ Canal criado: {canal.mention}", ephemeral=True, mention_author=False)

    # /ia excluir -------------------------------------------------------------

    @ia.command(name="excluir", description="「 IA 」Exclui o seu canal de IA.")
    @not_banned()
    @commands.guild_only()
    async def ia_excluir(self, ctx: commands.Context):
        atual = self.sessoes.get(ctx.channel.id)
        if atual:
            if atual.owner_id != ctx.author.id and not ctx.author.guild_permissions.manage_channels:
                return await ctx.reply("❌ Só o dono deste canal (ou quem tem **Gerenciar Canais**) pode apagá-lo.",
                                       ephemeral=True, mention_author=False)
            alvo = atual
        else:
            alvo = self._sessao_do_usuario(ctx.guild.id, ctx.author.id)

        if not alvo:
            return await ctx.reply("Você não tem nenhum canal de IA neste servidor. Use `/ia criar`.",
                                   ephemeral=True, mention_author=False)

        canal = ctx.guild.get_channel(alvo.channel_id)
        self.sessoes.pop(alvo.channel_id, None)
        if canal is None:
            return await ctx.reply("Seu canal de IA já não existe mais.", ephemeral=True, mention_author=False)

        try:
            await ctx.reply("🗑️ Apagando o canal de IA…", ephemeral=True, mention_author=False)
        except discord.HTTPException:
            pass
        try:
            await canal.delete(reason=f"Crystal IA: apagado por {ctx.author} ({ctx.author.id})")
        except discord.Forbidden:
            try:
                await ctx.send("❌ Não tenho permissão para apagar esse canal (**Gerenciar Canais**).")
            except discord.HTTPException:
                pass

    # /ia tools ---------------------------------------------------------------

    @ia.command(name="tools", description="「 IA 」Mostra as ferramentas (tools) da IA.")
    @not_banned()
    @commands.guild_only()
    async def ia_tools(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🛠️ Ferramentas da IA",
            description=(
                "Dentro do seu canal de IA é só pedir em linguagem normal — a IA usa a ferramenta certa sozinha. "
                "Por trás, ela escreve a tag no formato `{ferramenta <conteúdo>}` (o conteúdo vai **entre `<` e `>`**)."
            ),
            color=0x5865F2,
        )
        for titulo, formato, desc in TOOLS_INFO:
            embed.add_field(name=titulo, value=f"`{formato}`\n{desc}", inline=False)
        embed.set_footer(text="Crie seu canal com /ia criar")
        await ctx.reply(embed=embed, ephemeral=True, mention_author=False)

    # ── conversa no canal ────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        sessao = self.sessoes.get(message.channel.id)
        if not sessao or message.author.id != sessao.owner_id:
            return

        texto = (message.content or "").strip()
        if not texto:
            return

        # Deixa comandos (ex: `*ia excluir`) passarem sem virar pergunta pra IA
        ctx = await self.bot.get_context(message)
        if ctx.valid:
            return

        # O Premium do servidor pode ter expirado com o canal aberto
        if not await is_server_premium(message.guild.id):
            self.sessoes.pop(message.channel.id, None)
            try:
                await message.channel.send(MSG_SEM_PREMIUM + "\n\nEste canal será apagado.")
                await asyncio.sleep(5)
                await message.channel.delete(reason="Crystal IA: servidor sem Premium")
            except discord.HTTPException:
                pass
            return

        sessao.ultima = time.time()

        if sessao.fila >= MAX_FILA:
            try:
                await message.add_reaction("⏳")
            except discord.HTTPException:
                pass
            return

        sessao.fila += 1
        try:
            async with sessao.lock:
                await self._responder(message, sessao, texto[:4000])
        finally:
            sessao.fila -= 1
            sessao.ultima = time.time()

    async def _responder(self, message: discord.Message, sessao: Sessao, texto: str):
        canal = message.channel
        mensagens = [{"role": "system", "content": SYSTEM_PROMPT}, *sessao.historico,
                     {"role": "user", "content": texto}]

        async with canal.typing():
            resposta, erro = await _chamar_ia(mensagens)

        if erro:
            return await canal.send(erro, allowed_mentions=NO_MENTIONS)

        sessao.historico.append({"role": "user", "content": texto})
        sessao.historico.append({"role": "assistant", "content": resposta})

        await self._entregar(canal, resposta, sessao, texto)

    async def _entregar(self, canal: discord.TextChannel, resposta: str,
                        sessao: Sessao | None = None, texto_usuario: str = ""):
        # 1) blocos de código e suas posições (tags dentro de código são ignoradas)
        blocos_regex = list(CODE_BLOCK_REGEX.finditer(resposta))
        spans = [(m.start(), m.end()) for m in blocos_regex]
        dentro = lambda pos: any(a <= pos < b for a, b in spans)

        # 2) tags de ferramenta fora de blocos de código
        # (tag entre crases, ex: `{gerar-imagem <x>}`, é só um exemplo no texto — não executa)
        chamadas = [m for m in TOOL_REGEX.finditer(resposta)
                    if not dentro(m.start()) and resposta[max(0, m.start() - 1):m.start()] != "`"]
        chamadas = [m for m in chamadas if m.group(1).lower() in TOOLS]
        vistas_pesquisa = False
        filtradas = []
        for m in chamadas:                       # no máx. 1 pesquisa por resposta (custa caro)
            if m.group(1).lower() == "pesquisar":
                if vistas_pesquisa:
                    continue
                vistas_pesquisa = True
            filtradas.append(m)
        todas_as_tags = chamadas                 # todas somem do texto, mesmo as acima do limite
        chamadas = filtradas[:MAX_TOOLS_POR_RESPOSTA]

        # 3) k-ésimo {criar-codigo} ↔ k-ésimo bloco; os blocos usados saem do texto visível
        qtd_codigo = sum(1 for m in chamadas if m.group(1).lower() == "criar-codigo")
        usados = blocos_regex[:qtd_codigo]

        remover = [(m.start(), m.end()) for m in todas_as_tags] + [(m.start(), m.end()) for m in usados]
        visivel, cursor = [], 0
        for a, b in sorted(remover):
            visivel.append(resposta[cursor:a])
            cursor = max(cursor, b)
        visivel.append(resposta[cursor:])
        texto = re.sub(r"\n{3,}", "\n\n", "".join(visivel)).strip()

        for parte in _dividir_mensagem(texto):
            await canal.send(parte, allowed_mentions=NO_MENTIONS)

        ctx = {
            "blocos_codigo": [(m.group(1), m.group(2)) for m in blocos_regex],
            "indice_codigo": 0,
            "sessao": sessao,
            "texto_usuario": texto_usuario,
        }
        for m in chamadas:
            ctx["extra"] = m.group(3)
            try:
                await TOOLS[m.group(1).lower()](canal, m.group(2).strip(), ctx)
            except discord.HTTPException as e:
                print(f"[ia] tool {m.group(1)} falhou: {e!r}", flush=True)
                try:
                    await canal.send("❌ Não consegui executar essa ferramenta.", allowed_mentions=NO_MENTIONS)
                except discord.HTTPException:
                    pass


async def setup(bot: commands.Bot):
    await bot.add_cog(IAChat(bot))
