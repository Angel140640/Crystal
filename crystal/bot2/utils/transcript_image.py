"""
Gera uma imagem PNG (visual de chat do Discord) de uma mensagem, usando a lib
chat-exporter — pra anexar nos Logs de Moderação (mensagem editada/apagada)
em vez de só texto cru.

Como funciona:
  1. chat_exporter.raw_export monta um HTML no estilo do chat do Discord
     (avatar, nick, cor do cargo, embeds, anexos...) a partir da(s)
     mensagem(ns) passada(s). Isso é puro texto, não precisa de navegador.
  2. Esse HTML é convertido pra PNG chamando um binário externo de
     "html -> imagem" (padrão: `wkhtmltoimage`, configurável pela env
     HTML_RENDER_BIN) num subprocesso.

Se a lib chat-exporter não estiver instalada, ou o binário renderizador não
existir no PATH do sistema (bem provável em instalações no Termux que não
tiverem esse programa — não é algo que dá pra garantir que existe em todo
lugar), ou a renderização falhar por qualquer motivo, `gerar_imagem_mensagens`
retorna None — quem chama deve continuar só com o embed de texto normal
(mesmo padrão de fallback que `cogs/ticket.py` já usa pro transcript de
ticket em HTML).
"""
from __future__ import annotations

import asyncio
import io
import os
import shutil
import tempfile
import traceback

import discord

try:
    import chat_exporter
except ImportError:
    chat_exporter = None

# Pode trocar o renderizador setando essa env (ex.: outro binário compatível
# com a CLI do wkhtmltoimage, ou um wrapper que fale com um serviço remoto).
HTML_RENDER_BIN = os.getenv("HTML_RENDER_BIN", "wkhtmltoimage")
RENDER_WIDTH = 700
RENDER_TIMEOUT = 20  # segundos


def renderer_disponivel() -> bool:
    """True se existir um binário renderizador utilizável no PATH."""
    return shutil.which(HTML_RENDER_BIN) is not None


async def _html_para_png(html: str) -> bytes | None:
    if not renderer_disponivel():
        return None
    with tempfile.TemporaryDirectory() as tmp:
        html_path = os.path.join(tmp, "transcript.html")
        png_path = os.path.join(tmp, "transcript.png")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html)
        try:
            proc = await asyncio.create_subprocess_exec(
                HTML_RENDER_BIN, "--quiet", "--format", "png",
                "--width", str(RENDER_WIDTH),
                "--disable-smart-width",
                "--load-error-handling", "ignore",
                "--load-media-error-handling", "ignore",
                html_path, png_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=RENDER_TIMEOUT)
        except Exception:
            traceback.print_exc()
            return None
        if not os.path.exists(png_path) or os.path.getsize(png_path) == 0:
            return None
        with open(png_path, "rb") as f:
            return f.read()


async def gerar_imagem_mensagens(
    channel: "discord.abc.Messageable",
    mensagens: list,
    guild: "discord.Guild",
    bot=None,
    nome_arquivo: str = "log.png",
) -> "discord.File | None":
    """Gera um discord.File PNG (visual de chat do Discord) com as
    `mensagens` dadas (uma lista, geralmente com 1 mensagem só — a que
    disparou o log). Retorna None se algo não estiver disponível/der
    errado; quem chama deve seguir só com o embed de texto nesse caso."""
    if chat_exporter is None or not mensagens:
        return None
    try:
        html = await chat_exporter.raw_export(
            channel, mensagens, tz_info="America/Sao_Paulo", guild=guild, bot=bot,
            military_time=True, fancy_times=False, support_dev=False,
        )
    except Exception:
        traceback.print_exc()
        return None
    if not html:
        return None

    png_bytes = await _html_para_png(html)
    if not png_bytes:
        return None
    return discord.File(io.BytesIO(png_bytes), filename=nome_arquivo)
