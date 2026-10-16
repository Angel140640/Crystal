"""
Crystal — CrystalCoin (CC)

Criptomoeda "simulada" da Crystal: o preço varia com o tempo e com a
compra/venda dos próprios usuários, sempre cotada em RUBIS (a moeda
convencional da Crystal, campo `wallet` da collection `economy`).

COMO O MERCADO FUNCIONA
───────────────────────
• Preço = reserva_rubis / reserva_cc ("pool virtual" de produto constante,
  x·y = k). Não existe rubi de verdade lá dentro: a Crystal é a contraparte.
  Comprar sobe o preço, vender derruba — e como o modelo é path-independent,
  comprar e vender logo em seguida NUNCA dá lucro (só paga as taxas).
• A cada TICK_SEG segundos o preço sofre um choque aleatório (passeio
  aleatório com volatilidade que "agrupa", como em mercados reais) e,
  raramente, um evento de notícia (boom/crash). O choque é calibrado pra ter
  retorno esperado ZERO (martingale): segurar CC não imprime rubis.
• Taxa em cada operação (queimada = sumidouro de rubis). Premium paga menos.
• Tudo que mexe em dinheiro é atômico em UM documento do Mongo (`economy`),
  com marcador `cc_pend`, e pendências travadas por queda do bot são
  recuperadas sozinhas (ver `recuperar_pendentes`).

CAMPOS NOVOS no documento do usuário em `economy`:
  crystalcoin  int  saldo em "fragmentos" (1 CC = 10.000 fragmentos)
  cc_custo     int  quanto de rubis ainda está "investido" nesse saldo
  cc_lucro     int  lucro/prejuízo já realizado nas vendas
  cc_pend      list marcadores de operações em andamento (uso interno)
  cc_recv      list marcadores de envios recebidos em andamento (uso interno)

bot1 e bot2 carregam esta cog ao mesmo tempo: o tick do mercado é "eleito"
via Mongo (campo `proximo_tick`), então só UM dos dois processos roda cada
tick, e as operações usam versionamento otimista (`versao`) no documento
do mercado.
"""
import asyncio
import io
import math
import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import discord
from bson import ObjectId
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps
from pymongo import ReturnDocument

from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.db import (
    crystalcoin_historico as historico,
    crystalcoin_mercado as mercado,
    crystalcoin_transacoes as transacoes,
    devs,
    economy,
)
from utils.vip_decorator import is_premium

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURAÇÃO — mexa aqui pra ajustar a economia
# ─────────────────────────────────────────────────────────────────────────────
OWNER_ID = 1415163300546875492
TZ = ZoneInfo("America/Sao_Paulo")

MERCADO_ID = "crystalcoin"
SCALE = 10_000                    # 1 CC = 10.000 fragmentos (4 casas decimais)

PRECO_INICIAL = 25_000.0          # rubis por 1 CC no lançamento
PRECO_ANCORA = 25_000.0           # centro da "banda" de preço (ver BANDA)
PRECO_MIN = 500.0                 # o preço nunca passa desses limites
PRECO_MAX = 500_000.0
BANDA = 4.0                       # dentro de ancora/4 … ancora*4 o preço é livre;
REVERSAO = 0.05                   # fora dela, é puxado de volta (5% do excesso/tick)

RESERVA_RUBIS_INICIAL = 30_000_000.0   # profundidade do mercado (maior = preço mexe menos
                                       # com as compras/vendas dos usuários)
MAX_TRADE_FRAC = 0.04             # máx. por operação: 4% da reserva (~1,2M 💎 hoje)
MIN_TRADE_RUBIS = 100             # operação mínima (em rubis)

TAXA = 0.02                       # 2% por operação (compra e venda)
TAXA_PREMIUM = 0.01               # 1% pra quem tem Premium
TOLERANCIA_PRECO = 0.01           # confirmou e o preço piorou mais de 1%? aborta
COOLDOWN_TRADE = 4.0              # segundos entre operações do mesmo usuário

TICK_SEG = 300                    # o preço se mexe a cada 5 minutos
SIGMA_BASE = 0.010                # volatilidade por tick (1%)
P_EVENTO = 0.004                  # chance de notícia (boom/crash) por tick (~1,1 por dia)
EVENTO_MIN, EVENTO_MAX = 0.04, 0.12    # tamanho (log) de um evento: ~4% a ~13%
RET_MAX = 0.30                    # nenhum tick mexe mais que isso

HISTORICO_DIAS = 90               # quanto tempo o histórico de preços fica no Mongo
PENDENCIA_SEG = 120               # operação "iniciada" há mais que isso = travou

COR = discord.Color.from_str("#a78bfa")
COR_ALTA = discord.Color.from_str("#4ade80")
COR_BAIXA = discord.Color.from_str("#ff6b9d")

NOTICIAS_BOOM = [
    "🚀 Uma baleia misteriosa entrou no mercado e comprou um montão de CrystalCoin!",
    "📈 Rumores de uma função nova na Crystal fizeram a CC disparar!",
    "🔥 Os mineradores de rubis estão trocando tudo por CC!",
    "💎 A galera acredita que a CC vai longe — todo mundo comprando!",
]
NOTICIAS_CRASH = [
    "📉 Uma baleia despejou CrystalCoin e o mercado entrou em pânico!",
    "😱 Boatos de que ninguém mais quer CC derrubaram o preço!",
    "🧊 O mercado esfriou de repente e a CC despencou.",
    "💸 Muita gente realizando lucro ao mesmo tempo: a CC caiu forte.",
]

# Correção de martingale: garante E[preço_fim / preço_início] = 1 por tick,
# incluindo os eventos (cosh pq o sinal do evento é simétrico).
_E_COSH = (math.sinh(EVENTO_MAX) - math.sinh(EVENTO_MIN)) / (EVENTO_MAX - EVENTO_MIN)
_AJUSTE_EVENTO = math.log(1 - P_EVENTO + P_EVENTO * _E_COSH)

MSG_PAUSADO = "⏸️ O mercado da CrystalCoin está **pausado** no momento. Tente mais tarde!"
MSG_PRECO_MUDOU = "📊 O preço mudou enquanto você decidia e ficou pior pra você. Confira a cotação e tente de novo!"
MSG_OCUPADO = "⏳ O mercado está agitado agora, tente de novo em instantes."


class MercadoErro(Exception):
    """Erro 'esperado' de negócio — a mensagem é mostrada ao usuário."""


# ─────────────────────────────────────────────────────────────────────────────
# MATEMÁTICA DO MERCADO (funções puras — fáceis de testar)
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Cotacao:
    frags: int            # CC (em fragmentos) comprados / vendidos
    rubis_bruto: int      # rubis antes da taxa
    taxa_rubis: int       # rubis queimados na taxa
    rubis_liquido: int    # compra: o que o usuário pagou; venda: o que ele recebe
    preco_antes: float
    preco_depois: float
    preco_exec: float     # rubis por 1 CC efetivamente pagos/recebidos (já com taxa)
    R: float              # novas reservas (pra gravar no mercado)
    C: float
    custo_baixa: int = 0  # (venda) parte do custo que saiu junto com as CC vendidas
    lucro: int = 0        # (venda) rubis recebidos - custo_baixa

    @property
    def impacto(self) -> float:
        return self.preco_depois / self.preco_antes - 1


def cotar_compra(R: float, C: float, rubis: int, taxa: float) -> Cotacao:
    if rubis < MIN_TRADE_RUBIS:
        raise MercadoErro(f"❌ O valor mínimo por operação é **{MIN_TRADE_RUBIS:,} 💎**.")
    taxa_r = int(rubis * taxa)
    liquido = rubis - taxa_r
    if liquido > R * MAX_TRADE_FRAC:
        maximo = int(R * MAX_TRADE_FRAC / (1 - taxa))
        raise MercadoErro(f"❌ Máximo por operação: **{maximo:,} 💎**. Divida em várias compras!")
    k = R * C
    R2 = R + liquido
    C2 = k / R2
    frags = int((C - C2) * SCALE)
    if frags <= 0:
        raise MercadoErro("❌ Esse valor é pequeno demais pra comprar qualquer fração de CC.")
    preco_antes, preco_depois = R / C, R2 / C2
    if preco_depois > PRECO_MAX:
        raise MercadoErro("📈 A CrystalCoin está no teto de preço. Espere o mercado respirar!")
    return Cotacao(
        frags=frags, rubis_bruto=rubis, taxa_rubis=taxa_r, rubis_liquido=rubis,
        preco_antes=preco_antes, preco_depois=preco_depois,
        preco_exec=rubis / (frags / SCALE), R=R2, C=C2,
    )


def cotar_venda(R: float, C: float, frags: int, taxa: float) -> Cotacao:
    if frags <= 0:
        raise MercadoErro("❌ Quantidade inválida.")
    k = R * C
    C2 = C + frags / SCALE
    R2 = k / C2
    bruto = R - R2
    if bruto > R * MAX_TRADE_FRAC:
        raise MercadoErro("❌ Essa venda é grande demais pro mercado. Divida em várias vendas!")
    payout = int(bruto * (1 - taxa))
    taxa_r = int(bruto) - payout
    if payout <= 0:       # (sem mínimo na venda: assim ninguém fica com "poeira" de CC presa)
        raise MercadoErro("❌ Essa quantidade de CC vale menos de 1 💎, é pequena demais pra vender.")
    preco_antes, preco_depois = R / C, R2 / C2
    if preco_depois < PRECO_MIN:
        raise MercadoErro("📉 A CrystalCoin está no piso de preço. Espere o mercado respirar!")
    return Cotacao(
        frags=frags, rubis_bruto=int(bruto), taxa_rubis=taxa_r, rubis_liquido=payout,
        preco_antes=preco_antes, preco_depois=preco_depois,
        preco_exec=payout / (frags / SCALE), R=R2, C=C2,
    )


def proximo_estado(m: dict, rnd: random.Random, log_ret_forcado: Optional[float] = None) -> dict:
    """
    Calcula o próximo "tick" do mercado a partir do documento atual.
    Retorna R, C, preco, vol_mult e (se houve) o evento de notícia.
    """
    R, C = m["R"], m["C"]
    P = R / C
    vm = m.get("vol_mult", 1.0)
    sigma = SIGMA_BASE * vm
    eps = rnd.gauss(0.0, 1.0)
    evento = None

    if log_ret_forcado is not None:
        ret = log_ret_forcado
    else:
        ret = -0.5 * sigma ** 2 - _AJUSTE_EVENTO + sigma * eps
        if rnd.random() < P_EVENTO:
            alta = rnd.random() < 0.5
            salto = rnd.uniform(EVENTO_MIN, EVENTO_MAX)
            ret += salto if alta else -salto
            evento = {
                "tipo": "boom" if alta else "crash",
                "pct": round((math.exp(salto if alta else -salto) - 1) * 100, 1),
                "texto": rnd.choice(NOTICIAS_BOOM if alta else NOTICIAS_CRASH),
            }
        # Fora da banda de preço, é puxado de volta (evita ir a zero / infinito).
        desvio = math.log(P / PRECO_ANCORA)
        lim = math.log(BANDA)
        if abs(desvio) > lim:
            ret -= REVERSAO * (desvio - math.copysign(lim, desvio))

    ret = max(-RET_MAX, min(RET_MAX, ret))
    P2 = min(PRECO_MAX, max(PRECO_MIN, P * math.exp(ret)))
    ret_real = math.log(P2 / P)
    # Um choque de preço = reescalar as reservas mantendo k = R·C.
    R2 = R * math.exp(ret_real / 2)
    C2 = C * math.exp(-ret_real / 2)
    vm2 = min(2.0, max(0.6, 0.94 * vm + 0.06 * (0.25 + 0.94 * abs(eps))))
    return {"R": R2, "C": C2, "preco": R2 / C2, "vol_mult": vm2, "evento": evento}


# ─────────────────────────────────────────────────────────────────────────────
# PARSE / FORMATAÇÃO
# ─────────────────────────────────────────────────────────────────────────────
_TUDO = {"tudo", "all", "max", "maximo", "máximo", "todos", "todas"}
_SUFIXOS = {"k": 10 ** 3, "mil": 10 ** 3, "m": 10 ** 6, "mi": 10 ** 6, "b": 10 ** 9, "bi": 10 ** 9}


_ERRO_VALOR = "❌ Valor inválido. Exemplos: `5000`, `5k`, `50%`, `tudo`."
_MILHAR = r"\d{1,3}(?:[.,]\d{3})+"


def _normalizar_numero(num: str, casas: int, tem_sufixo: bool) -> str:
    """'1.500' (milhar) / '0,5' (decimal) → string que o Decimal entende. Rejeita o ambíguo."""
    if casas == 0 and not tem_sufixo:                          # rubis inteiros: só milhar
        if num.isdigit() or re.fullmatch(_MILHAR, num):
            return num.replace(".", "").replace(",", "")
        raise MercadoErro(_ERRO_VALOR)
    ultimo = max(num.rfind("."), num.rfind(","))               # último separador = decimal
    if ultimo == -1:
        return num
    inteiro, frac = num[:ultimo], num[ultimo + 1:]
    if not frac.isdigit() or (inteiro and not (inteiro.isdigit() or re.fullmatch(_MILHAR, inteiro))):
        raise MercadoErro(_ERRO_VALOR)
    return inteiro.replace(".", "").replace(",", "") + "." + frac


def parse_quantia(texto: str, maximo: int, casas: int) -> int:
    """
    Converte o que o usuário digitou em unidades inteiras.
      casas=0 → rubis ("5000", "5k", "1.500", "2m", "50%", "tudo")
      casas=4 → CC em fragmentos ("0,5", "1.25", "2", "50%", "tudo")
    `maximo` é o saldo na mesma unidade (usado por "tudo" e "%").
    """
    t = (texto or "").strip().lower().replace("💎", "").replace(" ", "")
    if t.endswith("cc"):
        t = t[:-2]
    if not t or len(t) > 24:
        raise MercadoErro("❌ Valor inválido. Exemplos: `5000`, `5k`, `50%`, `tudo`.")
    if t in _TUDO:
        return maximo
    try:
        if t.endswith("%"):
            pct = Decimal(t[:-1].replace(",", "."))
            if not (0 < pct <= 100):
                raise MercadoErro("❌ A porcentagem precisa estar entre 0 e 100.")
            return int(Decimal(maximo) * pct / 100)

        m = re.fullmatch(r"([\d.,]+?)(k|mil|mi|m|bi|b)?", t)
        if not m:
            raise MercadoErro("❌ Valor inválido. Exemplos: `5000`, `5k`, `50%`, `tudo`.")
        num, suf = m.group(1), m.group(2)

        num = _normalizar_numero(num, casas, bool(suf))
        val = Decimal(num)
        if suf:
            val *= _SUFIXOS[suf]
        return int(val * (10 ** casas))
    except (InvalidOperation, ValueError):
        raise MercadoErro("❌ Valor inválido. Exemplos: `5000`, `5k`, `50%`, `tudo`.")


def fmt_cc(frags: int) -> str:
    s = f"{frags / SCALE:,.4f}".rstrip("0").rstrip(".")
    return s or "0"


def fmt_pct(p: float) -> str:
    return f"{p * 100:+.2f}%"


def seta(p: float) -> str:
    return "🟢▲" if p > 0 else ("🔴▼" if p < 0 else "⚪▬")


def _agora_dt() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ─────────────────────────────────────────────────────────────────────────────
# OPERAÇÕES NO BANCO
# ─────────────────────────────────────────────────────────────────────────────
_locks: dict = {}
_ultimo_trade: dict = {}


def _lock(uid: int) -> asyncio.Lock:
    lk = _locks.get(uid)
    if lk is None:
        if len(_locks) > 5000:
            _locks.clear()
        lk = _locks[uid] = asyncio.Lock()
    return lk


def checar_cooldown(uid: int) -> None:
    agora = time.monotonic()
    falta = COOLDOWN_TRADE - (agora - _ultimo_trade.get(uid, 0))
    if falta > 0:
        raise MercadoErro(f"⏳ Calma! Espere **{math.ceil(falta)}s** pra fazer outra operação.")
    _ultimo_trade[uid] = agora
    if len(_ultimo_trade) > 5000:
        _ultimo_trade.clear()


async def garantir_mercado() -> dict:
    m = await mercado.find_one({"_id": MERCADO_ID})
    if m:
        return m
    C0 = RESERVA_RUBIS_INICIAL / PRECO_INICIAL
    doc = {
        "_id": MERCADO_ID, "R": RESERVA_RUBIS_INICIAL, "C": C0, "preco": PRECO_INICIAL,
        "versao": 0, "vol_mult": 1.0, "vol_acum": 0, "pausado": False,
        "ath": PRECO_INICIAL, "atl": PRECO_INICIAL, "proximo_tick": 0,
        "ultimo_evento": None, "criado_em": time.time(),
    }
    try:
        await mercado.insert_one(doc)
        await historico.insert_one({"t": int(time.time()), "ts": _agora_dt(), "p": PRECO_INICIAL, "v": 0})
    except Exception:
        pass  # outro processo criou ao mesmo tempo
    return await mercado.find_one({"_id": MERCADO_ID})


async def aplicar_mercado(cotar: Callable[[float, float], Cotacao], tentativas: int = 8) -> Cotacao:
    """
    Aplica uma operação ao mercado com versionamento otimista: lê, calcula a
    cotação em cima do estado lido e só grava se ninguém mexeu no meio.
    """
    for _ in range(tentativas):
        m = await garantir_mercado()
        if m.get("pausado"):
            raise MercadoErro(MSG_PAUSADO)
        cot = cotar(m["R"], m["C"])
        r = await mercado.update_one(
            {"_id": MERCADO_ID, "versao": m["versao"]},
            {
                "$set": {"R": cot.R, "C": cot.C, "preco": cot.preco_depois},
                "$inc": {"versao": 1, "vol_acum": cot.rubis_bruto},
                "$max": {"ath": cot.preco_depois},
                "$min": {"atl": cot.preco_depois},
            },
        )
        if r.matched_count:
            return cot
        await asyncio.sleep(random.uniform(0.02, 0.08))
    raise MercadoErro(MSG_OCUPADO)


# ── liquidação (exatamente-uma-vez, guiada pelo marcador `cc_pend`) ──────────
async def _liquidar_credito(tx: dict) -> bool:
    tid = str(tx["_id"])
    if tx["tipo"] == "compra":
        inc = {"crystalcoin": tx["frags"], "cc_custo": tx["rubis"]}
    else:  # venda
        inc = {"wallet": tx["rubis"], "cc_lucro": tx["rubis"] - tx["custo_baixa"]}
    r = await economy.update_one(
        {"user_id": tx["user_id"], "cc_pend": tid},
        {"$inc": inc, "$pull": {"cc_pend": tid}},
    )
    return r.matched_count == 1


async def _liquidar_estorno(tx: dict) -> bool:
    tid = str(tx["_id"])
    if tx["tipo"] == "compra":
        inc = {"wallet": tx["rubis"]}
    else:  # venda / envio: devolve as CC e o custo
        inc = {"crystalcoin": tx["frags"], "cc_custo": tx["custo_baixa"]}
    r = await economy.update_one(
        {"user_id": tx["user_id"], "cc_pend": tid},
        {"$inc": inc, "$pull": {"cc_pend": tid}},
    )
    return r.matched_count == 1


async def _tx_novo(tipo: str, uid: int, **campos) -> dict:
    tx = {"_id": ObjectId(), "tipo": tipo, "user_id": uid, "status": "iniciada",
          "ts": _agora_dt(), "t": int(time.time()), **campos}
    await transacoes.insert_one(tx)
    return tx


async def op_compra(uid: int, rubis: int, taxa: float, minimo_frags: int = 0) -> Cotacao:
    async with _lock(uid):
        m = await garantir_mercado()
        if m.get("pausado"):
            raise MercadoErro(MSG_PAUSADO)
        u = await economy.find_one({"user_id": uid}) or {}
        if u.get("wallet", 0) < rubis:
            raise MercadoErro(f"❌ Saldo insuficiente. Você tem **{u.get('wallet', 0):,} 💎**.")
        pre = cotar_compra(m["R"], m["C"], rubis, taxa)
        if pre.frags < minimo_frags:
            raise MercadoErro(MSG_PRECO_MUDOU)

        tx = await _tx_novo("compra", uid, rubis=rubis, frags=0, custo_baixa=0)
        tid = str(tx["_id"])
        r = await economy.update_one(
            {"user_id": uid, "wallet": {"$gte": rubis}},
            {"$inc": {"wallet": -rubis}, "$push": {"cc_pend": tid}},
        )
        if r.matched_count == 0:
            await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "recusada"}})
            raise MercadoErro("❌ Saldo insuficiente.")

        def _cotar(R, C):
            cot = cotar_compra(R, C, rubis, taxa)
            if cot.frags < minimo_frags:
                raise MercadoErro(MSG_PRECO_MUDOU)
            return cot

        try:
            cot = await aplicar_mercado(_cotar)
        except Exception:
            await _liquidar_estorno(tx)
            await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "estornada"}})
            raise

        tx.update(frags=cot.frags)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {
            "status": "mercado_ok", "frags": cot.frags, "taxa_rubis": cot.taxa_rubis,
            "preco_exec": cot.preco_exec, "preco_depois": cot.preco_depois}})
        await _liquidar_credito(tx)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "concluida"}})
        return cot


def _filtro_exato(u: dict, uid: int) -> dict:
    """Filtro que só casa se o saldo de CC/custo continuarem exatamente como lemos."""
    f = {"user_id": uid}
    for campo in ("crystalcoin", "cc_custo"):
        f[campo] = u[campo] if campo in u else {"$exists": False}
    return f


async def _debitar_cc(uid: int, frags: int, tipo: str, **extra) -> dict:
    """
    Tira `frags` de CC do usuário (com a parte proporcional do custo) de forma
    atômica e deixa um marcador `cc_pend`. Devolve o documento da transação.
    """
    for _ in range(5):
        u = await economy.find_one({"user_id": uid}) or {}
        h, custo = int(u.get("crystalcoin", 0)), int(u.get("cc_custo", 0))
        if frags > h:
            raise MercadoErro(f"❌ Você só tem **{fmt_cc(h)} CC**.")
        baixa = custo if frags == h else (custo * frags) // h
        tx = await _tx_novo(tipo, uid, frags=frags, custo_baixa=baixa, rubis=0, **extra)
        tid = str(tx["_id"])
        r = await economy.update_one(
            _filtro_exato(u, uid),
            {"$inc": {"crystalcoin": -frags, "cc_custo": -baixa}, "$push": {"cc_pend": tid}},
        )
        if r.matched_count:
            return tx
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "cancelada"}})
        await asyncio.sleep(random.uniform(0.02, 0.08))
    raise MercadoErro(MSG_OCUPADO)


async def op_venda(uid: int, frags: int, taxa: float, minimo_rubis: int = 0) -> Cotacao:
    async with _lock(uid):
        m = await garantir_mercado()
        if m.get("pausado"):
            raise MercadoErro(MSG_PAUSADO)
        pre = cotar_venda(m["R"], m["C"], frags, taxa)
        if pre.rubis_liquido < minimo_rubis:
            raise MercadoErro(MSG_PRECO_MUDOU)

        tx = await _debitar_cc(uid, frags, "venda")

        def _cotar(R, C):
            cot = cotar_venda(R, C, frags, taxa)
            if cot.rubis_liquido < minimo_rubis:
                raise MercadoErro(MSG_PRECO_MUDOU)
            return cot

        try:
            cot = await aplicar_mercado(_cotar)
        except Exception:
            await _liquidar_estorno(tx)
            await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "estornada"}})
            raise

        tx.update(rubis=cot.rubis_liquido)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {
            "status": "mercado_ok", "rubis": cot.rubis_liquido, "taxa_rubis": cot.taxa_rubis,
            "preco_exec": cot.preco_exec, "preco_depois": cot.preco_depois}})
        await _liquidar_credito(tx)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "concluida"}})
        cot.custo_baixa = tx["custo_baixa"]
        cot.lucro = cot.rubis_liquido - cot.custo_baixa
        return cot


async def _creditar_destino(tx: dict) -> None:
    """Credita o destinatário do envio no máximo UMA vez (marcador `cc_recv`)."""
    tid, dest = str(tx["_id"]), tx["destino_id"]
    await economy.update_one(
        {"user_id": dest},
        {"$setOnInsert": {"wallet": 0, "last_daily": 0, "last_work": 0, "last_weekly": 0}},
        upsert=True,
    )
    await economy.update_one(
        {"user_id": dest, "cc_recv": {"$ne": tid}},
        {"$inc": {"crystalcoin": tx["frags"], "cc_custo": tx["custo_baixa"]}, "$push": {"cc_recv": tid}},
    )


async def _finalizar_envio(tx: dict) -> None:
    tid = str(tx["_id"])
    await economy.update_one({"user_id": tx["user_id"]}, {"$pull": {"cc_pend": tid}})
    await economy.update_one({"user_id": tx["destino_id"]}, {"$pull": {"cc_recv": tid}})
    await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "concluida"}})


async def op_envio(uid: int, destino: int, frags: int) -> dict:
    if uid == destino:
        raise MercadoErro("❌ Você não pode enviar CC pra si mesmo.")
    if frags <= 0:
        raise MercadoErro("❌ Quantidade inválida.")
    async with _lock(uid):
        tx = await _debitar_cc(uid, frags, "envio", destino_id=destino)
        # Se algo falhar daqui pra frente, a transação fica pendente e
        # `recuperar_pendentes` decide (conferindo o marcador no destinatário).
        await _creditar_destino(tx)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "destino_ok"}})
        await _finalizar_envio(tx)
        return tx


async def recuperar_pendentes(limite_seg: int = PENDENCIA_SEG) -> int:
    """
    Resolve operações que travaram (bot caiu / banco oscilou no meio).
    Sempre decide a favor do usuário e é idempotente (marcadores).
    """
    corte = _agora_dt() - timedelta(seconds=limite_seg)
    resolvidas = 0
    cur = transacoes.find(
        {"status": {"$in": ["iniciada", "mercado_ok", "destino_ok"]}, "ts": {"$lt": corte}}
    ).limit(50)
    async for tx in cur:
        tid = str(tx["_id"])
        if tx["tipo"] == "envio":
            ja_creditado = tx["status"] == "destino_ok" or await economy.find_one(
                {"user_id": tx["destino_id"], "cc_recv": tid}, {"_id": 1})
            if ja_creditado:
                await _finalizar_envio(tx)      # só limpa marcadores e marca concluída
                resolvidas += 1
                continue
            novo = "estornada" if await _liquidar_estorno(tx) else "cancelada"
        elif tx["status"] == "mercado_ok":
            await _liquidar_credito(tx)
            novo = "concluida"
        else:
            novo = "estornada" if await _liquidar_estorno(tx) else "cancelada"
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": novo}})
        resolvidas += 1
    return resolvidas


async def tick_mercado(rnd: Optional[random.Random] = None, agora: Optional[float] = None) -> bool:
    """Roda UM tick de preço. Só um processo (bot1/bot2) ganha cada tick."""
    rnd = rnd or random
    agora = agora if agora is not None else time.time()
    await garantir_mercado()
    claim = await mercado.find_one_and_update(
        {"_id": MERCADO_ID, "proximo_tick": {"$lte": agora}},
        {"$set": {"proximo_tick": agora + TICK_SEG}},
        projection={"_id": 1},
    )
    if not claim:
        return False

    for _ in range(8):
        m = await mercado.find_one({"_id": MERCADO_ID})
        upd = {"$set": {"vol_acum": 0}, "$inc": {"versao": 1}}
        preco = m["R"] / m["C"]
        if not m.get("pausado"):
            novo = proximo_estado(m, rnd)
            preco = novo["preco"]
            upd["$set"].update(R=novo["R"], C=novo["C"], preco=preco, vol_mult=novo["vol_mult"])
            upd["$max"], upd["$min"] = {"ath": preco}, {"atl": preco}
            if novo["evento"]:
                upd["$set"]["ultimo_evento"] = {**novo["evento"], "t": int(agora)}
        r = await mercado.update_one({"_id": MERCADO_ID, "versao": m["versao"]}, upd)
        if r.matched_count:
            await historico.insert_one({"t": int(agora), "ts": _agora_dt(), "p": preco, "v": m.get("vol_acum", 0)})
            return True
        await asyncio.sleep(random.uniform(0.02, 0.08))
    return False


async def aplicar_evento_manual(tipo: str, pct: float, texto: str) -> float:
    """Evento disparado por dev (`*ccadmin evento`). Retorna o novo preço."""
    fator = 1 + pct / 100 if tipo == "boom" else 1 - pct / 100
    for _ in range(8):
        m = await garantir_mercado()
        novo = proximo_estado(m, random, log_ret_forcado=math.log(fator))
        r = await mercado.update_one(
            {"_id": MERCADO_ID, "versao": m["versao"]},
            {"$set": {"R": novo["R"], "C": novo["C"], "preco": novo["preco"],
                      "ultimo_evento": {"tipo": tipo, "pct": round((fator - 1) * 100, 1),
                                        "texto": texto, "t": int(time.time())}},
             "$inc": {"versao": 1},
             "$max": {"ath": novo["preco"]}, "$min": {"atl": novo["preco"]}},
        )
        if r.matched_count:
            return novo["preco"]
        await asyncio.sleep(random.uniform(0.02, 0.08))
    raise MercadoErro(MSG_OCUPADO)


# ─────────────────────────────────────────────────────────────────────────────
# GRÁFICO (Pillow puro — mesmo padrão de fontes de economia/perfil/xp)
# ─────────────────────────────────────────────────────────────────────────────
_FONT_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
]
_FONT_REG = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
]


def _fonte(size: int, bold: bool = True):
    for path in (_FONT_BOLD if bold else _FONT_REG):
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


def gerar_grafico(pontos: list, rotulo: str) -> io.BytesIO:
    """`pontos` = [(epoch, preco), …] em ordem crescente de tempo."""
    S = 2                                   # supersampling pra linha ficar suave
    W, H = 900 * S, 420 * S
    topo, base = 96 * S, 50 * S
    esq, dir_ = 96 * S, 28 * S
    pw, ph = W - esq - dir_, H - topo - base

    strip = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / H
        strip.putpixel((0, y), (int(18 + 12 * t), int(6 + 2 * t), int(42 + 13 * t)))
    img = strip.resize((W, H), Image.NEAREST).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")

    f_tit, f_preco = _fonte(22 * S), _fonte(30 * S)
    f_peq, f_lbl = _fonte(14 * S, bold=False), _fonte(15 * S, bold=False)

    d.text((esq, 22 * S), "CrystalCoin  •  CC / Rubis", font=f_tit, fill=(255, 107, 157))
    d.text((esq, 54 * S), rotulo, font=f_peq, fill=(200, 160, 255))

    if len(pontos) < 2:
        d.text((W // 2, H // 2), "Coletando dados do mercado…", font=f_tit, fill=(200, 160, 255), anchor="mm")
        buf = io.BytesIO()
        img.convert("RGB").resize((W // S, H // S), Image.LANCZOS).save(buf, "PNG")
        buf.seek(0)
        return buf

    if len(pontos) > 240:                    # reduz sem perder o último ponto
        passo = len(pontos) / 240
        pontos = [pontos[int(i * passo)] for i in range(240)] + [pontos[-1]]

    ts = [p[0] for p in pontos]
    ps = [p[1] for p in pontos]
    t0, t1 = ts[0], ts[-1]
    pmin, pmax = min(ps), max(ps)
    if pmax - pmin < pmax * 0.002:
        pmin, pmax = pmin * 0.99, pmax * 1.01
    folga = (pmax - pmin) * 0.10
    pmin, pmax = pmin - folga, pmax + folga

    def X(t):
        return esq + (t - t0) / max(1, t1 - t0) * pw

    def Y(p):
        return topo + (1 - (p - pmin) / (pmax - pmin)) * ph

    subiu = ps[-1] >= ps[0]
    cor = (74, 222, 128) if subiu else (255, 107, 157)

    # grade + rótulos do eixo Y
    for i in range(5):
        v = pmin + (pmax - pmin) * i / 4
        y = Y(v)
        d.line([(esq, y), (W - dir_, y)], fill=(200, 160, 255, 38), width=S)
        d.text((esq - 10 * S, y), f"{v:,.0f}", font=f_lbl, fill=(200, 160, 255), anchor="rm")

    # rótulos do eixo X
    span = t1 - t0
    fmt = "%H:%M" if span <= 2 * 86400 else "%d/%m"
    for i in range(5):
        t = t0 + span * i / 4
        txt = datetime.fromtimestamp(t, TZ).strftime(fmt)
        d.text((X(t), H - base + 14 * S), txt, font=f_lbl, fill=(200, 160, 255), anchor="mt")

    xy = [(X(t), Y(p)) for t, p in pontos]

    # área preenchida com degradê
    poly = xy + [(xy[-1][0], topo + ph), (xy[0][0], topo + ph)]
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)
    grad = ImageOps.invert(Image.linear_gradient("L").resize((W, ph)))
    alpha = Image.new("L", (W, H), 0)
    alpha.paste(grad, (0, topo))
    alpha = ImageChops.multiply(alpha, mask).point(lambda v: int(v * 0.38))
    camada = Image.new("RGBA", (W, H), cor + (255,))
    camada.putalpha(alpha)
    img = Image.alpha_composite(img, camada)
    d = ImageDraw.Draw(img, "RGBA")

    d.line(xy, fill=cor, width=3 * S, joint="curve")
    lx, ly = xy[-1]
    d.ellipse([lx - 9 * S, ly - 9 * S, lx + 9 * S, ly + 9 * S], fill=cor + (70,))
    d.ellipse([lx - 5 * S, ly - 5 * S, lx + 5 * S, ly + 5 * S], fill=(255, 255, 255), outline=cor, width=2 * S)

    var = ps[-1] / ps[0] - 1
    d.text((W - dir_, 22 * S), f"{ps[-1]:,.0f} Rubis", font=f_preco, fill=(255, 255, 255), anchor="ra")
    d.text((W - dir_, 58 * S), f"{var * 100:+.2f}% no período", font=f_peq, fill=cor, anchor="ra")

    buf = io.BytesIO()
    img.convert("RGB").resize((W // S, H // S), Image.LANCZOS).save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# VIEWS
# ─────────────────────────────────────────────────────────────────────────────
PERIODOS = {"1h": (3600, "Última hora"), "24h": (86400, "Últimas 24 horas"), "7d": (7 * 86400, "Últimos 7 dias")}


class PainelView(CrystalView):
    """Botões de período do painel de cotação."""

    def __init__(self, cog: "CrystalCoin", autor_id: int, periodo: str = "24h"):
        super().__init__(timeout=180)
        self.cog, self.autor_id, self.periodo = cog, autor_id, periodo
        self._estilo()

    def _estilo(self):
        for b in self.children:
            if getattr(b, "custom_id", None) in PERIODOS:
                b.style = discord.ButtonStyle.primary if b.custom_id == self.periodo else discord.ButtonStyle.secondary

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("❌ Use `/crystalcoin preco` pra ter o seu próprio painel!", ephemeral=True)
            return False
        return True

    async def _trocar(self, interaction: discord.Interaction, periodo: str):
        self.periodo = periodo
        self._estilo()
        await interaction.response.defer()
        embed, arq = await self.cog.montar_painel(periodo)
        await interaction.edit_original_response(embed=embed, attachments=[arq], view=self)

    @discord.ui.button(label="1H", custom_id="1h", style=discord.ButtonStyle.secondary)
    async def b1h(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trocar(interaction, "1h")

    @discord.ui.button(label="24H", custom_id="24h", style=discord.ButtonStyle.primary)
    async def b24h(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trocar(interaction, "24h")

    @discord.ui.button(label="7D", custom_id="7d", style=discord.ButtonStyle.secondary)
    async def b7d(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trocar(interaction, "7d")

    @discord.ui.button(emoji="🔄", style=discord.ButtonStyle.secondary)
    async def batualizar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trocar(interaction, self.periodo)


class ConfirmarView(CrystalView):
    """Confirmação de compra / venda / envio, com a prévia da cotação."""

    def __init__(self, autor: discord.abc.User, executar: Callable):
        super().__init__(timeout=45)
        self.autor, self.executar, self.usado = autor, executar, False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.autor.id:
            await interaction.response.send_message("❌ Só quem pediu a operação pode confirmar.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.green, emoji="✅")
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.usado:
            return await interaction.response.defer()
        self.usado = True
        await interaction.response.defer()
        try:
            embed = await self.executar()
        except MercadoErro as e:
            embed = discord.Embed(description=str(e), color=discord.Color.red())
        await interaction.edit_original_response(embed=embed, view=None)
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.red, emoji="❌")
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.usado = True
        await interaction.response.edit_message(
            embed=discord.Embed(description="❌ Operação cancelada.", color=discord.Color.red()), view=None)
        self.stop()


# ─────────────────────────────────────────────────────────────────────────────
# COG
# ─────────────────────────────────────────────────────────────────────────────
def apenas_devs_cc():
    async def checar_admin_cc(ctx: commands.Context):
        if ctx.author.id == OWNER_ID:
            return True
        return await devs.find_one({"user_id": ctx.author.id}) is not None
    return commands.check(checar_admin_cc)


class CrystalCoin(commands.Cog, name="CrystalCoin"):
    def __init__(self, bot):
        self.bot = bot
        self._cache_pontos = (0.0, [])

    async def cog_load(self):
        try:
            await asyncio.gather(
                historico.create_index([("t", -1)]),
                historico.create_index("ts", expireAfterSeconds=HISTORICO_DIAS * 86400),
                transacoes.create_index([("user_id", 1), ("ts", -1)]),
                transacoes.create_index([("destino_id", 1), ("ts", -1)]),
                transacoes.create_index([("status", 1), ("ts", 1)]),
            )
        except Exception as e:
            print(f"⚠️ CrystalCoin: erro ao criar índices: {e}")
        self.loop_mercado.start()

    def cog_unload(self):
        self.loop_mercado.cancel()

    # ── tarefa de fundo ──────────────────────────────────────────────────────
    @tasks.loop(seconds=20)
    async def loop_mercado(self):
        try:
            await tick_mercado()
            if await recuperar_pendentes():
                print("🪙 CrystalCoin: operações pendentes recuperadas.")
        except Exception as e:
            print(f"⚠️ CrystalCoin (tick): {e}")

    @loop_mercado.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    # ── helpers ──────────────────────────────────────────────────────────────
    async def _taxa(self, uid: int) -> float:
        return TAXA_PREMIUM if await is_premium(uid) else TAXA

    async def _pontos(self, segundos: int) -> list:
        agora = time.time()
        ts_cache, cache = self._cache_pontos
        if agora - ts_cache > 20 or not cache:
            cur = historico.find({"t": {"$gte": int(agora - 7 * 86400)}}, {"_id": 0, "t": 1, "p": 1, "v": 1}).sort("t", 1)
            cache = await cur.to_list(length=3000)
            self._cache_pontos = (agora, cache)
        return [(x["t"], x["p"], x.get("v", 0)) for x in cache if x["t"] >= agora - segundos]

    @staticmethod
    def _variacao(pontos_7d: list, preco: float, segundos: int) -> float:
        if not pontos_7d:
            return 0.0
        alvo = time.time() - segundos
        base = pontos_7d[0][1]
        for t, p, _ in pontos_7d:
            if t <= alvo:
                base = p
            else:
                break
        return preco / base - 1 if base else 0.0

    async def montar_painel(self, periodo: str):
        m = await garantir_mercado()
        preco = m["R"] / m["C"]
        seg, rotulo = PERIODOS[periodo]
        pts7 = await self._pontos(7 * 86400)
        pts24 = [p for p in pts7 if p[0] >= time.time() - 86400]
        pts_graf = [(t, p) for t, p, _ in pts7 if t >= time.time() - seg] + [(int(time.time()), preco)]

        v1, v24, v7 = (self._variacao(pts7, preco, s) for s in (3600, 86400, 7 * 86400))
        precos24 = [p for _, p, _ in pts24] + [preco]
        vol24 = sum(v for _, _, v in pts24) + m.get("vol_acum", 0)

        buf = await asyncio.get_running_loop().run_in_executor(None, gerar_grafico, pts_graf, rotulo)
        arq = discord.File(buf, filename="crystalcoin.png")

        embed = discord.Embed(
            title="🪙 CrystalCoin (CC)",
            description=f"## {preco:,.0f} 💎 {seta(v24)} {fmt_pct(v24)}\n-# por 1 CC • variação de 24h",
            color=COR_ALTA if v24 >= 0 else COR_BAIXA,
        )
        embed.add_field(name="📊 Variação", inline=True,
                        value=f"1h: `{fmt_pct(v1)}`\n24h: `{fmt_pct(v24)}`\n7d: `{fmt_pct(v7)}`")
        embed.add_field(name="📈 Máx / Mín (24h)", inline=True,
                        value=f"`{max(precos24):,.0f}` / `{min(precos24):,.0f}` 💎")
        embed.add_field(name="🏆 Recordes", inline=True,
                        value=f"Máx: `{m.get('ath', preco):,.0f}` 💎\nMín: `{m.get('atl', preco):,.0f}` 💎")
        embed.add_field(name="🔁 Volume (24h)", inline=True, value=f"`{vol24:,}` 💎")
        embed.add_field(name="💸 Taxa", inline=True,
                        value=f"`{TAXA * 100:g}%` por operação\n`{TAXA_PREMIUM * 100:g}%` no Premium")
        ev = m.get("ultimo_evento")
        if ev and time.time() - ev.get("t", 0) < 86400:
            sinal = "📈" if ev["tipo"] == "boom" else "📉"
            embed.add_field(name="📰 Última notícia", inline=False,
                            value=f"{ev['texto']}\n{sinal} `{ev['pct']:+.1f}%` • <t:{ev['t']}:R>")
        if m.get("pausado"):
            embed.add_field(name="⏸️ Mercado pausado", value="Compras e vendas estão suspensas.", inline=False)
        embed.set_image(url="attachment://crystalcoin.png")
        embed.set_footer(text=f"O preço se atualiza a cada {TICK_SEG // 60} min e reage às compras e vendas")
        return embed, arq

    async def _nome(self, uid: int, guild: Optional[discord.Guild] = None) -> str:
        if guild and (mb := guild.get_member(uid)):
            return mb.display_name
        u = self.bot.get_user(uid)
        if u is None:
            try:
                u = await self.bot.fetch_user(uid)
            except Exception:
                return f"ID {uid}"
        return u.display_name

    # ── GRUPO ────────────────────────────────────────────────────────────────
    @commands.hybrid_group(
        name="crystalcoin", aliases=["cc", "ccoin", "crystalcoins"],
        description="「 CrystalCoin 」Invista na criptomoeda da Crystal usando Rubis",
        invoke_without_command=True,
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def crystalcoin(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🪙 CrystalCoin (CC)",
            description=(
                "A **CrystalCoin** é a criptomoeda da Crystal! Você compra com **Rubis 💎**, o preço sobe e "
                "desce com o mercado (e com a compra/venda de todo mundo) e você vende quando quiser.\n\n"
                "`/crystalcoin preco` — Cotação atual + gráfico\n"
                "`/crystalcoin comprar` — Comprar CC com Rubis\n"
                "`/crystalcoin vender` — Vender CC por Rubis\n"
                "`/crystalcoin carteira` — Seu saldo, custo médio e lucro\n"
                "`/crystalcoin enviar` — Enviar CC pra outro usuário\n"
                "`/crystalcoin rank` — Maiores investidores\n"
                "`/crystalcoin historico` — Suas últimas operações\n\n"
                f"💸 Taxa de **{TAXA * 100:g}%** por operação (**{TAXA_PREMIUM * 100:g}%** no Premium).\n"
                "⚠️ É um jogo: o preço é volátil e você pode ter prejuízo!"
            ),
            color=COR,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @crystalcoin.command(name="preco", description="「 CrystalCoin 」Cotação atual e gráfico", aliases=["price", "cotacao", "mercado", "grafico"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(periodo="Período do gráfico")
    @app_commands.choices(periodo=[
        app_commands.Choice(name="Última hora", value="1h"),
        app_commands.Choice(name="Últimas 24 horas", value="24h"),
        app_commands.Choice(name="Últimos 7 dias", value="7d"),
    ])
    async def cc_preco(self, ctx: commands.Context, periodo: str = "24h"):
        await ctx.defer()
        periodo = periodo.lower() if periodo.lower() in PERIODOS else "24h"
        embed, arq = await self.montar_painel(periodo)
        view = PainelView(self, ctx.author.id, periodo)
        view.message = await ctx.reply(embed=embed, file=arq, view=view, mention_author=False)

    # ── COMPRAR ──────────────────────────────────────────────────────────────
    @crystalcoin.command(name="comprar", description="「 CrystalCoin 」Comprar CrystalCoin com Rubis", aliases=["buy", "invest", "investir"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(valor="Quantos Rubis gastar (ex: 5000, 5k, 50%, tudo)")
    async def cc_comprar(self, ctx: commands.Context, valor: str):
        try:
            u = await economy.find_one({"user_id": ctx.author.id}) or {}
            rubis = parse_quantia(valor, u.get("wallet", 0), casas=0)
            if rubis <= 0:
                raise MercadoErro("❌ O valor precisa ser maior que zero.")
            if rubis > u.get("wallet", 0):
                raise MercadoErro(f"❌ Saldo insuficiente. Você tem **{u.get('wallet', 0):,} 💎**.")
            m = await garantir_mercado()
            if m.get("pausado"):
                raise MercadoErro(MSG_PAUSADO)
            taxa = await self._taxa(ctx.author.id)
            cot = cotar_compra(m["R"], m["C"], rubis, taxa)
        except MercadoErro as e:
            return await ctx.reply(str(e), mention_author=False, ephemeral=True)

        prev = discord.Embed(title="🪙 Confirmar compra", color=COR_ALTA, description=(
            f"Você paga: **{rubis:,} 💎**\n"
            f"Taxa ({taxa * 100:g}%): **{cot.taxa_rubis:,} 💎**\n"
            f"Você recebe: **≈ {fmt_cc(cot.frags)} CC**\n\n"
            f"Preço médio: **{cot.preco_exec:,.0f} 💎/CC** (mercado: {cot.preco_antes:,.0f})\n"
            f"Impacto no preço: **{fmt_pct(cot.impacto)}**\n\n"
            "-# Expira em 45s. Se o preço piorar mais de 1% até você confirmar, a compra é cancelada."))

        async def executar():
            checar_cooldown(ctx.author.id)
            minimo = int(cot.frags * (1 - TOLERANCIA_PRECO))
            c = await op_compra(ctx.author.id, rubis, await self._taxa(ctx.author.id), minimo)
            return discord.Embed(title="✅ Compra realizada!", color=COR_ALTA, description=(
                f"Você comprou **{fmt_cc(c.frags)} CC** por **{rubis:,} 💎**\n"
                f"Preço médio: **{c.preco_exec:,.0f} 💎/CC** • Taxa: **{c.taxa_rubis:,} 💎**\n"
                f"Novo preço de mercado: **{c.preco_depois:,.0f} 💎** ({fmt_pct(c.impacto)})"))

        view = ConfirmarView(ctx.author, executar)
        view.message = await ctx.reply(embed=prev, view=view, mention_author=False)

    # ── VENDER ───────────────────────────────────────────────────────────────
    @crystalcoin.command(name="vender", description="「 CrystalCoin 」Vender CrystalCoin e receber Rubis", aliases=["sell", "resgatar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(quantidade="Quantas CC vender (ex: 0,5, 2, 50%, tudo)")
    async def cc_vender(self, ctx: commands.Context, quantidade: str):
        try:
            u = await economy.find_one({"user_id": ctx.author.id}) or {}
            tenho = int(u.get("crystalcoin", 0))
            frags = parse_quantia(quantidade, tenho, casas=4)
            if frags <= 0:
                raise MercadoErro("❌ A quantidade precisa ser maior que zero.")
            if frags > tenho:
                raise MercadoErro(f"❌ Você só tem **{fmt_cc(tenho)} CC**.")
            m = await garantir_mercado()
            if m.get("pausado"):
                raise MercadoErro(MSG_PAUSADO)
            taxa = await self._taxa(ctx.author.id)
            cot = cotar_venda(m["R"], m["C"], frags, taxa)
        except MercadoErro as e:
            return await ctx.reply(str(e), mention_author=False, ephemeral=True)

        custo = int(u.get("cc_custo", 0))
        baixa = custo if frags == tenho else (custo * frags) // tenho
        lucro = cot.rubis_liquido - baixa
        prev = discord.Embed(title="🪙 Confirmar venda", color=COR_BAIXA, description=(
            f"Você vende: **{fmt_cc(frags)} CC**\n"
            f"Taxa ({taxa * 100:g}%): **{cot.taxa_rubis:,} 💎**\n"
            f"Você recebe: **≈ {cot.rubis_liquido:,} 💎**\n\n"
            f"Preço médio: **{cot.preco_exec:,.0f} 💎/CC** (mercado: {cot.preco_antes:,.0f})\n"
            f"Impacto no preço: **{fmt_pct(cot.impacto)}**\n"
            f"Resultado estimado: **{lucro:+,} 💎** {'🟢' if lucro >= 0 else '🔴'}\n\n"
            "-# Expira em 45s. Se o preço piorar mais de 1% até você confirmar, a venda é cancelada."))

        async def executar():
            checar_cooldown(ctx.author.id)
            minimo = int(cot.rubis_liquido * (1 - TOLERANCIA_PRECO))
            c = await op_venda(ctx.author.id, frags, await self._taxa(ctx.author.id), minimo)
            return discord.Embed(title="✅ Venda realizada!", color=COR_ALTA if c.lucro >= 0 else COR_BAIXA, description=(
                f"Você vendeu **{fmt_cc(c.frags)} CC** e recebeu **{c.rubis_liquido:,} 💎**\n"
                f"Preço médio: **{c.preco_exec:,.0f} 💎/CC** • Taxa: **{c.taxa_rubis:,} 💎**\n"
                f"Resultado: **{c.lucro:+,} 💎** {'🟢' if c.lucro >= 0 else '🔴'}\n"
                f"Novo preço de mercado: **{c.preco_depois:,.0f} 💎** ({fmt_pct(c.impacto)})"))

        view = ConfirmarView(ctx.author, executar)
        view.message = await ctx.reply(embed=prev, view=view, mention_author=False)

    # ── CARTEIRA ─────────────────────────────────────────────────────────────
    @crystalcoin.command(name="carteira", description="「 CrystalCoin 」Ver a carteira de CrystalCoin", aliases=["wallet", "saldo", "bal", "atm"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="De quem ver a carteira")
    async def cc_carteira(self, ctx: commands.Context, membro: Optional[discord.User] = None):
        membro = membro or ctx.author
        u = await economy.find_one({"user_id": membro.id}) or {}
        m = await garantir_mercado()
        preco = m["R"] / m["C"]
        frags, custo = int(u.get("crystalcoin", 0)), int(u.get("cc_custo", 0))
        wallet = int(u.get("wallet", 0))
        valor = int(frags / SCALE * preco)

        embed = discord.Embed(title=f"🪙 Carteira de {membro.display_name}", color=COR)
        embed.add_field(name="🪙 CrystalCoin", value=f"**{fmt_cc(frags)} CC**", inline=True)
        embed.add_field(name="💎 Valor de mercado", value=f"**{valor:,} 💎**", inline=True)
        embed.add_field(name="👜 Rubis na carteira", value=f"**{wallet:,} 💎**", inline=True)
        if frags > 0:
            lucro = valor - custo
            pct = lucro / custo if custo else 0
            embed.add_field(name="📊 Preço médio de compra", value=f"**{custo / (frags / SCALE):,.0f} 💎/CC**", inline=True)
            embed.add_field(name="📈 Resultado (não realizado)", value=f"**{lucro:+,} 💎** ({fmt_pct(pct)}) {seta(lucro)[:1]}", inline=True)
        lr = int(u.get("cc_lucro", 0))
        if lr:
            embed.add_field(name="💰 Resultado realizado", value=f"**{lr:+,} 💎**", inline=True)
        embed.add_field(name="🏦 Patrimônio total", value=f"**{wallet + valor:,} 💎**", inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.set_footer(text=f"1 CC = {preco:,.0f} 💎 agora")
        await ctx.reply(embed=embed, mention_author=False)

    # ── ENVIAR ───────────────────────────────────────────────────────────────
    @crystalcoin.command(name="enviar", description="「 CrystalCoin 」Enviar CrystalCoin pra outro usuário", aliases=["send", "pagar", "pay", "transferir"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Quem vai receber", quantidade="Quantas CC enviar (ex: 0,5, 2, 50%, tudo)")
    async def cc_enviar(self, ctx: commands.Context, membro: discord.User, quantidade: str):
        try:
            if membro.bot:
                raise MercadoErro("❌ Você não pode enviar CC pra bots.")
            if membro.id == ctx.author.id:
                raise MercadoErro("❌ Você não pode enviar CC pra si mesmo.")
            u = await economy.find_one({"user_id": ctx.author.id}) or {}
            tenho = int(u.get("crystalcoin", 0))
            frags = parse_quantia(quantidade, tenho, casas=4)
            if frags <= 0:
                raise MercadoErro("❌ A quantidade precisa ser maior que zero.")
            if frags > tenho:
                raise MercadoErro(f"❌ Você só tem **{fmt_cc(tenho)} CC**.")
        except MercadoErro as e:
            return await ctx.reply(str(e), mention_author=False, ephemeral=True)

        prev = discord.Embed(title="🪙 Confirmar envio", color=COR, description=(
            f"Enviar **{fmt_cc(frags)} CC** pra {membro.mention}?\n"
            "-# Sem taxa e sem efeito no preço. Não dá pra desfazer!"))

        async def executar():
            checar_cooldown(ctx.author.id)
            await op_envio(ctx.author.id, membro.id, frags)
            return discord.Embed(title="✅ CC enviada!", color=COR_ALTA,
                                 description=f"{ctx.author.mention} enviou **{fmt_cc(frags)} CC** pra {membro.mention}.")

        view = ConfirmarView(ctx.author, executar)
        view.message = await ctx.reply(embed=prev, view=view, mention_author=False)

    # ── RANK ─────────────────────────────────────────────────────────────────
    @crystalcoin.command(name="rank", description="「 CrystalCoin 」Maiores investidores de CrystalCoin", aliases=["top", "ranking"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(tipo="Local (servidor) ou Global (todos)")
    @app_commands.choices(tipo=[
        app_commands.Choice(name="🏠 Local — Servidor atual", value="local"),
        app_commands.Choice(name="🌍 Global — Todos os usuários", value="global"),
    ])
    async def cc_rank(self, ctx: commands.Context, tipo: str = "local"):
        await ctx.defer()
        filtro: dict = {"crystalcoin": {"$gt": 0}}
        if tipo.lower() == "local":
            if ctx.guild is None:
                return await ctx.reply("❌ O rank local só funciona em servidores.", mention_author=False)
            filtro["user_id"] = {"$in": [mb.id for mb in ctx.guild.members if not mb.bot]}
            sub = ctx.guild.name
        else:
            sub = "Global"
        docs = await economy.find(filtro).sort("crystalcoin", -1).limit(10).to_list(length=10)
        if not docs:
            return await ctx.reply("❌ Ninguém tem CrystalCoin ainda. Seja o primeiro: `/crystalcoin comprar`!", mention_author=False)
        preco = (await garantir_mercado())
        preco = preco["R"] / preco["C"]
        medalhas = ["🥇", "🥈", "🥉"]
        linhas = []
        for i, d in enumerate(docs):
            nome = await self._nome(d["user_id"], ctx.guild)
            linhas.append(f"{medalhas[i] if i < 3 else f'`{i + 1}.`'} **{nome}** — {fmt_cc(d['crystalcoin'])} CC "
                          f"(≈ {int(d['crystalcoin'] / SCALE * preco):,} 💎)")
        embed = discord.Embed(title="🏆 Maiores investidores de CrystalCoin", description="\n".join(linhas), color=COR)
        embed.set_footer(text=f"{sub} • 1 CC = {preco:,.0f} 💎")
        await ctx.reply(embed=embed, mention_author=False)

    # ── HISTÓRICO ────────────────────────────────────────────────────────────
    @crystalcoin.command(name="historico", description="「 CrystalCoin 」Suas últimas operações", aliases=["extrato", "history", "tx"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def cc_historico(self, ctx: commands.Context):
        uid = ctx.author.id
        docs = await transacoes.find(
            {"status": "concluida", "$or": [{"user_id": uid}, {"destino_id": uid}]}
        ).sort("ts", -1).limit(10).to_list(length=10)
        if not docs:
            return await ctx.reply("📭 Você ainda não fez nenhuma operação com CrystalCoin.", mention_author=False, ephemeral=True)
        linhas = []
        for d in docs:
            quando = f"<t:{d['t']}:R>"
            if d["tipo"] == "compra":
                linhas.append(f"🟢 Compra • **{fmt_cc(d['frags'])} CC** por {d['rubis']:,} 💎 • {quando}")
            elif d["tipo"] == "venda":
                res = d["rubis"] - d.get("custo_baixa", 0)
                linhas.append(f"🔴 Venda • **{fmt_cc(d['frags'])} CC** → {d['rubis']:,} 💎 ({res:+,}) • {quando}")
            elif d["user_id"] == uid:
                linhas.append(f"📤 Envio • **{fmt_cc(d['frags'])} CC** pra <@{d['destino_id']}> • {quando}")
            else:
                linhas.append(f"📥 Recebido • **{fmt_cc(d['frags'])} CC** de <@{d['user_id']}> • {quando}")
        embed = discord.Embed(title="📜 Suas últimas operações", description="\n".join(linhas), color=COR)
        await ctx.reply(embed=embed, mention_author=False)

    # ── ADMIN (só devs, só prefixo) ──────────────────────────────────────────
    @commands.group(name="ccadmin", hidden=True, invoke_without_command=True)
    @apenas_devs_cc()
    async def ccadmin(self, ctx: commands.Context):
        await ctx.reply("`*ccadmin pausar` • `*ccadmin retomar` • `*ccadmin evento <boom|crash> <pct> [texto]` • "
                        "`*ccadmin status` • `*ccadmin recuperar`", mention_author=False)

    @ccadmin.command(name="pausar")
    @apenas_devs_cc()
    async def ccadmin_pausar(self, ctx: commands.Context):
        await garantir_mercado()
        await mercado.update_one({"_id": MERCADO_ID}, {"$set": {"pausado": True}, "$inc": {"versao": 1}})
        await ctx.reply("⏸️ Mercado da CrystalCoin **pausado**.", mention_author=False)

    @ccadmin.command(name="retomar")
    @apenas_devs_cc()
    async def ccadmin_retomar(self, ctx: commands.Context):
        await garantir_mercado()
        await mercado.update_one({"_id": MERCADO_ID}, {"$set": {"pausado": False}, "$inc": {"versao": 1}})
        await ctx.reply("▶️ Mercado da CrystalCoin **retomado**.", mention_author=False)

    @ccadmin.command(name="evento")
    @apenas_devs_cc()
    async def ccadmin_evento(self, ctx: commands.Context, tipo: str, pct: float, *, texto: str = ""):
        tipo = tipo.lower()
        if tipo not in ("boom", "crash") or not (0 < pct <= 50):
            return await ctx.reply("Uso: `*ccadmin evento <boom|crash> <1-50> [texto]`", mention_author=False)
        texto = texto or "📢 A equipe da Crystal movimentou o mercado!"
        novo = await aplicar_evento_manual(tipo, pct, texto)
        await ctx.reply(f"✅ Evento aplicado. Novo preço: **{novo:,.0f} 💎**.", mention_author=False)

    @ccadmin.command(name="status")
    @apenas_devs_cc()
    async def ccadmin_status(self, ctx: commands.Context):
        m = await garantir_mercado()
        pend = await transacoes.count_documents({"status": {"$in": ["iniciada", "mercado_ok", "destino_ok"]}})
        await ctx.reply(
            f"Preço: **{m['R'] / m['C']:,.2f}** • Reservas R={m['R']:,.0f} C={m['C']:,.2f} • "
            f"versão {m['versao']} • vol_mult {m.get('vol_mult', 1):.2f} • "
            f"{'⏸️ pausado' if m.get('pausado') else '▶️ ativo'} • pendências: {pend}",
            mention_author=False)

    @ccadmin.command(name="recuperar")
    @apenas_devs_cc()
    async def ccadmin_recuperar(self, ctx: commands.Context):
        n = await recuperar_pendentes(limite_seg=0)
        await ctx.reply(f"🛠️ {n} operação(ões) pendente(s) resolvida(s).", mention_author=False)


async def setup(bot):
    await bot.add_cog(CrystalCoin(bot))
