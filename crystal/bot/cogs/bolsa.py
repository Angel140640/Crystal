"""
Crystal — Bolsa de Valores (simulada)

Uma bolsa com empresas fictícias do universo Crystal, negociada em RUBIS
(campo `wallet` da collection `economy`).

COMO FUNCIONA
─────────────
• Cada empresa tem um "pool virtual" de produto constante (x·y = k), como a
  CrystalCoin: comprar sobe o preço, vender derruba, e como o modelo é
  path-independent, comprar e vender logo em seguida NUNCA dá lucro.
• A cada TICK_SEG segundos os preços se mexem: um fator de MERCADO (que puxa
  todas as ações, cada uma com seu "beta"), a volatilidade própria de cada
  empresa e, raramente, notícias (boom/crash) da empresa ou do mercado todo.
  Tudo calibrado pra retorno esperado ZERO: segurar ação não imprime rubis.
• DIVIDENDOS: as empresas "pagadoras" distribuem proventos de tempos em tempos
  e o preço cai o valor do dividendo no dia (como na vida real). Ou seja, é
  neutro: não é fonte de rubis, só um jeito de receber em caixa.
• TAXAS PRA TODO MUNDO (Premium paga menos, mas NINGUÉM fica isento):
    - corretagem em toda compra e venda;
    - imposto de renda sobre o LUCRO de cada venda;
    - imposto de renda sobre os dividendos recebidos.
  Taxas são queimadas (sumidouro de rubis).

Tudo que mexe em dinheiro é atômico em UM documento do Mongo (`economy`), com
marcador `bolsa_pend`; operações travadas por queda do bot são recuperadas
sozinhas. crystal e arcane carregam esta cog juntos: o tick é "eleito" via Mongo.

CAMPOS NOVOS no documento do usuário em `economy`:
  bolsa.<TICKER>.q   int   quantidade de ações
  bolsa.<TICKER>.c   int   custo total ainda "investido" nelas (rubis)
  bolsa_lucro        int   lucro/prejuízo realizado (já líquido de taxas)
  bolsa_taxas        int   total pago em taxas e impostos
  bolsa_proventos    int   total recebido em dividendos (líquido)
  bolsa_pend / bolsa_divs  listas de marcadores internos
"""
import asyncio
import io
import math
import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import discord
from bson import ObjectId
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.db import (
    bolsa_dividendos as dividendos,
    bolsa_empresas as empresas,
    bolsa_estado as estado,
    bolsa_historico as historico,
    bolsa_noticias as noticias,
    bolsa_transacoes as transacoes,
    devs,
    economy,
)
from utils.vip_decorator import is_premium

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURAÇÃO — mexa aqui pra ajustar a bolsa
# ─────────────────────────────────────────────────────────────────────────────
OWNER_ID = 1415163300546875492
TZ = ZoneInfo("America/Sao_Paulo")

# sigma = volatilidade por tick · beta = sensibilidade ao mercado · R = profundidade
# (rubis no pool virtual: maior = o preço mexe menos com as compras dos usuários)
# div = dividendo semanal médio (fração do preço) · evt = chance de notícia por tick
EMPRESAS = {
    "CRYS": dict(nome="Crystal Corp.", setor="Tecnologia", emoji="💠", preco=120.0, sigma=0.0050, beta=1.0,
                 R=40_000_000, div=0.006, evt=0.003, acoes=10_000_000,
                 desc="A dona do bot mais brilhante do Discord. A \"blue chip\" da bolsa: estável e confiável."),
    "BANC": dict(nome="Banco Crystal", setor="Financeiro", emoji="🏦", preco=85.0, sigma=0.0030, beta=0.7,
                 R=40_000_000, div=0.009, evt=0.002, acoes=20_000_000,
                 desc="O banco que guarda os rubis de todo mundo. Pouco emocionante, paga bons dividendos."),
    "SAPO": dict(nome="Sapinho Foods", setor="Alimentos", emoji="🐸", preco=45.0, sigma=0.0040, beta=0.5,
                 R=20_000_000, div=0.007, evt=0.003, acoes=15_000_000,
                 desc="Rações premium pra tamagotchis. Defensiva: sobe e cai devagarinho."),
    "RUBI": dict(nome="Rubis Mineração", setor="Mineração", emoji="💎", preco=250.0, sigma=0.0070, beta=1.1,
                 R=30_000_000, div=0.008, evt=0.004, acoes=5_000_000,
                 desc="Escava rubis dia e noite. Segue o humor do mercado e paga dividendos."),
    "DINO": dict(nome="Dino Energia", setor="Energia", emoji="🦖", preco=60.0, sigma=0.0070, beta=0.9,
                 R=20_000_000, div=0.006, evt=0.004, acoes=12_000_000,
                 desc="Combustível fóssil, literalmente. Oscila bastante com notícias do setor."),
    "VORT": dict(nome="Vortex Games", setor="Games", emoji="🎮", preco=35.0, sigma=0.0100, beta=1.3,
                 R=12_000_000, div=0.0, evt=0.006, acoes=8_000_000,
                 desc="Estúdio de jogos. Sem dividendos: reinveste tudo. Sobe e desce com os lançamentos."),
    "LUNA": dict(nome="Luna Space", setor="Espaço", emoji="🚀", preco=400.0, sigma=0.0120, beta=1.5,
                 R=10_000_000, div=0.0, evt=0.007, acoes=2_000_000,
                 desc="Turismo lunar. Alto risco, alto retorno... ou alto prejuízo."),
    "MEME": dict(nome="Meme Stonks", setor="Memes", emoji="🤡", preco=5.0, sigma=0.0200, beta=1.0,
                 R=5_000_000, div=0.0, evt=0.010, acoes=100_000_000,
                 desc="Vale o que a internet quiser que valha. Só pra quem tem estômago."),
}

SIGMA_M = 0.0025                  # volatilidade do fator de mercado por tick
P_MERCADO = 0.002                 # chance de notícia do mercado inteiro por tick
SALTO_MERCADO = (0.02, 0.06)      # tamanho (log) de uma notícia de mercado
SALTO_EMPRESA = (0.04, 0.12)      # tamanho (log) de uma notícia de empresa
RET_MAX = 0.25                    # nenhum tick mexe mais que isso
BANDA = 4.0                       # fora de ancora/4 … ancora*4 o preço é puxado de volta
REVERSAO = 0.05

TICK_SEG = 300                    # os preços se mexem a cada 5 minutos
DIV_INTERVALO = 7 * 86400         # dividendos a cada ~7 dias (±15%)
MAX_TRADE_FRAC = 0.04             # máx. por operação: 4% das ações do pool
TOLERANCIA_PRECO = 0.01           # confirmou e o preço piorou mais de 1%? aborta
COOLDOWN_TRADE = 4.0
HISTORICO_DIAS = 60
PENDENCIA_SEG = 120


@dataclass(frozen=True)
class Taxas:
    corretagem: float   # sobre o valor de cada compra e venda
    ir: float           # sobre o LUCRO de cada venda
    ir_div: float       # sobre os dividendos recebidos


TAXAS_NORMAL = Taxas(corretagem=0.005, ir=0.15, ir_div=0.10)
TAXAS_PREMIUM = Taxas(corretagem=0.0025, ir=0.10, ir_div=0.07)   # desconto, mas NÃO isento
CORRETAGEM_MIN = 1

COR = discord.Color.from_str("#a78bfa")
COR_ALTA = discord.Color.from_str("#4ade80")
COR_BAIXA = discord.Color.from_str("#ff6b9d")

NOTICIAS_BOOM = [
    "📈 {nome} anuncia lucro recorde e as ações disparam!",
    "🚀 Rumores de uma grande aquisição fazem {tk} voar!",
    "💰 Investidores correm pra comprar {tk} depois de um balanço surpreendente!",
]
NOTICIAS_CRASH = [
    "📉 Escândalo na {nome}: investidores correm pra vender!",
    "💥 {tk} despenca após um balanço decepcionante.",
    "⚠️ Rumores de fraude derrubam as ações da {nome}.",
]
NOTICIAS_MERCADO_BOOM = [
    "🌍 Onda de otimismo: o mercado inteiro sobe!",
    "🏦 Boa notícia na economia da Crystal: a bolsa está em festa!",
]
NOTICIAS_MERCADO_CRASH = [
    "🌋 Pânico geral! A bolsa despenca!",
    "🧨 Crise na economia da Crystal: todo mundo vendendo!",
]

MSG_PAUSADO = "⏸️ A negociação está **pausada** no momento. Tente mais tarde!"
MSG_PRECO_MUDOU = "📊 O preço mudou enquanto você decidia e ficou pior pra você. Confira a cotação e tente de novo!"
MSG_OCUPADO = "⏳ A bolsa está agitada agora, tente de novo em instantes."


class BolsaErro(Exception):
    """Erro 'esperado' de negócio — a mensagem é mostrada ao usuário."""


def _e_cosh(a: float, b: float, beta: float = 1.0) -> float:
    """E[cosh(beta·J)] pra J uniforme em [a, b] (correção de martingale dos eventos)."""
    x0, x1 = a * beta, b * beta
    return (math.sinh(x1) - math.sinh(x0)) / (x1 - x0)


def _ajuste_empresa(spec: dict) -> float:
    p = spec.get("evt", 0.004)
    return math.log(1 - p + p * _e_cosh(*SALTO_EMPRESA))


def _ajuste_mercado(beta: float) -> float:
    return math.log(1 - P_MERCADO + P_MERCADO * _e_cosh(*SALTO_MERCADO, beta))


def limites(spec: dict) -> tuple:
    """(piso, teto) absolutos do preço de uma empresa."""
    return max(0.5, spec["preco"] / 10), spec["preco"] * 20


# ─────────────────────────────────────────────────────────────────────────────
# MATEMÁTICA (funções puras — fáceis de testar)
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Cot:
    q: int
    bruto: int            # compra: custo das ações · venda: valor bruto recebido
    corretagem: int
    ir: int               # só na venda
    total: int            # compra: o que o usuário PAGA · venda: o que ele RECEBE
    preco_antes: float
    preco_depois: float
    preco_exec: float     # rubis por ação já com as taxas
    R: float
    C: float
    custo_baixa: int = 0  # venda: parte do custo que sai junto
    lucro: int = 0        # venda: líquido recebido - custo_baixa

    @property
    def impacto(self) -> float:
        return self.preco_depois / self.preco_antes - 1


def cotar_compra(R: float, C: float, q: int, taxas: Taxas, piso_teto: tuple) -> Cot:
    if q < 1:
        raise BolsaErro("❌ Quantidade inválida.")
    maximo = int(C * MAX_TRADE_FRAC)
    if q > maximo:
        raise BolsaErro(f"❌ Máximo por operação nessa ação: **{maximo:,} ações**. Divida em várias compras!")
    k = R * C
    C2 = C - q
    R2 = k / C2
    bruto = max(1, math.ceil(round(R2 - R, 6)))             # arredonda a favor da casa
    corr = max(CORRETAGEM_MIN, math.ceil(bruto * taxas.corretagem))
    pa, pd = R / C, R2 / C2
    if pd > piso_teto[1]:
        raise BolsaErro("📈 Essa ação está no teto de preço. Espere o mercado respirar!")
    return Cot(q=q, bruto=bruto, corretagem=corr, ir=0, total=bruto + corr, preco_antes=pa, preco_depois=pd,
               preco_exec=(bruto + corr) / q, R=R2, C=C2)


def cotar_venda(R: float, C: float, q: int, taxas: Taxas, custo_baixa: int, piso_teto: tuple) -> Cot:
    if q < 1:
        raise BolsaErro("❌ Quantidade inválida.")
    k = R * C
    C2 = C + q
    R2 = k / C2
    if q > C * MAX_TRADE_FRAC:
        raise BolsaErro("❌ Essa venda é grande demais pro mercado. Divida em várias vendas!")
    bruto = math.floor(round(R - R2, 6))                    # arredonda a favor da casa
    if bruto < 1:
        raise BolsaErro("❌ Essa quantidade vale menos de 1 💎, é pequena demais pra vender.")
    corr = min(bruto, max(CORRETAGEM_MIN, math.ceil(bruto * taxas.corretagem)))
    ganho = bruto - corr - custo_baixa
    ir = int(max(0, ganho) * taxas.ir)
    liquido = bruto - corr - ir
    if liquido < 1:
        raise BolsaErro("❌ Depois das taxas não sobraria nada. Essa venda é pequena demais.")
    pa, pd = R / C, R2 / C2
    if pd < piso_teto[0]:
        raise BolsaErro("📉 Essa ação está no piso de preço. Espere o mercado respirar!")
    return Cot(q=q, bruto=bruto, corretagem=corr, ir=ir, total=liquido, preco_antes=pa, preco_depois=pd,
               preco_exec=liquido / q, R=R2, C=C2, custo_baixa=custo_baixa, lucro=liquido - custo_baixa)


def qtd_max_compra(R: float, C: float, carteira: int, taxas: Taxas, piso_teto: tuple) -> int:
    """Maior quantidade de ações que cabe no saldo (busca binária; custo é crescente)."""
    lo, hi = 0, int(C * MAX_TRADE_FRAC)
    while lo < hi:
        meio = (lo + hi + 1) // 2
        try:
            ok = cotar_compra(R, C, meio, taxas, piso_teto).total <= carteira
        except BolsaErro:
            ok = False
        lo, hi = (meio, hi) if ok else (lo, meio - 1)
    return lo


def proximo_estado(doc: dict, spec: dict, ret_m: float, salto_m: float, rnd,
                   dividendo: float = 0.0, log_forcado: Optional[float] = None) -> dict:
    """
    Próximo tick de UMA empresa. `ret_m` = parte contínua do fator de mercado
    (SIGMA_M·ε) e `salto_m` = notícia de mercado (±J ou 0), ambos já sorteados
    pro mercado todo neste tick. Retorna R, C, preco, vol_mult e (se houve) o evento.
    """
    R, C = doc["R"], doc["C"]
    P = R / C
    vm = doc.get("vol_mult", 1.0)
    beta = spec["beta"]
    sig = spec["sigma"] * vm
    eps = rnd.gauss(0.0, 1.0)
    evento = None
    piso, teto = limites(spec)

    if log_forcado is not None:
        ret = log_forcado
    else:
        var = (beta * SIGMA_M) ** 2 + sig ** 2
        ret = (-0.5 * var - _ajuste_empresa(spec) - _ajuste_mercado(beta)
               + beta * ret_m + sig * eps + beta * salto_m)
        if rnd.random() < spec.get("evt", 0.004):
            alta = rnd.random() < 0.5
            salto = rnd.uniform(*SALTO_EMPRESA)
            ret += salto if alta else -salto
            evento = {"tipo": "boom" if alta else "crash",
                      "pct": round((math.exp(salto if alta else -salto) - 1) * 100, 1)}
        desvio = math.log(P / spec["preco"])
        lim = math.log(BANDA)
        if abs(desvio) > lim:                                  # fora da banda: puxa de volta
            ret -= REVERSAO * (desvio - math.copysign(lim, desvio))

    ret = max(-RET_MAX, min(RET_MAX, ret))
    P2 = min(teto, max(piso, P * math.exp(ret)))
    if dividendo > 0:                                          # preço "ex-dividendo"
        P2 = max(piso, P2 - dividendo)
    ret_real = math.log(P2 / P)
    R2 = R * math.exp(ret_real / 2)                            # reescala mantendo k = R·C
    C2 = C * math.exp(-ret_real / 2)
    vm2 = min(2.0, max(0.6, 0.94 * vm + 0.06 * (0.25 + 0.94 * abs(eps))))
    return {"R": R2, "C": C2, "preco": R2 / C2, "vol_mult": vm2, "evento": evento}


def indice(precos: dict) -> float:
    """Índice Crystal (ICRY): média simples de preço/preço_inicial × 1000."""
    xs = [precos[tk] / EMPRESAS[tk]["preco"] for tk in EMPRESAS if tk in precos]
    return 1000 * sum(xs) / len(xs) if xs else 1000.0


# ─────────────────────────────────────────────────────────────────────────────
# PARSE / FORMATAÇÃO
# ─────────────────────────────────────────────────────────────────────────────
_TUDO = {"tudo", "all", "max", "maximo", "máximo", "todas", "todos"}
from utils.valor import SUFIXOS as _SUFIXOS, SUFIXOS_RE as _SUF_RE
_ERRO_QTD = "❌ Quantidade inválida. Exemplos: `10`, `1k`, `50%`, `tudo`."


def parse_qtd(texto: str, maximo: int) -> int:
    t = (texto or "").strip().lower().replace(" ", "")
    if t.endswith("ações"):
        t = t[:-5]
    elif t.endswith("acoes"):
        t = t[:-5]
    if not t or len(t) > 20:
        raise BolsaErro(_ERRO_QTD)
    if t in _TUDO:
        return maximo
    if t.endswith("%"):
        try:
            pct = float(t[:-1].replace(",", "."))
        except ValueError:
            raise BolsaErro(_ERRO_QTD)
        if not (0 < pct <= 100):
            raise BolsaErro("❌ A porcentagem precisa estar entre 0 e 100.")
        return int(maximo * pct / 100)
    m = re.fullmatch(rf"(\d+(?:[.,]\d+)?)({_SUF_RE})?", t) or re.fullmatch(r"(\d{1,3}(?:\.\d{3})+)()", t)
    if not m:
        raise BolsaErro(_ERRO_QTD)
    num, suf = m.group(1), m.group(2)
    if suf:
        return int(float(num.replace(",", ".")) * _SUFIXOS[suf])
    if "," in num or ("." in num and not re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num)):
        raise BolsaErro("❌ Ações são inteiras: use `10`, não `10,5`.")
    return int(num.replace(".", ""))


def fmt_pct(p: float) -> str:
    return f"{p * 100:+.2f}%"


def seta(p: float) -> str:
    return "🟢" if p > 0 else ("🔴" if p < 0 else "⚪")


def _agora_dt() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def norm_ticker(t: str) -> str:
    tk = (t or "").strip().upper()
    if tk not in EMPRESAS:
        raise BolsaErro(f"❌ Não existe a ação **{tk or '?'}**. Veja `/bolsa mercado` — "
                        f"disponíveis: {', '.join(f'`{x}`' for x in EMPRESAS)}.")
    return tk


async def taxas_de(uid: int) -> Taxas:
    return TAXAS_PREMIUM if await is_premium(uid) else TAXAS_NORMAL


# ─────────────────────────────────────────────────────────────────────────────
# BANCO DE DADOS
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
        raise BolsaErro(f"⏳ Calma! Espere **{math.ceil(falta)}s** pra fazer outra operação.")
    _ultimo_trade[uid] = agora
    if len(_ultimo_trade) > 5000:
        _ultimo_trade.clear()


async def garantir_bolsa() -> None:
    """Cria (idempotente) o estado geral e as empresas que ainda não existem."""
    agora = time.time()
    await estado.update_one({"_id": "mercado"}, {"$setOnInsert": {
        "proximo_tick": 0, "pausado": False, "arrecadado": 0, "criado_em": agora}}, upsert=True)
    novas = False
    for tk, s in EMPRESAS.items():
        if await empresas.find_one({"_id": tk}, {"_id": 1}):
            continue
        novas = True
        await empresas.update_one({"_id": tk}, {"$setOnInsert": {
            "R": float(s["R"]), "C": s["R"] / s["preco"], "preco": s["preco"], "versao": 0, "vol_mult": 1.0,
            "vol_acum": 0, "pausado": False, "ath": s["preco"], "atl": s["preco"],
            "proximo_div": agora + DIV_INTERVALO * random.uniform(0.3, 1.0) if s.get("div") else None,
            "ultimo_div": None, "ultimo_evento": None}}, upsert=True)
    if novas and not await historico.find_one({}, {"_id": 1}):
        await historico.insert_one({"t": int(agora), "ts": _agora_dt(),
                                    "p": {tk: s["preco"] for tk, s in EMPRESAS.items()}, "v": {}})


async def get_empresa(tk: str) -> dict:
    d = await empresas.find_one({"_id": tk})
    if d is None:
        await garantir_bolsa()
        d = await empresas.find_one({"_id": tk})
    return d


async def aplicar_empresa(tk: str, cotar: Callable, tentativas: int = 8) -> Cot:
    """Aplica uma operação ao pool da empresa com versionamento otimista."""
    for _ in range(tentativas):
        d = await get_empresa(tk)
        est = await estado.find_one({"_id": "mercado"}) or {}
        if d.get("pausado") or est.get("pausado"):
            raise BolsaErro(MSG_PAUSADO)
        cot = cotar(d["R"], d["C"])
        r = await empresas.update_one(
            {"_id": tk, "versao": d["versao"]},
            {"$set": {"R": cot.R, "C": cot.C, "preco": cot.preco_depois},
             "$inc": {"versao": 1, "vol_acum": cot.bruto},
             "$max": {"ath": cot.preco_depois}, "$min": {"atl": cot.preco_depois}},
        )
        if r.matched_count:
            return cot
        await asyncio.sleep(random.uniform(0.02, 0.08))
    raise BolsaErro(MSG_OCUPADO)


def _pos(u: dict, tk: str) -> tuple:
    p = (u.get("bolsa") or {}).get(tk) or {}
    return int(p.get("q", 0)), int(p.get("c", 0))


async def _tx_novo(tipo: str, uid: int, **campos) -> dict:
    tx = {"_id": ObjectId(), "tipo": tipo, "user_id": uid, "status": "iniciada",
          "ts": _agora_dt(), "t": int(time.time()), **campos}
    await transacoes.insert_one(tx)
    return tx


# ── liquidação exatamente-uma-vez (guiada pelo marcador `bolsa_pend`) ────────
async def _liquidar_credito(tx: dict) -> bool:
    tid, tk = str(tx["_id"]), tx["ticker"]
    if tx["tipo"] == "compra":
        inc = {"wallet": tx["reserva"] - tx["total"],            # devolve a sobra da reserva
               f"bolsa.{tk}.q": tx["qtd"], f"bolsa.{tk}.c": tx["total"], "bolsa_taxas": tx["corretagem"]}
    else:
        inc = {"wallet": tx["total"], "bolsa_lucro": tx["total"] - tx["custo_baixa"],
               "bolsa_taxas": tx["corretagem"] + tx["ir"]}
    r = await economy.update_one({"user_id": tx["user_id"], "bolsa_pend": tid},
                                 {"$inc": inc, "$pull": {"bolsa_pend": tid}})
    if r.matched_count and tx.get("corretagem", 0) + tx.get("ir", 0) > 0:
        try:
            await estado.update_one({"_id": "mercado"}, {"$inc": {"arrecadado": tx["corretagem"] + tx.get("ir", 0)}})
        except Exception:
            pass                                                 # estatística, não é crítica
    return r.matched_count == 1


async def _liquidar_estorno(tx: dict) -> bool:
    tid, tk = str(tx["_id"]), tx["ticker"]
    if tx["tipo"] == "compra":
        inc = {"wallet": tx["reserva"]}
    else:
        inc = {f"bolsa.{tk}.q": tx["qtd"], f"bolsa.{tk}.c": tx["custo_baixa"]}
    r = await economy.update_one({"user_id": tx["user_id"], "bolsa_pend": tid},
                                 {"$inc": inc, "$pull": {"bolsa_pend": tid}})
    return r.matched_count == 1


async def op_compra(uid: int, tk: str, q: int, taxas: Taxas, max_total: Optional[int] = None) -> Cot:
    """
    Compra `q` ações. `max_total` = o máximo que o usuário aceita pagar (a prévia
    + tolerância); sem ele usa a tolerância padrão em cima da cotação atual.
    """
    spec = EMPRESAS[tk]
    async with _lock(uid):
        d = await get_empresa(tk)
        est = await estado.find_one({"_id": "mercado"}) or {}
        if d.get("pausado") or est.get("pausado"):
            raise BolsaErro(MSG_PAUSADO)
        u = await economy.find_one({"user_id": uid}) or {}
        carteira = int(u.get("wallet", 0))
        pre = cotar_compra(d["R"], d["C"], q, taxas, limites(spec))
        if carteira < pre.total:
            raise BolsaErro(f"❌ Saldo insuficiente. Essa compra custa **{pre.total:,} 💎** e você tem **{carteira:,} 💎**.")
        teto_pago = max_total if max_total is not None else math.ceil(pre.total * (1 + TOLERANCIA_PRECO))
        if pre.total > teto_pago:
            raise BolsaErro(MSG_PRECO_MUDOU)
        reserva = min(carteira, teto_pago)                      # o que fica "segurado" enquanto executa

        tx = await _tx_novo("compra", uid, ticker=tk, qtd=q, reserva=reserva, total=0, corretagem=0, ir=0)
        tid = str(tx["_id"])
        r = await economy.update_one({"user_id": uid, "wallet": {"$gte": reserva}},
                                     {"$inc": {"wallet": -reserva}, "$push": {"bolsa_pend": tid}})
        if r.matched_count == 0:
            await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "recusada"}})
            raise BolsaErro("❌ Saldo insuficiente.")

        def _cotar(R, C):
            cot = cotar_compra(R, C, q, taxas, limites(spec))
            if cot.total > reserva:
                raise BolsaErro(MSG_PRECO_MUDOU)
            return cot

        try:
            cot = await aplicar_empresa(tk, _cotar)
        except Exception:
            await _liquidar_estorno(tx)
            await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "estornada"}})
            raise

        tx.update(total=cot.total, corretagem=cot.corretagem)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {
            "status": "mercado_ok", "total": cot.total, "corretagem": cot.corretagem,
            "preco_exec": cot.preco_exec, "preco_depois": cot.preco_depois}})
        await _liquidar_credito(tx)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "concluida"}})
        return cot


async def _debitar_acoes(uid: int, tk: str, q: int) -> dict:
    """Tira `q` ações (e a parte proporcional do custo) de forma atômica, deixando o marcador."""
    campo_q, campo_c = f"bolsa.{tk}.q", f"bolsa.{tk}.c"
    for _ in range(5):
        u = await economy.find_one({"user_id": uid}) or {}
        q0, c0 = _pos(u, tk)
        if q > q0:
            raise BolsaErro(f"❌ Você só tem **{q0:,} ações** de {tk}.")
        baixa = c0 if q == q0 else (c0 * q) // q0
        tx = await _tx_novo("venda", uid, ticker=tk, qtd=q, custo_baixa=baixa, total=0, corretagem=0, ir=0)
        r = await economy.update_one(
            {"user_id": uid, campo_q: q0, campo_c: c0},
            {"$inc": {campo_q: -q, campo_c: -baixa}, "$push": {"bolsa_pend": str(tx["_id"])}})
        if r.matched_count:
            return tx
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "cancelada"}})
        await asyncio.sleep(random.uniform(0.02, 0.08))
    raise BolsaErro(MSG_OCUPADO)


async def op_venda(uid: int, tk: str, q: int, taxas: Taxas, min_liquido: int = 0) -> Cot:
    spec = EMPRESAS[tk]
    async with _lock(uid):
        d = await get_empresa(tk)
        est = await estado.find_one({"_id": "mercado"}) or {}
        if d.get("pausado") or est.get("pausado"):
            raise BolsaErro(MSG_PAUSADO)
        u = await economy.find_one({"user_id": uid}) or {}
        q0, c0 = _pos(u, tk)
        if q > q0:
            raise BolsaErro(f"❌ Você só tem **{q0:,} ações** de {tk}.")
        baixa_est = c0 if q == q0 else (c0 * q) // q0
        pre = cotar_venda(d["R"], d["C"], q, taxas, baixa_est, limites(spec))
        if pre.total < min_liquido:
            raise BolsaErro(MSG_PRECO_MUDOU)

        tx = await _debitar_acoes(uid, tk, q)

        def _cotar(R, C):
            cot = cotar_venda(R, C, q, taxas, tx["custo_baixa"], limites(spec))
            if cot.total < min_liquido:
                raise BolsaErro(MSG_PRECO_MUDOU)
            return cot

        try:
            cot = await aplicar_empresa(tk, _cotar)
        except Exception:
            await _liquidar_estorno(tx)
            await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "estornada"}})
            raise

        tx.update(total=cot.total, corretagem=cot.corretagem, ir=cot.ir)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {
            "status": "mercado_ok", "total": cot.total, "corretagem": cot.corretagem, "ir": cot.ir,
            "preco_exec": cot.preco_exec, "preco_depois": cot.preco_depois}})
        await _liquidar_credito(tx)
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": "concluida"}})
        return cot


async def recuperar_pendentes(limite_seg: int = PENDENCIA_SEG) -> int:
    """Resolve operações/dividendos que travaram. Sempre a favor do usuário e idempotente."""
    corte = _agora_dt() - timedelta(seconds=limite_seg)
    n = 0
    cur = transacoes.find({"status": {"$in": ["iniciada", "mercado_ok"]}, "ts": {"$lt": corte}}).limit(50)
    async for tx in cur:
        if tx["status"] == "mercado_ok":
            await _liquidar_credito(tx)
            novo = "concluida"
        else:
            novo = "estornada" if await _liquidar_estorno(tx) else "cancelada"
        await transacoes.update_one({"_id": tx["_id"]}, {"$set": {"status": novo}})
        n += 1
    # dividendo criado mas o preço ex-dividendo talvez nunca tenha sido aplicado
    async for ev in dividendos.find({"status": "criado", "ts": {"$lt": corte}}).limit(20):
        emp = await empresas.find_one({"_id": ev["ticker"]}, {"ultimo_div": 1})
        aplicado = bool(emp and (emp.get("ultimo_div") or {}).get("id") == str(ev["_id"]))
        await dividendos.update_one({"_id": ev["_id"]}, {"$set": {"status": "pendente" if aplicado else "cancelado"}})
        n += 1
    return n


async def postar_noticia(tk: Optional[str], tipo: str, texto: str, pct: float = 0.0, agora: Optional[float] = None) -> None:
    agora = agora if agora is not None else time.time()
    await noticias.insert_one({"t": int(agora), "ts": _agora_dt(), "ticker": tk, "tipo": tipo,
                               "texto": texto, "pct": pct})


async def tick_bolsa(rnd=None, agora: Optional[float] = None) -> bool:
    """Roda UM tick de preços de todas as empresas. Só um processo (crystal/arcane) ganha cada tick."""
    rnd = rnd or random
    agora = agora if agora is not None else time.time()
    await garantir_bolsa()
    claim = await estado.find_one_and_update(
        {"_id": "mercado", "proximo_tick": {"$lte": agora}},
        {"$set": {"proximo_tick": agora + TICK_SEG}}, projection={"_id": 1})
    if not claim:
        return False
    est = await estado.find_one({"_id": "mercado"}) or {}
    pausado_geral = bool(est.get("pausado"))

    ret_m = rnd.gauss(0.0, 1.0) * SIGMA_M
    salto_m = 0.0
    if rnd.random() < P_MERCADO:
        alta = rnd.random() < 0.5
        j = rnd.uniform(*SALTO_MERCADO)
        salto_m = j if alta else -j
        await postar_noticia(None, "mercado_alta" if alta else "mercado_queda",
                             rnd.choice(NOTICIAS_MERCADO_BOOM if alta else NOTICIAS_MERCADO_CRASH),
                             round((math.exp(salto_m) - 1) * 100, 1), agora)

    precos, vols = {}, {}
    for tk, spec in EMPRESAS.items():
        dps, evid, ev_oid = 0.0, None, None
        for tentativa in range(8):
            d = await empresas.find_one({"_id": tk})
            P = d["R"] / d["C"]
            if pausado_geral or d.get("pausado"):
                precos[tk], vols[tk] = P, d.get("vol_acum", 0)
                break
            if tentativa == 0 and spec.get("div") and d.get("proximo_div") is not None and agora >= d["proximo_div"]:
                dps = max(0.01, round(P * spec["div"] * rnd.uniform(0.75, 1.25), 2))
                ev_oid = ObjectId()
                evid = str(ev_oid)
                await dividendos.insert_one({"_id": ev_oid, "ticker": tk, "dps": dps, "status": "criado",
                                             "ts": _agora_dt(), "t": int(agora)})
            novo = proximo_estado(d, spec, ret_m, salto_m, rnd, dividendo=dps)
            upd = {"$set": {"R": novo["R"], "C": novo["C"], "preco": novo["preco"],
                            "vol_mult": novo["vol_mult"], "vol_acum": 0},
                   "$inc": {"versao": 1},
                   "$max": {"ath": novo["preco"]}, "$min": {"atl": novo["preco"]}}
            if novo["evento"]:
                txt = rnd.choice(NOTICIAS_BOOM if novo["evento"]["tipo"] == "boom" else NOTICIAS_CRASH)
                novo["evento"]["texto"] = txt.format(nome=spec["nome"], tk=tk)
                upd["$set"]["ultimo_evento"] = {**novo["evento"], "t": int(agora)}
            if evid:
                upd["$set"]["proximo_div"] = agora + DIV_INTERVALO * rnd.uniform(0.85, 1.15)
                upd["$set"]["ultimo_div"] = {"id": evid, "dps": dps, "t": int(agora)}
            r = await empresas.update_one({"_id": tk, "versao": d["versao"]}, upd)
            if r.matched_count:
                precos[tk], vols[tk] = novo["preco"], d.get("vol_acum", 0)
                if evid:
                    await dividendos.update_one({"_id": ev_oid}, {"$set": {"status": "pendente"}})
                    await postar_noticia(tk, "dividendo",
                                         f"💸 {spec['nome']} ({tk}) vai pagar **{dps:,.2f} 💎 por ação** em dividendos!", 0.0, agora)
                if novo["evento"]:
                    await postar_noticia(tk, novo["evento"]["tipo"], novo["evento"]["texto"], novo["evento"]["pct"], agora)
                break
            await asyncio.sleep(random.uniform(0.02, 0.08))
        else:
            if ev_oid:
                await dividendos.update_one({"_id": ev_oid}, {"$set": {"status": "cancelado"}})
            d = await empresas.find_one({"_id": tk})
            precos[tk], vols[tk] = d["R"] / d["C"], d.get("vol_acum", 0)

    await historico.insert_one({"t": int(agora), "ts": _agora_dt(), "p": precos, "v": vols})
    return True


async def pagar_dividendos() -> int:
    """Paga os dividendos pendentes pros acionistas (exatamente uma vez cada, com IR). Retorna nº de pagamentos."""
    pagos = 0
    async for ev in dividendos.find({"status": "pendente"}).sort("ts", 1).limit(5):
        tk, dps, evid = ev["ticker"], ev["dps"], str(ev["_id"])
        campo = f"bolsa.{tk}.q"
        prem: dict = {}
        total_ir = 0
        concluiu = False
        for _ in range(50):
            lote = await economy.find({campo: {"$gt": 0}, "bolsa_divs": {"$ne": evid}}).limit(200).to_list(length=200)
            if not lote:
                concluiu = True
                break
            progresso = 0
            for u in lote:
                uid = u["user_id"]
                q = int(u["bolsa"][tk]["q"])
                if uid not in prem:
                    prem[uid] = await is_premium(uid)
                taxa = (TAXAS_PREMIUM if prem[uid] else TAXAS_NORMAL).ir_div
                bruto = int(q * dps)
                ir = int(bruto * taxa)
                liquido = bruto - ir
                r = await economy.update_one(
                    {"user_id": uid, campo: q, "bolsa_divs": {"$ne": evid}},
                    {"$inc": {"wallet": liquido, "bolsa_proventos": liquido, "bolsa_taxas": ir},
                     "$push": {"bolsa_divs": {"$each": [evid], "$slice": -30}}})
                if r.matched_count:
                    progresso += 1
                    pagos += 1
                    total_ir += ir
            if progresso == 0:
                break
        if total_ir:
            await estado.update_one({"_id": "mercado"}, {"$inc": {"arrecadado": total_ir}})
        if concluiu:
            await dividendos.update_one({"_id": ev["_id"]}, {"$set": {"status": "pago"}})
    return pagos


async def aplicar_evento_manual(alvo: str, tipo: str, pct: float, texto: str) -> dict:
    """Evento disparado por dev. `alvo` = ticker ou 'MERCADO'. Retorna {ticker: novo_preco}."""
    fator = 1 + pct / 100 if tipo == "boom" else 1 - pct / 100
    tks = list(EMPRESAS) if alvo == "MERCADO" else [alvo]
    out = {}
    for tk in tks:
        spec = EMPRESAS[tk]
        ret = math.log(fator) * (spec["beta"] if alvo == "MERCADO" else 1.0)
        for _ in range(8):
            d = await get_empresa(tk)
            novo = proximo_estado(d, spec, 0.0, 0.0, random, log_forcado=ret)
            r = await empresas.update_one({"_id": tk, "versao": d["versao"]}, {
                "$set": {"R": novo["R"], "C": novo["C"], "preco": novo["preco"],
                         "ultimo_evento": {"tipo": tipo, "pct": round((math.exp(ret) - 1) * 100, 1),
                                           "texto": texto, "t": int(time.time())}},
                "$inc": {"versao": 1}, "$max": {"ath": novo["preco"]}, "$min": {"atl": novo["preco"]}})
            if r.matched_count:
                out[tk] = novo["preco"]
                break
            await asyncio.sleep(random.uniform(0.02, 0.08))
    await postar_noticia(None if alvo == "MERCADO" else alvo, "mercado_alta" if (alvo == "MERCADO" and tipo == "boom")
                         else "mercado_queda" if alvo == "MERCADO" else tipo, texto, round((fator - 1) * 100, 1))
    return out


# ─────────────────────────────────────────────────────────────────────────────
# IMAGENS (Pillow puro — mesmo padrão de fontes de economia/perfil/xp)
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
_ALTA, _BAIXA = (74, 222, 128), (255, 107, 157)
_PINK, _LAV, _WHITE = (255, 107, 157), (200, 160, 255), (255, 255, 255)


def _fonte(size: int, bold: bool = True):
    for path in (_FONT_BOLD if bold else _FONT_REG):
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


def _fundo(W: int, H: int) -> Image.Image:
    strip = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / H
        strip.putpixel((0, y), (int(18 + 12 * t), int(6 + 2 * t), int(42 + 13 * t)))
    return strip.resize((W, H), Image.NEAREST)   # RGB: o Draw "RGBA" só mistura transparência em imagem RGB


def gerar_grafico(pontos: list, titulo: str, rotulo: str) -> io.BytesIO:
    """`pontos` = [(epoch, preco), …] em ordem crescente."""
    S = 2
    W, H = 900 * S, 420 * S
    topo, base, esq, dir_ = 96 * S, 50 * S, 96 * S, 28 * S
    pw, ph = W - esq - dir_, H - topo - base
    img = _fundo(W, H)
    d = ImageDraw.Draw(img, "RGBA")
    f_tit, f_preco = _fonte(22 * S), _fonte(30 * S)
    f_peq, f_lbl = _fonte(14 * S, bold=False), _fonte(15 * S, bold=False)
    d.text((esq, 22 * S), titulo, font=f_tit, fill=_PINK)
    d.text((esq, 54 * S), rotulo, font=f_peq, fill=_LAV)

    def saida():
        buf = io.BytesIO()
        img.convert("RGB").resize((W // S, H // S), Image.LANCZOS).save(buf, "PNG", optimize=True)
        buf.seek(0)
        return buf

    if len(pontos) < 2:
        d.text((W // 2, H // 2), "Coletando dados do mercado…", font=f_tit, fill=_LAV, anchor="mm")
        return saida()
    if len(pontos) > 240:
        passo = len(pontos) / 240
        pontos = [pontos[int(i * passo)] for i in range(240)] + [pontos[-1]]

    ts, ps = [p[0] for p in pontos], [p[1] for p in pontos]
    t0, t1 = ts[0], ts[-1]
    pmin, pmax = min(ps), max(ps)
    if pmax - pmin < pmax * 0.002:
        pmin, pmax = pmin * 0.99, pmax * 1.01
    folga = (pmax - pmin) * 0.10
    pmin, pmax = pmin - folga, pmax + folga
    X = lambda t: esq + (t - t0) / max(1, t1 - t0) * pw
    Y = lambda p: topo + (1 - (p - pmin) / (pmax - pmin)) * ph
    cor = _ALTA if ps[-1] >= ps[0] else _BAIXA

    for i in range(5):
        v = pmin + (pmax - pmin) * i / 4
        y = Y(v)
        d.line([(esq, y), (W - dir_, y)], fill=_LAV + (38,), width=S)
        d.text((esq - 10 * S, y), f"{v:,.2f}", font=f_lbl, fill=_LAV, anchor="rm")
    span = t1 - t0
    fmt = "%H:%M" if span <= 2 * 86400 else "%d/%m"
    for i in range(5):
        t = t0 + span * i / 4
        d.text((X(t), H - base + 14 * S), datetime.fromtimestamp(t, TZ).strftime(fmt), font=f_lbl, fill=_LAV, anchor="mt")

    xy = [(X(t), Y(p)) for t, p in pontos]
    poly = xy + [(xy[-1][0], topo + ph), (xy[0][0], topo + ph)]
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)
    grad = ImageOps.invert(Image.linear_gradient("L").resize((W, ph)))
    alpha = Image.new("L", (W, H), 0)
    alpha.paste(grad, (0, topo))
    alpha = ImageChops.multiply(alpha, mask).point(lambda v: int(v * 0.38))
    camada = Image.new("RGBA", (W, H), cor + (255,))
    camada.putalpha(alpha)
    img = Image.alpha_composite(img.convert("RGBA"), camada).convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    d.line(xy, fill=cor, width=3 * S, joint="curve")
    lx, ly = xy[-1]
    d.ellipse([lx - 9 * S, ly - 9 * S, lx + 9 * S, ly + 9 * S], fill=cor + (70,))
    d.ellipse([lx - 5 * S, ly - 5 * S, lx + 5 * S, ly + 5 * S], fill=_WHITE, outline=cor, width=2 * S)
    d.text((W - dir_, 22 * S), f"{ps[-1]:,.2f} Rubis", font=f_preco, fill=_WHITE, anchor="ra")
    d.text((W - dir_, 58 * S), f"{(ps[-1] / ps[0] - 1) * 100:+.2f}% no período", font=f_peq, fill=cor, anchor="ra")
    return saida()


def gerar_painel(linhas: list, icry: float, var_icry: float) -> io.BytesIO:
    """O "telão" da bolsa. `linhas` = [{tk, nome, setor, preco, var, serie[]}, …]."""
    S = 2
    W, topo, lh = 900 * S, 128 * S, 66 * S
    H = topo + len(linhas) * lh + 46 * S
    img = _fundo(W, H)
    d = ImageDraw.Draw(img, "RGBA")
    f_tit, f_sub = _fonte(34 * S), _fonte(17 * S, bold=False)
    f_tk, f_nome, f_set = _fonte(20 * S), _fonte(19 * S), _fonte(13 * S, bold=False)
    f_preco, f_pill = _fonte(22 * S), _fonte(15 * S)

    d.text((W // 2, 34 * S), "BOLSA CRYSTAL", font=f_tit, fill=_PINK, anchor="mm")
    cor_i = _ALTA if var_icry >= 0 else _BAIXA
    d.text((W // 2, 78 * S), f"Índice Crystal (ICRY)   {icry:,.2f}   {var_icry * 100:+.2f}% em 24h",
           font=f_sub, fill=cor_i, anchor="mm")
    d.line([(28 * S, 108 * S), (W - 28 * S, 108 * S)], fill=_PINK + (80,), width=S)

    for i, l in enumerate(linhas):
        y0 = topo + i * lh
        cy = y0 + lh // 2
        cor = _ALTA if l["var"] >= 0 else _BAIXA
        d.rounded_rectangle([28 * S, y0 + 4 * S, W - 28 * S, y0 + lh - 4 * S], radius=14 * S,
                            fill=(35, 20, 70, 150) if i % 2 == 0 else (28, 14, 58, 150))
        d.rounded_rectangle([44 * S, cy - 18 * S, 134 * S, cy + 18 * S], radius=10 * S, fill=cor + (45,), outline=cor + (200,), width=2 * S)
        d.text((89 * S, cy), l["tk"], font=f_tk, fill=_WHITE, anchor="mm")
        d.text((152 * S, cy - 10 * S), l["nome"], font=f_nome, fill=_WHITE, anchor="lm")
        d.text((152 * S, cy + 14 * S), l["setor"], font=f_set, fill=_LAV, anchor="lm")
        s = l["serie"]
        if len(s) >= 2:
            x0, x1, ya, yb = 440 * S, 640 * S, cy - 18 * S, cy + 18 * S
            lo, hi = min(s), max(s)
            rng = (hi - lo) or 1.0
            if len(s) > 80:
                passo = len(s) / 80
                s = [s[int(k * passo)] for k in range(80)] + [s[-1]]
            pts = [(x0 + (x1 - x0) * k / (len(s) - 1), yb - (v - lo) / rng * (yb - ya)) for k, v in enumerate(s)]
            d.line(pts, fill=cor, width=2 * S, joint="curve")
            d.ellipse([pts[-1][0] - 3 * S, pts[-1][1] - 3 * S, pts[-1][0] + 3 * S, pts[-1][1] + 3 * S], fill=cor)
        d.text((765 * S, cy), f"{l['preco']:,.2f}", font=f_preco, fill=_WHITE, anchor="rm")
        d.rounded_rectangle([778 * S, cy - 14 * S, 872 * S, cy + 14 * S], radius=12 * S, fill=cor + (60,))
        d.text((825 * S, cy), f"{l['var'] * 100:+.2f}%", font=f_pill, fill=cor, anchor="mm")

    d.text((W // 2, H - 22 * S), "Crystal Bot  •  preços em Rubis  •  atualizam a cada 5 min",
           font=_fonte(14 * S, bold=False), fill=_LAV, anchor="mm")
    buf = io.BytesIO()
    img.convert("RGB").resize((W // S, H // S), Image.LANCZOS).save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# VIEWS
# ─────────────────────────────────────────────────────────────────────────────
PERIODOS = {"1h": (3600, "Última hora"), "24h": (86400, "Últimas 24 horas"), "7d": (7 * 86400, "Últimos 7 dias")}


class _ViewDoAutor(CrystalView):
    autor_id: int

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("❌ Use `/bolsa mercado` pra ter o seu próprio painel!", ephemeral=True)
            return False
        return True


class MercadoView(_ViewDoAutor):
    """Telão da bolsa + seletor pra abrir uma empresa."""

    def __init__(self, cog: "Bolsa", autor_id: int):
        super().__init__(timeout=180)
        self.cog, self.autor_id = cog, autor_id
        sel = discord.ui.Select(
            placeholder="📂 Abrir uma empresa…",
            options=[discord.SelectOption(label=f"{tk} — {s['nome']}", value=tk, emoji=s["emoji"], description=s["setor"])
                     for tk, s in EMPRESAS.items()])
        sel.callback = self._escolheu
        self.add_item(sel)

    async def _escolheu(self, interaction: discord.Interaction):
        tk = interaction.data["values"][0]
        await interaction.response.defer()
        embed, arq = await self.cog.montar_detalhe(tk, "24h")
        v = DetalheView(self.cog, self.autor_id, tk)
        v.message = interaction.message
        await interaction.edit_original_response(embed=embed, attachments=[arq], view=v)

    @discord.ui.button(emoji="🔄", label="Atualizar", style=discord.ButtonStyle.secondary)
    async def atualizar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        embed, arq = await self.cog.montar_mercado()
        await interaction.edit_original_response(embed=embed, attachments=[arq], view=self)


class DetalheView(_ViewDoAutor):
    def __init__(self, cog: "Bolsa", autor_id: int, tk: str, periodo: str = "24h"):
        super().__init__(timeout=180)
        self.cog, self.autor_id, self.tk, self.periodo = cog, autor_id, tk, periodo
        self._estilo()

    def _estilo(self):
        for b in self.children:
            if getattr(b, "custom_id", None) in PERIODOS:
                b.style = discord.ButtonStyle.primary if b.custom_id == self.periodo else discord.ButtonStyle.secondary

    async def _trocar(self, interaction: discord.Interaction, periodo: str):
        self.periodo = periodo
        self._estilo()
        await interaction.response.defer()
        embed, arq = await self.cog.montar_detalhe(self.tk, periodo)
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

    @discord.ui.button(label="Mercado", emoji="📋", style=discord.ButtonStyle.secondary)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        embed, arq = await self.cog.montar_mercado()
        v = MercadoView(self.cog, self.autor_id)
        v.message = interaction.message
        await interaction.edit_original_response(embed=embed, attachments=[arq], view=v)


class ConfirmarView(CrystalView):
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
        except BolsaErro as e:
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
def apenas_devs_bolsa():
    async def checar_admin_bolsa(ctx: commands.Context):
        if ctx.author.id == OWNER_ID:
            return True
        return await devs.find_one({"user_id": ctx.author.id}) is not None
    return commands.check(checar_admin_bolsa)


_ESCOLHAS_TICKER = [app_commands.Choice(name=f"{tk} — {s['nome']}", value=tk) for tk, s in EMPRESAS.items()]


def _texto_taxas(t: Taxas) -> str:
    return (f"corretagem `{t.corretagem * 100:g}%` · IR sobre o lucro `{t.ir * 100:g}%` · IR sobre dividendos `{t.ir_div * 100:g}%`")


class Bolsa(commands.Cog, name="Bolsa"):
    def __init__(self, bot):
        self.bot = bot
        self._cache = (0.0, [])

    async def cog_load(self):
        try:
            await asyncio.gather(
                historico.create_index([("t", -1)]),
                historico.create_index("ts", expireAfterSeconds=HISTORICO_DIAS * 86400),
                transacoes.create_index([("user_id", 1), ("ts", -1)]),
                transacoes.create_index([("status", 1), ("ts", 1)]),
                noticias.create_index([("t", -1)]),
                noticias.create_index("ts", expireAfterSeconds=7 * 86400),
                dividendos.create_index([("status", 1), ("ts", 1)]),
            )
        except Exception as e:
            print(f"⚠️ Bolsa: erro ao criar índices: {e}")
        self.loop_bolsa.start()

    def cog_unload(self):
        self.loop_bolsa.cancel()

    @tasks.loop(seconds=20)
    async def loop_bolsa(self):
        try:
            await tick_bolsa()
            await pagar_dividendos()
            if await recuperar_pendentes():
                print("📊 Bolsa: pendências recuperadas.")
        except Exception as e:
            print(f"⚠️ Bolsa (tick): {e}")

    @loop_bolsa.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    # ── dados ────────────────────────────────────────────────────────────────
    async def _historico(self) -> list:
        agora = time.time()
        ts_cache, cache = self._cache
        if agora - ts_cache > 20 or not cache:
            cur = historico.find({"t": {"$gte": int(agora - 7 * 86400)}}, {"_id": 0}).sort("t", 1)
            cache = await cur.to_list(length=3000)
            self._cache = (agora, cache)
        return cache

    @staticmethod
    def _variacao(serie: list, preco: float, segundos: int) -> float:
        """serie = [(t, p)] crescente."""
        if not serie:
            return 0.0
        alvo = time.time() - segundos
        base = serie[0][1]
        for t, p in serie:
            if t <= alvo:
                base = p
            else:
                break
        return preco / base - 1 if base else 0.0

    async def _precos_atuais(self) -> dict:
        await garantir_bolsa()
        out = {}
        async for d in empresas.find({}):
            out[d["_id"]] = d["R"] / d["C"]
        return out

    async def montar_mercado(self):
        hist = await self._historico()
        precos = await self._precos_atuais()
        agora = time.time()
        linhas, icry_antes = [], {}
        for tk, s in EMPRESAS.items():
            serie = [(h["t"], h["p"][tk]) for h in hist if tk in h["p"]]
            p = precos.get(tk, s["preco"])
            ult24 = [v for t, v in serie if t >= agora - 86400] + [p]
            linhas.append({"tk": tk, "nome": s["nome"], "setor": s["setor"], "preco": p,
                           "var": self._variacao(serie, p, 86400), "serie": ult24})
            icry_antes[tk] = p / (1 + linhas[-1]["var"]) if linhas[-1]["var"] > -1 else p
        icry = indice(precos)
        var_icry = icry / indice(icry_antes) - 1
        buf = await asyncio.get_running_loop().run_in_executor(None, gerar_painel, linhas, icry, var_icry)
        arq = discord.File(buf, filename="bolsa.png")
        melhor = max(linhas, key=lambda l: l["var"])
        pior = min(linhas, key=lambda l: l["var"])
        embed = discord.Embed(
            title="📊 Bolsa Crystal",
            description=(f"**ICRY** `{icry:,.2f}` {seta(var_icry)} `{fmt_pct(var_icry)}` em 24h\n"
                         f"🏆 Maior alta: **{melhor['tk']}** `{fmt_pct(melhor['var'])}`   "
                         f"💀 Maior queda: **{pior['tk']}** `{fmt_pct(pior['var'])}`"),
            color=COR_ALTA if var_icry >= 0 else COR_BAIXA)
        embed.set_image(url="attachment://bolsa.png")
        embed.set_footer(text="Escolha uma empresa no menu • /bolsa comprar • /bolsa taxas")
        return embed, arq

    async def montar_detalhe(self, tk: str, periodo: str):
        spec = EMPRESAS[tk]
        d = await get_empresa(tk)
        preco = d["R"] / d["C"]
        seg, rotulo = PERIODOS[periodo]
        hist = await self._historico()
        agora = time.time()
        serie7 = [(h["t"], h["p"][tk]) for h in hist if tk in h["p"]]
        pts = [(t, p) for t, p in serie7 if t >= agora - seg] + [(int(agora), preco)]
        ult24 = [p for t, p in serie7 if t >= agora - 86400] + [preco]
        vol24 = sum(h.get("v", {}).get(tk, 0) for h in hist if h["t"] >= agora - 86400) + d.get("vol_acum", 0)
        v1, v24, v7 = (self._variacao(serie7, preco, s) for s in (3600, 86400, 7 * 86400))

        buf = await asyncio.get_running_loop().run_in_executor(
            None, gerar_grafico, pts, f"{tk}  •  {spec['nome']}", rotulo)
        arq = discord.File(buf, filename="acao.png")
        embed = discord.Embed(
            title=f"{spec['emoji']} {tk} — {spec['nome']}",
            description=f"## {preco:,.2f} 💎 {seta(v24)} {fmt_pct(v24)}\n-# por ação • {spec['setor']} • variação de 24h\n\n{spec['desc']}",
            color=COR_ALTA if v24 >= 0 else COR_BAIXA)
        embed.add_field(name="📊 Variação", inline=True, value=f"1h: `{fmt_pct(v1)}`\n24h: `{fmt_pct(v24)}`\n7d: `{fmt_pct(v7)}`")
        embed.add_field(name="📈 Máx / Mín (24h)", inline=True, value=f"`{max(ult24):,.2f}` / `{min(ult24):,.2f}`")
        embed.add_field(name="🏆 Recordes", inline=True, value=f"Máx: `{d.get('ath', preco):,.2f}`\nMín: `{d.get('atl', preco):,.2f}`")
        embed.add_field(name="🔁 Volume (24h)", inline=True, value=f"`{vol24:,}` 💎")
        embed.add_field(name="🏢 Valor de mercado", inline=True, value=f"`{int(preco * spec['acoes']):,}` 💎")
        if spec.get("div"):
            ud = d.get("ultimo_div")
            prox = d.get("proximo_div")
            txt = f"~`{spec['div'] * 100:.1f}%` por semana"
            if ud:
                txt += f"\nÚltimo: `{ud['dps']:,.2f}` 💎/ação • <t:{ud['t']}:R>"
            if prox:
                txt += f"\nPróximo: <t:{int(prox)}:R>"
            embed.add_field(name="💸 Dividendos", inline=True, value=txt)
        else:
            embed.add_field(name="💸 Dividendos", inline=True, value="Não paga")
        ev = d.get("ultimo_evento")
        if ev and time.time() - ev.get("t", 0) < 86400:
            embed.add_field(name="📰 Última notícia", inline=False,
                            value=f"{ev['texto']}\n{'📈' if ev['tipo'] == 'boom' else '📉'} `{ev['pct']:+.1f}%` • <t:{ev['t']}:R>")
        if d.get("pausado"):
            embed.add_field(name="⏸️ Negociação pausada", value="Compras e vendas suspensas.", inline=False)
        embed.set_image(url="attachment://acao.png")
        embed.set_footer(text=f"/bolsa comprar {tk} <qtd>  •  taxas pra todo mundo: /bolsa taxas")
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
        name="bolsa", aliases=["acoes", "ações", "stocks", "b3"],
        description="「 Bolsa 」Compre e venda ações de empresas fictícias com Rubis",
        invoke_without_command=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def bolsa(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📊 Bolsa Crystal",
            description=(
                "Invista seus **Rubis 💎** em ações de empresas fictícias! Os preços sobem e descem com o "
                "mercado, com notícias e com a compra/venda de todo mundo. Algumas pagam **dividendos**.\n\n"
                "`/bolsa mercado` — O telão com todas as ações\n"
                "`/bolsa ver` — Detalhes e gráfico de uma ação\n"
                "`/bolsa comprar` / `/bolsa vender` — Negociar ações\n"
                "`/bolsa carteira` — Suas ações, custo médio e lucro\n"
                "`/bolsa rank` — Maiores investidores\n"
                "`/bolsa noticias` — O que está movimentando o mercado\n"
                "`/bolsa historico` — Suas últimas operações\n"
                "`/bolsa taxas` — Quanto a bolsa (e o governo 😈) cobra\n\n"
                "💸 **Taxa pra todo mundo:** corretagem, imposto sobre o lucro e sobre dividendos. "
                "O Premium paga menos, mas ninguém escapa!\n"
                "⚠️ É um jogo: o preço é volátil e você pode ter prejuízo!"),
            color=COR)
        await ctx.reply(embed=embed, mention_author=False)

    @bolsa.command(name="mercado", description="「 Bolsa 」O telão com todas as ações e o índice", aliases=["painel", "cotacoes", "telao", "market"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def b_mercado(self, ctx: commands.Context):
        await ctx.defer()
        embed, arq = await self.montar_mercado()
        view = MercadoView(self, ctx.author.id)
        view.message = await ctx.reply(embed=embed, file=arq, view=view, mention_author=False)

    @bolsa.command(name="ver", description="「 Bolsa 」Detalhes e gráfico de uma ação", aliases=["acao", "info", "grafico", "preco"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(ticker="Qual ação")
    @app_commands.choices(ticker=_ESCOLHAS_TICKER)
    async def b_ver(self, ctx: commands.Context, ticker: str):
        try:
            tk = norm_ticker(ticker)
        except BolsaErro as e:
            return await ctx.reply(str(e), mention_author=False, ephemeral=True)
        await ctx.defer()
        embed, arq = await self.montar_detalhe(tk, "24h")
        view = DetalheView(self, ctx.author.id, tk)
        view.message = await ctx.reply(embed=embed, file=arq, view=view, mention_author=False)

    # ── COMPRAR ──────────────────────────────────────────────────────────────
    @bolsa.command(name="comprar", description="「 Bolsa 」Comprar ações com Rubis", aliases=["buy", "investir"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(ticker="Qual ação", quantidade="Quantas ações (ex: 10, 1k, 50%, tudo = o máximo que o saldo paga)")
    @app_commands.choices(ticker=_ESCOLHAS_TICKER)
    async def b_comprar(self, ctx: commands.Context, ticker: str, quantidade: str):
        try:
            tk = norm_ticker(ticker)
            spec = EMPRESAS[tk]
            d = await get_empresa(tk)
            est = await estado.find_one({"_id": "mercado"}) or {}
            if d.get("pausado") or est.get("pausado"):
                raise BolsaErro(MSG_PAUSADO)
            taxas = await taxas_de(ctx.author.id)
            u = await economy.find_one({"user_id": ctx.author.id}) or {}
            carteira = int(u.get("wallet", 0))
            q = parse_qtd(quantidade, qtd_max_compra(d["R"], d["C"], carteira, taxas, limites(spec)))
            if q <= 0:
                raise BolsaErro("❌ Com esse saldo não dá pra comprar nenhuma ação dessa empresa.")
            cot = cotar_compra(d["R"], d["C"], q, taxas, limites(spec))
            if cot.total > carteira:
                raise BolsaErro(f"❌ Saldo insuficiente. Essa compra custa **{cot.total:,} 💎** e você tem **{carteira:,} 💎**.")
        except BolsaErro as e:
            return await ctx.reply(str(e), mention_author=False, ephemeral=True)

        prem = taxas is TAXAS_PREMIUM
        prev = discord.Embed(title=f"{spec['emoji']} Confirmar compra — {tk}", color=COR_ALTA, description=(
            f"**{q:,} ações** de {spec['nome']}\n\n"
            f"Ações: **{cot.bruto:,} 💎**\n"
            f"Corretagem ({taxas.corretagem * 100:g}%{' • Premium' if prem else ''}): **{cot.corretagem:,} 💎**\n"
            f"**Total: {cot.total:,} 💎**\n\n"
            f"Preço médio: **{cot.preco_exec:,.2f} 💎/ação** (mercado: {cot.preco_antes:,.2f})\n"
            f"Impacto no preço: **{fmt_pct(cot.impacto)}**\n\n"
            "-# Expira em 45s. Se o preço piorar mais de 1% até você confirmar, a compra é cancelada."))
        max_total = math.ceil(cot.total * (1 + TOLERANCIA_PRECO))

        async def executar():
            checar_cooldown(ctx.author.id)
            c = await op_compra(ctx.author.id, tk, q, await taxas_de(ctx.author.id), max_total)
            return discord.Embed(title="✅ Compra realizada!", color=COR_ALTA, description=(
                f"Você comprou **{q:,} ações de {tk}** por **{c.total:,} 💎**\n"
                f"Preço médio: **{c.preco_exec:,.2f} 💎/ação** • Corretagem: **{c.corretagem:,} 💎**\n"
                f"Novo preço de mercado: **{c.preco_depois:,.2f} 💎** ({fmt_pct(c.impacto)})"))

        view = ConfirmarView(ctx.author, executar)
        view.message = await ctx.reply(embed=prev, view=view, mention_author=False)

    # ── VENDER ───────────────────────────────────────────────────────────────
    @bolsa.command(name="vender", description="「 Bolsa 」Vender ações e receber Rubis", aliases=["sell"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(ticker="Qual ação", quantidade="Quantas ações (ex: 10, 1k, 50%, tudo)")
    @app_commands.choices(ticker=_ESCOLHAS_TICKER)
    async def b_vender(self, ctx: commands.Context, ticker: str, quantidade: str):
        try:
            tk = norm_ticker(ticker)
            spec = EMPRESAS[tk]
            d = await get_empresa(tk)
            est = await estado.find_one({"_id": "mercado"}) or {}
            if d.get("pausado") or est.get("pausado"):
                raise BolsaErro(MSG_PAUSADO)
            u = await economy.find_one({"user_id": ctx.author.id}) or {}
            q0, c0 = _pos(u, tk)
            q = parse_qtd(quantidade, q0)
            if q <= 0:
                raise BolsaErro(f"❌ Você não tem ações de **{tk}**." if q0 == 0 else "❌ A quantidade precisa ser maior que zero.")
            if q > q0:
                raise BolsaErro(f"❌ Você só tem **{q0:,} ações** de {tk}.")
            taxas = await taxas_de(ctx.author.id)
            baixa = c0 if q == q0 else (c0 * q) // q0
            cot = cotar_venda(d["R"], d["C"], q, taxas, baixa, limites(spec))
        except BolsaErro as e:
            return await ctx.reply(str(e), mention_author=False, ephemeral=True)

        prem = taxas is TAXAS_PREMIUM
        prev = discord.Embed(title=f"{spec['emoji']} Confirmar venda — {tk}", color=COR_BAIXA, description=(
            f"**{q:,} ações** de {spec['nome']}\n\n"
            f"Valor bruto: **{cot.bruto:,} 💎**\n"
            f"Corretagem ({taxas.corretagem * 100:g}%{' • Premium' if prem else ''}): **-{cot.corretagem:,} 💎**\n"
            f"IR sobre o lucro ({taxas.ir * 100:g}%): **-{cot.ir:,} 💎**\n"
            f"**Você recebe: {cot.total:,} 💎**\n\n"
            f"Preço médio: **{cot.preco_exec:,.2f} 💎/ação** (mercado: {cot.preco_antes:,.2f})\n"
            f"Resultado (já com taxas): **{cot.lucro:+,} 💎** {seta(cot.lucro)}\n\n"
            "-# Expira em 45s. Se o preço piorar mais de 1% até você confirmar, a venda é cancelada."))
        minimo = int(cot.total * (1 - TOLERANCIA_PRECO))

        async def executar():
            checar_cooldown(ctx.author.id)
            c = await op_venda(ctx.author.id, tk, q, await taxas_de(ctx.author.id), minimo)
            return discord.Embed(title="✅ Venda realizada!", color=COR_ALTA if c.lucro >= 0 else COR_BAIXA, description=(
                f"Você vendeu **{q:,} ações de {tk}** e recebeu **{c.total:,} 💎**\n"
                f"Corretagem: **{c.corretagem:,} 💎** • IR: **{c.ir:,} 💎**\n"
                f"Resultado: **{c.lucro:+,} 💎** {seta(c.lucro)}\n"
                f"Novo preço de mercado: **{c.preco_depois:,.2f} 💎** ({fmt_pct(c.impacto)})"))

        view = ConfirmarView(ctx.author, executar)
        view.message = await ctx.reply(embed=prev, view=view, mention_author=False)

    # ── CARTEIRA ─────────────────────────────────────────────────────────────
    @bolsa.command(name="carteira", description="「 Bolsa 」Ver a carteira de ações", aliases=["wallet", "portfolio", "meus", "saldo"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="De quem ver a carteira")
    async def b_carteira(self, ctx: commands.Context, membro: Optional[discord.User] = None):
        membro = membro or ctx.author
        u = await economy.find_one({"user_id": membro.id}) or {}
        precos = await self._precos_atuais()
        linhas, total_valor, total_custo = [], 0, 0
        for tk in EMPRESAS:
            q, c = _pos(u, tk)
            if q <= 0:
                continue
            valor = int(q * precos.get(tk, EMPRESAS[tk]["preco"]))
            total_valor += valor
            total_custo += c
            pct = (valor - c) / c if c else 0
            linhas.append(f"{EMPRESAS[tk]['emoji']} **{tk}** • {q:,} ações • `{valor:,}` 💎 "
                          f"• custo médio `{c / q:,.2f}` • {seta(valor - c)} `{fmt_pct(pct)}`")
        embed = discord.Embed(title=f"📊 Carteira de {membro.display_name}", color=COR)
        embed.description = "\n".join(linhas) if linhas else "Nenhuma ação ainda. Veja o `/bolsa mercado`!"
        if linhas:
            lucro = total_valor - total_custo
            embed.add_field(name="📈 Valor em ações", value=f"**{total_valor:,} 💎**", inline=True)
            embed.add_field(name="🧾 Investido (custo)", value=f"**{total_custo:,} 💎**", inline=True)
            embed.add_field(name="📉 Resultado (não realizado)", value=f"**{lucro:+,} 💎** {seta(lucro)}", inline=True)
        wallet = int(u.get("wallet", 0))
        embed.add_field(name="👜 Rubis na carteira", value=f"**{wallet:,} 💎**", inline=True)
        embed.add_field(name="🏦 Patrimônio total", value=f"**{wallet + total_valor:,} 💎**", inline=True)
        extra = []
        if u.get("bolsa_lucro"):
            extra.append(f"💰 Resultado realizado: **{int(u['bolsa_lucro']):+,} 💎**")
        if u.get("bolsa_proventos"):
            extra.append(f"💸 Dividendos recebidos: **{int(u['bolsa_proventos']):,} 💎**")
        if u.get("bolsa_taxas"):
            extra.append(f"😈 Taxas e impostos pagos: **{int(u['bolsa_taxas']):,} 💎**")
        if extra:
            embed.add_field(name="📒 Histórico", value="\n".join(extra), inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        await ctx.reply(embed=embed, mention_author=False)

    # ── RANK ─────────────────────────────────────────────────────────────────
    @bolsa.command(name="rank", description="「 Bolsa 」Maiores investidores da bolsa", aliases=["top", "ranking"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(tipo="Local (servidor) ou Global (todos)")
    @app_commands.choices(tipo=[
        app_commands.Choice(name="🏠 Local — Servidor atual", value="local"),
        app_commands.Choice(name="🌍 Global — Todos os usuários", value="global"),
    ])
    async def b_rank(self, ctx: commands.Context, tipo: str = "local"):
        await ctx.defer()
        filtro: dict = {"bolsa": {"$exists": True}}
        if tipo.lower() == "local":
            if ctx.guild is None:
                return await ctx.reply("❌ O rank local só funciona em servidores.", mention_author=False)
            filtro["user_id"] = {"$in": [m.id for m in ctx.guild.members if not m.bot]}
            sub = ctx.guild.name
        else:
            sub = "Global"
        precos = await self._precos_atuais()
        placar = []
        async for u in economy.find(filtro).limit(5000):
            valor = sum(int(q * precos.get(tk, 0)) for tk in EMPRESAS for q in [_pos(u, tk)[0]] if q > 0)
            if valor > 0:
                placar.append((valor, u["user_id"]))
        placar.sort(reverse=True)
        if not placar:
            return await ctx.reply("❌ Ninguém tem ações ainda. Seja o primeiro: `/bolsa comprar`!", mention_author=False)
        medalhas = ["🥇", "🥈", "🥉"]
        linhas = []
        for i, (valor, uid) in enumerate(placar[:10]):
            linhas.append(f"{medalhas[i] if i < 3 else f'`{i + 1}.`'} **{await self._nome(uid, ctx.guild)}** — `{valor:,}` 💎 em ações")
        embed = discord.Embed(title="🏆 Maiores investidores da bolsa", description="\n".join(linhas), color=COR)
        embed.set_footer(text=f"{sub} • valor de mercado das ações")
        await ctx.reply(embed=embed, mention_author=False)

    # ── NOTÍCIAS ─────────────────────────────────────────────────────────────
    @bolsa.command(name="noticias", description="「 Bolsa 」O que está movimentando o mercado", aliases=["news", "notícias"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def b_noticias(self, ctx: commands.Context):
        docs = await noticias.find({}).sort("t", -1).limit(10).to_list(length=10)
        if not docs:
            return await ctx.reply("📭 Nenhuma notícia por enquanto. O mercado está calmo!", mention_author=False)
        linhas = []
        for n in docs:
            pct = f" `{n['pct']:+.1f}%`" if n.get("pct") else ""
            linhas.append(f"{n['texto']}{pct} • <t:{n['t']}:R>")
        await ctx.reply(embed=discord.Embed(title="📰 Notícias da bolsa", description="\n\n".join(linhas), color=COR),
                        mention_author=False)

    # ── HISTÓRICO ────────────────────────────────────────────────────────────
    @bolsa.command(name="historico", description="「 Bolsa 」Suas últimas operações", aliases=["extrato", "history", "tx"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def b_historico(self, ctx: commands.Context):
        docs = await transacoes.find({"user_id": ctx.author.id, "status": "concluida"}).sort("ts", -1).limit(10).to_list(length=10)
        if not docs:
            return await ctx.reply("📭 Você ainda não fez nenhuma operação na bolsa.", mention_author=False, ephemeral=True)
        linhas = []
        for d in docs:
            quando = f"<t:{d['t']}:R>"
            if d["tipo"] == "compra":
                linhas.append(f"🟢 Compra • **{d['qtd']:,} {d['ticker']}** por `{d['total']:,}` 💎 • {quando}")
            else:
                res = d["total"] - d.get("custo_baixa", 0)
                linhas.append(f"🔴 Venda • **{d['qtd']:,} {d['ticker']}** → `{d['total']:,}` 💎 ({res:+,}) • {quando}")
        await ctx.reply(embed=discord.Embed(title="📜 Suas últimas operações", description="\n".join(linhas), color=COR),
                        mention_author=False)

    # ── TAXAS ────────────────────────────────────────────────────────────────
    @bolsa.command(name="taxas", description="「 Bolsa 」Quanto a bolsa (e o governo) cobra de você", aliases=["impostos", "fees", "tributos"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def b_taxas(self, ctx: commands.Context):
        u = await economy.find_one({"user_id": ctx.author.id}) or {}
        est = await estado.find_one({"_id": "mercado"}) or {}
        prem = await is_premium(ctx.author.id)
        embed = discord.Embed(
            title="😈 Taxas e impostos da bolsa",
            description=("**Taxa pra todo mundo!** O Premium tem desconto, mas ninguém fica isento.\n\n"
                         f"🧑 Normal: {_texto_taxas(TAXAS_NORMAL)}\n"
                         f"💎 Premium: {_texto_taxas(TAXAS_PREMIUM)}\n\n"
                         f"Você está pagando a tabela **{'Premium' if prem else 'Normal'}**."),
            color=COR)
        embed.add_field(name="🧾 Como funciona", inline=False, value=(
            "• **Corretagem:** sobre o valor de toda compra e venda (mínimo 1 💎).\n"
            "• **IR sobre o lucro:** só na venda, sobre o lucro (valor recebido - custo das ações).\n"
            "• **IR sobre dividendos:** descontado na fonte quando a empresa paga.\n"
            "• Vendeu no prejuízo? Sem IR (mas a corretagem fica)."))
        embed.add_field(name="😈 Você já pagou", value=f"**{int(u.get('bolsa_taxas', 0)):,} 💎**", inline=True)
        embed.add_field(name="🏛️ Arrecadado de todo mundo", value=f"**{int(est.get('arrecadado', 0)):,} 💎**", inline=True)
        await ctx.reply(embed=embed, mention_author=False)

    # ── ADMIN (só devs, só prefixo) ──────────────────────────────────────────
    @commands.group(name="bolsaadmin", hidden=True, invoke_without_command=True)
    @apenas_devs_bolsa()
    async def bolsaadmin(self, ctx: commands.Context):
        await ctx.reply("`*bolsaadmin pausar [TICKER]` • `*bolsaadmin retomar [TICKER]` • "
                        "`*bolsaadmin evento <TICKER|MERCADO> <boom|crash> <pct> [texto]` • "
                        "`*bolsaadmin dividendo <TICKER>` • `*bolsaadmin status` • `*bolsaadmin recuperar`",
                        mention_author=False)

    @bolsaadmin.command(name="pausar")
    @apenas_devs_bolsa()
    async def ba_pausar(self, ctx: commands.Context, ticker: str = ""):
        await garantir_bolsa()
        if ticker:
            tk = norm_ticker(ticker)
            await empresas.update_one({"_id": tk}, {"$set": {"pausado": True}, "$inc": {"versao": 1}})
            return await ctx.reply(f"⏸️ **{tk}** pausada.", mention_author=False)
        await estado.update_one({"_id": "mercado"}, {"$set": {"pausado": True}})
        await ctx.reply("⏸️ Bolsa **inteira** pausada.", mention_author=False)

    @bolsaadmin.command(name="retomar")
    @apenas_devs_bolsa()
    async def ba_retomar(self, ctx: commands.Context, ticker: str = ""):
        await garantir_bolsa()
        if ticker:
            tk = norm_ticker(ticker)
            await empresas.update_one({"_id": tk}, {"$set": {"pausado": False}, "$inc": {"versao": 1}})
            return await ctx.reply(f"▶️ **{tk}** retomada.", mention_author=False)
        await estado.update_one({"_id": "mercado"}, {"$set": {"pausado": False}})
        await ctx.reply("▶️ Bolsa retomada.", mention_author=False)

    @bolsaadmin.command(name="evento")
    @apenas_devs_bolsa()
    async def ba_evento(self, ctx: commands.Context, alvo: str, tipo: str, pct: float, *, texto: str = ""):
        alvo, tipo = alvo.upper(), tipo.lower()
        if tipo not in ("boom", "crash") or not (0 < pct <= 50) or (alvo != "MERCADO" and alvo not in EMPRESAS):
            return await ctx.reply("Uso: `*bolsaadmin evento <TICKER|MERCADO> <boom|crash> <1-50> [texto]`", mention_author=False)
        texto = texto or ("📢 A equipe da Crystal movimentou o mercado!" if alvo == "MERCADO"
                          else f"📢 Notícia de última hora sobre {alvo}!")
        novos = await aplicar_evento_manual(alvo, tipo, pct, texto)
        await ctx.reply("✅ Evento aplicado:\n" + "\n".join(f"`{tk}` → **{p:,.2f} 💎**" for tk, p in novos.items()),
                        mention_author=False)

    @bolsaadmin.command(name="dividendo")
    @apenas_devs_bolsa()
    async def ba_dividendo(self, ctx: commands.Context, ticker: str):
        tk = norm_ticker(ticker)
        if not EMPRESAS[tk].get("div"):
            return await ctx.reply(f"{tk} não paga dividendos.", mention_author=False)
        await garantir_bolsa()
        await empresas.update_one({"_id": tk}, {"$set": {"proximo_div": 0}})
        await estado.update_one({"_id": "mercado"}, {"$set": {"proximo_tick": 0}})
        await ctx.reply(f"✅ O dividendo de **{tk}** sai no próximo tick (até 20s).", mention_author=False)

    @bolsaadmin.command(name="status")
    @apenas_devs_bolsa()
    async def ba_status(self, ctx: commands.Context):
        await garantir_bolsa()
        est = await estado.find_one({"_id": "mercado"})
        pend = await transacoes.count_documents({"status": {"$in": ["iniciada", "mercado_ok"]}})
        precos = await self._precos_atuais()
        linhas = [f"`{tk}` {p:,.2f}" for tk, p in precos.items()]
        await ctx.reply(f"{'⏸️ pausada' if est.get('pausado') else '▶️ ativa'} • ICRY {indice(precos):,.2f} • "
                        f"pendências: {pend} • arrecadado: {int(est.get('arrecadado', 0)):,} 💎\n" + " • ".join(linhas),
                        mention_author=False)

    @bolsaadmin.command(name="recuperar")
    @apenas_devs_bolsa()
    async def ba_recuperar(self, ctx: commands.Context):
        n = await recuperar_pendentes(limite_seg=0)
        p = await pagar_dividendos()
        await ctx.reply(f"🛠️ {n} pendência(s) resolvida(s) • {p} dividendo(s) pago(s).", mention_author=False)


async def setup(bot):
    await bot.add_cog(Bolsa(bot))
