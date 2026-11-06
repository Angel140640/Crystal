"""
Mensagens automáticas.

A configuração é feita 100% pela dashboard (aba "Mensagens Automáticas") — este
cog só executa o agendamento. Cada mensagem pode ser:
  • modo "text"  → só texto
  • modo "embed" → só embed
  • modo "both"  → texto + embed na mesma mensagem

Compatível com as mensagens antigas (campos `conteudo` + `cor`), que continuam
saindo como embed.
"""
import datetime

import discord
from discord.ext import commands, tasks

from utils.db import MensagemRepository


def _cor(valor, padrao=None) -> discord.Color:
    padrao = padrao or discord.Color.blurple()
    if not valor:
        return padrao
    try:
        return discord.Color.from_str(str(valor))
    except ValueError:
        return padrao


def montar_envio(msg: dict) -> tuple[str | None, discord.Embed | None]:
    """(texto, embed) prontos para `canal.send(content=..., embed=...)`."""
    modo = msg.get("modo") or "embed"
    texto = (msg.get("texto") or "").strip() or None
    dados = msg.get("embed")
    if dados is None:                                   # formato antigo
        dados = {"title": msg.get("nome"), "description": msg.get("conteudo"), "color": msg.get("cor")}

    embed = None
    if modo in ("embed", "both"):
        titulo = (dados.get("title") or "")[:256] or None
        desc = (dados.get("description") or "")[:4000] or None
        if titulo or desc or dados.get("image") or dados.get("thumbnail"):
            embed = discord.Embed(title=titulo, description=desc, color=_cor(dados.get("color")))
            if dados.get("footer"):
                embed.set_footer(text=str(dados["footer"])[:2048])
            if dados.get("thumbnail"):
                embed.set_thumbnail(url=dados["thumbnail"])
            if dados.get("image"):
                embed.set_image(url=dados["image"])
    if modo == "embed":
        texto = None
    if modo == "text" and not texto:
        texto = "​"                                # nunca envia vazio
    if not texto and not embed:
        texto = msg.get("conteudo") or msg.get("nome") or "​"
    return texto, embed


async def enviar_mensagem(bot: commands.Bot, msg: dict) -> tuple[bool, str]:
    guild = bot.get_guild(msg.get("guild_id"))
    if not guild:
        return False, "O bot não está neste servidor."
    canal = guild.get_channel(msg.get("canal_id") or 0)
    if not canal:
        return False, "Canal não encontrado."
    texto, embed = montar_envio(msg)
    try:
        await canal.send(content=texto, embed=embed)
    except discord.HTTPException as e:
        return False, f"Não consegui enviar: {e}"
    return True, "ok"


class MensagensAuto(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.loop_mensagens.start()

    def cog_unload(self):
        self.loop_mensagens.cancel()

    @tasks.loop(minutes=1)
    async def loop_mensagens(self):
        agora = discord.utils.utcnow()
        for mensagem in await MensagemRepository.listar_ativas():
            ultimo_envio = mensagem.get("ultimo_envio")
            intervalo = mensagem.get("intervalo", 60)
            if ultimo_envio:
                try:
                    ultimo = datetime.datetime.fromisoformat(str(ultimo_envio))
                    if ultimo.tzinfo is None:
                        ultimo = ultimo.replace(tzinfo=datetime.timezone.utc)
                    if (agora - ultimo).total_seconds() / 60 < intervalo:
                        continue
                except Exception:
                    pass

            if not self.bot.get_guild(mensagem.get("guild_id")):
                continue
            ok, motivo = await enviar_mensagem(self.bot, mensagem)
            if not ok:
                print(f"[AutoMensagens] {mensagem.get('nome')}: {motivo}")
                continue
            await MensagemRepository.atualizar(
                mensagem["guild_id"], mensagem["nome"], {"ultimo_envio": agora.isoformat()}
            )

    @loop_mensagens.before_loop
    async def _antes_loop(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(MensagensAuto(bot))
