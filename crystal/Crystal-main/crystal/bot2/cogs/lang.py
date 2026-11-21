"""
lang.py — idioma por usuário + tradução automática das mensagens do bot.

COMO FUNCIONA (sem precisar editar nenhuma outra cog):
  • O usuário escolhe o idioma com `/linguagem configurar <pt-br/en-us/es-es>`.
  • Ao carregar, esta cog "envolve" os pontos por onde o bot envia mensagens
    (ctx.send/reply, message.reply, interaction.response.*, followup.send,
    edições de mensagem, modais e DMs). Se quem recebeu a resposta escolheu
    en-us ou es-es, o texto (content, embeds, botões, selects, TextDisplay,
    modais) é traduzido ANTES de ir pro Discord. pt-br = nada muda.
  • Tradução: Groq (mesma GROQ_API_KEY do iamod/ia) → fallback Google Translate
    (sem chave). Resultado fica em cache (memória + Mongo), então qualquer
    texto fixo só é traduzido UMA vez.
  • Se a tradução falhar, demorar demais ou der qualquer erro, a mensagem
    original (pt-br) é enviada normalmente — o bot nunca deixa de responder.

LIMITES CONHECIDOS (ver resposta do Claude):
  • Mensagens enviadas SEM um usuário-alvo (ex.: bem-vindo/aviso num canal,
    logs) não são traduzidas — não há como saber o idioma de quem vai ler.
  • Interações têm 3s pra responder: se o texto ainda não estiver em cache e a
    tradução não couber nesse prazo, a 1ª resposta sai em pt-br e a tradução
    fica pronta no cache para as próximas vezes.
  • Nomes/descrições dos slash commands continuam em português.

Variáveis de ambiente opcionais:
  GROQ_API_KEY        (já usada pelo bot)
  TRADUCAO_MODELO     modelo da Groq p/ traduzir (padrão: openai/gpt-oss-20b)
"""
import asyncio
import contextvars
import hashlib
import json
import os
import re
import time
from collections import OrderedDict
from contextlib import contextmanager

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from pymongo import ReplaceOne

from utils.ban_decorator import not_banned
from utils.db import idiomas_usuarios, traducoes_cache

# ─────────────────────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────────────────────

PADRAO = "pt-br"

IDIOMAS = {
    "pt-br": {"nome": "Português", "alvo": None,                        "gt": "pt"},
    "en-us": {"nome": "English",   "alvo": "American English",          "gt": "en"},
    "es-es": {"nome": "Español",   "alvo": "Spanish (Spain, Castilian)", "gt": "es"},
}

ALIASES = {
    "pt-br": "pt-br", "pt": "pt-br", "ptbr": "pt-br", "pt_br": "pt-br", "br": "pt-br",
    "português": "pt-br", "portugues": "pt-br", "portuguese": "pt-br",
    "en-us": "en-us", "en": "en-us", "enus": "en-us", "en_us": "en-us", "us": "en-us",
    "english": "en-us", "inglês": "en-us", "ingles": "en-us",
    "es-es": "es-es", "es": "es-es", "eses": "es-es", "es_es": "es-es",
    "español": "es-es", "espanol": "es-es", "spanish": "es-es", "espanhol": "es-es",
}

# Todos os idiomas aceitos por /mensagem traduzir (código → nome em português | nome em inglês).
# Os 3 idiomas do bot (pt-br, en-us, es-es) continuam em IDIOMAS; aqui entram TODOS os demais.
_LISTA_IDIOMAS = """
af|Africâner|Afrikaans
sq|Albanês|Albanian
de|Alemão|German
am|Amárico|Amharic
ar|Árabe|Arabic
hy|Armênio|Armenian
as|Assamês|Assamese
ay|Aimará|Aymara
az|Azerbaijano|Azerbaijani
bm|Bambara|Bambara
eu|Basco|Basque
be|Bielorrusso|Belarusian
bn|Bengali|Bengali
bho|Bhojpuri|Bhojpuri
bs|Bósnio|Bosnian
bg|Búlgaro|Bulgarian
kn|Canarês|Kannada
ca|Catalão|Catalan
kk|Cazaque|Kazakh
ceb|Cebuano|Cebuano
cs|Tcheco|Czech
zh-cn|Chinês|Chinese (Simplified)
zh-tw|Chinês tradicional|Chinese (Traditional)
si|Cingalês|Sinhala
ko|Coreano|Korean
co|Corso|Corsican
hr|Croata|Croatian
ckb|Curdo (sorani)|Kurdish (Sorani)
ku|Curdo|Kurdish
da|Dinamarquês|Danish
dv|Divehi|Dhivehi
doi|Dogri|Dogri
sk|Eslovaco|Slovak
sl|Esloveno|Slovenian
es|Espanhol|Spanish
eo|Esperanto|Esperanto
et|Estoniano|Estonian
ee|Ewe|Ewe
fi|Finlandês|Finnish
fr|Francês|French
gd|Gaélico escocês|Scottish Gaelic
cy|Galês|Welsh
gl|Galego|Galician
lg|Luganda|Luganda
ka|Georgiano|Georgian
el|Grego|Greek
gn|Guarani|Guarani
gu|Guzerate|Gujarati
ht|Crioulo haitiano|Haitian Creole
ha|Hauçá|Hausa
haw|Havaiano|Hawaiian
he|Hebraico|Hebrew
hi|Hindi|Hindi
hmn|Hmong|Hmong
nl|Holandês|Dutch
hu|Húngaro|Hungarian
yo|Iorubá|Yoruba
id|Indonésio|Indonesian
en|Inglês|English
ig|Igbo|Igbo
ilo|Ilocano|Ilocano
ga|Irlandês|Irish
is|Islandês|Icelandic
it|Italiano|Italian
ja|Japonês|Japanese
jv|Javanês|Javanese
km|Khmer|Khmer
rw|Quiniaruanda|Kinyarwanda
gom|Concani|Konkani
kri|Krio|Krio
ky|Quirguiz|Kyrgyz
lo|Laosiano|Lao
la|Latim|Latin
lv|Letão|Latvian
ln|Lingala|Lingala
lt|Lituano|Lithuanian
lb|Luxemburguês|Luxembourgish
mk|Macedônio|Macedonian
mai|Maithili|Maithili
mg|Malgaxe|Malagasy
ms|Malaio|Malay
ml|Malaiala|Malayalam
mt|Maltês|Maltese
mi|Maori|Maori
mr|Marata|Marathi
mni-mtei|Meiteilon (manipuri)|Meiteilon (Manipuri)
lus|Mizo|Mizo
mn|Mongol|Mongolian
my|Birmanês|Burmese
ne|Nepalês|Nepali
no|Norueguês|Norwegian
ny|Nianja|Chichewa
or|Odia|Odia (Oriya)
om|Oromo|Oromo
ps|Pachto|Pashto
fa|Persa|Persian
pl|Polonês|Polish
pt|Português|Portuguese
pa|Punjabi|Punjabi
qu|Quéchua|Quechua
ro|Romeno|Romanian
ru|Russo|Russian
sm|Samoano|Samoan
sa|Sânscrito|Sanskrit
nso|Sepedi|Sepedi
sr|Sérvio|Serbian
st|Sesoto|Sesotho
sn|Chona|Shona
sd|Sindi|Sindhi
so|Somali|Somali
su|Sundanês|Sundanese
sw|Suaíli|Swahili
sv|Sueco|Swedish
tl|Tagalo|Tagalog
fil|Filipino|Filipino
tg|Tadjique|Tajik
ta|Tâmil|Tamil
tt|Tártaro|Tatar
te|Telugu|Telugu
th|Tailandês|Thai
ti|Tigrínia|Tigrinya
ts|Tsonga|Tsonga
tr|Turco|Turkish
tk|Turcomeno|Turkmen
ak|Twi (akan)|Twi (Akan)
uk|Ucraniano|Ukrainian
ur|Urdu|Urdu
ug|Uigur|Uyghur
uz|Uzbeque|Uzbek
vi|Vietnamita|Vietnamese
xh|Xhosa|Xhosa
yi|Iídiche|Yiddish
zu|Zulu|Zulu
fy|Frísio|Frisian
"""

TODOS: dict[str, tuple[str, str]] = {}
for _l in _LISTA_IDIOMAS.strip().splitlines():
    _c, _pt, _en = _l.split("|")
    TODOS[_c] = (_pt, _en)

_ATALHOS_CODIGO = {"pt-br": "pt", "en-us": "en", "es-es": "es", "zh": "zh-cn", "iw": "he", "tl-ph": "tl"}


def _sem_acento(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t.lower().strip()) if unicodedata.category(c) != "Mn")


def _alvo(lang: str) -> str:
    """Nome (em inglês) do idioma de destino, p/ o prompt."""
    i = IDIOMAS.get(lang)
    return i["alvo"] if i else TODOS[lang][1]


def _gt(lang: str) -> str:
    i = IDIOMAS.get(lang)
    return i["gt"] if i else lang


def nome_idioma(codigo: str) -> str:
    i = IDIOMAS.get(codigo)
    if i:
        return i["nome"]
    return TODOS.get(codigo, (codigo, codigo))[1]


def resolver_idioma_livre(texto: str | None) -> str | None:
    """Aceita código (en, pt-br, zh-cn…), nome em português ou em inglês. Devolve o código ou None."""
    if not texto:
        return None
    t = _sem_acento(texto)
    t = _ATALHOS_CODIGO.get(t, t)
    if t in TODOS:
        return t
    for cod, (pt, en) in TODOS.items():
        if t in (_sem_acento(pt), _sem_acento(en), _sem_acento(en.split(" (")[0])):
            return cod
    achados = [c for c, (pt, en) in TODOS.items() if _sem_acento(pt).startswith(t) or _sem_acento(en).startswith(t)]
    return achados[0] if len(achados) == 1 and len(t) >= 3 else None


def sugerir_idiomas(atual: str) -> list[tuple[str, str]]:
    """[(rótulo, código)] p/ autocomplete (máx. 25, limite do Discord)."""
    t = _sem_acento(atual)
    saida = []
    for cod, (pt, en) in sorted(TODOS.items(), key=lambda kv: _sem_acento(kv[1][0])):
        if not t or t in cod or t in _sem_acento(pt) or t in _sem_acento(en):
            saida.append((f"{pt} ({en})"[:100] if pt != en else pt, cod))
        if len(saida) >= 25:
            break
    return saida


MODELO = os.getenv("TRADUCAO_MODELO", "openai/gpt-oss-20b")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GOOGLE_URL = "https://translate.googleapis.com/translate_a/single"

TRADUZIR_COMPONENTES = True     # botões, selects, TextDisplay (layout views) e modais
LANG_TTL = 30                   # s — cache do idioma do usuário (vários bots compartilham o Mongo)
PRAZO_NORMAL = 8.0              # s — mensagens normais / interação já reconhecida
PRAZO_INTERACAO = 2.6           # s — total permitido p/ responder uma interação ainda sem ack
CACHE_MEM_MAX = 6000
CACHE_DB_DIAS = 60
CHUNK_MAX_ITENS = 25
CHUNK_MAX_CHARS = 6000
SIMULTANEAS = 4                 # chamadas simultâneas ao provedor

TEXTOS_OK = {
    "pt-br": "✅ Idioma definido para **Português**. O bot vai responder em português para você.",
    "en-us": "✅ Language set to **English**. The bot will now reply to you in English.\n"
             "-# Automatically translated — some texts may still appear in Portuguese.",
    "es-es": "✅ Idioma establecido en **Español**. A partir de ahora el bot te responderá en español.\n"
             "-# Traducido automáticamente — algunos textos pueden seguir en portugués.",
}

# ─────────────────────────────────────────────────────────────────────────────
# ESTADO
# ─────────────────────────────────────────────────────────────────────────────

_PULAR = contextvars.ContextVar("lang_pular", default=False)       # bypass explícito
_EM_CURSO = contextvars.ContextVar("lang_em_curso", default=False)  # evita traduzir 2x (send→followup→...)

_cache_lang: dict[int, tuple[str, float]] = {}
_cache_mem: "OrderedDict[tuple[str, str], str]" = OrderedDict()
_msg_lang: "OrderedDict[int, str]" = OrderedDict()        # id da mensagem → idioma em que foi enviada
_tokens: "OrderedDict[str, int]" = OrderedDict()          # token da interação → id do usuário
_tarefas: set = set()
_sessao: aiohttp.ClientSession | None = None
_sem: asyncio.Semaphore | None = None
_ORIG: dict = {}


@contextmanager
def sem_traducao():
    """Use `with sem_traducao():` em volta de um envio que NÃO deve ser traduzido."""
    token = _PULAR.set(True)
    try:
        yield
    finally:
        _PULAR.reset(token)


def normalizar_idioma(texto: str | None) -> str | None:
    if not texto:
        return None
    return ALIASES.get(texto.strip().lower())


async def obter_idioma(user_id: int) -> str:
    agora = time.monotonic()
    c = _cache_lang.get(user_id)
    if c and agora - c[1] < LANG_TTL:
        return c[0]
    try:
        doc = await idiomas_usuarios.find_one({"_id": user_id})
    except Exception:
        return c[0] if c else PADRAO
    lang = (doc or {}).get("lang", PADRAO)
    if lang not in IDIOMAS:
        lang = PADRAO
    if len(_cache_lang) > 5000:
        _cache_lang.clear()
    _cache_lang[user_id] = (lang, agora)
    return lang


# ─────────────────────────────────────────────────────────────────────────────
# PROTEÇÃO DE TRECHOS QUE NÃO PODEM SER TRADUZIDOS
# ─────────────────────────────────────────────────────────────────────────────

_PROTEGER = re.compile(
    r"```[\s\S]*?```"                    # bloco de código
    r"|`[^`\n]+`"                        # código inline (comandos, nomes)
    r"|<a?:\w+:\d+>"                     # emoji custom
    r"|<(?:@[!&]?|#)\d+>"                # menções
    r"|</[\w -]+:\d+>"                   # menção de slash command
    r"|<t:-?\d+(?::[tTdDfFR])?>"         # timestamp
    r"|https?://\S+",                    # links
    re.IGNORECASE,
)
_PH = re.compile(r"⟦(\d+)⟧")
_LETRA = re.compile(r"[^\W\d_]")


def _proteger(texto: str) -> tuple[str, list[str]]:
    guardados: list[str] = []

    def troca(m: re.Match) -> str:
        guardados.append(m.group(0))
        return f"⟦{len(guardados) - 1}⟧"

    return _PROTEGER.sub(troca, texto), guardados


def _restaurar(texto: str, guardados: list[str]) -> str | None:
    """Devolve o texto com os trechos originais; None se o provedor perdeu/alterou algum marcador."""
    achados = _PH.findall(texto)
    if sorted(int(x) for x in achados) != list(range(len(guardados))):
        return None
    if _PH.sub("", texto).count("⟦") or _PH.sub("", texto).count("⟧"):
        return None
    return _PH.sub(lambda m: guardados[int(m.group(1))], texto)


def _vale_traduzir(texto) -> bool:
    if not isinstance(texto, str) or not texto.strip():
        return False
    protegido, _ = _proteger(texto)
    return bool(_LETRA.search(_PH.sub("", protegido)))


# ─────────────────────────────────────────────────────────────────────────────
# CACHE
# ─────────────────────────────────────────────────────────────────────────────

def _chave_db(lang: str, texto: str) -> str:
    return hashlib.sha1(f"{lang}\x00{texto}".encode("utf-8")).hexdigest()


def _mem_get(lang: str, texto: str) -> str | None:
    k = (lang, texto)
    v = _cache_mem.get(k)
    if v is not None:
        _cache_mem.move_to_end(k)
    return v


def _mem_set(lang: str, texto: str, traduzido: str) -> None:
    _cache_mem[(lang, texto)] = traduzido
    _cache_mem[(lang, traduzido)] = traduzido      # texto já traduzido não precisa ir ao provedor de novo
    while len(_cache_mem) > CACHE_MEM_MAX:
        _cache_mem.popitem(last=False)


# ─────────────────────────────────────────────────────────────────────────────
# PROVEDORES
# ─────────────────────────────────────────────────────────────────────────────

def _get_sessao() -> aiohttp.ClientSession:
    global _sessao
    if _sessao is None or _sessao.closed:
        _sessao = aiohttp.ClientSession()
    return _sessao


def _get_sem() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(SIMULTANEAS)
    return _sem


async def _groq(textos: list[str], lang: str, auto: bool = False) -> list[str] | None:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return None
    alvo = _alvo(lang)
    origem = "its original language (auto-detect)" if auto else "Brazilian Portuguese"
    sistema = (
        f"You are the translation engine of a Discord bot. Translate every string in the JSON array "
        f"from {origem} to {alvo}. Rules: keep markers like ⟦0⟧ exactly as they are, once each; "
        f"keep Markdown (**, __, ~~, >, #, -#), emojis, numbers, line breaks, names and slash-command names "
        f"unchanged; do not add, remove, explain or merge anything; keep the tone short and friendly; "
        f"if a string is already in {alvo}, return it unchanged. "
        f'Answer ONLY with a JSON object: {{"t": [<translated strings, same order and same length>]}}.'
    )
    total = sum(len(t) for t in textos)
    payload = {
        "model": MODELO,
        "messages": [
            {"role": "system", "content": sistema},
            {"role": "user", "content": json.dumps({"t": textos}, ensure_ascii=False)},
        ],
        "temperature": 0.1,
        "max_tokens": min(8000, 1024 + total * 2),
        "response_format": {"type": "json_object"},
        "reasoning_effort": "low",          # só gpt-oss aceita; removido abaixo se o modelo recusar
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    for _ in range(3):
        try:
            async with _get_sessao().post(GROQ_URL, json=payload, headers=headers,
                                          timeout=aiohttp.ClientTimeout(total=15)) as resp:
                corpo = await resp.text()
                if resp.status == 200:
                    conteudo = json.loads(corpo)["choices"][0]["message"].get("content") or ""
                    conteudo = re.sub(r"^```(?:json)?\s*|\s*```$", "", conteudo.strip())
                    lista = json.loads(conteudo)["t"]
                    if isinstance(lista, list) and len(lista) == len(textos) and all(isinstance(x, str) for x in lista):
                        return lista
                    return None
                if resp.status == 400:
                    if "reasoning_effort" in payload:
                        payload.pop("reasoning_effort")
                        continue
                    if "response_format" in payload:
                        payload.pop("response_format")
                        continue
                print(f"[lang] Groq HTTP {resp.status}: {corpo[:200]}", flush=True)
                return None
        except Exception as e:
            print(f"[lang] erro Groq: {e!r}", flush=True)
            return None
    return None


async def _google(textos: list[str], lang: str, auto: bool = False) -> list[str | None]:
    gt = _gt(lang)

    async def um(t: str) -> str | None:
        try:
            async with _get_sessao().post(
                GOOGLE_URL, params={"client": "gtx", "sl": "auto" if auto else "pt", "tl": gt, "dt": "t"}, data={"q": t},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status != 200:
                    return None
                dados = await r.json(content_type=None)
                return "".join(seg[0] for seg in dados[0] if seg and seg[0])
        except Exception as e:
            print(f"[lang] erro Google: {e!r}", flush=True)
            return None

    return list(await asyncio.gather(*(um(t) for t in textos)))


async def _traduzir_chunk(textos: list[str], lang: str, auto: bool = False) -> list[str | None]:
    protegidos, mapas = [], []
    for t in textos:
        p, m = _proteger(t)
        protegidos.append(p)
        mapas.append(m)

    async with _get_sem():
        brutos: list[str | None] = list(await _groq(protegidos, lang, auto) or [None] * len(textos))

        def finalizar(i: int, bruto: str | None) -> str | None:
            if not bruto or not bruto.strip():
                return None
            bruto = bruto.strip()
            return _restaurar(bruto, mapas[i])

        saida = [finalizar(i, b) for i, b in enumerate(brutos)]

        # o que o Groq não entregou (ou quebrou marcadores) tenta no Google
        faltam = [i for i, s in enumerate(saida) if s is None]
        if faltam:
            extras = await _google([protegidos[i] for i in faltam], lang, auto)
            for i, bruto in zip(faltam, extras):
                saida[i] = finalizar(i, bruto)

    # preserva espaços/linhas nas pontas do texto original
    for i, s in enumerate(saida):
        if s is not None:
            orig = textos[i]
            ini = orig[: len(orig) - len(orig.lstrip())]
            fim = orig[len(orig.rstrip()):]
            saida[i] = f"{ini}{s.strip()}{fim}"
    return saida


async def traduzir_lote(textos: list[str], lang: str, auto: bool = False) -> dict[str, str]:
    """{original: traduzido} (só entram os que foram traduzidos). Usa cache memória → Mongo → provedor."""
    unicos = [t for t in dict.fromkeys(textos) if _vale_traduzir(t)]
    resultado: dict[str, str] = {}
    faltam: list[str] = []

    for t in unicos:
        v = _mem_get(lang, t)
        if v is not None:
            resultado[t] = v
        else:
            faltam.append(t)

    if faltam:
        chaves = {_chave_db(lang, t): t for t in faltam}
        try:
            async for doc in traducoes_cache.find({"_id": {"$in": list(chaves)}}):
                t = chaves[doc["_id"]]
                resultado[t] = doc["t"]
                _mem_set(lang, t, doc["t"])
        except Exception as e:
            print(f"[lang] erro lendo cache: {e!r}", flush=True)
        faltam = [t for t in faltam if t not in resultado]

    if faltam:
        chunks, atual, chars = [], [], 0
        for t in faltam:
            if atual and (len(atual) >= CHUNK_MAX_ITENS or chars + len(t) > CHUNK_MAX_CHARS):
                chunks.append(atual)
                atual, chars = [], 0
            atual.append(t)
            chars += len(t)
        if atual:
            chunks.append(atual)

        novos = []
        for chunk, saida in zip(chunks, await asyncio.gather(*(_traduzir_chunk(c, lang, auto) for c in chunks))):
            for orig, tr in zip(chunk, saida):
                if tr:
                    resultado[orig] = tr
                    _mem_set(lang, orig, tr)
                    novos.append(ReplaceOne(
                        {"_id": _chave_db(lang, orig)},
                        {"_id": _chave_db(lang, orig), "lang": lang, "t": tr, "ts": _agora_dt()},
                        upsert=True,
                    ))
        if novos:
            try:
                await traducoes_cache.bulk_write(novos, ordered=False)
            except Exception as e:
                print(f"[lang] erro gravando cache: {e!r}", flush=True)

    return resultado


async def traduzir_texto(texto: str, codigo: str) -> str | None:
    """Traduz um texto QUALQUER (idioma de origem detectado) para `codigo` (qualquer chave de TODOS / IDIOMAS).
    Devolve None se não conseguiu traduzir. Pensado p/ /mensagem traduzir."""
    if not _vale_traduzir(texto):
        return texto
    mapa = await traduzir_lote([texto], codigo, auto=True)
    return mapa.get(texto)


def _agora_dt():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


# ─────────────────────────────────────────────────────────────────────────────
# COLETA / APLICAÇÃO DAS TRADUÇÕES NOS PARÂMETROS DE ENVIO
# ─────────────────────────────────────────────────────────────────────────────

class _Coletor:
    def __init__(self):
        self.itens: list[tuple[str, int, callable]] = []

    def add(self, texto, limite: int, setter) -> None:
        if _vale_traduzir(texto):
            self.itens.append((texto, limite, setter))


def _coletar_embed(col: _Coletor, e: discord.Embed) -> None:
    if e.title:
        col.add(e.title, 256, lambda v: setattr(e, "title", v))
    if e.description:
        col.add(e.description, 4096, lambda v: setattr(e, "description", v))
    for i, f in enumerate(e.fields):
        def set_nome(v, i=i):
            f2 = e.fields[i]
            e.set_field_at(i, name=v, value=f2.value, inline=f2.inline)

        def set_valor(v, i=i):
            f2 = e.fields[i]
            e.set_field_at(i, name=f2.name, value=v, inline=f2.inline)

        col.add(f.name, 256, set_nome)
        col.add(f.value, 1024, set_valor)
    if e.footer and e.footer.text:
        col.add(e.footer.text, 2048, lambda v: e.set_footer(text=v, icon_url=e.footer.icon_url))
    if e.author and e.author.name:
        col.add(e.author.name, 256,
                lambda v: e.set_author(name=v, url=e.author.url, icon_url=e.author.icon_url))


def _filhos(view):
    if hasattr(view, "walk_children"):
        return list(view.walk_children())
    return list(getattr(view, "children", []))


def _coletar_view(col: _Coletor, view) -> None:
    for it in _filhos(view):
        if isinstance(it, discord.ui.Button):
            col.add(it.label, 80, lambda v, it=it: setattr(it, "label", v))
        elif isinstance(it, discord.ui.Select) and hasattr(it, "options"):
            col.add(it.placeholder, 150, lambda v, it=it: setattr(it, "placeholder", v))
            for o in it.options:
                col.add(o.label, 100, lambda v, o=o: setattr(o, "label", v))
                col.add(o.description, 100, lambda v, o=o: setattr(o, "description", v))
        elif isinstance(it, discord.ui.TextDisplay):
            col.add(it.content, 4000, lambda v, it=it: setattr(it, "content", v))


def _agendar(coro) -> asyncio.Task:
    t = asyncio.ensure_future(coro)
    _tarefas.add(t)
    t.add_done_callback(_tarefas.discard)
    return t


async def _traduzir_itens(col: _Coletor, lang: str, prazo: float) -> None:
    """Traduz os itens coletados e aplica via setter. Em qualquer falha/estouro de prazo, não altera nada."""
    if not col.itens:
        return
    textos = [i[0] for i in col.itens]

    # caminho rápido: tudo já em memória → sem await
    mapa = {t: _mem_get(lang, t) for t in dict.fromkeys(textos) if _vale_traduzir(t)}
    if any(v is None for v in mapa.values()):
        tarefa = _agendar(traduzir_lote(textos, lang))      # continua em 2º plano mesmo se o prazo estourar (esquenta o cache)
        try:
            mapa = await asyncio.wait_for(asyncio.shield(tarefa), timeout=max(prazo, 0.0))
        except asyncio.TimeoutError:
            return
        except Exception as e:
            print(f"[lang] falha ao traduzir: {e!r}", flush=True)
            return

    for texto, limite, setter in col.itens:
        tr = mapa.get(texto)
        if tr and len(tr) <= limite:
            try:
                setter(tr)
            except Exception:
                pass


async def _traduzir_kw(lang: str, kw: dict, prazo: float) -> dict:
    """Copia kw e traduz content / embeds / componentes. Embeds são copiados (os originais não são alterados)."""
    kw = dict(kw)
    col = _Coletor()

    if isinstance(kw.get("content"), str):
        col.add(kw["content"], 2000, lambda v: kw.__setitem__("content", v))

    embeds = []
    if isinstance(kw.get("embed"), discord.Embed):
        kw["embed"] = kw["embed"].copy()
        embeds.append(kw["embed"])
    if kw.get("embeds"):
        kw["embeds"] = [e.copy() for e in kw["embeds"]]
        embeds.extend(kw["embeds"])
    for e in embeds:
        _coletar_embed(col, e)

    if TRADUZIR_COMPONENTES and kw.get("view") is not None:
        _coletar_view(col, kw["view"])

    await _traduzir_itens(col, lang, prazo)
    return kw


async def _traduzir_modal(lang: str, modal, prazo: float) -> None:
    col = _Coletor()
    if getattr(modal, "title", None):
        col.add(modal.title, 45, lambda v: setattr(modal, "title", v))
    for it in _filhos(modal):
        if isinstance(it, discord.ui.TextInput):
            if it.label:
                col.add(it.label, 45, lambda v, it=it: setattr(it, "label", v))
            col.add(it.placeholder, 100, lambda v, it=it: setattr(it, "placeholder", v))
        elif hasattr(discord.ui, "Label") and isinstance(it, discord.ui.Label):
            col.add(it.text, 45, lambda v, it=it: setattr(it, "text", v))
            col.add(getattr(it, "description", None), 100, lambda v, it=it: setattr(it, "description", v))
    await _traduzir_itens(col, lang, prazo)


# ─────────────────────────────────────────────────────────────────────────────
# PATCHES NOS PONTOS DE ENVIO DO DISCORD.PY
# ─────────────────────────────────────────────────────────────────────────────

def _prazo(inter: discord.Interaction | None) -> float:
    if inter is None or inter.response.is_done():
        return PRAZO_NORMAL
    gasto = (discord.utils.utcnow() - inter.created_at).total_seconds()
    return max(0.0, PRAZO_INTERACAO - gasto)


def _registrar(resultado, lang: str) -> None:
    msg = resultado
    if not hasattr(msg, "id"):
        msg = getattr(resultado, "resource", None)       # InteractionCallbackResponse
    mid = getattr(msg, "id", None)
    if mid:
        _msg_lang[mid] = lang
        while len(_msg_lang) > 4000:
            _msg_lang.popitem(last=False)


def _envolver(orig, resolver, modal: bool = False):
    """
    resolver(self) -> (user_id | None, interaction | None, lang | None)
    Se lang vier None, busca o idioma do user_id no banco.
    """
    async def wrapper(self, *args, **kw):
        if _PULAR.get() or _EM_CURSO.get():
            return await orig(self, *args, **kw)
        try:
            user_id, inter, lang = resolver(self)
            if lang is None and user_id is not None:
                lang = await obter_idioma(user_id)
        except Exception:
            return await orig(self, *args, **kw)
        if not lang or lang == PADRAO:
            return await orig(self, *args, **kw)

        token = _EM_CURSO.set(True)
        try:
            if modal:
                try:
                    await _traduzir_modal(lang, args[0], _prazo(inter))
                except Exception as e:
                    print(f"[lang] modal: {e!r}", flush=True)
                return await orig(self, *args, **kw)

            original = dict(kw)
            if args:                                  # content posicional
                original.setdefault("content", args[0])
                args = args[1:]
            try:
                novo = await _traduzir_kw(lang, original, _prazo(inter))
            except Exception as e:
                print(f"[lang] erro: {e!r}", flush=True)
                novo = original

            try:
                resultado = await orig(self, *args, **novo)
            except discord.HTTPException as e:
                # tradução estourou algum limite do Discord → reenvia o original
                if e.status == 400 and novo is not original and "file" not in original and "files" not in original:
                    resultado = await orig(self, *args, **original)
                    return resultado
                raise
            if novo is not original:
                _registrar(resultado, lang)
            return resultado
        finally:
            _EM_CURSO.reset(token)

    wrapper.__wrapped__ = orig
    return wrapper


def _envolver_edicao(orig):
    """Edições de mensagem: só traduz se a mensagem foi enviada traduzida por nós."""
    async def wrapper(self, *args, **kw):
        lang = _msg_lang.get(getattr(self, "id", None))
        if not lang or _PULAR.get() or _EM_CURSO.get():
            return await orig(self, *args, **kw)
        token = _EM_CURSO.set(True)
        try:
            original = dict(kw)
            try:
                novo = await _traduzir_kw(lang, original, PRAZO_NORMAL)
            except Exception as e:
                print(f"[lang] erro: {e!r}", flush=True)
                novo = original
            try:
                return await orig(self, *args, **novo)
            except discord.HTTPException as e:
                if e.status == 400 and novo is not original and "attachments" not in original:
                    return await orig(self, *args, **original)
                raise
        finally:
            _EM_CURSO.reset(token)

    wrapper.__wrapped__ = orig
    return wrapper


def _usuario_de_dm(self):
    """Messageable.send só é traduzido quando o destino é um usuário (DM) — não canais."""
    if isinstance(self, (discord.User, discord.Member)):
        alvo = self
    elif isinstance(self, discord.DMChannel):
        alvo = self.recipient
    else:
        return None, None, None
    if alvo is None or alvo.bot:
        return None, None, None
    return alvo.id, None, None


def _resolver_ctx(self):
    a = self.author
    return (None, None, None) if a is None or a.bot else (a.id, self.interaction, None)


def _resolver_msg(self):
    a = self.author
    return (None, None, None) if a is None or a.bot else (a.id, None, None)


def _resolver_resp(self):
    inter = self._parent
    return inter.user.id, inter, None


def _resolver_inter(self):
    return self.user.id, self, None


def _resolver_webhook(self):
    uid = _tokens.get(getattr(self, "token", None))
    return (uid, None, None) if uid else (None, None, None)


def _aplicar_patches() -> None:
    from discord import abc as dabc

    alvos = [
        (commands.Context,                "send",                  lambda o: _envolver(o, _resolver_ctx)),
        (discord.Message,                 "reply",                 lambda o: _envolver(o, _resolver_msg)),
        (dabc.Messageable,                "send",                  lambda o: _envolver(o, _usuario_de_dm)),
        (discord.InteractionResponse,     "send_message",          lambda o: _envolver(o, _resolver_resp)),
        (discord.InteractionResponse,     "edit_message",          lambda o: _envolver(o, _resolver_resp)),
        (discord.InteractionResponse,     "send_modal",            lambda o: _envolver(o, _resolver_resp, modal=True)),
        (discord.Interaction,             "edit_original_response", lambda o: _envolver(o, _resolver_inter)),
        (discord.Webhook,                 "send",                  lambda o: _envolver(o, _resolver_webhook)),
        (discord.Message,                 "edit",                  _envolver_edicao),
        (discord.WebhookMessage,          "edit",                  _envolver_edicao),
        (discord.InteractionMessage,      "edit",                  _envolver_edicao),
    ]
    for cls, nome, fabrica in alvos:
        chave = (cls, nome)
        if chave in _ORIG:
            continue
        orig = getattr(cls, nome)                       # pode ser herdado (ex.: Message.reply vem de PartialMessage)
        _ORIG[chave] = (orig, nome in cls.__dict__)
        setattr(cls, nome, fabrica(orig))

    # followup: registra token → usuário, pra Webhook.send saber pra quem traduzir
    if (discord.Interaction, "followup") not in _ORIG:
        orig_prop = discord.Interaction.__dict__["followup"]
        _ORIG[(discord.Interaction, "followup")] = (orig_prop, True)

        def followup(self):
            if self.token not in _tokens:
                _tokens[self.token] = self.user.id
                while len(_tokens) > 3000:
                    _tokens.popitem(last=False)
            return orig_prop.__get__(self, type(self))

        discord.Interaction.followup = property(followup)

    # original_response(): marca a mensagem p/ edições futuras serem traduzidas
    if (discord.Interaction, "original_response") not in _ORIG:
        orig_or = discord.Interaction.__dict__["original_response"]
        _ORIG[(discord.Interaction, "original_response")] = (orig_or, True)

        async def original_response(self):
            msg = await orig_or(self)
            try:
                lang = await obter_idioma(self.user.id)
                if lang != PADRAO:
                    _registrar(msg, lang)
            except Exception:
                pass
            return msg

        discord.Interaction.original_response = original_response


def _remover_patches() -> None:
    for (cls, nome), (orig, propria) in list(_ORIG.items()):
        if propria:
            setattr(cls, nome, orig)
        else:
            delattr(cls, nome)                          # volta a herdar da classe-pai
    _ORIG.clear()


# ─────────────────────────────────────────────────────────────────────────────
# COG
# ─────────────────────────────────────────────────────────────────────────────

class Linguagem(commands.Cog, name="Linguagem"):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        _aplicar_patches()
        try:
            await traducoes_cache.create_index("ts", expireAfterSeconds=CACHE_DB_DIAS * 86400)
        except Exception as e:
            print(f"[lang] índice do cache: {e!r}", flush=True)

    # ── API p/ outras cogs: use bot.get_cog("Linguagem") em vez de importar este módulo
    #    (o discord.py recarrega o módulo ao carregar a extensão; o import criaria uma cópia com estado separado)
    def sem_traducao(self):
        return sem_traducao()

    async def traduzir(self, texto: str, codigo: str) -> str | None:
        return await traduzir_texto(texto, codigo)

    async def para_usuario(self, texto: str, user_id: int) -> str:
        """Traduz um texto fixo do bot (pt-br) para o idioma do usuário; devolve o original se não der."""
        lang = await obter_idioma(user_id)
        if lang == PADRAO:
            return texto
        try:
            return (await asyncio.wait_for(traduzir_lote([texto], lang), PRAZO_NORMAL)).get(texto, texto)
        except Exception:
            return texto

    @staticmethod
    def resolver_idioma(texto: str | None) -> str | None:
        return resolver_idioma_livre(texto)

    @staticmethod
    def sugerir(atual: str) -> list[tuple[str, str]]:
        return sugerir_idiomas(atual)

    @staticmethod
    def nome(codigo: str) -> str:
        return nome_idioma(codigo)

    async def cog_unload(self):
        _remover_patches()
        global _sessao
        if _sessao is not None and not _sessao.closed:
            await _sessao.close()
        _sessao = None

    @commands.hybrid_group(
        name="linguagem",
        description="「 Utilitário 」Escolha o idioma das mensagens do bot",
        aliases=["lang", "idioma", "language"],
        invoke_without_command=True,
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def linguagem(self, ctx: commands.Context):
        atual = await obter_idioma(ctx.author.id)
        await ctx.reply(
            f"🌐 Seu idioma atual: **{IDIOMAS[atual]['nome']}**\n"
            f"Para mudar, use `/linguagem configurar <pt-br/en-us/es-es>`.",
            mention_author=False,
        )

    @linguagem.command(
        name="configurar",
        description="「 Utilitário 」Define em qual idioma o bot responde para você",
        aliases=["set", "definir", "config"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(idioma="Idioma das mensagens do bot")
    @app_commands.choices(idioma=[
        app_commands.Choice(name="Português", value="pt-br"),
        app_commands.Choice(name="English", value="en-us"),
        app_commands.Choice(name="Español", value="es-es"),
    ])
    async def linguagem_configurar(self, ctx: commands.Context, idioma: str):
        lang = normalizar_idioma(idioma)
        if lang is None:
            return await ctx.reply(
                "❌ Idioma inválido. Use `pt-br`, `en-us` ou `es-es`.",
                ephemeral=True, mention_author=False,
            )

        await idiomas_usuarios.update_one(
            {"_id": ctx.author.id},
            {"$set": {"lang": lang, "atualizado_em": int(time.time())}},
            upsert=True,
        )
        _cache_lang[ctx.author.id] = (lang, time.monotonic())

        # já está escrito em cada idioma → não passa pelo tradutor
        with sem_traducao():
            await ctx.reply(TEXTOS_OK[lang], mention_author=False)


async def setup(bot):
    await bot.add_cog(Linguagem(bot))
