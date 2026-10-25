"""
utils/evento.py — lógica compartilhada do sistema de EVENTOS (eventos temporários).

Quem usa:
  • cogs/admin_commands.py  → `*cmdadmin evento configurar|carteira`
  • utils/evento_painel.py  → painel interativo de configuração
  • cogs/eventos-bot.py     → /evento entrar|info|carteira|sacar|sair + drops

Modelo de dados (Mongo, mesmo banco `crystal`):
  evento_config         1 doc por "vaga" de evento  → _id = "global" | "guild:<id>"
                        (por isso só existe 1 evento global e 1 por servidor)
  evento_participantes  quem entrou em cada "rodada" (run_id) do evento
  evento_carteiras      carteira do usuário — NÃO é apagada quando o evento acaba
  evento_templates      templates salvos (.json) por vaga (global / servidor)
  evento_drops          reações que "caíram" e ainda podem ser coletadas

Regras de "qual evento vale onde": dentro de um servidor, se existir um evento
DO SERVIDOR ativo, ele tem prioridade; senão vale o evento GLOBAL ativo.
Em DM só vale o global.
"""
from __future__ import annotations

import re
import time
import unicodedata
from typing import Iterable, Optional

import discord
from pymongo import ReturnDocument

from utils.db import db, economy, config_servidores

evento_config = db["evento_config"]
evento_participantes = db["evento_participantes"]
evento_carteiras = db["evento_carteiras"]
evento_templates = db["evento_templates"]
evento_drops = db["evento_drops"]

MAX_REACOES = 10
CACHE_TTL = 10  # segundos — o outro processo (bot1/bot2) enxerga mudanças em até isso

DROP_PADRAO = {"chance": 8.0, "cooldown": 20, "duracao": 60}


# ─────────────────────────────────────────────────────────────────────────────
# Números / dinheiro
# ─────────────────────────────────────────────────────────────────────────────

_SUFIXOS = {"k": 10**3, "kk": 10**6, "m": 10**6, "mi": 10**6, "b": 10**9, "bi": 10**9}
_NUM_SUF_RE = re.compile(r"^(\d[\d.,]*)\s*(kk|mi|bi|k|m|b)?$")
_PCT_RE = re.compile(r"^(\d[\d.,]*)\s*%$")


def _para_float(txt: str, tem_sufixo: bool) -> Optional[float]:
    """'1.000' → 1000 · '1,5' → 1.5 · '1.500,75' → 1500.75 · '1.5k' → 1.5 (o k vem depois)."""
    txt = txt.strip()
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
            if len(partes) > 2:                       # 1.000.000 → milhar
                if any(len(p) != 3 for p in partes[1:]):
                    return None
                txt = "".join(partes)
            elif len(partes[1]) == 3 and not tem_sufixo:  # 1.000 → milhar
                txt = "".join(partes)
            else:                                     # 1.5 / 1,5 → decimal
                txt = partes[0] + "." + partes[1]
    try:
        return float(txt)
    except ValueError:
        return None


def parse_quantia(texto, saldo: Optional[int] = None, minimo: int = 1) -> Optional[int]:
    """
    Converte o que o usuário digitou em um inteiro de rubis.

        1000 · 1k = 1.000 · 1.5k · 2m / 2kk / 2mi = 2.000.000 · 1b
        50%  (precisa de `saldo`) · all / tudo / max / todos (precisa de `saldo`)

    Retorna None se não entendeu (ou se ficou abaixo de `minimo`).
    """
    t = str(texto).strip().lower().replace(" ", "").replace("_", "")
    if not t:
        return None

    if t in ("all", "tudo", "max", "todos", "todo", "allin"):
        if saldo is None:
            return None
        valor = int(saldo)
    elif (mp := _PCT_RE.match(t)):
        if saldo is None:
            return None
        pct = _para_float(mp.group(1), True)
        if pct is None or pct <= 0 or pct > 100:
            return None
        valor = int(saldo * pct // 100)
    else:
        m = _NUM_SUF_RE.match(t)
        if not m:
            return None
        base = _para_float(m.group(1), bool(m.group(2)))
        if base is None:
            return None
        valor = int(round(base * _SUFIXOS.get(m.group(2), 1)))

    return valor if valor >= minimo else None


def fmt_curto(n: int) -> str:
    """1000 → '1k' · 1500 → '1.5k' · 2_000_000 → '2m' · 750 → '750'."""
    n = int(n)
    for suf, v in (("b", 10**9), ("m", 10**6), ("k", 10**3)):
        if n >= v:
            q = n / v
            if round(q, 3) * v == n:
                return f"{q:g}{suf}"
    return str(n)


def fmt(n) -> str:
    return f"{int(n):,}"


# ─────────────────────────────────────────────────────────────────────────────
# Emojis das reações do evento
# ─────────────────────────────────────────────────────────────────────────────

_CUSTOM_RE = re.compile(r"^<(?P<a>a)?:(?P<nome>\w{2,32}):(?P<id>\d{5,25})>$")
_CUSTOM_CURTO_RE = re.compile(r"^<(?P<nome>\w{2,32}):(?P<id>\d{5,25})>$")   # <nome:id>
_SHORTCODE_RE = re.compile(r"^:(?P<nome>[A-Za-z0-9_+\-]{1,64}):$")
_TOKEN_RE = re.compile(r"^(?P<emoji><[^>]+>|:[A-Za-z0-9_+\-]+:|[^%$\s<]+)(?P<resto>(?:[%$][^%$\s]+)*)$")


def chave_unicode(s: str) -> str:
    s = s.replace("️", "")
    return "u" + "-".join(f"{ord(c):x}" for c in s)


def chave_custom(emoji_id: int) -> str:
    return f"c{int(emoji_id)}"


def chave_de_emoji(e) -> str:
    """Chave estável de um emoji vindo do Discord (PartialEmoji/Emoji/str)."""
    if isinstance(e, str):
        pe = discord.PartialEmoji.from_str(e)
    elif isinstance(e, discord.PartialEmoji):
        pe = e
    else:  # discord.Emoji
        return chave_custom(e.id)
    if pe.id:
        return chave_custom(pe.id)
    return chave_unicode(pe.name or "")


def _parece_emoji_unicode(s: str) -> bool:
    if not s or len(s) > 16 or s.isascii():
        return False
    for c in s:
        cat = unicodedata.category(c)
        if cat in ("So", "Sk", "Sm", "Mn", "Cf", "Me"):
            continue
        if c in "0123456789#*":     # keycaps: 1️⃣ #️⃣
            continue
        return False
    return True


def _shortcode_para_unicode(nome: str) -> Optional[str]:
    try:                                  # se a lib `emoji` estiver instalada, usa ela
        import emoji as _emoji            # type: ignore
        r = _emoji.emojize(f":{nome}:", language="alias")
        if r != f":{nome}:":
            return r
    except Exception:
        pass
    base = nome.replace("-", "_").upper()
    for cand in (base.replace("_", " "), base.replace("_", "-")):
        try:
            return unicodedata.lookup(cand)
        except KeyError:
            continue
    return None


def _montar_reacao(emoji_txt: str, peso: float, preco: int, emojis_bot: Iterable[discord.Emoji]):
    """Retorna (reacao_dict, erro). `emoji_txt` = '<:nome:id>' | '<nome:id>' | ':nome:' | '⭐'."""
    custom = _CUSTOM_RE.match(emoji_txt) or _CUSTOM_CURTO_RE.match(emoji_txt)
    if custom:
        gd = custom.groupdict()
        animado = bool(gd.get("a"))
        eid = int(gd["id"])
        nome = gd["nome"]
        return _reacao_custom(nome, eid, animado, peso, preco), None

    sc = _SHORTCODE_RE.match(emoji_txt)
    if sc:
        nome = sc.group("nome")
        uni = _shortcode_para_unicode(nome)
        if uni:
            return _reacao_unicode(uni, peso, preco), None
        achado = discord.utils.get(list(emojis_bot), name=nome)
        if achado:
            return _reacao_custom(achado.name, achado.id, achado.animated, peso, preco), None
        return None, (f"não achei o emoji `:{nome}:` — mande o emoji em si (ex.: ⭐) "
                      f"ou o formato `<nome:id>` se for personalizado")

    if _parece_emoji_unicode(emoji_txt):
        return _reacao_unicode(emoji_txt, peso, preco), None

    return None, f"`{emoji_txt[:40]}` não parece um emoji válido"


def _reacao_custom(nome, eid, animado, peso, preco) -> dict:
    return {
        "tipo": "custom", "nome": nome, "id": int(eid), "animado": bool(animado),
        "unicode": None, "peso": float(peso), "preco": int(preco),
        "chave": chave_custom(eid),
        "display": f"<{'a' if animado else ''}:{nome}:{eid}>",
    }


def _reacao_unicode(char, peso, preco) -> dict:
    return {
        "tipo": "unicode", "nome": char, "id": None, "animado": False,
        "unicode": char, "peso": float(peso), "preco": int(preco),
        "chave": chave_unicode(char), "display": char,
    }


def emoji_da_reacao(r: dict):
    """Objeto que o discord.py aceita em add_reaction()."""
    if r.get("tipo") == "custom":
        return discord.PartialEmoji(name=r["nome"], id=int(r["id"]), animated=bool(r.get("animado")))
    return r["unicode"]


def reacao_para_linha(r: dict) -> str:
    return f"{r['display']}%{r['peso']:g}${fmt_curto(r['preco'])}"


def _peso_preco(resto: str):
    """'%1$1k' → (1.0, 1000) · '%1%1k' também vale (2º '%' = preço). Retorna (peso, preco, erro)."""
    itens = re.findall(r"([%$])([^%$\s]+)", resto)
    pesos = [v for m, v in itens if m == "%"]
    precos = [v for m, v in itens if m == "$"]
    if not precos and len(pesos) >= 2:      # formato '<nome:id>%1%1k'
        precos = [pesos.pop(1)]
    if len(pesos) > 1 or len(precos) > 1:
        return None, None, "peso/preço repetidos"
    peso = 1.0
    if pesos:
        p = _para_float(pesos[0], True)       # aceita 1 · 0.5 · 1,5 (float)
        if p is None or p <= 0 or p > 1_000_000:
            return None, None, f"peso `{pesos[0]}` inválido (use um número maior que 0, ex.: %1 ou %0.5)"
        peso = p
    if not precos:
        return None, None, "faltou o preço (ex.: `$1k`)"
    preco = parse_quantia(precos[0], minimo=0)
    if preco is None:
        return None, None, f"preço `{precos[0]}` inválido (ex.: `$500`, `$1k`, `$2.5k`, `$1m`)"
    return peso, preco, None


def parse_reacoes(texto: str, emojis_bot: Iterable[discord.Emoji] = ()):
    """
    Lê todas as reações de uma vez.

        <nome:id>%1$1k  ·  <nome:id>%1%1k  ·  :nome:%1$1k  ·  ⭐%2.5$500

    Separe por espaço, quebra de linha ou `;`. Retorna (lista, erros).
    """
    texto = re.sub(r"\s*([%$])\s*", r"\1", texto or "")
    tokens = [t for t in re.split(r"[\s;]+", texto.strip()) if t]
    reacoes, erros, vistos = [], [], set()

    if not tokens:
        return [], ["nenhuma reação foi enviada"]

    for tk in tokens:
        m = _TOKEN_RE.match(tk)
        if not m:
            erros.append(f"`{tk[:40]}` — formato inválido (use `<nome:id>%1$1k` ou `:nome:%1$1k`)")
            continue
        peso, preco, err = _peso_preco(m.group("resto"))
        if err:
            erros.append(f"`{tk[:40]}` — {err}")
            continue
        r, err = _montar_reacao(m.group("emoji"), peso, preco, emojis_bot)
        if err:
            erros.append(f"`{tk[:40]}` — {err}")
            continue
        if r["chave"] in vistos:
            erros.append(f"`{tk[:40]}` — emoji repetido")
            continue
        vistos.add(r["chave"])
        reacoes.append(r)

    if len(reacoes) > MAX_REACOES:
        erros.append(f"o máximo é {MAX_REACOES} emojis (você mandou {len(reacoes)})")
    return reacoes, erros


def pct_chance(reacoes: list) -> list:
    total = sum(r["peso"] for r in reacoes) or 1.0
    return [r["peso"] / total * 100 for r in reacoes]


# ─────────────────────────────────────────────────────────────────────────────
# Configuração (JSON de import/export)
# ─────────────────────────────────────────────────────────────────────────────

def config_para_json(cfg: dict) -> dict:
    return {
        "versao": 1,
        "nome": cfg.get("nome", ""),
        "descricao": cfg.get("descricao", ""),
        "reacoes": [reacao_para_linha(r) for r in cfg.get("reacoes", [])],
        "drop": {
            "chance": cfg.get("drop_chance", DROP_PADRAO["chance"]),
            "cooldown": cfg.get("drop_cooldown", DROP_PADRAO["cooldown"]),
            "duracao": cfg.get("drop_duracao", DROP_PADRAO["duracao"]),
        },
    }


def json_para_config(data, emojis_bot: Iterable[discord.Emoji] = ()):
    """
    Valida um .json de evento. Retorna (campos_para_set, erros).
    Só devolve os campos que vieram no arquivo.
    """
    if not isinstance(data, dict):
        return {}, ["o JSON precisa ser um objeto { ... }"]
    campos, erros = {}, []

    if "nome" in data:
        nome = str(data["nome"]).strip()
        if not nome or len(nome) > 100:
            erros.append("`nome` precisa ter de 1 a 100 caracteres")
        else:
            campos["nome"] = nome
    if "descricao" in data:
        desc = str(data["descricao"]).strip()
        if len(desc) > 1000:
            erros.append("`descricao` passa de 1000 caracteres")
        else:
            campos["descricao"] = desc

    if "reacoes" in data:
        bruto = data["reacoes"]
        linhas = []
        if isinstance(bruto, str):
            linhas = [bruto]
        elif isinstance(bruto, list):
            for it in bruto:
                if isinstance(it, str):
                    linhas.append(it)
                elif isinstance(it, dict) and "emoji" in it:
                    linhas.append(f"{str(it['emoji']).strip()}%{it.get('peso', 1)}${it.get('preco', 0)}")
                else:
                    erros.append(f"item de `reacoes` inválido: {str(it)[:40]}")
        else:
            erros.append("`reacoes` precisa ser uma lista")
        if linhas:
            reacoes, errs = parse_reacoes(" ".join(linhas), emojis_bot)
            erros.extend(errs)
            if not errs:
                campos["reacoes"] = reacoes
        elif isinstance(bruto, list) and not bruto:
            campos["reacoes"] = []

    drop = data.get("drop")
    if isinstance(drop, dict):
        campos.update(validar_drop(drop.get("chance"), drop.get("cooldown"), drop.get("duracao"), erros))
    return campos, erros


def validar_drop(chance, cooldown, duracao, erros: list) -> dict:
    out = {}
    try:
        if chance is not None:
            c = float(str(chance).replace(",", ".").replace("%", ""))
            if not (0.01 <= c <= 100):
                raise ValueError
            out["drop_chance"] = c
    except (ValueError, TypeError):
        erros.append("chance de drop inválida (use de 0.01 a 100, em %)")
    try:
        if cooldown is not None:
            c = int(float(str(cooldown).replace(",", ".")))
            if not (0 <= c <= 3600):
                raise ValueError
            out["drop_cooldown"] = c
    except (ValueError, TypeError):
        erros.append("cooldown inválido (0 a 3600 segundos)")
    try:
        if duracao is not None:
            d = int(float(str(duracao).replace(",", ".")))
            if not (10 <= d <= 600):
                raise ValueError
            out["drop_duracao"] = d
    except (ValueError, TypeError):
        erros.append("duração do drop inválida (10 a 600 segundos)")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Config do evento no Mongo (+ cache curtinho pro on_message não bater no banco)
# ─────────────────────────────────────────────────────────────────────────────

def scope_id(tipo: str, guild_id: Optional[int] = None) -> str:
    return "global" if tipo == "global" else f"guild:{int(guild_id)}"


def _stats_zerado() -> dict:
    return {"total": 0, "rubis": 0, "emojis": {}, "guilds": {}}


_cache: dict = {}


def invalidar_cache(scope: Optional[str] = None):
    if scope is None:
        _cache.clear()
    else:
        _cache.pop(scope, None)


async def obter_config(scope: str) -> Optional[dict]:
    return await evento_config.find_one({"_id": scope})


async def config_cache(scope: str) -> Optional[dict]:
    agora = time.monotonic()
    hit = _cache.get(scope)
    if hit and agora - hit[0] < CACHE_TTL:
        return hit[1]
    doc = await evento_config.find_one({"_id": scope})
    _cache[scope] = (agora, doc)
    return doc


async def obter_ou_criar_config(scope: str, tipo: str, guild_id: Optional[int]) -> dict:
    await evento_config.update_one(
        {"_id": scope},
        {"$setOnInsert": {
            "tipo": tipo, "guild_id": guild_id, "nome": "", "descricao": "", "reacoes": [],
            "ativo": False, "run_id": 0, "iniciado_em": None, "encerrado_em": None,
            "drop_chance": DROP_PADRAO["chance"], "drop_cooldown": DROP_PADRAO["cooldown"],
            "drop_duracao": DROP_PADRAO["duracao"],
            "stats": _stats_zerado(), "criado_em": time.time(),
        }},
        upsert=True,
    )
    return await evento_config.find_one({"_id": scope})


async def salvar_campos(scope: str, campos: dict):
    campos = dict(campos)
    campos["atualizado_em"] = time.time()
    await evento_config.update_one({"_id": scope}, {"$set": campos})
    invalidar_cache(scope)


async def evento_efetivo(guild_id: Optional[int]) -> Optional[dict]:
    """O evento ATIVO que vale nesse servidor (servidor > global). None se não houver."""
    if guild_id:
        srv = await config_cache(f"guild:{int(guild_id)}")
        if srv and srv.get("ativo"):
            return srv
    glob = await config_cache("global")
    if glob and glob.get("ativo"):
        return glob
    return None


async def ultimo_evento(guild_id: Optional[int]) -> Optional[dict]:
    """Último evento (já encerrado) que valia nesse servidor — pra /evento info quando não há nenhum ativo."""
    ids = ["global"] + ([f"guild:{int(guild_id)}"] if guild_id else [])
    docs = [d async for d in evento_config.find({"_id": {"$in": ids}, "run_id": {"$gt": 0}})]
    docs = [d for d in docs if d.get("encerrado_em")]
    return max(docs, key=lambda d: d["encerrado_em"]) if docs else None


async def iniciar_evento(scope: str):
    cfg = await obter_config(scope)
    if not cfg:
        return False, "Configure o evento antes de iniciar."
    if cfg.get("ativo"):
        return False, "Esse evento já está ativo."
    if not (cfg.get("nome") or "").strip():
        return False, "Defina o **nome** do evento antes de iniciar."
    if not cfg.get("reacoes"):
        return False, "Adicione pelo menos **1 reação** antes de iniciar."
    novo = await evento_config.find_one_and_update(
        {"_id": scope, "ativo": {"$ne": True}},
        {"$set": {"ativo": True, "iniciado_em": time.time(), "encerrado_em": None, "stats": _stats_zerado()},
         "$inc": {"run_id": 1}},
        return_document=ReturnDocument.AFTER,
    )
    invalidar_cache(scope)
    if novo is None:
        return False, "Esse evento já está ativo."
    return True, novo


async def encerrar_evento(scope: str):
    antigo = await evento_config.find_one_and_update(
        {"_id": scope, "ativo": True},
        {"$set": {"ativo": False, "encerrado_em": time.time()}},
    )
    invalidar_cache(scope)
    return antigo is not None


# ─────────────────────────────────────────────────────────────────────────────
# Liga/desliga por servidor (`/servidor eventos ativar|desativar`)
# ─────────────────────────────────────────────────────────────────────────────
# Guardado em config_servidores.eventos_ativo. Sem o campo = LIGADO (o evento global
# vale em todo servidor, a não ser que um admin desative aqui).

_cache_srv: dict = {}


async def eventos_habilitados(guild_id: int) -> bool:
    agora = time.monotonic()
    hit = _cache_srv.get(guild_id)
    if hit and agora - hit[0] < CACHE_TTL:
        return hit[1]
    doc = await config_servidores.find_one({"guild_id": guild_id}, {"eventos_ativo": 1})
    ativo = (doc or {}).get("eventos_ativo", True) is not False
    _cache_srv[guild_id] = (agora, ativo)
    return ativo


async def definir_eventos_servidor(guild_id: int, ativo: bool):
    await config_servidores.update_one(
        {"guild_id": guild_id}, {"$set": {"eventos_ativo": bool(ativo)}}, upsert=True)
    _cache_srv[guild_id] = (time.monotonic(), bool(ativo))


# ─────────────────────────────────────────────────────────────────────────────
# Participantes
# ─────────────────────────────────────────────────────────────────────────────

async def garantir_indices():
    for col, args, kw in (
        (evento_participantes, [("scope", 1), ("run_id", 1), ("user_id", 1)], {"unique": True}),
        (evento_carteiras, "user_id", {"unique": True}),
        (evento_templates, [("scope", 1), ("nome", 1)], {"unique": True}),
        (evento_drops, "criado_dt", {"expireAfterSeconds": 86400}),
    ):
        try:
            await col.create_index(args, **kw)
        except Exception as e:  # índice divergente/permissão: o resto funciona sem
            print(f"⚠️ Evento: não consegui criar índice em {col.name}: {e}")


async def entrar_no_evento(cfg: dict, user_id: int) -> bool:
    """True = entrou agora · False = já estava dentro."""
    r = await evento_participantes.update_one(
        {"scope": cfg["_id"], "run_id": cfg["run_id"], "user_id": user_id},
        {"$setOnInsert": {"entrou_em": time.time(), "coletados": 0}},
        upsert=True,
    )
    return r.upserted_id is not None


async def sair_do_evento(cfg: dict, user_id: int) -> bool:
    r = await evento_participantes.delete_one(
        {"scope": cfg["_id"], "run_id": cfg["run_id"], "user_id": user_id})
    return r.deleted_count > 0


async def eh_participante(scope: str, run_id: int, user_id: int) -> bool:
    return await evento_participantes.find_one(
        {"scope": scope, "run_id": run_id, "user_id": user_id}, {"_id": 1}) is not None


async def contar_participantes(cfg: dict) -> int:
    return await evento_participantes.count_documents({"scope": cfg["_id"], "run_id": cfg["run_id"]})


# ─────────────────────────────────────────────────────────────────────────────
# Carteira do evento (separada da carteira normal de rubis; sobrevive aos eventos)
# ─────────────────────────────────────────────────────────────────────────────

async def obter_carteira(user_id: int) -> dict:
    doc = await evento_carteiras.find_one({"user_id": user_id})
    return doc or {"user_id": user_id, "rubis": 0, "emojis": {}, "total_coletado": 0, "total_sacado": 0}


async def creditar_coleta(user_id: int, drop: dict, scope: str, run_id: int, guild_id: Optional[int]):
    """Soma o emoji coletado (e o valor dele em rubis) na carteira + estatísticas do evento."""
    k = drop["emoji_key"]
    await evento_carteiras.update_one(
        {"user_id": user_id},
        {"$inc": {"rubis": int(drop["preco"]), f"emojis.{k}.qtd": 1, "total_coletado": 1},
         "$set": {f"emojis.{k}.display": drop["display"], f"emojis.{k}.nome": drop["nome"]}},
        upsert=True,
    )
    inc = {"stats.total": 1, "stats.rubis": int(drop["preco"]), f"stats.emojis.{k}": 1}
    if guild_id:
        inc[f"stats.guilds.{int(guild_id)}"] = 1
    await evento_config.update_one({"_id": scope}, {"$inc": inc})
    await evento_participantes.update_one(
        {"scope": scope, "run_id": run_id, "user_id": user_id}, {"$inc": {"coletados": 1}})
    invalidar_cache(scope)


async def ajustar_carteira(user_id: int, modo: str, qtd: int) -> int:
    """adicionar | remover | sobrepor — cada passo é uma operação atômica no Mongo."""
    if modo == "adicionar":
        await evento_carteiras.update_one({"user_id": user_id}, {"$inc": {"rubis": qtd}}, upsert=True)
    elif modo == "sobrepor":
        await evento_carteiras.update_one({"user_id": user_id}, {"$set": {"rubis": qtd}}, upsert=True)
    elif modo == "remover":
        r = await evento_carteiras.update_one({"user_id": user_id, "rubis": {"$gte": qtd}}, {"$inc": {"rubis": -qtd}})
        if r.modified_count == 0:    # tinha menos que `qtd` (ou não existia) → zera
            await evento_carteiras.update_one(
                {"user_id": user_id, "rubis": {"$lt": qtd}}, {"$set": {"rubis": 0}})
    else:
        raise ValueError(modo)
    return (await obter_carteira(user_id)).get("rubis", 0)


async def sacar(user_id: int, qtd: int):
    """
    Passa `qtd` rubis da carteira do evento pra carteira normal (`*rubis atm`).
    Débito condicional (`rubis >= qtd`) → nunca fica negativo nem saca 2× o mesmo saldo,
    mesmo com cliques/comandos simultâneos. Retorna (ok, saldo_evento_atual).
    """
    antes = await evento_carteiras.find_one_and_update(
        {"user_id": user_id, "rubis": {"$gte": qtd}},
        {"$inc": {"rubis": -qtd, "total_sacado": qtd}},
    )
    if antes is None:
        return False, (await obter_carteira(user_id)).get("rubis", 0)
    try:
        await economy.update_one(
            {"user_id": user_id},
            {"$inc": {"wallet": qtd},
             "$setOnInsert": {"last_daily": 0, "last_work": 0, "last_weekly": 0}},
            upsert=True,
        )
    except Exception:
        # não conseguiu creditar → devolve pra carteira do evento (nada some)
        await evento_carteiras.update_one(
            {"user_id": user_id}, {"$inc": {"rubis": qtd, "total_sacado": -qtd}})
        raise
    return True, int(antes.get("rubis", 0)) - qtd
