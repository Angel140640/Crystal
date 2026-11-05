"""
Valores com sufixo — padrão ÚNICO do bot inteiro (pagamentos, cassino, bolsa...).

    1        → 1
    1k / 1mil          → 1.000
    1kk / 1m / 1mi / 1milhão   → 1.000.000
    1b / 1bi / 1bilhão → 1.000.000.000
    1.5k · 1,5m · 2.5bi → decimais valem com sufixo
    1.000 · 1.000.000  → separador de milhar sem sufixo
    50% · tudo / all / max → relativo ao saldo (quando o comando tem saldo)

Uso em comando híbrido / prefixo:   aposta: Valor
Uso em slash puro (app_commands):   valor: app_commands.Transform[int, ValorT]
Uso direto:                          parse_valor("2.5k") -> 2500   (None se inválido)
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

SUFIXOS: dict[str, int] = {
    "k": 10**3, "mil": 10**3,
    "kk": 10**6, "m": 10**6, "mi": 10**6,
    "milhao": 10**6, "milhão": 10**6, "milhoes": 10**6, "milhões": 10**6,
    "b": 10**9, "bi": 10**9,
    "bilhao": 10**9, "bilhão": 10**9, "bilhoes": 10**9, "bilhões": 10**9,
}
# alternância com os mais longos primeiro (kk antes de k, bilhão antes de bi/b...)
SUFIXOS_RE = "|".join(sorted((re.escape(s) for s in SUFIXOS), key=len, reverse=True))

TUDO = {"tudo", "all", "max", "maximo", "máximo", "todos", "todas", "todo", "allin"}
EXEMPLOS = "`500`, `1k`, `2.5k`, `1kk`, `1m`, `1bi`, `50%`, `tudo`"

_NUM_RE = re.compile(rf"^(\d[\d.,]*)({SUFIXOS_RE})?$")
_PCT_RE = re.compile(r"^(\d[\d.,]*)%$")
_MILHAR = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")


def _para_decimal(txt: str, tem_sufixo: bool) -> Optional[Decimal]:
    """'1.000' → 1000 · '1,5' → 1.5 (só com sufixo) · '1.500,75' → 1500.75."""
    if not txt or not txt[0].isdigit() or not txt[-1].isdigit():
        return None
    if "." in txt and "," in txt:
        dec = "," if txt.rfind(",") > txt.rfind(".") else "."
        mil = "." if dec == "," else ","
        txt = txt.replace(mil, "").replace(dec, ".")
    else:
        sep = "." if "." in txt else ("," if "," in txt else None)
        if sep:
            partes = txt.split(sep)
            if len(partes) > 2:                              # 1.000.000
                if any(len(p) != 3 for p in partes[1:]):
                    return None
                txt = "".join(partes)
            elif len(partes[1]) == 3 and not tem_sufixo:      # 1.000
                txt = "".join(partes)
            else:                                            # 1.5 / 1,5
                txt = partes[0] + "." + partes[1]
    try:
        return Decimal(txt)
    except InvalidOperation:
        return None


def parse_valor(texto, saldo: Optional[int] = None, minimo: int = 1) -> Optional[int]:
    """Converte o texto digitado em inteiro. None se inválido (ou < minimo).
    'tudo' e '%' só funcionam quando `saldo` é informado."""
    t = str(texto).strip().lower().replace(" ", "").replace("_", "").replace("💎", "")
    if not t or len(t) > 30:
        return None

    if t in TUDO:
        if saldo is None:
            return None
        valor = int(saldo)
    elif (mp := _PCT_RE.match(t)):
        if saldo is None:
            return None
        pct = _para_decimal(mp.group(1), True)
        if pct is None or pct <= 0 or pct > 100:
            return None
        valor = int(Decimal(int(saldo)) * pct / 100)
    else:
        m = _NUM_RE.match(t)
        if not m:
            return None
        base = _para_decimal(m.group(1), bool(m.group(2)))
        if base is None:
            return None
        if not m.group(2) and base != base.to_integral_value():
            return None                                      # 1.5 sem sufixo não é inteiro
        valor = int(base * SUFIXOS.get(m.group(2), 1))

    return valor if valor >= minimo else None


def fmt_curto(n: int) -> str:
    """1000 → '1k' · 1500000 → '1.5m' · 2_000_000_000 → '2bi'."""
    n = int(n)
    for suf, v in (("bi", 10**9), ("m", 10**6), ("k", 10**3)):
        if n >= v:
            q = n / v
            if round(q, 3) * v == n:
                return f"{q:g}{suf}"
    return str(n)


async def _saldo(user_id: int) -> int:
    from utils.db import economy
    doc = await economy.find_one({"user_id": user_id}, {"wallet": 1})
    return int((doc or {}).get("wallet", 0))


def _msg_erro(txt: str) -> str:
    return f"❌ Valor inválido: `{txt[:30]}`. Exemplos: {EXEMPLOS}."


class Valor(commands.Converter):
    """Converter p/ comandos híbridos/prefixo: `aposta: Valor` → int."""

    async def convert(self, ctx: commands.Context, argument: str) -> int:
        t = argument.strip().lower().replace(" ", "")
        precisa_saldo = t in TUDO or t.endswith("%")
        saldo = await _saldo(ctx.author.id) if precisa_saldo else None
        v = parse_valor(argument, saldo=saldo)
        if v is None:
            raise commands.BadArgument(_msg_erro(argument))
        return v


class ValorT(app_commands.Transformer):
    """Transformer p/ slash puro: `Transform[int, ValorT]` → int."""

    async def transform(self, interaction: discord.Interaction, value: str) -> int:
        t = value.strip().lower().replace(" ", "")
        precisa_saldo = t in TUDO or t.endswith("%")
        saldo = await _saldo(interaction.user.id) if precisa_saldo else None
        v = parse_valor(value, saldo=saldo)
        if v is None:
            raise app_commands.TransformerError(value, discord.AppCommandOptionType.string, self)
        return v
