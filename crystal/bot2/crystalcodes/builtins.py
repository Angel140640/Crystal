"""
Crystal Codes — funções nativas ("stdlib" da linguagem).
Cada função documentada em /docs/crystal-codes/funcoes vira uma entrada no
dicionário BUILTINS: nome -> corrotina async(interp, env, args, kwargs, line).
`interp` dá acesso ao bot, à guild e às coleções do Mongo; `args`/`kwargs`
já vêm com os valores resolvidos (não são mais nós da AST).

Nem toda função da documentação está implementada nesta primeira versão do
motor — as que faltam (marcadas "_NAO_IMPLEMENTADA") registram um aviso nos
Logs em vez de derrubar o script, pra dar espaço pra próximas versões sem
quebrar Módulos existentes.
"""
from __future__ import annotations

import asyncio
import random
import re
import time
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import discord

from .runtime import (
    CrystalCodesRuntimeError, MembroObj, CanalObj, CargoObj, ServidorObj,
    TicketObj, MensagemObj, CtxObj, cc_str,
)

_LINK_RE = re.compile(r"https?://\S+")
_ID_RE = re.compile(r"<[#@&!]*(\d+)>|(\d+)")
LIMITE_MENSAGEM = 2000  # limite de caracteres de uma mensagem do Discord


def _norm(texto) -> str:
    """Normaliza pra comparar nomes: sem acento, sem maiúscula, sem '#'."""
    t = unicodedata.normalize("NFKD", str(texto)).casefold().strip().lstrip("#").strip()
    # tira acentos e também os seletores de emoji (U+FE0E/U+FE0F): "🛡️" e "🛡"
    # são o mesmo emoji pro olho humano, mas bytes diferentes pro Discord.
    return "".join(c for c in t if not unicodedata.combining(c) and c not in ("\ufe0e", "\ufe0f"))


def _extrair_id(valor):
    """Aceita 123, 123.0, "123", "<#123>", "<@&123>", "<@123>" -> int (ou None)."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float):
        return int(valor) if valor.is_integer() else None
    if isinstance(valor, str):
        m = _ID_RE.fullmatch(valor.strip())
        if m:
            return int(m.group(1) or m.group(2))
    return None


def _resolve_channel(interp, canal_valor):
    """Aceita: canal (ex.: ticket.canal, ctx.canal), ticket, mensagem, id,
    menção ("<#123>") ou nome ("#geral" / "geral" — ignora acento e maiúscula)."""
    guild: discord.Guild = interp.guild
    canal = None

    if isinstance(canal_valor, CanalObj):
        canal = canal_valor.channel
    elif isinstance(canal_valor, TicketObj):
        canal = canal_valor.channel
        if canal is None:
            raise CrystalCodesRuntimeError("o canal desse ticket não existe mais (já foi apagado?)")
    elif isinstance(canal_valor, CtxObj):
        canal = canal_valor.canal.channel
    elif isinstance(canal_valor, MensagemObj):
        canal = canal_valor.message.channel
    elif canal_valor is None:
        raise CrystalCodesRuntimeError(
            "canal não informado (o valor é nulo — ex.: ticket.canal de um ticket que já foi apagado)"
        )
    elif isinstance(canal_valor, (str, int, float)) and not isinstance(canal_valor, bool):
        candidatos = list(guild.channels) + list(guild.threads)
        id_ = _extrair_id(canal_valor)
        if id_ is not None:
            canal = guild.get_channel_or_thread(id_)
        if canal is None and isinstance(canal_valor, str):
            nome = canal_valor.strip().lstrip("#").strip()
            canal = next((c for c in candidatos if c.name == nome), None)
            if canal is None:
                alvo = _norm(nome)
                canal = next((c for c in candidatos if _norm(c.name) == alvo), None)
        if canal is None:
            raise CrystalCodesRuntimeError(f"canal '{cc_str(canal_valor)}' não encontrado")
    else:
        raise CrystalCodesRuntimeError(f"não consegui usar um valor do tipo {type(canal_valor).__name__} como canal")

    if not hasattr(canal, "send"):
        raise CrystalCodesRuntimeError(f"o canal '{getattr(canal, 'name', canal)}' não aceita mensagens de texto")
    return canal


def _resolve_member(interp, membro_valor) -> discord.Member:
    if isinstance(membro_valor, MembroObj):
        return membro_valor.member
    id_ = _extrair_id(membro_valor)
    if id_ is not None:
        membro = interp.guild.get_member(id_)
        if membro is not None:
            return membro
        raise CrystalCodesRuntimeError(f"membro '{cc_str(membro_valor)}' não encontrado no servidor")
    raise CrystalCodesRuntimeError("era esperado um membro nesse parâmetro (valor nulo ou de outro tipo)")


def _resolve_role(interp, cargo_valor) -> discord.Role:
    guild: discord.Guild = interp.guild
    if isinstance(cargo_valor, CargoObj):
        return cargo_valor.role
    if isinstance(cargo_valor, (str, int, float)) and not isinstance(cargo_valor, bool):
        id_ = _extrair_id(cargo_valor)
        if id_ is not None:
            role = guild.get_role(id_)
            if role is not None:
                return role
        if isinstance(cargo_valor, str):
            nome = cargo_valor.strip()
            for r in guild.roles:
                if r.name == nome:
                    return r
            alvo = _norm(nome)
            for r in guild.roles:
                if _norm(r.name) == alvo:
                    return r
    raise CrystalCodesRuntimeError(f"cargo '{cc_str(cargo_valor)}' não encontrado")


def _resolve_ticket(valor) -> TicketObj:
    if isinstance(valor, TicketObj):
        return valor
    raise CrystalCodesRuntimeError(
        "era esperado um ticket nesse parâmetro (use o `ticket` do evento ticket_aberto, por exemplo)"
    )


def _kw(kwargs, args, name, index=None, default=None):
    if name in kwargs:
        return kwargs[name]
    if index is not None and index < len(args):
        return args[index]
    return default


async def _enviar_texto(interp, canal, texto, line):
    texto = cc_str(texto)
    if not texto.strip():
        raise CrystalCodesRuntimeError("o texto da mensagem está vazio", line)
    await interp.checar_orcamento(line)
    try:
        enviada = await canal.send(texto[:LIMITE_MENSAGEM])
    except discord.Forbidden:
        raise CrystalCodesRuntimeError(
            f"o bot não tem permissão para enviar mensagens em #{getattr(canal, 'name', canal)}", line,
        )
    return MensagemObj(enviada)


async def _enviar_embed(interp, canal, embed, line):
    if not isinstance(embed, discord.Embed):
        raise CrystalCodesRuntimeError("'embed' precisa vir de criar_embed(...)", line)
    await interp.checar_orcamento(line)
    try:
        enviada = await canal.send(embed=embed)
    except discord.Forbidden:
        raise CrystalCodesRuntimeError(
            f"o bot não tem permissão para enviar mensagens em #{getattr(canal, 'name', canal)}", line,
        )
    return MensagemObj(enviada)


# ── mensagens ─────────────────────────────────────────────────────────────────

async def _f_enviar(interp, env, args, kwargs, line):
    canal = _resolve_channel(interp, _kw(kwargs, args, "canal", 0))
    texto = _kw(kwargs, args, "texto", 1, "")
    return await _enviar_texto(interp, canal, texto, line)


async def _f_enviar_embed(interp, env, args, kwargs, line):
    canal = _resolve_channel(interp, _kw(kwargs, args, "canal", 0))
    embed = _kw(kwargs, args, "embed", 1)
    return await _enviar_embed(interp, canal, embed, line)


# ── funções de ambiente do ticket ────────────────────────────────────────────
# Dentro de `quando ticket_aberto(ticket) { ... }` (e ticket_reivindicado /
# ticket_fechado) o `ticket` traz o canal do ticket em `ticket.canal`. Estas
# funções são o atalho pra mandar mensagem direto nesse canal.

async def _f_enviar_ticket(interp, env, args, kwargs, line):
    """enviar_ticket(ticket, texto: "...") — manda texto no canal do ticket."""
    ticket = _resolve_ticket(args[0] if args else _kw(kwargs, args, "ticket"))
    texto = _kw(kwargs, args, "texto", 1, "")
    return await _enviar_texto(interp, _resolve_channel(interp, ticket), texto, line)


async def _f_enviar_embed_ticket(interp, env, args, kwargs, line):
    """enviar_embed_ticket(ticket, embed: criar_embed(...)) — embed no canal do ticket."""
    ticket = _resolve_ticket(args[0] if args else _kw(kwargs, args, "ticket"))
    embed = _kw(kwargs, args, "embed", 1)
    return await _enviar_embed(interp, _resolve_channel(interp, ticket), embed, line)


async def _f_enviar_dm(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    texto = _kw(kwargs, args, "texto", 1, "")
    await interp.checar_orcamento(line)
    try:
        await membro.send(cc_str(texto))
    except discord.Forbidden:
        pass
    return None


async def _f_responder(interp, env, args, kwargs, line):
    ctx = args[0] if args else _kw(kwargs, args, "ctx")
    texto = _kw(kwargs, args, "texto", 1, "")
    await interp.responder_comando(cc_str(texto))
    return None


def _resolve_mensagem(valor, line) -> discord.Message:
    if isinstance(valor, MensagemObj):
        return valor.message
    raise CrystalCodesRuntimeError(
        "era esperada uma mensagem nesse parâmetro (use o `mensagem` de um evento como mensagem_enviada)", line,
    )


async def _f_apagar_mensagem(interp, env, args, kwargs, line):
    mensagem = _resolve_mensagem(args[0] if args else _kw(kwargs, args, "mensagem"), line)
    await interp.checar_orcamento(line)
    try:
        await mensagem.delete()
    except discord.NotFound:
        pass  # já foi apagada por outra pessoa/bot
    except discord.Forbidden:
        raise CrystalCodesRuntimeError("o bot não tem permissão para apagar essa mensagem", line)
    return None


async def _f_fixar_mensagem(interp, env, args, kwargs, line):
    mensagem = _resolve_mensagem(args[0] if args else _kw(kwargs, args, "mensagem"), line)
    await interp.checar_orcamento(line)
    try:
        await mensagem.pin(reason="Crystal Codes")
    except discord.Forbidden:
        raise CrystalCodesRuntimeError("o bot não tem permissão para fixar mensagens nesse canal", line)
    return None


async def _f_reagir(interp, env, args, kwargs, line):
    """reagir(mensagem, "🎁") — o bot reage na mensagem (ex.: a que `enviar` devolveu)."""
    mensagem = _resolve_mensagem(args[0] if args else _kw(kwargs, args, "mensagem"), line)
    emoji = args[1] if len(args) > 1 else _kw(kwargs, args, "emoji")
    if emoji is None or not cc_str(emoji).strip():
        raise CrystalCodesRuntimeError("reagir precisa de um emoji, ex.: reagir(mensagem, \"🎁\")", line)
    await interp.checar_orcamento(line)
    try:
        await mensagem.add_reaction(cc_str(emoji).strip())
    except discord.NotFound:
        raise CrystalCodesRuntimeError("a mensagem não existe mais (ou o emoji é inválido)", line)
    except discord.Forbidden:
        raise CrystalCodesRuntimeError("o bot não tem permissão para reagir nessa mensagem", line)
    return None


async def _f_contem_link(interp, env, args, kwargs, line):
    texto = cc_str(args[0] if args else _kw(kwargs, args, "texto"))
    return bool(_LINK_RE.search(texto))


async def _f_contem_palavra(interp, env, args, kwargs, line):
    texto = cc_str(args[0] if args else _kw(kwargs, args, "texto")).lower()
    lista = args[1] if len(args) > 1 else _kw(kwargs, args, "lista", default=[])
    return any(str(p).lower() in texto for p in (lista or []))


# ── embeds ────────────────────────────────────────────────────────────────────

async def _f_criar_embed(interp, env, args, kwargs, line):
    titulo = kwargs.get("titulo")
    descricao = kwargs.get("descricao")
    cor = (kwargs.get("cor") or "#8B5CF6").lstrip("#")
    try:
        cor_int = int(cor, 16)
    except ValueError:
        cor_int = 0x8B5CF6
    embed = discord.Embed(
        title=cc_str(titulo) if titulo is not None else None,
        description=cc_str(descricao) if descricao is not None else None,
        color=cor_int,
    )
    imagem = kwargs.get("imagem")
    if imagem:
        embed.set_thumbnail(url=cc_str(imagem))
    rodape = kwargs.get("rodape")
    if rodape:
        embed.set_footer(text=cc_str(rodape))
    return embed


async def _f_adicionar_campo(interp, env, args, kwargs, line):
    embed = args[0] if args else _kw(kwargs, args, "embed")
    if not isinstance(embed, discord.Embed):
        raise CrystalCodesRuntimeError("'embed' precisa vir de criar_embed(...)", line)
    embed.add_field(
        name=cc_str(kwargs.get("nome", "")),
        value=cc_str(kwargs.get("valor", "")),
        inline=bool(kwargs.get("inline", False)),
    )
    return embed


# ── cargos ────────────────────────────────────────────────────────────────────

async def _f_dar_cargo(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    cargo = _resolve_role(interp, _kw(kwargs, args, "cargo", 1))
    await interp.checar_orcamento(line)
    try:
        await membro.add_roles(cargo, reason="Crystal Codes")
    except discord.Forbidden:
        raise CrystalCodesRuntimeError(
            "o bot não tem permissão pra dar esse cargo (verifique a hierarquia de cargos)", line,
        )
    return None


async def _f_remover_cargo(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    cargo = _resolve_role(interp, _kw(kwargs, args, "cargo", 1))
    await interp.checar_orcamento(line)
    try:
        await membro.remove_roles(cargo, reason="Crystal Codes")
    except discord.Forbidden:
        raise CrystalCodesRuntimeError(
            "o bot não tem permissão pra remover esse cargo (verifique a hierarquia de cargos)", line,
        )
    return None


async def _f_tem_cargo(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    cargo_valor = args[1] if len(args) > 1 else _kw(kwargs, args, "cargo")
    try:
        cargo = _resolve_role(interp, cargo_valor)
    except CrystalCodesRuntimeError:
        return False
    return cargo in membro.roles


async def _f_criar_cargo(interp, env, args, kwargs, line):
    nome = cc_str(kwargs.get("nome", "Novo Cargo"))
    cor_hex = (kwargs.get("cor") or "#99AAB5").lstrip("#")
    try:
        cor = discord.Color(int(cor_hex, 16))
    except ValueError:
        cor = discord.Color.default()
    await interp.checar_orcamento(line)
    role = await interp.guild.create_role(name=nome, color=cor, reason="Crystal Codes")
    return CargoObj(role)


# ── moderação ─────────────────────────────────────────────────────────────────

async def _f_banir(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    motivo = cc_str(kwargs.get("motivo") or "Crystal Codes")
    dias = int(kwargs.get("apagar_mensagens_dias") or 0)
    await interp.checar_orcamento(line)
    await interp.guild.ban(membro, reason=motivo, delete_message_seconds=min(max(dias, 0), 7) * 86400)
    return None


async def _f_expulsar(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    motivo = cc_str(kwargs.get("motivo") or "Crystal Codes")
    await interp.checar_orcamento(line)
    await interp.guild.kick(membro, reason=motivo)
    return None


async def _f_mutar(interp, env, args, kwargs, line):
    import datetime as _dt
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    minutos = float(kwargs.get("duracao") or 10)
    motivo = cc_str(kwargs.get("motivo") or "Crystal Codes")
    await interp.checar_orcamento(line)
    ate = discord.utils.utcnow() + _dt.timedelta(minutes=minutos)
    await membro.timeout(ate, reason=motivo)
    return None


async def _f_desmutar(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    await interp.checar_orcamento(line)
    await membro.timeout(None, reason="Crystal Codes")
    return None


async def _f_avisar(interp, env, args, kwargs, line):
    interp.avisar_nao_implementado("avisar", line)
    return None


async def _f_conta_criada_ha_menos_de(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    dias = float(args[1] if len(args) > 1 else _kw(kwargs, args, "dias", default=0))
    idade = (discord.utils.utcnow() - membro.created_at).days
    return idade < dias


async def _f_idade_conta(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    return float((discord.utils.utcnow() - membro.created_at).days)


async def _f_limpar_canal(interp, env, args, kwargs, line):
    canal = _resolve_channel(interp, args[0] if args else _kw(kwargs, args, "canal"))
    quantidade = int(args[1] if len(args) > 1 else _kw(kwargs, args, "quantidade", default=10))
    await interp.checar_orcamento(line)
    await canal.purge(limit=min(max(quantidade, 1), 100))
    return None


# ── tickets (parcial — depende do formato salvo pelo cog de tickets) ─────────

async def _f_abrir_ticket(interp, env, args, kwargs, line):
    interp.avisar_nao_implementado("abrir_ticket", line)
    return None


async def _f_fechar_ticket(interp, env, args, kwargs, line):
    interp.avisar_nao_implementado("fechar_ticket", line)
    return None


async def _f_adicionar_ao_ticket(interp, env, args, kwargs, line):
    """adicionar_ao_ticket(ticket, membro) — dá acesso ao canal do ticket."""
    ticket = _resolve_ticket(args[0] if args else _kw(kwargs, args, "ticket"))
    membro = _resolve_member(interp, args[1] if len(args) > 1 else _kw(kwargs, args, "membro"))
    canal = ticket.channel
    if canal is None:
        raise CrystalCodesRuntimeError("o canal desse ticket não existe mais", line)
    await interp.checar_orcamento(line)
    try:
        await canal.set_permissions(
            membro, view_channel=True, send_messages=True, read_message_history=True,
            reason="Crystal Codes",
        )
    except discord.Forbidden:
        raise CrystalCodesRuntimeError("o bot não tem permissão para editar o canal desse ticket", line)
    return None


async def _f_tickets_abertos(interp, env, args, kwargs, line):
    """tickets_abertos() -> lista de `ticket` (todos os tickets abertos do servidor)."""
    if interp.tickets_db is None:
        raise CrystalCodesRuntimeError("tickets não estão disponíveis nesta execução", line)
    cursor = interp.tickets_db.find({"guild_id": interp.guild.id, "status": "aberto"})
    tickets = []
    async for doc in cursor:
        tickets.append(TicketObj(doc, interp.guild))
    return tickets


async def _f_nomes_canais_tickets_abertos(interp, env, args, kwargs, line):
    """nomes_canais_tickets_abertos() -> lista de textos com o nome de cada
    canal de ticket aberto no servidor (tickets cujo canal já foi apagado
    são ignorados)."""
    if interp.tickets_db is None:
        raise CrystalCodesRuntimeError("tickets não estão disponíveis nesta execução", line)
    cursor = interp.tickets_db.find({"guild_id": interp.guild.id, "status": "aberto"})
    nomes = []
    async for doc in cursor:
        canal = interp.guild.get_channel(doc.get("channel_id"))
        if canal is not None:
            nomes.append(canal.name)
    return nomes


# ── reações ───────────────────────────────────────────────────────────────────

async def _f_quem_reagiu(interp, env, args, kwargs, line):
    """
    quem_reagiu(canal, mensagem_id, emoji: opcional) -> lista de `membro`

    Só funciona em mensagens que o BOT enviou ou nas quais o bot também
    reagiu — é uma restrição proposital: um script não pode usar isso pra
    ler as reações de uma mensagem qualquer de outra pessoa no servidor,
    só das mensagens "configuradas" (enviadas/marcadas pelo próprio bot).
    """
    canal = _resolve_channel(interp, args[0] if args else _kw(kwargs, args, "canal"))
    mensagem_id_valor = args[1] if len(args) > 1 else _kw(kwargs, args, "mensagem_id")
    emoji_filtro = args[2] if len(args) > 2 else _kw(kwargs, args, "emoji", default=None)

    # NÃO passa por float: IDs do Discord têm 18-19 dígitos e float só guarda ~15,
    # então int(float("1428...")) apontava pra OUTRA mensagem.
    mensagem_id = _extrair_id(mensagem_id_valor)
    if mensagem_id is None:
        raise CrystalCodesRuntimeError("'mensagem_id' precisa ser um id válido", line)

    await interp.checar_orcamento(line)
    try:
        mensagem = await canal.fetch_message(mensagem_id)
    except discord.NotFound:
        raise CrystalCodesRuntimeError("mensagem não encontrada nesse canal", line)
    except discord.Forbidden:
        raise CrystalCodesRuntimeError("o bot não tem permissão para ler essa mensagem", line)

    bot_id = interp.bot.user.id if interp.bot.user else None
    enviada_pelo_bot = mensagem.author.id == bot_id
    reagida_pelo_bot = any(reacao.me for reacao in mensagem.reactions)
    if not enviada_pelo_bot and not reagida_pelo_bot:
        raise CrystalCodesRuntimeError(
            "só é possível ver quem reagiu numa mensagem que o bot enviou ou em que o bot também reagiu",
            line,
        )

    membros: dict[int, MembroObj] = {}
    for reacao in mensagem.reactions:
        if emoji_filtro is not None and str(reacao.emoji) != cc_str(emoji_filtro):
            continue
        async for usuario in reacao.users():
            if usuario.bot:
                continue
            membro = interp.guild.get_member(usuario.id)
            if membro is not None:
                membros[usuario.id] = MembroObj(membro)
    return list(membros.values())


# ── xp e economia ─────────────────────────────────────────────────────────────

async def _f_somar_xp(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    quantidade = int(args[1] if len(args) > 1 else _kw(kwargs, args, "quantidade", default=0))
    await interp.xp_users.update_one(
        {"guild_id": interp.guild.id, "user_id": membro.id},
        {"$inc": {"total_xp": quantidade}},
        upsert=True,
    )
    return None


async def _f_nivel_xp(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    doc = await interp.xp_users.find_one({"guild_id": interp.guild.id, "user_id": membro.id})
    total_xp = (doc or {}).get("total_xp", 0)
    # Mesma conta do cog de XP (cogs/xp.py -> calculate_level): 1000 XP por nível.
    return float(max(int(total_xp), 0) // 1000)


async def _f_dar_moedas(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    quantidade = float(args[1] if len(args) > 1 else _kw(kwargs, args, "quantidade", default=0))
    await interp.economy.update_one(
        {"user_id": membro.id}, {"$inc": {"wallet": quantidade}}, upsert=True,
    )
    return None


async def _f_remover_moedas(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    quantidade = float(args[1] if len(args) > 1 else _kw(kwargs, args, "quantidade", default=0))
    doc = await interp.economy.find_one({"user_id": membro.id})
    saldo_atual = (doc or {}).get("wallet", 0)
    if saldo_atual < quantidade:
        return False
    await interp.economy.update_one(
        {"user_id": membro.id}, {"$inc": {"wallet": -quantidade}}, upsert=True,
    )
    return True


async def _f_saldo(interp, env, args, kwargs, line):
    membro = _resolve_member(interp, args[0] if args else _kw(kwargs, args, "membro"))
    doc = await interp.economy.find_one({"user_id": membro.id})
    return float((doc or {}).get("wallet", 0))


# ── sorteios e aleatoriedade ──────────────────────────────────────────────────

async def _f_criar_sorteio(interp, env, args, kwargs, line):
    interp.avisar_nao_implementado("criar_sorteio", line)
    return None


async def _f_sortear(interp, env, args, kwargs, line):
    lista = args[0] if args else _kw(kwargs, args, "lista", default=[])
    if not lista:
        return None
    return random.choice(lista)


async def _f_numero_aleatorio(interp, env, args, kwargs, line):
    minimo = int(args[0] if args else _kw(kwargs, args, "min", default=0))
    maximo = int(args[1] if len(args) > 1 else _kw(kwargs, args, "max", default=minimo))
    if maximo < minimo:
        minimo, maximo = maximo, minimo
    return float(random.randint(minimo, maximo))


# ── tempo e controle ──────────────────────────────────────────────────────────

async def _f_esperar(interp, env, args, kwargs, line):
    # Sem limite máximo — quem escreve o script decide quanto tempo esperar
    # (era limitado a 10s antes, o que inviabilizava módulos tipo "a cada 2
    # minutos"). O limite de operações por execução (MAX_CHAMADAS_POR_EXECUCAO,
    # em interpreter.py) continua valendo como proteção contra scripts
    # travados/abusivos.
    segundos = float(args[0] if args else _kw(kwargs, args, "segundos", default=1))
    segundos = max(0.0, segundos)
    await interp.checar_orcamento(line)
    await asyncio.sleep(segundos)
    return None


async def _f_agora(interp, env, args, kwargs, line):
    now = datetime.now(ZoneInfo("America/Sao_Paulo"))
    return now.strftime("%d/%m/%Y %H:%M")


async def _f_agora_segundos(interp, env, args, kwargs, line):
    """agora_segundos() -> segundos desde 1970 (UTC), como número inteiro.
    Serve pra comparar/somar tempo (ex.: guardar numa `var global` "só pode
    de novo depois de X") — e sobrevive a reinício do bot, ao contrário de
    esperar()/agendar()."""
    return int(time.time())


# `agendar(em:, executar:)` NÃO passa mais por aqui — precisa acessar o nó da
# AST de `executar:` sem avaliar na hora (senão a lapidação rodaria
# imediatamente em vez de ser adiada), então é tratado num caso especial
# dentro de `Interpreter._eval_agendar` (crystalcodes/interpreter.py). Esta
# entrada em BUILTINS só existe como uma rede de segurança, pro caso de
# `agendar` ser chamado de um jeito que o caso especial não reconheça.
async def _f_agendar(interp, env, args, kwargs, line):
    raise CrystalCodesRuntimeError(
        "uso inválido de agendar — use: agendar(em: \"30m\", executar: minha_funcao(args))", line,
    )


# ── log / depuração ───────────────────────────────────────────────────────────

async def _f_registrar_log(interp, env, args, kwargs, line):
    texto = cc_str(args[0] if args else _kw(kwargs, args, "texto", default=""))
    await interp.registrar_log(texto)
    return None


BUILTINS = {
    "enviar": _f_enviar,
    "enviar_embed": _f_enviar_embed,
    "enviar_ticket": _f_enviar_ticket,
    "enviar_embed_ticket": _f_enviar_embed_ticket,
    "enviar_dm": _f_enviar_dm,
    "responder": _f_responder,
    "reagir": _f_reagir,
    "apagar_mensagem": _f_apagar_mensagem,
    "fixar_mensagem": _f_fixar_mensagem,
    "contem_link": _f_contem_link,
    "contem_palavra": _f_contem_palavra,

    "criar_embed": _f_criar_embed,
    "adicionar_campo": _f_adicionar_campo,

    "dar_cargo": _f_dar_cargo,
    "remover_cargo": _f_remover_cargo,
    "tem_cargo": _f_tem_cargo,
    "criar_cargo": _f_criar_cargo,

    "banir": _f_banir,
    "expulsar": _f_expulsar,
    "mutar": _f_mutar,
    "desmutar": _f_desmutar,
    "avisar": _f_avisar,
    "conta_criada_ha_menos_de": _f_conta_criada_ha_menos_de,
    "idade_conta": _f_idade_conta,
    "limpar_canal": _f_limpar_canal,

    "abrir_ticket": _f_abrir_ticket,
    "fechar_ticket": _f_fechar_ticket,
    "adicionar_ao_ticket": _f_adicionar_ao_ticket,
    "tickets_abertos": _f_tickets_abertos,
    "nomes_canais_tickets_abertos": _f_nomes_canais_tickets_abertos,

    "quem_reagiu": _f_quem_reagiu,

    "somar_xp": _f_somar_xp,
    "nivel_xp": _f_nivel_xp,
    "dar_moedas": _f_dar_moedas,
    "remover_moedas": _f_remover_moedas,
    "saldo": _f_saldo,

    "criar_sorteio": _f_criar_sorteio,
    "sortear": _f_sortear,
    "numero_aleatorio": _f_numero_aleatorio,

    "esperar": _f_esperar,
    "agora": _f_agora,
    "agora_segundos": _f_agora_segundos,
    "agendar": _f_agendar,

    "registrar_log": _f_registrar_log,
}
