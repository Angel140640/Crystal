"""
Cog: Apps de mensagem (botão direito numa mensagem → Apps)

  🎙️ Transcrever áudio   — transcreve áudios / mensagens de voz numa embed (Whisper)
  ⬇️ Baixar áudio         — devolve o(s) arquivo(s) de áudio da mensagem para você
  🔎 OCR                  — lê o texto de uma imagem; um menu na resposta permite
                            escolher o idioma e refazer a leitura

Usa GROQ_API_KEY (Whisper large-v3-turbo + modelo de visão); se não houver,
tenta OPENAI_API_KEY (whisper-1 + gpt-4o-mini). Respostas são só suas (efêmeras),
com botão para compartilhar no canal.
"""
import asyncio
import base64
import io
import os
import time

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from utils.base_view import CrystalView
from utils.http import sessao_http

EXT_AUDIO = (".ogg", ".oga", ".opus", ".mp3", ".wav", ".m4a", ".aac", ".flac", ".webm", ".mp4", ".mov", ".mkv", ".mpeg", ".mpga")
EXT_IMAGEM = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
LIMITE_AUDIO = 24 * 1024 * 1024          # limite da API de transcrição (25 MB)
LIMITE_IMAGEM = 20 * 1024 * 1024
COOLDOWN = 6.0

IDIOMAS = [
    ("auto", "Automático", None),
    ("pt", "Português", "português"), ("en", "English", "inglês"), ("es", "Español", "espanhol"),
    ("fr", "Français", "francês"), ("de", "Deutsch", "alemão"), ("it", "Italiano", "italiano"),
    ("ja", "日本語", "japonês"), ("zh", "中文", "chinês"), ("ko", "한국어", "coreano"),
    ("ru", "Русский", "russo"), ("ar", "العربية", "árabe"),
]
_NOME_IDIOMA = {c: (n, e) for c, n, e in IDIOMAS}


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════════════
def _eh_audio(a: discord.Attachment) -> bool:
    ct = (a.content_type or "").lower()
    return ct.startswith("audio/") or ct.startswith("video/") or a.filename.lower().endswith(EXT_AUDIO) \
        or getattr(a, "duration", None) is not None


def _eh_imagem(a: discord.Attachment) -> bool:
    return (a.content_type or "").lower().startswith("image/") or a.filename.lower().endswith(EXT_IMAGEM)


def _audios(msg: discord.Message) -> list[discord.Attachment]:
    return [a for a in msg.attachments if _eh_audio(a)]


def _imagens(msg: discord.Message) -> list[tuple[str, str]]:
    """[(url, nome)] — anexos de imagem e imagens dentro de embeds."""
    achados = [(a.url, a.filename) for a in msg.attachments if _eh_imagem(a)]
    for e in msg.embeds:
        for ref in (e.image, e.thumbnail):
            if ref and ref.url and (ref.url, "imagem") not in achados:
                achados.append((ref.url, "imagem"))
    return achados


async def _baixar(url: str, limite: int) -> bytes:
    async with sessao_http() as s:
        async with s.get(url, timeout=aiohttp.ClientTimeout(total=45)) as r:
            if r.status != 200:
                raise RuntimeError(f"não consegui baixar o arquivo (HTTP {r.status}).")
            if r.content_length and r.content_length > limite:
                raise RuntimeError("o arquivo é grande demais.")
            dados = await r.content.read(limite + 1)
            if len(dados) > limite:
                raise RuntimeError("o arquivo é grande demais.")
            return dados


def _chaves():
    return os.getenv("GROQ_API_KEY"), os.getenv("OPENAI_API_KEY")


def _fmt_dur(seg: float | None) -> str:
    if not seg:
        return "?"
    seg = int(round(seg))
    return f"{seg // 60}:{seg % 60:02d}"


async def _transcrever(dados: bytes, nome: str) -> tuple[dict | None, str]:
    groq, openai = _chaves()
    if groq:
        url, modelo, chave = "https://api.groq.com/openai/v1/audio/transcriptions", "whisper-large-v3-turbo", groq
    elif openai:
        url, modelo, chave = "https://api.openai.com/v1/audio/transcriptions", "whisper-1", openai
    else:
        return None, "nenhuma chave de IA configurada (`GROQ_API_KEY` ou `OPENAI_API_KEY`)."
    form = aiohttp.FormData()
    form.add_field("file", dados, filename=nome or "audio.ogg", content_type="application/octet-stream")
    form.add_field("model", modelo)
    form.add_field("response_format", "verbose_json")
    form.add_field("temperature", "0")
    try:
        async with sessao_http() as s:
            async with s.post(url, data=form, headers={"Authorization": f"Bearer {chave}"},
                              timeout=aiohttp.ClientTimeout(total=90)) as r:
                if r.status != 200:
                    corpo = (await r.text())[:300]
                    print(f"[AppsMensagem] transcrição HTTP {r.status}: {corpo}", flush=True)
                    if r.status == 413:
                        return None, "o áudio é grande demais para transcrever."
                    if r.status == 400:
                        return None, "não consegui ler esse áudio (formato não suportado ou arquivo corrompido)."
                    if r.status == 429:
                        return None, "a IA está sobrecarregada agora. Tente de novo em instantes."
                    return None, f"a API de transcrição respondeu com erro {r.status}."
                return await r.json(), ""
    except asyncio.TimeoutError:
        return None, "a transcrição demorou demais. Tente de novo."
    except Exception as e:
        print(f"[AppsMensagem] transcrição falhou: {e!r}", flush=True)
        return None, "falha ao falar com a IA."


def _preparar_imagem(dados: bytes) -> tuple[bytes, str]:
    """Normaliza p/ PNG/JPEG leve (≤ ~2,5 MB e ≤ 2000 px) — roda em thread."""
    from PIL import Image
    im = Image.open(io.BytesIO(dados))
    fmt = (im.format or "").upper()
    if fmt in ("PNG", "JPEG", "WEBP") and len(dados) <= 2_500_000 and max(im.size) <= 2000:
        return dados, {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[fmt]
    im.seek(0)
    im = im.convert("RGB")
    im.thumbnail((2000, 2000))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue(), "image/jpeg"


async def _ocr(dados: bytes, lingua: str) -> tuple[str | None, str]:
    groq, openai = _chaves()
    if groq:
        url, modelo, chave = "https://api.groq.com/openai/v1/chat/completions", "meta-llama/llama-4-scout-17b-16e-instruct", groq
    elif openai:
        url, modelo, chave = "https://api.openai.com/v1/chat/completions", "gpt-4o-mini", openai
    else:
        return None, "nenhuma chave de IA configurada (`GROQ_API_KEY` ou `OPENAI_API_KEY`)."
    try:
        dados, mime = await asyncio.to_thread(_preparar_imagem, dados)
    except Exception:
        return None, "não consegui abrir essa imagem."
    ling = _NOME_IDIOMA.get(lingua, (None, None))[1]
    dica = f" O texto está em {ling}." if ling else ""
    prompt = (
        "Faça OCR desta imagem: transcreva TODO o texto visível, exatamente como está escrito, "
        "na ordem de leitura, preservando as quebras de linha." + dica +
        " Não traduza, não resuma, não explique e não adicione comentários. "
        "Se não houver nenhum texto legível, responda exatamente: [SEM TEXTO]"
    )
    payload = {
        "model": modelo, "temperature": 0, "max_tokens": 2500,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(dados).decode()}"}},
        ]}],
    }
    try:
        async with sessao_http() as s:
            async with s.post(url, json=payload, headers={"Authorization": f"Bearer {chave}"},
                              timeout=aiohttp.ClientTimeout(total=60)) as r:
                if r.status != 200:
                    print(f"[AppsMensagem] OCR HTTP {r.status}: {(await r.text())[:300]}", flush=True)
                    if r.status == 429:
                        return None, "a IA está sobrecarregada agora. Tente de novo em instantes."
                    return None, f"a API de visão respondeu com erro {r.status}."
                j = await r.json()
        texto = (j["choices"][0]["message"].get("content") or "").strip()
    except asyncio.TimeoutError:
        return None, "a leitura demorou demais. Tente de novo."
    except Exception as e:
        print(f"[AppsMensagem] OCR falhou: {e!r}", flush=True)
        return None, "falha ao falar com a IA."
    if not texto or texto.upper().startswith("[SEM TEXTO]"):
        return "", ""
    return texto, ""


def _embed_texto(titulo: str, cor: discord.Color, texto: str, original: discord.Message, rodape: str,
                 bloco: bool = False) -> tuple[discord.Embed, discord.File | None]:
    arquivo = None
    corpo = texto.replace("```", "'''") if bloco else texto
    limite = 3900
    if len(corpo) > limite:
        arquivo = discord.File(io.BytesIO(texto.encode("utf-8")), filename="texto-completo.txt")
        corpo = corpo[:limite].rsplit(" ", 1)[0] + "…\n\n*(texto completo no arquivo anexo)*"
    e = discord.Embed(title=titulo, description=f"```\n{corpo}\n```" if bloco and arquivo is None else corpo, color=cor)
    e.add_field(name="Mensagem", value=f"[Ir para a original]({original.jump_url}) • {original.author.mention}", inline=False)
    e.set_footer(text=rodape)
    return e, arquivo


# ══════════════════════════════════════════════════════════════════════════════
# VIEWS
# ══════════════════════════════════════════════════════════════════════════════
class _Base(CrystalView):
    def __init__(self, dono: discord.abc.User, original: discord.Message):
        super().__init__(timeout=300)
        self.dono, self.original = dono, original
        self.compartilhado = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.dono.id:
            await interaction.response.send_message("❌ Só quem usou o app pode mexer aqui.", ephemeral=True)
            return False
        return True

    def _atual(self) -> tuple[discord.Embed, discord.File | None]:
        raise NotImplementedError

    @discord.ui.button(label="Compartilhar no canal", emoji="📢", style=discord.ButtonStyle.secondary, row=1)
    async def compartilhar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.compartilhado:
            return await interaction.response.send_message("📢 Já compartilhado.", ephemeral=True)
        embed, arquivo = self._atual()
        embed.set_footer(text=f"{embed.footer.text} • pedido por {interaction.user.display_name}")
        try:
            kw = {"embed": embed, "mention_author": False}
            if arquivo:
                kw["file"] = arquivo
            await self.original.reply(**kw)
        except discord.HTTPException:
            return await interaction.response.send_message("❌ Não consegui postar neste canal.", ephemeral=True)
        self.compartilhado = True
        button.disabled = True
        await interaction.response.edit_message(view=self)


class TranscricaoView(_Base):
    def __init__(self, dono, original, embed, arquivo_bytes):
        super().__init__(dono, original)
        self.embed, self.arquivo_bytes = embed, arquivo_bytes

    def _atual(self):
        arq = discord.File(io.BytesIO(self.arquivo_bytes), filename="texto-completo.txt") if self.arquivo_bytes else None
        return self.embed.copy(), arq


class OcrView(_Base):
    def __init__(self, dono, original, imagem: bytes, lingua: str, cog: "AppsMensagem"):
        super().__init__(dono, original)
        self.imagem, self.lingua, self.cog = imagem, lingua, cog
        self.embed: discord.Embed | None = None
        self.texto = ""
        self.select_idioma.options = [
            discord.SelectOption(label=n, value=c, default=(c == lingua), emoji="🌐" if c == "auto" else None)
            for c, n, _ in IDIOMAS
        ]

    def _atual(self):
        e, arq = _embed_texto("🔎 Texto da imagem (OCR)", discord.Color.teal(), self.texto, self.original,
                              f"Idioma: {_NOME_IDIOMA[self.lingua][0]} • leitura por IA, confira o resultado", bloco=True)
        return e, arq

    @discord.ui.select(placeholder="🌐 Idioma do texto (opcional) — refaz a leitura", row=0, min_values=1, max_values=1,
                       options=[discord.SelectOption(label="Automático", value="auto")])
    async def select_idioma(self, interaction: discord.Interaction, select: discord.ui.Select):
        if not self.cog.pode(interaction.user.id):
            return await interaction.response.send_message("⏳ Calma! Aguarde alguns segundos.", ephemeral=True)
        self.lingua = select.values[0]
        for o in select.options:
            o.default = o.value == self.lingua
        await interaction.response.defer()
        async with self.cog.sem:
            texto, erro = await _ocr(self.imagem, self.lingua)
        if erro:
            return await interaction.followup.send(f"❌ Não consegui ler a imagem: {erro}", ephemeral=True)
        await self.aplicar(interaction, texto)

    async def aplicar(self, interaction: discord.Interaction, texto: str):
        self.texto = texto or "Nenhum texto encontrado nesta imagem."
        embed, arq = self._atual()
        kw = {"embed": embed, "view": self}
        if arq:
            kw["attachments"] = [arq]
        else:
            kw["attachments"] = []
        await interaction.edit_original_response(**kw)


# ══════════════════════════════════════════════════════════════════════════════
# COG
# ══════════════════════════════════════════════════════════════════════════════
class AppsMensagem(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.sem = asyncio.Semaphore(2)
        self._ultimo: dict[int, float] = {}
        self.menus = [
            app_commands.ContextMenu(name="🎙️ Transcrever áudio", callback=self.transcrever_audio),
            app_commands.ContextMenu(name="⬇️ Baixar áudio", callback=self.baixar_audio),
            app_commands.ContextMenu(name="🔎 OCR (texto da imagem)", callback=self.ocr_imagem),
        ]
        for m in self.menus:
            bot.tree.add_command(m)

    async def cog_unload(self):
        for m in self.menus:
            self.bot.tree.remove_command(m.name, type=m.type)

    def pode(self, user_id: int) -> bool:
        agora = time.monotonic()
        if agora - self._ultimo.get(user_id, 0) < COOLDOWN:
            return False
        self._ultimo[user_id] = agora
        if len(self._ultimo) > 500:
            self._ultimo = {k: v for k, v in self._ultimo.items() if agora - v < COOLDOWN}
        return True

    # ── 🎙️ transcrever ───────────────────────────────────────────────────
    async def transcrever_audio(self, interaction: discord.Interaction, message: discord.Message):
        audios = _audios(message)
        if not audios:
            return await interaction.response.send_message("❌ Essa mensagem não tem nenhum áudio.", ephemeral=True)
        if not self.pode(interaction.user.id):
            return await interaction.response.send_message("⏳ Calma! Aguarde alguns segundos.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        anexo = audios[0]
        if anexo.size > LIMITE_AUDIO:
            return await interaction.followup.send("❌ Esse áudio passa de 24 MB — grande demais para transcrever.", ephemeral=True)
        async with self.sem:
            try:
                dados = await _baixar(anexo.url, LIMITE_AUDIO)
            except Exception as e:
                return await interaction.followup.send(f"❌ {e}", ephemeral=True)
            resp, erro = await _transcrever(dados, anexo.filename)
        if erro:
            return await interaction.followup.send(f"❌ Não consegui transcrever: {erro}", ephemeral=True)
        texto = (resp.get("text") or "").strip()
        if not texto:
            return await interaction.followup.send("🔇 Não encontrei fala nesse áudio.", ephemeral=True)
        idioma = (resp.get("language") or "").strip()
        dur = resp.get("duration") or getattr(anexo, "duration", None)
        rodape = f"Duração: {_fmt_dur(dur)}" + (f" • Idioma: {idioma}" if idioma else "") + " • transcrição por IA, pode conter erros"
        embed, arquivo = _embed_texto("🎙️ Transcrição do áudio", discord.Color.blurple(), texto, message, rodape)
        view = TranscricaoView(interaction.user, message, embed, texto.encode("utf-8") if arquivo else None)
        kw = {"embed": embed, "view": view, "ephemeral": True}
        if arquivo:
            kw["file"] = arquivo
        await interaction.followup.send(**kw)

    # ── ⬇️ baixar ────────────────────────────────────────────────────────
    async def baixar_audio(self, interaction: discord.Interaction, message: discord.Message):
        audios = _audios(message)
        if not audios:
            return await interaction.response.send_message("❌ Essa mensagem não tem nenhum áudio.", ephemeral=True)
        if not self.pode(interaction.user.id):
            return await interaction.response.send_message("⏳ Calma! Aguarde alguns segundos.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        limite = (interaction.guild.filesize_limit if interaction.guild else 10 * 1024 * 1024) - 64 * 1024
        arquivos, links, usado = [], [], 0
        async with self.sem:
            for a in audios[:5]:
                if usado + a.size > limite:
                    links.append(f"[{a.filename}]({a.url})")
                    continue
                try:
                    dados = await _baixar(a.url, limite)
                except Exception:
                    links.append(f"[{a.filename}]({a.url})")
                    continue
                usado += len(dados)
                nome = a.filename
                if nome.lower() == "voice-message.ogg":
                    nome = f"mensagem-de-voz-{message.id}.ogg"
                arquivos.append(discord.File(io.BytesIO(dados), filename=nome))
        texto = f"🎧 Áudio de {message.author.mention}:"
        if links:
            texto += "\n⚠️ Grande demais para reenviar aqui — baixe pelo link: " + " • ".join(links)
        if not arquivos and not links:
            return await interaction.followup.send("❌ Não consegui baixar o áudio.", ephemeral=True)
        await interaction.followup.send(texto, files=arquivos, ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())

    # ── 🔎 OCR ────────────────────────────────────────────────────────────
    async def ocr_imagem(self, interaction: discord.Interaction, message: discord.Message):
        imagens = _imagens(message)
        if not imagens:
            return await interaction.response.send_message("❌ Essa mensagem não tem nenhuma imagem.", ephemeral=True)
        if not self.pode(interaction.user.id):
            return await interaction.response.send_message("⏳ Calma! Aguarde alguns segundos.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        url, _ = imagens[0]
        async with self.sem:
            try:
                dados = await _baixar(url, LIMITE_IMAGEM)
            except Exception as e:
                return await interaction.followup.send(f"❌ {e}", ephemeral=True)
            texto, erro = await _ocr(dados, "auto")
        if erro:
            return await interaction.followup.send(f"❌ Não consegui ler a imagem: {erro}", ephemeral=True)
        view = OcrView(interaction.user, message, dados, "auto", self)
        view.texto = texto or "Nenhum texto encontrado nesta imagem."
        embed, arquivo = view._atual()
        kw = {"embed": embed, "view": view, "ephemeral": True}
        if arquivo:
            kw["file"] = arquivo
        await interaction.followup.send(**kw)


async def setup(bot: commands.Bot):
    await bot.add_cog(AppsMensagem(bot))
