"""
drops.py
Cog de DROPS automáticos de rubis (estilo sorteio) — sem nenhum comando.

Como funciona:
  1. Entre 10h e 22h (horário de Brasília) o bot manda um drop no chat da staff
     e reage nele com 🎁. O primeiro drop do dia sai às 10h em ponto.
  2. Quem quiser participar reage com 🎁 (vale por 10 minutos).
  3. Quando o tempo acaba, o bot sorteia UM vencedor entre quem reagiu, paga os
     rubis, avisa no canal e APAGA a mensagem do drop.
  4. O próximo drop sai 1 hora depois que o anterior terminou — se isso cair
     fora da janela, ele fica pro dia seguinte às 10h. Nenhum drop fica aberto
     depois das 22h (o último a sair é o que ainda termina até 22h).

Só funciona no servidor GUILD_ID (abaixo). O estado fica no MongoDB
(collection `drops_state`), então um reinício do bot no meio de um drop não
perde nada: ao voltar, o drop é encerrado/sorteado normalmente. As trocas de
estado são atômicas no Mongo, então nem dois processos do bot (ex.: crystal e
arcane no mesmo servidor) conseguem lançar ou pagar o mesmo drop duas vezes.

Como carregar: é só colocar em cogs/ — o app.py carrega sozinho.
Dependência: motor (já usada pelo resto do bot).
"""
from __future__ import annotations

import asyncio
import random
import time
import traceback
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands, tasks

from utils.db import db, economy
from utils.ban_decorator import _is_user_banned

# ── configuração ─────────────────────────────────────────────────────────────
GUILD_ID = 1388335534383824946          # só este servidor tem drops
CANAL_NOME = "🦇╺╸bate-papo"           # canal onde o drop sai (acento/maiúscula/emoji-seletor não importam)
CANAL_ID = None                         # opcional: ID do canal (se preencher, vale mais que o nome)
PREMIO = 500                            # rubis pro vencedor
EMOJI = "<:membro:1493070231072014537>"                            # reação pra participar
DURACAO = 30                       # segundos que o drop fica aberto
INTERVALO = 60 * 60                     # segundos entre o FIM de um drop e o próximo
HORA_INICIO = 10                        # drops a partir das 10h (Brasília)
HORA_FIM = 22                           # nenhum drop fica aberto depois das 22h (Brasília)
COR = discord.Color.from_str("#a78bfa")
EMOJI_FALLBACK = "🎁"                   # usado se o bot não conseguir reagir com o EMOJI acima

try:
    TZ = ZoneInfo("America/Sao_Paulo")
except Exception:  # sem tzdata (ex.: alguns Termux) — o Brasil não tem horário de verão desde 2019
    TZ = timezone(timedelta(hours=-3))


# ── helpers ──────────────────────────────────────────────────────────────────

def _agora() -> int:
    return int(time.time())


def _emoji_alvo(emoji_txt: str):
    """'<:nome:id>' → PartialEmoji (o discord.py monta certo mesmo se for animado); '🎁' → '🎁'."""
    return discord.PartialEmoji.from_str(emoji_txt) if emoji_txt.startswith("<") else emoji_txt


def _mesmo_emoji(emoji_reacao, emoji_txt: str) -> bool:
    """
    Compara o emoji de uma reação com o do drop pelo ID (custom) ou pelo caractere (unicode).
    Antes comparava `str(reacao.emoji) != EMOJI`: se o emoji fosse animado (`<a:...>`), tivesse
    sido renomeado no servidor de origem, ou o bot não o tivesse em cache, a string não batia e a
    reação de TODO MUNDO era ignorada ("Ninguém participou"), como se tivesse sido excluída.
    """
    alvo = _emoji_alvo(emoji_txt)
    if isinstance(alvo, discord.PartialEmoji) and alvo.id:
        return getattr(emoji_reacao, "id", None) == alvo.id
    nome = emoji_reacao if isinstance(emoji_reacao, str) else getattr(emoji_reacao, "name", "")
    return str(nome).replace("\ufe0f", "") == str(emoji_txt).replace("\ufe0f", "")


def _norm(texto: str) -> str:
    """Compara nomes sem ligar pra acento, maiúscula, '#' nem seletor de emoji (U+FE0F)."""
    t = unicodedata.normalize("NFKD", str(texto)).casefold().strip().lstrip("#").strip()
    return "".join(c for c in t if not unicodedata.combining(c) and c not in ("︎", "️"))


def _limites(ts: int):
    dt = datetime.fromtimestamp(ts, TZ)
    inicio = dt.replace(hour=HORA_INICIO, minute=0, second=0, microsecond=0)
    fim = dt.replace(hour=HORA_FIM, minute=0, second=0, microsecond=0)
    return dt, inicio, fim


def pode_lancar_em(ts: int) -> bool:
    """Um drop lançado em `ts` está dentro da janela de 10h–22h (e termina até as 22h)?"""
    dt, inicio, fim = _limites(ts)
    return inicio <= dt and dt + timedelta(seconds=DURACAO) <= fim


def proximo_horario_valido(ts: int) -> int:
    """Primeiro instante >= ts em que um drop pode ser lançado."""
    dt, inicio, fim = _limites(ts)
    if dt < inicio:
        return int(inicio.timestamp())
    if dt + timedelta(seconds=DURACAO) > fim:
        return int((inicio + timedelta(days=1)).timestamp())
    return ts


class Drops(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.col = db["drops_state"]
        self._ultimo_aviso_canal = 0
        self._falhas: dict = {}   # message_id -> nº de falhas seguidas ao ler o drop no Discord

    async def cog_load(self):
        try:
            await self.col.create_index("guild_id", unique=True)
        except Exception as e:
            print(f"⚠️ Drops: não consegui criar o índice: {e}")
        self.loop_drops.start()

    async def cog_unload(self):
        self.loop_drops.cancel()

    # ── loop principal ───────────────────────────────────────────────────────

    @tasks.loop(seconds=15)
    async def loop_drops(self):
        try:
            await self._tick()
        except Exception:
            # um erro aqui não pode matar o loop (tasks.loop para em erro inesperado)
            print("⚠️ Drops: erro no loop:")
            traceback.print_exc()

    @loop_drops.before_loop
    async def _antes_do_loop(self):
        await self.bot.wait_until_ready()

    async def _tick(self):
        guild = self.bot.get_guild(GUILD_ID)
        if guild is None:
            return  # este bot não está no servidor dos drops

        estado = await self.col.find_one({"guild_id": GUILD_ID})
        if estado is None:
            await self.col.update_one(
                {"guild_id": GUILD_ID},
                {"$setOnInsert": {"message_id": None, "channel_id": None, "ends_at": 0, "next_at": 0}},
                upsert=True,
            )
            estado = await self.col.find_one({"guild_id": GUILD_ID}) or {}

        agora = _agora()
        mid = estado.get("message_id")

        if mid == "pendente":
            # o envio do drop está em andamento (ou o processo caiu no meio dele). Antes isso era
            # finalizado já no `ends_at`, podendo "roubar" o estado de um drop que ainda estava
            # sendo enviado e deixar a mensagem + reação órfãs. Agora dá uma folga antes de limpar.
            if agora >= estado.get("ends_at", 0) + 30:
                await self.col.update_one(
                    {"guild_id": GUILD_ID, "message_id": "pendente"},
                    {"$set": {"message_id": None, "next_at": agora + 60}},
                )
            return

        if mid:
            if agora >= estado.get("ends_at", 0):
                await self._finalizar(guild, estado)
            else:
                await self._garantir_reacao(guild, estado)
            return

        if agora < estado.get("next_at", 0) or not pode_lancar_em(agora):
            return
        await self._lancar(guild, agora)

    # ── reações ──────────────────────────────────────────────────────────────

    async def _reagir(self, msg: discord.Message, emoji_txt: str) -> bool:
        """Coloca a reação do bot no drop, com algumas tentativas (rate limit / falha momentânea)."""
        alvo = _emoji_alvo(emoji_txt)
        for tentativa in range(3):
            try:
                await msg.add_reaction(alvo)
                return True
            except discord.Forbidden as e:
                print(f"⚠️ Drops: sem permissão pra reagir com {emoji_txt} em #{msg.channel}: {e}")
                return False
            except discord.NotFound as e:
                # "Unknown Emoji" (bot não enxerga esse emoji) ou mensagem apagada
                print(f"⚠️ Drops: emoji {emoji_txt} desconhecido pro bot (ou drop apagado): {e}")
                return False
            except discord.HTTPException as e:
                print(f"⚠️ Drops: falha ao reagir (tentativa {tentativa + 1}/3): {e}")
                await asyncio.sleep(1 + tentativa)
        return False

    async def _garantir_reacao(self, guild: discord.Guild, estado: dict):
        """Se a reação do bot sumir do drop enquanto ele está aberto, coloca de novo."""
        canal = guild.get_channel(estado.get("channel_id") or 0)
        if canal is None:
            return
        try:
            msg = await canal.fetch_message(estado["message_id"])
        except discord.HTTPException:
            return  # apagado/indisponível — o _finalizar trata
        emoji_txt = estado.get("emoji") or EMOJI
        if any(r.me and _mesmo_emoji(r.emoji, emoji_txt) for r in msg.reactions):
            return
        print("⚠️ Drops: a reação do bot sumiu do drop aberto — recolocando")
        await self._reagir(msg, emoji_txt)

    # ── lançar ───────────────────────────────────────────────────────────────

    def _achar_canal(self, guild: discord.Guild):
        if CANAL_ID:
            canal = guild.get_channel(CANAL_ID)
            if canal is not None:
                return canal
        alvo = _norm(CANAL_NOME)
        for canal in guild.text_channels:
            if canal.name == CANAL_NOME.lstrip("#") or _norm(canal.name) == alvo:
                return canal
        return None

    def _embed_drop(self, ends_at: int, emoji: str = EMOJI) -> discord.Embed:
        embed = discord.Embed(
            title=f"BOLSA JEGUE CAIU!! | <:presente:1487437682454827018>",
            description=(
                f"Reaja com {emoji} para participar!\n\n"
                f"🎲 <t:{ends_at}:R> eu sorteio **1 pessoa**, e quem reagir com {emoji} "
                f"e for sorteado, leva **{PREMIO} rubis**."
            ),
            color=COR,
        )
        embed.set_footer(text="Bolsa Jegue | feito por @niko140640_sec")
        return embed

    async def _lancar(self, guild: discord.Guild, agora: int):
        canal = self._achar_canal(guild)
        if canal is None:
            if agora - self._ultimo_aviso_canal > 600:
                print(f"⚠️ Drops: canal '{CANAL_NOME}' não encontrado em {guild.name}")
                self._ultimo_aviso_canal = agora
            return

        ends_at = agora + DURACAO
        # "reserva" atômica: se outro processo/tick já lançou, volta None
        reservado = await self.col.find_one_and_update(
            {"guild_id": GUILD_ID, "message_id": None, "next_at": {"$lte": agora}},
            {"$set": {"message_id": "pendente", "ends_at": ends_at}},
        )
        if reservado is None:
            return

        try:
            msg = await canal.send(embed=self._embed_drop(ends_at))
        except Exception as e:
            print(f"⚠️ Drops: não consegui enviar o drop em #{canal.name}: {e}")
            # libera a reserva e tenta de novo em 1 minuto
            await self.col.update_one(
                {"guild_id": GUILD_ID, "message_id": "pendente"},
                {"$set": {"message_id": None, "next_at": agora + 60}},
            )
            return

        await self.col.update_one(
            {"guild_id": GUILD_ID, "message_id": "pendente"},
            {"$set": {"message_id": msg.id, "channel_id": canal.id, "emoji": EMOJI}},
        )
        if not await self._reagir(msg, EMOJI):
            # o bot não conseguiu usar o emoji personalizado → troca pro 🎁 (que sempre funciona)
            # e atualiza o texto do drop, senão ninguém saberia onde reagir
            await self.col.update_one(
                {"guild_id": GUILD_ID, "message_id": msg.id}, {"$set": {"emoji": EMOJI_FALLBACK}})
            try:
                await msg.edit(embed=self._embed_drop(ends_at, EMOJI_FALLBACK))
            except discord.HTTPException as e:
                print(f"⚠️ Drops: não consegui atualizar o texto do drop: {e}")
            await self._reagir(msg, EMOJI_FALLBACK)

    # ── finalizar ────────────────────────────────────────────────────────────

    async def _participantes(self, guild: discord.Guild, msg: discord.Message, emoji_txt: str) -> list[discord.Member]:
        membros: dict[int, discord.Member] = {}
        for reacao in msg.reactions:
            if not _mesmo_emoji(reacao.emoji, emoji_txt):
                continue
            async for usuario in reacao.users():
                if usuario.bot or usuario.id in membros:
                    continue
                if await _is_user_banned(usuario.id):
                    continue  # banido do bot não ganha rubis
                membro = guild.get_member(usuario.id)
                if membro is None:
                    try:
                        membro = await guild.fetch_member(usuario.id)
                    except discord.HTTPException:
                        continue  # saiu do servidor
                membros[usuario.id] = membro
        return list(membros.values())

    async def _pagar(self, user_id: int):
        await economy.update_one(
            {"user_id": user_id},
            {
                "$inc": {"wallet": PREMIO},
                # mesmos campos que economia.get_user cria pra um usuário novo
                "$setOnInsert": {"last_daily": 0, "last_work": 0, "last_weekly": 0},
            },
            upsert=True,
        )

    async def _finalizar(self, guild: discord.Guild, estado: dict):
        mid = estado["message_id"]
        agora = _agora()
        emoji_txt = estado.get("emoji") or EMOJI
        canal = guild.get_channel(estado.get("channel_id") or 0)

        # 1) LÊ o drop e quem reagiu ANTES de mexer no estado. Antes o estado era limpo primeiro; se
        #    o Discord desse um erro momentâneo ao ler a mensagem, o drop era perdido pra sempre
        #    (sem sorteio, sem apagar a mensagem, reação largada no chat).
        msg = None
        participantes: list = []
        if canal is not None:
            try:
                msg = await canal.fetch_message(mid)
                participantes = await self._participantes(guild, msg, emoji_txt)
            except discord.NotFound:
                msg = None  # alguém apagou o drop na mão: considera cancelado
            except discord.HTTPException as e:
                falhas = self._falhas[mid] = self._falhas.get(mid, 0) + 1
                print(f"⚠️ Drops: não consegui ler o drop {mid} (tentativa {falhas}/5): {e}")
                if falhas < 5:
                    return  # o estado continua intacto → tenta de novo no próximo tick
                msg = None
        self._falhas.pop(mid, None)

        # 2) troca atômica de estado: só UM processo/tick segue daqui (e só uma vez)
        proximo = proximo_horario_valido(agora + INTERVALO)
        antigo = await self.col.find_one_and_update(
            {"guild_id": GUILD_ID, "message_id": mid},
            {"$set": {"message_id": None, "next_at": proximo}},
        )
        if antigo is None or msg is None or canal is None:
            return

        if not participantes:
            texto = (
                f"⌛ Ninguém participou do drop de **{PREMIO} rubis**. "
                f"O próximo sai <t:{proximo}:R>."
            )
        else:
            vencedor = random.choice(participantes)
            try:
                await self._pagar(vencedor.id)
                texto = (
                    f"🎉 {vencedor.mention} foi sorteado(a) entre **{len(participantes)}** "
                    f"participante(s) e ganhou **{PREMIO} rubis**! O próximo drop sai <t:{proximo}:R>."
                )
            except Exception:
                print("⚠️ Drops: erro ao pagar o vencedor:")
                traceback.print_exc()
                texto = (
                    f"⚠️ {vencedor.mention} foi sorteado(a), mas não consegui pagar os "
                    f"**{PREMIO} rubis**. Avise um administrador!"
                )

        try:
            await canal.send(texto)
        except discord.HTTPException as e:
            print(f"⚠️ Drops: não consegui anunciar o resultado: {e}")

        # por fim, apaga a mensagem do drop
        try:
            await msg.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            print(f"⚠️ Drops: não consegui apagar a mensagem do drop: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Drops(bot))
