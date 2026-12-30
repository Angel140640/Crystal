"""
Crystal Flow — motor de execução (parte pura: não importa discord).

O editor visual (Blockly) salva o fluxo como JSON. Este motor INTERPRETA esse
JSON diretamente (não gera código), então nunca executa nada fora dos blocos
catalogados em `spec.py`.

Cada bloco tem um handler registrado em `H`:
    P  → função pura síncrona      fn(a)      → valor       (a = argumentos já avaliados)
    A  → função assíncrona         fn(rt, a)  → valor
    L  → "lazy": recebe o bloco    fn(rt, b)  → valor       (controla a própria avaliação)

Limites de segurança (por execução): passos, tempo total, ações no Discord,
quantidade de execuções em segundo plano, profundidade de funções.
"""
from __future__ import annotations

import asyncio
import json
import math
import random
import re
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import spec

MAX_PASSOS = 4000
MAX_SEGUNDOS = 1800          # tempo total de uma execução (inclui esperas)
MAX_ESPERA = 600             # um único "esperar"
MAX_ACOES = 80               # ações no Discord por execução
MAX_SEGUNDO_PLANO = 30       # "daqui a N segundos" simultâneos por servidor
MAX_PROFUNDIDADE_FUNCAO = 20
MAX_LISTA = 5000
MAX_TEXTO = 20000

BRT = timezone(timedelta(hours=-3))

H: dict[str, tuple[str, object]] = {}
FILTROS: dict[str, object] = {}     # hat -> fn(rt, hat, a) -> bool


# ──────────────────────────────────────────────────────────────────────────────
# erros / controle de fluxo
# ──────────────────────────────────────────────────────────────────────────────

class FlowError(Exception):
    """Erro 'normal' de execução (aparece no console do painel)."""


class FlowLimit(FlowError):
    """Estourou um limite de segurança."""


class _Stop(Exception): ...
class _Break(Exception): ...
class _Continue(Exception): ...


class _Return(Exception):
    def __init__(self, value=None):
        self.value = value


# ──────────────────────────────────────────────────────────────────────────────
# conversões
# ──────────────────────────────────────────────────────────────────────────────

def num(x, default=0):
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, (int, float)):
        return x if not (isinstance(x, float) and x.is_integer() and abs(x) < 1e15) else int(x)
    if isinstance(x, str):
        s = x.strip().replace(",", ".") if re.fullmatch(r"\s*-?\d+,\d+\s*", x) else x.strip()
        try:
            f = float(s)
        except ValueError:
            return default
        return int(f) if f.is_integer() and abs(f) < 1e15 else f
    return default


def is_num(x) -> bool:
    if isinstance(x, bool):
        return False
    if isinstance(x, (int, float)):
        return True
    if isinstance(x, str):
        try:
            float(x.strip().replace(",", "."))
            return bool(x.strip())
        except ValueError:
            return False
    return False


def txt(x) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "verdadeiro" if x else "falso"
    if isinstance(x, float):
        return str(int(x)) if x.is_integer() and abs(x) < 1e15 else str(round(x, 6))
    if isinstance(x, (list, dict)):
        try:
            return json.dumps(x, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(x)
    return str(x)[:MAX_TEXTO]


def boo(x) -> bool:
    if isinstance(x, str):
        return x.strip().lower() not in ("", "0", "false", "falso", "nao", "não", "no")
    return bool(x)


def lst(x) -> list:
    if isinstance(x, list):
        return x
    raise FlowError("Isso não é uma lista (use um bloco de lista ou uma variável de lista).")


def igual(a, b) -> bool:
    if is_num(a) and is_num(b):
        return num(a) == num(b)
    if isinstance(a, (list, dict)) or isinstance(b, (list, dict)):
        return a == b
    return txt(a).casefold() == txt(b).casefold()


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


# ──────────────────────────────────────────────────────────────────────────────
# registro
# ──────────────────────────────────────────────────────────────────────────────

def P(*names):
    def deco(fn):
        for n in names:
            H[n] = ("P", fn)
        return fn
    return deco


def A(*names):
    def deco(fn):
        for n in names:
            H[n] = ("A", fn)
        return fn
    return deco


def L(*names):
    def deco(fn):
        for n in names:
            H[n] = ("L", fn)
        return fn
    return deco


def F(*names):
    """Filtro de hat (decide se o evento dispara aquele chapéu)."""
    def deco(fn):
        for n in names:
            FILTROS[n] = fn
        return fn
    return deco


# ──────────────────────────────────────────────────────────────────────────────
# variáveis persistentes do servidor
# ──────────────────────────────────────────────────────────────────────────────

class VarStore:
    """Variáveis globais do servidor, carregadas em memória; só grava o que mudou."""

    def __init__(self, docs=None):
        self.data: dict = {}
        self.snap: dict = {}
        for d in docs or []:
            self.data[d["name"]] = d.get("value")
            self.snap[d["name"]] = json.dumps(d.get("value"), sort_keys=True, ensure_ascii=False)

    def get(self, name, default=0):
        return self.data.get(name, default)

    def set(self, name, value):
        if len(self.data) >= 300 and name not in self.data:
            raise FlowError("Limite de 300 variáveis do servidor atingido.")
        self.data[name] = _jsonavel(value)

    def alteradas(self):
        out = {}
        for k, v in self.data.items():
            s = json.dumps(v, sort_keys=True, ensure_ascii=False)
            if self.snap.get(k) != s:
                out[k] = v
        return out

    def marcar_salvas(self):
        for k, v in self.data.items():
            self.snap[k] = json.dumps(v, sort_keys=True, ensure_ascii=False)


def _jsonavel(v, prof=0):
    if prof > 6:
        raise FlowError("Valor aninhado demais para guardar.")
    if v is None or isinstance(v, (bool, int, float, str)):
        return v if not isinstance(v, str) else v[:MAX_TEXTO]
    if isinstance(v, list):
        if len(v) > MAX_LISTA:
            raise FlowError(f"Lista grande demais (máx. {MAX_LISTA} itens).")
        return [_jsonavel(i, prof + 1) for i in v]
    if isinstance(v, dict):
        return {str(k): _jsonavel(i, prof + 1) for k, i in list(v.items())[:200]}
    return txt(v)


# ──────────────────────────────────────────────────────────────────────────────
# runtime
# ──────────────────────────────────────────────────────────────────────────────

class Runtime:
    def __init__(self, store: VarStore, event: dict | None = None, varmap: dict | None = None,
                 procs: dict | None = None, shared: dict | None = None):
        self.store = store
        self.event = dict(event or {})
        self.varmap = varmap or {}          # id -> (nome, tipo)
        self.procs = procs or {}            # nome -> bloco hat
        self.shared = shared if shared is not None else {}
        self.tmp: dict = {}
        self.frames: list = []              # argumentos de funções
        self.passos = 0
        self.acoes = 0
        self.inicio = time.monotonic()
        self.logs: list = []                # (nivel, texto)
        self.fmt_hook = None                # fn(chave) -> str | None
        self.on_signal = None               # async fn(nome, dados)
        self.ctx: dict = {}                 # coisas do host (bot, guild, interaction...)
        self.last_ok = False
        self.flow_nome = ""
        self.profundidade = 0

    # ── limites ──
    def passo(self):
        self.passos += 1
        if self.passos > MAX_PASSOS:
            raise FlowLimit(f"Limite de {MAX_PASSOS} passos por execução (laço infinito?).")
        if (self.passos & 63) == 0 and time.monotonic() - self.inicio > MAX_SEGUNDOS:
            raise FlowLimit("Tempo máximo de execução excedido.")

    def acao(self):
        self.acoes += 1
        if self.acoes > MAX_ACOES:
            raise FlowLimit(f"Limite de {MAX_ACOES} ações no Discord por execução.")

    async def dormir(self, seg):
        seg = max(0.0, min(float(seg), MAX_ESPERA))
        if time.monotonic() - self.inicio + seg > MAX_SEGUNDOS:
            raise FlowLimit("Tempo máximo de execução excedido.")
        await asyncio.sleep(seg)

    def log(self, nivel, texto):
        if len(self.logs) < 100:
            self.logs.append((nivel, str(texto)[:400]))

    def filho(self):
        r = Runtime(self.store, self.event, self.varmap, self.procs, self.shared)
        r.tmp = dict(self.tmp)
        r.fmt_hook, r.on_signal, r.ctx, r.flow_nome = self.fmt_hook, self.on_signal, self.ctx, self.flow_nome
        return r

    # ── formatação de {placeholders} ──
    _FMT = re.compile(r"\{([^{}\n]{1,40})\}")

    def fmt(self, texto) -> str:
        t = txt(texto)
        if "{" not in t:
            return t

        def sub(m):
            k = m.group(1).strip()
            if k in self.tmp:
                return txt(self.tmp[k])
            if self.fmt_hook:
                v = self.fmt_hook(k.lower())
                if v is not None:
                    return txt(v)
            if k in self.store.data:
                return txt(self.store.data[k])
            return m.group(0)
        return self._FMT.sub(sub, t)

    # ── variáveis do editor ──
    def var_info(self, field) -> tuple[str, str]:
        vid = field.get("id") if isinstance(field, dict) else field
        nome, tipo = self.varmap.get(vid, (None, ""))
        if not nome:
            raise FlowError("Variável não encontrada (recrie o bloco).")
        return nome, tipo

    # ── avaliação ──
    async def entrada(self, b: dict, name: str):
        i = (b.get("inputs") or {}).get(name)
        if not i:
            return None
        x = i.get("block") or i.get("shadow")
        if not x:
            return None
        t = x.get("type")
        if t == "shadow_text":
            return (x.get("fields") or {}).get("TEXT", "")
        if t == "shadow_num":
            return (x.get("fields") or {}).get("NUM", 0)
        return await self.avaliar(x)

    def corredor(self, b: dict, name: str):
        i = (b.get("inputs") or {}).get(name)
        return (i or {}).get("block")

    async def argumentos(self, b: dict) -> dict:
        sp = spec.BLOCOS.get(b.get("type"))
        if not sp:
            raise FlowError(f"Bloco desconhecido: {b.get('type')}")
        a, campos = {}, b.get("fields") or {}
        for arg in sp["args"]:
            k, n = arg["kind"], arg["name"]
            if k in "tnab":
                a[n] = await self.entrada(b, n)
            elif k in "df":
                a[n] = campos.get(n, arg["default"].split("|")[0].split("=")[-1] if k == "d" else arg["default"])
            elif k in "xl":
                a[n] = self.var_info(campos.get(n))
        return a

    async def avaliar(self, b: dict):
        self.passo()
        h = H.get(b.get("type"))
        if not h:
            raise FlowError(f"O bloco '{b.get('type')}' ainda não tem implementação neste bot.")
        kind, fn = h
        if kind == "L":
            return await fn(self, b)
        a = await self.argumentos(b)
        if kind == "P":
            return fn(a)
        return await fn(self, a)

    async def executar(self, primeiro: dict | None):
        b = primeiro
        while b:
            await self.avaliar(b)
            b = (b.get("next") or {}).get("block")

    async def rodar_hat(self, hat: dict):
        """Executa o script debaixo de um chapéu."""
        try:
            await self.executar((hat.get("next") or {}).get("block"))
        except (_Stop, _Return, _Break, _Continue):
            pass


async def rodar_funcao(rt: Runtime, nome: str, args: list):
    hat = rt.procs.get(nome)
    if not hat:
        raise FlowError(f"A função '{nome}' não existe.")
    if rt.profundidade >= MAX_PROFUNDIDADE_FUNCAO:
        raise FlowLimit("Funções chamando funções demais (recursão?).")
    rt.profundidade += 1
    rt.frames.append(args)
    try:
        await rt.executar((hat.get("next") or {}).get("block"))
    except _Return as r:
        return r.value
    except (_Stop, _Break, _Continue):
        return None
    finally:
        rt.frames.pop()
        rt.profundidade -= 1
    return None


# ──────────────────────────────────────────────────────────────────────────────
# CONTROLE
# ──────────────────────────────────────────────────────────────────────────────

@A("ctl_wait")
async def _(rt, a):
    await rt.dormir(num(a["SEC"], 1))


@L("ctl_repeat")
async def _(rt, b):
    n = int(num(await rt.entrada(b, "N"), 0))
    corpo = rt.corredor(b, "DO")
    for i in range(max(0, min(n, MAX_PASSOS))):
        try:
            await rt.executar(corpo)
        except _Break:
            break
        except _Continue:
            continue
        if i % 50 == 49:
            await asyncio.sleep(0)


@L("ctl_while", "ctl_until")
async def _(rt, b):
    corpo, ate = rt.corredor(b, "DO"), b["type"] == "ctl_until"
    i = 0
    while boo(await rt.entrada(b, "COND")) != ate:
        i += 1
        try:
            await rt.executar(corpo)
        except _Break:
            break
        except _Continue:
            pass
        if i % 50 == 49:
            await asyncio.sleep(0)


@L("ctl_foreach")
async def _(rt, b):
    nome = (b.get("fields") or {}).get("NAME", "item")
    itens = list(lst(await rt.entrada(b, "LIST")))[:MAX_LISTA]
    corpo = rt.corredor(b, "DO")
    for i, it in enumerate(itens):
        rt.tmp[nome] = it
        try:
            await rt.executar(corpo)
        except _Break:
            break
        except _Continue:
            pass
        if i % 50 == 49:
            await asyncio.sleep(0)


@L("ctl_range")
async def _(rt, b):
    nome = (b.get("fields") or {}).get("NAME", "i")
    ini, fim = int(num(await rt.entrada(b, "A"), 1)), int(num(await rt.entrada(b, "B"), 10))
    corpo = rt.corredor(b, "DO")
    passo = 1 if fim >= ini else -1
    for i, v in enumerate(range(ini, fim + passo, passo)):
        if i >= MAX_PASSOS:
            raise FlowLimit("Laço longo demais.")
        rt.tmp[nome] = v
        try:
            await rt.executar(corpo)
        except _Break:
            break
        except _Continue:
            pass
        if i % 50 == 49:
            await asyncio.sleep(0)


@L("ctl_if")
async def _(rt, b):
    if boo(await rt.entrada(b, "COND")):
        await rt.executar(rt.corredor(b, "DO"))


@L("ctl_ifelse")
async def _(rt, b):
    await rt.executar(rt.corredor(b, "DO" if boo(await rt.entrada(b, "COND")) else "ELSE"))


@L("ctl_try")
async def _(rt, b):
    try:
        await rt.executar(rt.corredor(b, "DO"))
    except FlowLimit:
        raise
    except FlowError as e:
        rt.tmp["erro"] = str(e)
        await rt.executar(rt.corredor(b, "ELSE"))
    except Exception as e:
        if isinstance(e, (_Stop, _Break, _Continue, _Return, asyncio.CancelledError)):
            raise
        rt.tmp["erro"] = f"{type(e).__name__}"
        await rt.executar(rt.corredor(b, "ELSE"))


@L("ctl_chance")
async def _(rt, b):
    if random.random() * 100 < num(await rt.entrada(b, "P"), 50):
        await rt.executar(rt.corredor(b, "DO"))


@L("ctl_cooldown")
async def _(rt, b):
    seg = num(await rt.entrada(b, "SEC"), 30)
    chave = f"{b.get('id', '')}:{txt(await rt.entrada(b, 'KEY'))}"
    cds = rt.shared.setdefault("cooldowns", {})
    agora = time.time()
    if len(cds) > 5000:
        for k in [k for k, v in cds.items() if v < agora]:
            cds.pop(k, None)
    if cds.get(chave, 0) > agora:
        return
    cds[chave] = agora + seg
    await rt.executar(rt.corredor(b, "DO"))


@L("ctl_later")
async def _(rt, b):
    seg = max(0.0, min(num(await rt.entrada(b, "SEC"), 60), 86400))
    corpo = rt.corredor(b, "DO")
    if rt.shared.get("bg", 0) >= MAX_SEGUNDO_PLANO:
        raise FlowLimit("Execuções em segundo plano demais ao mesmo tempo.")
    filho = rt.filho()

    async def tarefa():
        rt.shared["bg"] = rt.shared.get("bg", 0) + 1
        try:
            await asyncio.sleep(seg)
            filho.inicio = time.monotonic()
            await filho.executar(corpo)
        except (_Stop, _Return, _Break, _Continue, asyncio.CancelledError):
            pass
        except Exception as e:
            filho.log("erro", f"(em segundo plano) {e}")
        finally:
            rt.shared["bg"] = max(0, rt.shared.get("bg", 1) - 1)
            hook = rt.ctx.get("flush_filho")
            if hook:
                await hook(filho)

    t = asyncio.create_task(tarefa())
    rt.shared.setdefault("bg_tasks", set()).add(t)
    t.add_done_callback(lambda x: rt.shared.get("bg_tasks", set()).discard(x))


@L("ctl_wait_until")
async def _(rt, b):
    for _i in range(MAX_ESPERA):
        if boo(await rt.entrada(b, "COND")):
            return
        await rt.dormir(1)


@A("ctl_signal")
async def _(rt, a):
    if rt.on_signal:
        await rt.on_signal(txt(a["NAME"]), a["DATA"])


@P("ctl_comment")
def _(a):
    return None


@P("ctl_stop")
def _(a):
    raise _Stop()


@P("ctl_break")
def _(a):
    raise _Break()


@P("ctl_continue")
def _(a):
    raise _Continue()


# ── funções ("meus blocos") ──

@A("proc_call")
async def _(rt, a):
    await rodar_funcao(rt, txt(a["NAME"]), [a["A1"], a["A2"], a["A3"]])


@A("proc_call_val")
async def _(rt, a):
    return await rodar_funcao(rt, txt(a["NAME"]), [a["A1"], a["A2"], a["A3"]])


@A("proc_arg")
async def _(rt, a):
    n = int(num(a["N"], 1))
    return rt.frames[-1][n - 1] if rt.frames and 1 <= n <= len(rt.frames[-1]) else None


@A("proc_return")
async def _(rt, a):
    raise _Return(a["VALUE"])


# ──────────────────────────────────────────────────────────────────────────────
# OPERADORES
# ──────────────────────────────────────────────────────────────────────────────

@P("op_add")
def _(a): return num(a["A"]) + num(a["B"])
@P("op_sub")
def _(a): return num(a["A"]) - num(a["B"])
@P("op_mul")
def _(a): return num(a["A"]) * num(a["B"])


@P("op_div")
def _(a):
    d = num(a["B"])
    if d == 0:
        raise FlowError("Divisão por zero.")
    return num(a["A"]) / d


@P("op_mod")
def _(a):
    d = num(a["B"])
    if d == 0:
        raise FlowError("Divisão por zero.")
    return num(a["A"]) % d


@P("op_pow")
def _(a):
    try:
        r = num(a["A"]) ** num(a["B"])
    except (OverflowError, ZeroDivisionError):
        raise FlowError("Potência inválida.")
    if isinstance(r, complex) or abs(r) > 1e300:
        raise FlowError("Resultado grande/inválido demais.")
    return r


@P("op_round")
def _(a): return int(round(num(a["A"])))


@P("op_math")
def _(a):
    x, fn = num(a["A"]), a["FN"]
    try:
        return {"abs": abs, "floor": math.floor, "ceil": math.ceil, "sqrt": math.sqrt, "sin": math.sin,
                "cos": math.cos, "ln": math.log, "log10": math.log10}[fn](x)
    except (ValueError, KeyError):
        raise FlowError("Conta matemática inválida.")


@P("op_min")
def _(a): return min(num(a["A"]), num(a["B"]))
@P("op_max")
def _(a): return max(num(a["A"]), num(a["B"]))
@P("op_clamp")
def _(a): return max(num(a["MIN"]), min(num(a["A"]), num(a["MAX"])))


@P("op_random")
def _(a):
    x, y = int(num(a["A"], 1)), int(num(a["B"], 10))
    return random.randint(min(x, y), max(x, y))


@P("op_percent")
def _(a): return num(a["A"]) * num(a["B"]) / 100
@P("op_eq")
def _(a): return igual(a["A"], a["B"])
@P("op_ne")
def _(a): return not igual(a["A"], a["B"])
@P("op_gt")
def _(a): return num(a["A"]) > num(a["B"])
@P("op_lt")
def _(a): return num(a["A"]) < num(a["B"])
@P("op_ge")
def _(a): return num(a["A"]) >= num(a["B"])
@P("op_le")
def _(a): return num(a["A"]) <= num(a["B"])
@P("op_between")
def _(a): return num(a["MIN"]) <= num(a["A"]) <= num(a["MAX"])
@P("op_not")
def _(a): return not boo(a["A"])
@P("op_true")
def _(a): return True
@P("op_false")
def _(a): return False
@P("op_null")
def _(a): return None
@P("op_chance")
def _(a): return random.random() * 100 < num(a["P"], 50)


@P("op_is_empty")
def _(a):
    v = a["A"]
    return v is None or v == "" or v == [] or v == {}


@P("op_is_number")
def _(a): return is_num(a["A"])
@P("op_to_number")
def _(a): return num(a["A"])


@L("op_and")
async def _(rt, b):
    return boo(await rt.entrada(b, "A")) and boo(await rt.entrada(b, "B"))


@L("op_or")
async def _(rt, b):
    return boo(await rt.entrada(b, "A")) or boo(await rt.entrada(b, "B"))


@L("op_if")
async def _(rt, b):
    return await rt.entrada(b, "A" if boo(await rt.entrada(b, "C")) else "B")


# ──────────────────────────────────────────────────────────────────────────────
# TEXTO
# ──────────────────────────────────────────────────────────────────────────────

_LINK = re.compile(r"(https?://|www\.)\S+|\b[a-z0-9-]+\.(com|net|org|gg|io|xyz|br|me|co|app|dev)\b", re.I)
_CONVITE = re.compile(r"(discord\.gg|discord(app)?\.com/invite|dsc\.gg)/[\w-]+", re.I)
_EMOJI = re.compile(r"<a?:\w+:\d+>|[\U0001F300-\U0001FAFF☀-➿]")
_MENCAO = re.compile(r"<@[!&]?\d+>|@everyone|@here")


@P("tx_join")
def _(a): return txt(a["A"]) + txt(a["B"])
@P("tx_join3")
def _(a): return txt(a["A"]) + txt(a["B"]) + txt(a["C"])
@P("tx_length")
def _(a): return len(txt(a["T"]))


@P("tx_letter")
def _(a):
    t, n = txt(a["T"]), int(num(a["N"], 1))
    return t[n - 1] if 1 <= n <= len(t) else ""


@P("tx_sub")
def _(a):
    x, y = int(num(a["A"], 1)), int(num(a["B"], 1))
    return txt(a["T"])[max(0, x - 1):max(0, y)]


@P("tx_contains")
def _(a): return txt(a["S"]).casefold() in txt(a["T"]).casefold()
@P("tx_starts")
def _(a): return txt(a["T"]).casefold().startswith(txt(a["S"]).casefold())
@P("tx_ends")
def _(a): return txt(a["T"]).casefold().endswith(txt(a["S"]).casefold())


@P("tx_replace")
def _(a):
    s = txt(a["S"])
    return re.sub(re.escape(s), lambda m: txt(a["R"]), txt(a["T"]), flags=re.I) if s else txt(a["T"])


@P("tx_upper")
def _(a): return txt(a["T"]).upper()
@P("tx_lower")
def _(a): return txt(a["T"]).lower()
@P("tx_title")
def _(a): return txt(a["T"]).title()
@P("tx_trim")
def _(a): return txt(a["T"]).strip()


@P("tx_split")
def _(a):
    t, sep = txt(a["T"]), txt(a["SEP"])
    return [p.strip() if sep == "," else p for p in (t.split(sep) if sep else list(t))][:MAX_LISTA]


@P("tx_repeat")
def _(a):
    n = int(num(a["N"], 1))
    t = txt(a["T"])
    if n * len(t) > MAX_TEXTO:
        raise FlowError("Texto repetido grande demais.")
    return t * max(0, n)


@P("tx_reverse")
def _(a): return txt(a["T"])[::-1]
@P("tx_index")
def _(a): return txt(a["T"]).casefold().find(txt(a["S"]).casefold()) + 1
@P("tx_count")
def _(a): return txt(a["T"]).casefold().count(txt(a["S"]).casefold()) if txt(a["S"]) else 0


def _regex(r):
    r = txt(r)
    if len(r) > 200:
        raise FlowError("Regex grande demais.")
    try:
        return re.compile(r, re.I)
    except re.error:
        raise FlowError("Regex inválida.")


@P("tx_regex")
def _(a): return bool(_regex(a["R"]).search(txt(a["T"])[:2000]))


@P("tx_regex_get")
def _(a):
    m = _regex(a["R"]).search(txt(a["T"])[:2000])
    return m.group(0) if m else ""


@P("tx_noaccent")
def _(a): return sem_acento(txt(a["T"]))
@P("tx_words")
def _(a): return len(txt(a["T"]).split())
@P("tx_newline")
def _(a): return "\n"


@P("tx_number_fmt")
def _(a):
    n, d = num(a["N"]), max(0, min(int(num(a["D"], 0)), 8))
    return f"{n:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


@P("tx_pad")
def _(a):
    c = (txt(a["C"]) or "0")[0]
    return txt(a["T"]).rjust(min(int(num(a["N"], 2)), 200), c)


@P("tx_has_link")
def _(a): return bool(_LINK.search(txt(a["T"])))
@P("tx_has_invite")
def _(a): return bool(_CONVITE.search(txt(a["T"])))


@P("tx_caps_pct")
def _(a):
    letras = [c for c in txt(a["T"]) if c.isalpha()]
    return round(100 * sum(c.isupper() for c in letras) / len(letras)) if letras else 0


@P("tx_mentions")
def _(a): return len(_MENCAO.findall(txt(a["T"])))
@P("tx_emoji_count")
def _(a): return len(_EMOJI.findall(txt(a["T"])))


@P("tx_max_repeat")
def _(a):
    best = cur = 0
    prev = None
    for c in txt(a["T"]).lower():
        cur = cur + 1 if c == prev else 1
        prev = c
        best = max(best, cur)
    return best


@P("tx_trunc")
def _(a):
    t, n = txt(a["T"]), max(1, int(num(a["N"], 100)))
    return t if len(t) <= n else t[: max(0, n - 1)] + "…"


@P("tx_style")
def _(a):
    t = txt(a["T"])
    return {"bold": f"**{t}**", "italic": f"*{t}*", "underline": f"__{t}__", "strike": f"~~{t}~~",
            "code": f"`{t}`", "block": f"```\n{t}\n```", "spoiler": f"||{t}||"}.get(a["S"], t)


@P("tx_url_encode")
def _(a): return urllib.parse.quote(txt(a["T"]), safe="")
@P("tx_escape")
def _(a): return re.sub(r"([*_`~|>\\])", r"\\\1", txt(a["T"]))


# ──────────────────────────────────────────────────────────────────────────────
# LISTAS
# ──────────────────────────────────────────────────────────────────────────────

def _idx(n, tam, extra=0):
    i = int(num(n, 1))
    return i - 1 if 1 <= i <= tam + extra else None


@P("ls_new")
def _(a): return [p.strip() for p in txt(a["TEXT"]).split(",") if p.strip()][:MAX_LISTA]
@P("ls_empty")
def _(a): return []


@P("ls_range")
def _(a):
    x, y = int(num(a["A"], 1)), int(num(a["B"], 10))
    if abs(y - x) > MAX_LISTA:
        raise FlowError("Intervalo grande demais.")
    return list(range(x, y + (1 if y >= x else -1), 1 if y >= x else -1))


@P("ls_add")
def _(a):
    l = lst(a["LIST"])
    if len(l) >= MAX_LISTA:
        raise FlowError(f"Lista cheia (máx. {MAX_LISTA}).")
    l.append(a["ITEM"])


@P("ls_insert")
def _(a):
    l = lst(a["LIST"])
    if len(l) >= MAX_LISTA:
        raise FlowError(f"Lista cheia (máx. {MAX_LISTA}).")
    i = _idx(a["N"], len(l), 1)
    l.insert(len(l) if i is None else i, a["ITEM"])


@P("ls_delete")
def _(a):
    l = lst(a["LIST"])
    i = _idx(a["N"], len(l))
    if i is not None:
        del l[i]


@P("ls_remove")
def _(a):
    l = lst(a["LIST"])
    for i, v in enumerate(l):
        if igual(v, a["ITEM"]):
            del l[i]
            return


@P("ls_clear")
def _(a): lst(a["LIST"]).clear()


@P("ls_replace")
def _(a):
    l = lst(a["LIST"])
    i = _idx(a["N"], len(l))
    if i is not None:
        l[i] = a["ITEM"]


@P("ls_item")
def _(a):
    l = lst(a["LIST"])
    i = _idx(a["N"], len(l))
    return l[i] if i is not None else None


@P("ls_first")
def _(a): return (lst(a["LIST"]) or [None])[0]
@P("ls_last")
def _(a): return (lst(a["LIST"]) or [None])[-1]
@P("ls_length")
def _(a): return len(lst(a["LIST"]))
@P("ls_contains")
def _(a): return any(igual(v, a["ITEM"]) for v in lst(a["LIST"]))


@P("ls_index")
def _(a):
    for i, v in enumerate(lst(a["LIST"])):
        if igual(v, a["ITEM"]):
            return i + 1
    return 0


@P("ls_join")
def _(a): return txt(a["SEP"]).join(txt(v) for v in lst(a["LIST"]))[:MAX_TEXTO]
@P("ls_random")
def _(a):
    l = lst(a["LIST"])
    return random.choice(l) if l else None


def _chave(v):
    return (0, num(v), "") if is_num(v) else (1, 0, txt(v).casefold())


@P("ls_sort")
def _(a): return sorted(lst(a["LIST"]), key=_chave)
@P("ls_reverse")
def _(a): return list(reversed(lst(a["LIST"])))


@P("ls_unique")
def _(a):
    out = []
    for v in lst(a["LIST"]):
        if not any(igual(v, o) for o in out):
            out.append(v)
    return out


@P("ls_shuffle")
def _(a):
    l = list(lst(a["LIST"]))
    random.shuffle(l)
    return l


@P("ls_slice")
def _(a): return lst(a["LIST"])[max(0, int(num(a["A"], 1)) - 1):max(0, int(num(a["B"], 1)))]
@P("ls_sum")
def _(a): return sum(num(v) for v in lst(a["LIST"]))
@P("ls_concat")
def _(a): return (lst(a["A"]) + lst(a["B"]))[:MAX_LISTA]
@P("ls_copy")
def _(a): return json.loads(json.dumps(lst(a["LIST"])))


# ──────────────────────────────────────────────────────────────────────────────
# VARIÁVEIS
# ──────────────────────────────────────────────────────────────────────────────

@A("var_set")
async def _(rt, a):
    nome, _t = a["VAR"]
    rt.store.set(nome, a["VALUE"])


@A("var_change")
async def _(rt, a):
    nome, _t = a["VAR"]
    rt.store.set(nome, num(rt.store.get(nome, 0)) + num(a["VALUE"], 1))


@A("var_get")
async def _(rt, a):
    nome, tipo = a["VAR"]
    if tipo == "lista":
        v = rt.store.data.get(nome)
        if not isinstance(v, list):
            rt.store.set(nome, [])
            v = rt.store.data[nome]
        return v
    return rt.store.get(nome, 0)


@A("tmp_set")
async def _(rt, a): rt.tmp[txt(a["NAME"])] = a["VALUE"]
@A("tmp_change")
async def _(rt, a): rt.tmp[txt(a["NAME"])] = num(rt.tmp.get(txt(a["NAME"]), 0)) + num(a["VALUE"], 1)
@A("tmp_get")
async def _(rt, a): return rt.tmp.get(txt(a["NAME"]))
@A("gv_set")
async def _(rt, a): rt.store.set(txt(a["NAME"]).strip()[:60], a["VALUE"])
@A("gv_get")
async def _(rt, a): return rt.store.get(txt(a["NAME"]).strip(), 0)


# ──────────────────────────────────────────────────────────────────────────────
# TEMPO
# ──────────────────────────────────────────────────────────────────────────────

def agora_brt() -> datetime:
    return datetime.now(BRT)


@P("tm_now")
def _(a): return int(time.time())
@P("tm_hour")
def _(a): return agora_brt().hour
@P("tm_minute")
def _(a): return agora_brt().minute
@P("tm_weekday")
def _(a): return agora_brt().weekday()
@P("tm_day")
def _(a): return agora_brt().day
@P("tm_month")
def _(a): return agora_brt().month
@P("tm_year")
def _(a): return agora_brt().year


def _strftime(dt, fmt):
    try:
        return dt.strftime(txt(fmt)[:60])
    except ValueError:
        return ""


@P("tm_format")
def _(a): return _strftime(agora_brt(), a["FMT"])
@P("tm_fmt_ts")
def _(a): return _strftime(datetime.fromtimestamp(num(a["TS"]), BRT), a["FMT"])
@P("tm_discord")
def _(a): return f"<t:{int(num(a['TS']))}:{a['STYLE']}>"


def humanizar(seg) -> str:
    seg = int(max(0, num(seg)))
    if seg == 0:
        return "0s"
    partes = []
    for nome, v in (("d", 86400), ("h", 3600), ("min", 60), ("s", 1)):
        q, seg = divmod(seg, v)
        if q:
            partes.append(f"{q}{nome}")
    return " ".join(partes)


_UNID = {"s": 1, "seg": 1, "segundo": 1, "segundos": 1, "m": 60, "min": 60, "minuto": 60, "minutos": 60,
         "h": 3600, "hora": 3600, "horas": 3600, "d": 86400, "dia": 86400, "dias": 86400,
         "w": 604800, "sem": 604800, "semana": 604800, "semanas": 604800}


def parse_duracao(t) -> int:
    total = 0
    for n, u in re.findall(r"(\d+(?:[.,]\d+)?)\s*([a-zA-Zçã]+)", txt(t).lower()):
        total += float(n.replace(",", ".")) * _UNID.get(u, 0)
    if not total and is_num(t):
        total = num(t)
    return int(total)


@P("tm_duration")
def _(a): return humanizar(a["SEC"])
@P("tm_parse")
def _(a): return parse_duracao(a["T"])
@P("tm_since_days")
def _(a): return int((time.time() - num(a["TS"])) // 86400)


# ──────────────────────────────────────────────────────────────────────────────
# UTILIDADES
# ──────────────────────────────────────────────────────────────────────────────

@P("ut_dice")
def _(a): return random.randint(1, max(1, int(num(a["N"], 6))))
@P("ut_coin")
def _(a): return random.choice(["cara", "coroa"])


@P("ut_pick")
def _(a):
    op = [txt(a[k]) for k in ("A", "B", "C") if txt(a[k]) != ""]
    return random.choice(op) if op else ""


@P("ut_color")
def _(a): return "#%06X" % random.randint(0, 0xFFFFFF)
@P("ut_id")
def _(a): return "%08x" % random.getrandbits(32)


@A("dbg_log")
async def _(rt, a): rt.log("log", rt.fmt(a["TEXT"]))


# ──────────────────────────────────────────────────────────────────────────────
# DADOS DO EVENTO (os valores em si são preenchidos pelo cog em rt.event)
# ──────────────────────────────────────────────────────────────────────────────

_EV = {"ev_member": "member", "ev_channel": "channel", "ev_role": "role", "ev_message_id": "message_id",
       "ev_text": "text", "ev_message_link": "message_link", "ev_old_text": "old_text",
       "ev_attachment": "attachment", "ev_reason": "reason", "ev_emoji": "emoji", "ev_args": "args",
       "ev_old_value": "old_value", "ev_new_value": "new_value", "ev_level": "level", "ev_data": "data",
       "ev_select_value": "select_value", "ev_ticket_number": "ticket_number", "ev_invite": "invite"}


def _mk_ev(chave, padrao=""):
    async def f(rt, a):
        v = rt.event.get(chave)
        return padrao if v is None else v
    return f


for _t, _k in _EV.items():
    A(_t)(_mk_ev(_k))


@A("ev_arg")
async def _(rt, a):
    partes = txt(rt.event.get("args", "")).split()
    n = int(num(a["N"], 1))
    return partes[n - 1] if 1 <= n <= len(partes) else ""


@A("ev_input")
async def _(rt, a):
    campos = rt.event.get("inputs") or []
    n = int(num(a["N"], 1))
    return campos[n - 1] if 1 <= n <= len(campos) else ""


# ──────────────────────────────────────────────────────────────────────────────
# FILTROS DOS CHAPÉUS
# ──────────────────────────────────────────────────────────────────────────────

@F("evt_message")
async def _(rt, hat, a):
    t, modo, alvo = txt(rt.event.get("text")).casefold(), a["MODE"], txt(a["TEXT"]).casefold()
    return {"any": True, "contains": alvo in t, "starts": t.startswith(alvo), "ends": t.endswith(alvo),
            "equals": t.strip() == alvo.strip()}.get(modo, True)


@F("evt_command")
async def _(rt, hat, a):
    return txt(a["NAME"]).strip().lower().lstrip("*!/.") == txt(rt.event.get("command")).lower()


@F("evt_reaction_add", "evt_reaction_remove")
async def _(rt, hat, a):
    e = txt(a["EMOJI"]).strip()
    return not e or e == txt(rt.event.get("emoji")).strip() or e.strip(":").lower() == txt(rt.event.get("emoji_name")).lower()


@F("evt_button", "evt_select", "evt_modal")
async def _(rt, hat, a):
    return txt(a["ID"]).strip() == txt(rt.event.get("custom_id")).strip()


@F("evt_signal")
async def _(rt, hat, a):
    return txt(a["NAME"]).strip().lower() == txt(rt.event.get("signal")).lower()


async def hat_confere(rt: Runtime, hat: dict) -> bool:
    f = FILTROS.get(hat.get("type"))
    if not f:
        return True
    a = await rt.argumentos(hat)
    return bool(await f(rt, hat, a))


# ──────────────────────────────────────────────────────────────────────────────
# util de projeto
# ──────────────────────────────────────────────────────────────────────────────

def mapa_variaveis(ws: dict) -> dict:
    return {v["id"]: (v.get("name", ""), v.get("type", "")) for v in (ws.get("variables") or []) if v.get("id")}


def blocos_topo(ws: dict) -> list:
    return list((ws.get("blocks") or {}).get("blocks") or [])
