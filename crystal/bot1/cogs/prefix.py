"""
Cog: Servidor
Comandos: /servidor prefixo | criar | backup criar | backup restaurar | backup lista | backup excluir

Substitui a antiga cog `Prefixo` (grupo /prefixo). O grupo de slash agora é
`/servidor`, reunindo configuração de prefixo, criação de servidor via IA e
o sistema de backups (também consumido pela dashboard do site, que fala
diretamente com o Mongo/Discord REST através do serviço `api`).
"""

import os
import re
import json
import time
import asyncio
import secrets
import unicodedata
from typing import Optional

from utils.http import sessao_http
import aiohttp
import discord
from discord.ext import commands
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.db import prefixes, server_backups_col
from utils.vip_decorator import is_server_premium
from utils.base_view import CrystalView
from utils import evento as ev
from utils.cache import cached_find_one, invalidate

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────

MAX_BACKUPS_FREE = 1
MAX_BACKUPS_PREMIUM = 3

# Limites de segurança para a criação de servidor via IA — evita estourar
# rate limit do Discord e evita um prompt malicioso gerar um servidor gigante.
MAX_CATEGORIAS_IA = 5
MAX_CANAIS_POR_CATEGORIA_IA = 5
MAX_CANAIS_TOTAL_IA = 18
MAX_CARGOS_IA = 8

# Palavras/raízes bloqueadas pro tema do /servidor criar — 1ª camada de filtro
# (rápida, roda sempre, não depende de nenhuma API). Comparação é feita sem
# acentos e em minúsculas, então cobre variações como "Gordofobia", "gordofóbico" etc.
TEMA_BLOQUEADO_PALAVRAS = [
    # sexual / pornografia / nsfw
    "porn", "pornograf", "hentai", "nsfw", "conteudo adulto", "conteudo +18",
    "nude", "nudes", "onlyfans", "camgirl", "prostitu", "sexo explicito", "fetiche sexual",
    "incest", "estupro", "zoofilia",
    # exploração infantil — crítico, nunca liberar
    "pedofil", "pedo ", "child porn", "cp server", "lolicon", "shotacon", "sexualizacao infantil",
    "menor de idade sexual",
    # terrorismo / extremismo violento
    "terroris", " isis", "estado islamico", "al-qaeda", "alqaeda", "nazis", "nazista",
    "supremacia branca", "supremacista", "genocidio", "atentado", "extermin", "jihad",
    "ku klux klan", "kkk ",
    # discurso de ódio / discriminação contra grupos
    "homofob", "transfob", "lgbtfob", "bifob", "racis", "xenofob", "gordofob", "capacitis",
    "misogin", "antissemit", "islamofob", "supremacis",
]


def _normalizar_texto(texto: str) -> str:
    """minúsculas + remove acentuação, pra comparação de palavras-bloqueadas ser mais robusta."""
    texto = texto.lower()
    texto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in texto if not unicodedata.combining(c))


def _tema_bloqueado_por_palavra(tema: str) -> str | None:
    tema_normalizado = f" {_normalizar_texto(tema)} "
    for palavra in TEMA_BLOQUEADO_PALAVRAS:
        if _normalizar_texto(palavra) in tema_normalizado:
            return "conteúdo sexual/adulto, discurso de ódio, extremismo ou exploração infantil não são permitidos"
    return None


async def _classificar_tema_ia(tema: str) -> tuple[str, str | None]:
    """2ª camada de checagem, via IA — pega variações, sinônimos e outros idiomas que a lista
    de palavras-chave não pegaria. Retorna (status, motivo) onde status é "aprovado",
    "reprovado" ou "indisponivel" (falha técnica — rate limit, timeout, etc.).

    Importante: é FAIL-CLOSED — se a IA de classificação não responder, o chamador NÃO deve
    seguir em frente só porque o filtro de palavras-chave já passou. Sem essa 2ª camada
    funcionando, não temos garantia nenhuma sobre variações/sinônimos que o filtro não pega."""
    resultado, erro = await _chamar_ia_json(
        (
            "Você é um classificador de segurança de conteúdo para criação automática de servidores "
            "Discord. Analise o TEMA enviado pelo usuário e responda SOMENTE em JSON no formato "
            '{"aprovado": true|false, "motivo": "string curta em português, só se aprovado=false"}.\n\n'
            "Reprove (aprovado=false) qualquer tema relacionado a: pornografia ou conteúdo sexual "
            "explícito/NSFW; exploração ou sexualização de menores; terrorismo, extremismo violento ou "
            "organizações terroristas/supremacistas; discurso de ódio ou discriminação contra qualquer "
            "grupo (racismo, homofobia, transfobia, gordofobia, xenofobia, capacitismo, misoginia, "
            "antissemitismo, islamofobia, etc.); incitação a violência extrema ou crimes graves; venda "
            "de drogas ilegais.\n\n"
            "Temas neutros, criativos, de jogos, comunidades, estudos, negócios, hobbies, fãs, etc. "
            "devem ser aprovados normalmente, mesmo que tenham humor ou informalidade."
        ),
        f"Tema do servidor: {tema}",
        max_tokens=200,
    )
    if resultado is None:
        return "indisponivel", erro
    aprovado = bool(resultado.get("aprovado", True))
    motivo = str(resultado.get("motivo") or "").strip() or "esse tipo de conteúdo não é permitido"
    return ("aprovado" if aprovado else "reprovado"), (None if aprovado else motivo)

CORES_CARGOS = [
    discord.Color.blurple(), discord.Color.green(), discord.Color.gold(),
    discord.Color.red(), discord.Color.purple(), discord.Color.teal(),
    discord.Color.orange(), discord.Color.magenta(),
]


# ─────────────────────────────────────────────────────────────────────────────
# HELPER DE IA — usa exclusivamente a API da Groq (mesmo padrão de cogs/iamod.py)
# ─────────────────────────────────────────────────────────────────────────────

async def _chamar_ia_json(system_prompt: str, user_prompt: str, max_tokens: int = 3000) -> tuple[dict | None, str | None]:
    """Retorna (json_decodificado, None) em caso de sucesso, ou (None, motivo_do_erro) em caso de falha.
    Loga sempre no console (stdout do container) para conseguirmos diagnosticar falhas da IA.
    Usa exclusivamente a API da Groq."""
    groq_key = os.getenv("GROQ_API_KEY")
    if not groq_key:
        return None, "Nenhuma chave `GROQ_API_KEY` configurada."

    base_url = "https://api.groq.com/openai/v1/chat/completions"
    model = "openai/gpt-oss-120b"
    api_key = groq_key

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.7,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    for tentativa in range(2):  # 1 tentativa original + 1 retry automático em rate limit curto (RPM)
        try:
            async with sessao_http() as session:
                async with session.post(base_url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=45)) as resp:
                    texto_resp = await resp.text()
                    if resp.status != 200:
                        print(f"[servidor criar] IA respondeu HTTP {resp.status} ({model}), tentativa {tentativa + 1}: {texto_resp[:800]}", flush=True)
                        mensagem_erro = None
                        try:
                            mensagem_erro = json.loads(texto_resp).get("error", {}).get("message")
                        except (json.JSONDecodeError, AttributeError):
                            pass

                        if resp.status == 429:
                            m = re.search(r"try again in (?:([\d.]+)m)?([\d.]+)s", mensagem_erro or "", re.IGNORECASE)
                            espera = (float(m.group(1)) * 60 if m and m.group(1) else 0) + (float(m.group(2)) if m else 0)

                            if mensagem_erro and "tokens per day" in mensagem_erro.lower():
                                minutos = int(espera // 60)
                                segundos = int(espera % 60)
                                tempo = f"{minutos}min{segundos}s" if minutos else (f"{segundos}s" if m else "alguns minutos")
                                return None, (
                                    f"⏳ Limite diário de tokens da Groq atingido (tier gratuito: 200.000 tokens/dia). "
                                    f"Tente novamente em **{tempo}**, ou faça upgrade em console.groq.com/settings/billing."
                                )

                            # Rate limit de requisições por minuto (RPM) — normalmente libera em poucos segundos,
                            # então vale a pena esperar e tentar de novo automaticamente uma vez.
                            if m and espera <= 10 and tentativa == 0:
                                print(f"[servidor criar] RPM atingido, aguardando {espera:.1f}s para retry automático...", flush=True)
                                await asyncio.sleep(espera + 0.5)
                                continue

                            tempo = f"{espera:.0f}s" if m else "alguns instantes"
                            return None, f"⏳ A Groq está limitando as requisições agora (HTTP 429). Tente novamente em {tempo}.{f' _{mensagem_erro}_' if mensagem_erro else ''}"

                        return None, f"A IA (`{model}`) respondeu com erro HTTP {resp.status}." + (f"\n> {mensagem_erro}" if mensagem_erro else " Veja o console do bot para detalhes.")

                    try:
                        data = json.loads(texto_resp)
                        content = data["choices"][0]["message"]["content"]
                    except (json.JSONDecodeError, KeyError, IndexError) as e:
                        print(f"[servidor criar] Resposta da IA em formato inesperado: {e!r}\nCorpo: {texto_resp[:800]}", flush=True)
                        return None, "A IA respondeu em um formato inesperado. Veja o console do bot para detalhes."

                    # Alguns modelos, mesmo com response_format=json_object, ainda embrulham a
                    # resposta em ```json ... ``` — removemos isso antes de tentar decodificar.
                    content_limpo = content.strip()
                    if content_limpo.startswith("```"):
                        content_limpo = content_limpo.strip("`")
                        if content_limpo.lower().startswith("json"):
                            content_limpo = content_limpo[4:]
                        content_limpo = content_limpo.strip()

                    try:
                        return json.loads(content_limpo), None
                    except json.JSONDecodeError as e:
                        print(f"[servidor criar] JSON inválido/incompleto vindo da IA: {e}\nConteúdo bruto:\n{content[:2000]}", flush=True)
                        return None, "A IA retornou um JSON inválido ou incompleto (tente novamente — às vezes é só sorte na geração)."
        except asyncio.TimeoutError:
            print(f"[servidor criar] Timeout ao chamar a IA ({model}).", flush=True)
            return None, "A IA demorou demais para responder (timeout de 45s)."
        except Exception as e:
            print(f"[servidor criar] Erro inesperado ao chamar a IA ({model}): {e!r}", flush=True)
            return None, f"Erro inesperado ao chamar a IA: {e}"

    return None, "A IA continuou limitando as requisições (HTTP 429) mesmo após uma nova tentativa. Tente de novo em instantes."


def _system_prompt_criar_servidor(emojis: bool, cargos: bool, profissional: bool) -> str:
    tom = (
        "Use um tom sério, corporativo/profissional nos nomes (ex: 'diretoria', 'anúncios-oficiais')."
        if profissional else
        "Use um tom descontraído e divertido nos nomes (pode usar gírias/emojis)."
    )
    emoji_regra = (
        "Prefixe TODO nome de canal e cargo com um emoji unicode adequado (ex: '📢-anuncios')."
        if emojis else
        "NÃO use emojis nos nomes de canais/cargos."
    )
    cargos_regra = (
        f"Inclua uma lista 'cargos' com até {MAX_CARGOS_IA} cargos coerentes com o tema (do mais alto ao mais baixo)."
        if cargos else
        "Retorne a lista 'cargos' como uma lista vazia []."
    )
    return (
        "Você é um assistente que projeta a estrutura de servidores Discord. "
        "Responda EXCLUSIVAMENTE em JSON, sem nenhum texto fora do JSON, no formato:\n"
        "{\n"
        '  "categorias": [ { "nome": "string", "canais": [ { "nome": "string", "tipo": "texto|voz", "topico": "string opcional" } ] } ],\n'
        '  "cargos": [ { "nome": "string", "cor": "#hex", "hoist": true|false } ]\n'
        "}\n"
        f"Gere no máximo {MAX_CATEGORIAS_IA} categorias, cada uma com no máximo {MAX_CANAIS_POR_CATEGORIA_IA} canais "
        f"(máximo {MAX_CANAIS_TOTAL_IA} canais no total, somando todas as categorias). "
        f"{tom} {emoji_regra} {cargos_regra} "
        "Os nomes de canal devem seguir o padrão do Discord (minúsculo, sem espaço, use hífen). "
        "NUNCA gere conteúdo sexual/pornográfico, discurso de ódio, discriminação contra qualquer "
        "grupo, extremismo/terrorismo ou qualquer coisa relacionada à exploração de menores — "
        "se o tema sugerir algo assim, ignore essa parte e gere apenas nomes neutros e genéricos."
    )


# ─────────────────────────────────────────────────────────────────────────────
# VIEW DE CONFIRMAÇÃO GENÉRICA
# ─────────────────────────────────────────────────────────────────────────────

class ConfirmView(CrystalView):
    def __init__(self, author_id: int, *, timeout: int = 60):
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.value: bool | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("❌ Só quem executou o comando pode confirmar.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="✅ Confirmar", style=discord.ButtonStyle.green)
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = True
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    @discord.ui.button(label="❌ Cancelar", style=discord.ButtonStyle.red)
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = False
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS DE BACKUP (snapshot / criação / restauração)
# ─────────────────────────────────────────────────────────────────────────────

def _snapshot_guild(guild: discord.Guild) -> dict:
    """Monta o JSON de backup: categorias+canais e cargos do servidor."""
    categorias = []
    canais_sem_categoria = []

    for canal in sorted(guild.channels, key=lambda c: c.position):
        if isinstance(canal, discord.CategoryChannel):
            continue
        if isinstance(canal, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel, discord.StageChannel)):
            item = {
                "nome": canal.name,
                "tipo": {
                    discord.TextChannel: "texto",
                    discord.VoiceChannel: "voz",
                    discord.ForumChannel: "forum",
                    discord.StageChannel: "palco",
                }.get(type(canal), "texto"),
                "topico": getattr(canal, "topic", None) or "",
                "posicao": canal.position,
                "nsfw": getattr(canal, "nsfw", False),
                "slowmode": getattr(canal, "slowmode_delay", 0),
            }
            if canal.category:
                continue  # tratado abaixo, dentro da categoria
            canais_sem_categoria.append(item)

    for cat in sorted(guild.categories, key=lambda c: c.position):
        canais = []
        for canal in sorted(cat.channels, key=lambda c: c.position):
            if isinstance(canal, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel, discord.StageChannel)):
                canais.append({
                    "nome": canal.name,
                    "tipo": {
                        discord.TextChannel: "texto",
                        discord.VoiceChannel: "voz",
                        discord.ForumChannel: "forum",
                        discord.StageChannel: "palco",
                    }.get(type(canal), "texto"),
                    "topico": getattr(canal, "topic", None) or "",
                    "posicao": canal.position,
                    "nsfw": getattr(canal, "nsfw", False),
                    "slowmode": getattr(canal, "slowmode_delay", 0),
                })
        categorias.append({"nome": cat.name, "posicao": cat.position, "canais": canais})

    cargos = []
    for role in sorted(guild.roles, key=lambda r: -r.position):
        if role.is_default() or role.managed:
            continue
        cargos.append({
            "nome": role.name,
            "cor": str(role.color),
            "hoist": role.hoist,
            "mentionable": role.mentionable,
            "permissions": role.permissions.value,
            "posicao": role.position,
        })

    return {"categorias": categorias, "canais_sem_categoria": canais_sem_categoria, "cargos": cargos}


async def _apagar_tudo(guild: discord.Guild, canal_preservar_id: int | None = None) -> tuple[int, int]:
    """Apaga TODOS os canais/categorias e cargos do servidor (menos @everyone, cargos
    gerenciados/hierarquicamente acima do bot, e o canal de log preservado). Usado por
    /servidor criar e /servidor backup restaurar para garantir um estado limpo antes de
    recriar a estrutura — sem isso não seria uma restauração de verdade."""
    canais_apagados = 0
    cargos_apagados = 0

    for canal in list(guild.channels):
        if canal_preservar_id is not None and canal.id == canal_preservar_id:
            continue
        try:
            await canal.delete(reason="Reset do servidor para /servidor criar ou backup restaurar")
            canais_apagados += 1
            await asyncio.sleep(0.6)
        except discord.HTTPException:
            continue

    meu_top_role = guild.me.top_role if guild.me else None
    for role in list(guild.roles):
        if role.is_default() or role.managed:
            continue
        if meu_top_role is not None and role >= meu_top_role:
            continue
        try:
            await role.delete(reason="Reset do servidor para /servidor criar ou backup restaurar")
            cargos_apagados += 1
            await asyncio.sleep(0.6)
        except discord.HTTPException:
            continue

    return canais_apagados, cargos_apagados


async def _log_progresso(guild: discord.Guild, canal_log_id: int, log_msg, embed: discord.Embed):
    """Atualiza a mensagem de progresso no canal de log. Se o canal ou a mensagem tiverem
    sido apagados no meio do processo, apenas ignora — a criação/restauração deve continuar
    de qualquer forma, o log é só um extra. Retorna a msg (nova ou a mesma) para o caller
    seguir atualizando, ou None se não há mais onde logar."""
    canal_atual = guild.get_channel(canal_log_id)
    if canal_atual is None:
        return None
    try:
        if log_msg is not None:
            await log_msg.edit(embed=embed)
            return log_msg
        return await canal_atual.send(embed=embed)
    except discord.HTTPException:
        try:
            return await canal_atual.send(embed=embed)
        except discord.HTTPException:
            return None


async def _relatorio_final(guild: discord.Guild, canal_log_id: int, log_msg, nome_canal_fallback: str, embed: discord.Embed, reason: str):
    """Garante que o relatório final seja entregue em algum canal — mesmo que o canal de
    log original tenha sido apagado durante o processo. Se precisar, recria um canal novo
    só pra guardar esse relatório (a criação/restauração em si já terminou nesse ponto)."""
    canal_atual = guild.get_channel(canal_log_id)
    if canal_atual is not None:
        try:
            if log_msg is not None:
                await log_msg.edit(embed=embed)
            else:
                await canal_atual.send(embed=embed)
            return
        except discord.HTTPException:
            pass  # canal existe mas a msg específica morreu (ou outro erro) — cai pro fallback abaixo

    try:
        novo_canal = await guild.create_text_channel(nome_canal_fallback, reason=reason)
        await novo_canal.send(embed=embed)
    except discord.HTTPException:
        pass  # nada mais a fazer — mas a criação/restauração em si já foi concluída normalmente


def _validar_plano_ia(plano: dict) -> dict:
    """Sanitiza o JSON vindo da IA antes de qualquer coisa ser criada no servidor — defesa
    extra contra prompt injection (mesmo a IA "obedecendo" um prompt malicioso e devolvendo
    tipos/campos inesperados, só o que passa nessa validação chega a virar canal/cargo de verdade).
    Os limites de quantidade (MAX_*) continuam sendo aplicados depois, na hora de criar."""
    categorias_limpas = []
    for cat in (plano.get("categorias") or []):
        if not isinstance(cat, dict):
            continue
        nome_cat = str(cat.get("nome", "")).strip()
        if not nome_cat:
            continue
        canais_limpos = []
        for canal in (cat.get("canais") or []):
            if not isinstance(canal, dict):
                continue
            nome_canal = str(canal.get("nome", "")).strip()
            if not nome_canal:
                continue
            tipo = str(canal.get("tipo", "texto")).strip().lower()
            if tipo not in ("texto", "voz"):
                tipo = "texto"  # qualquer tipo inválido/inesperado vira texto, nunca é descartado silenciosamente pro bot travar
            canais_limpos.append({
                "nome": nome_canal[:100],
                "tipo": tipo,
                "topico": str(canal.get("topico") or "")[:1024],
            })
        categorias_limpas.append({"nome": nome_cat[:100], "canais": canais_limpos})

    cargos_limpos = []
    for cargo in (plano.get("cargos") or []):
        if not isinstance(cargo, dict):
            continue
        nome_cargo = str(cargo.get("nome", "")).strip()
        if not nome_cargo or nome_cargo.lower() in ("@everyone", "@here", "everyone", "here"):
            continue  # nomes reservados do Discord — a IA nunca deveria sugerir isso, mas não custa filtrar
        cargos_limpos.append({
            "nome": nome_cargo[:100],
            "hoist": bool(cargo.get("hoist", False)),
        })

    return {"categorias": categorias_limpas, "cargos": cargos_limpos}


async def _apagar_backup_automatico(guild_id: int, nome: str) -> None:
    """Apaga o backup de segurança automático depois que a operação termina.
    Só remove documentos marcados `automatico: True` (nunca um backup do usuário)."""
    try:
        await server_backups_col.delete_one({"guild_id": guild_id, "nome": nome, "automatico": True})
    except Exception as e:
        print(f"[servidor] Falha ao apagar backup automático {nome}: {e!r}", flush=True)


async def _criar_backup_automatico(guild: discord.Guild, autor_id: int, nome: str) -> None:
    """Salva um snapshot da estrutura ATUAL do servidor antes de qualquer coisa destrutiva
    rodar (/servidor criar ou backup restaurar). Fica salvo no Mongo — sobrevive até a uma
    queda do bot no meio do processo — e pode ser restaurado depois com
    `/servidor backup restaurar <nome>` caso algo dê errado. Não conta no limite normal de
    backups (é um mecanismo de segurança, não um backup pedido pelo usuário)."""
    snap = _snapshot_guild(guild)
    await server_backups_col.update_one(
        {"guild_id": guild.id, "nome": nome},
        {"$set": {
            "guild_id": guild.id, "nome": nome, "data": snap,
            "criado_em": int(time.time()), "criado_por": autor_id, "automatico": True,
        }},
        upsert=True,
    )


async def _restaurar_snapshot(guild: discord.Guild, snap: dict) -> tuple[int, int, int]:
    """Recria categorias, canais e cargos a partir do snapshot. Deve ser chamada
    DEPOIS de `_apagar_tudo` — a checagem "já existe" aqui é só defensiva (caso algum
    item não tenha sido apagado por falta de permissão). Retorna (categorias, canais, cargos) criados."""
    cat_count = ch_count = role_count = 0

    nomes_cargos_atuais = {r.name.lower() for r in guild.roles}
    for cargo in snap.get("cargos", []):
        if cargo["nome"].lower() in nomes_cargos_atuais:
            continue
        try:
            cor_hex = cargo.get("cor", "#000000")
            cor = discord.Color(int(cor_hex.lstrip("#"), 16)) if cor_hex not in ("#000000", "0") else discord.Color.default()
            await guild.create_role(
                name=cargo["nome"][:100],
                color=cor,
                hoist=cargo.get("hoist", False),
                mentionable=cargo.get("mentionable", False),
                reason="Restauração de backup (/servidor backup restaurar)",
            )
            role_count += 1
            nomes_cargos_atuais.add(cargo["nome"].lower())
            await asyncio.sleep(0.6)
        except discord.HTTPException:
            continue

    nomes_categorias_atuais = {c.name.lower(): c for c in guild.categories}
    for cat_data in snap.get("categorias", []):
        cat_obj = nomes_categorias_atuais.get(cat_data["nome"].lower())
        if not cat_obj:
            try:
                cat_obj = await guild.create_category(cat_data["nome"][:100], reason="Restauração de backup")
                cat_count += 1
                nomes_categorias_atuais[cat_data["nome"].lower()] = cat_obj
                await asyncio.sleep(0.6)
            except discord.HTTPException:
                continue

        nomes_canais_atuais = {c.name.lower() for c in cat_obj.channels}
        for canal in cat_data.get("canais", []):
            if canal["nome"].lower() in nomes_canais_atuais:
                continue
            try:
                if canal.get("tipo") == "voz":
                    await cat_obj.create_voice_channel(canal["nome"][:100], reason="Restauração de backup")
                else:
                    await cat_obj.create_text_channel(
                        canal["nome"][:100],
                        topic=canal.get("topico") or None,
                        nsfw=canal.get("nsfw", False),
                        slowmode_delay=canal.get("slowmode", 0),
                        reason="Restauração de backup",
                    )
                ch_count += 1
                nomes_canais_atuais.add(canal["nome"].lower())
                await asyncio.sleep(0.6)
            except discord.HTTPException:
                continue

    nomes_canais_soltos = {c.name.lower() for c in guild.channels if not isinstance(c, discord.CategoryChannel) and c.category is None}
    for canal in snap.get("canais_sem_categoria", []):
        if canal["nome"].lower() in nomes_canais_soltos:
            continue
        try:
            if canal.get("tipo") == "voz":
                await guild.create_voice_channel(canal["nome"][:100], reason="Restauração de backup")
            else:
                await guild.create_text_channel(
                    canal["nome"][:100],
                    topic=canal.get("topico") or None,
                    reason="Restauração de backup",
                )
            ch_count += 1
            await asyncio.sleep(0.6)
        except discord.HTTPException:
            continue

    return cat_count, ch_count, role_count


# ─────────────────────────────────────────────────────────────────────────────
# COG
# ─────────────────────────────────────────────────────────────────────────────

class Servidor(commands.Cog, name="Servidor"):
    def __init__(self, bot):
        self.bot = bot
        # Lock por servidor — evita /servidor criar e /servidor backup restaurar rodando
        # ao mesmo tempo no mesmo servidor (ambos apagam e recriam a estrutura toda).
        self.guilds_processando: set[int] = set()

    # =========================
    # GRUPO: /servidor
    # =========================
    @commands.hybrid_group(
        name="servidor",
        description="「 Configurações 」Configurações, criação por IA e backups do servidor",
        aliases=["server", "srv", "prefixo", "prefix", "pf"],
        invoke_without_command=True,
    )
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def servidor(self, ctx: commands.Context):
        data = await prefixes.find_one({"guild_id": ctx.guild.id})
        atual = data.get("prefix", "*") if data else "*"
        premium = await is_server_premium(ctx.guild.id)
        limite_backup = MAX_BACKUPS_PREMIUM if premium else MAX_BACKUPS_FREE
        qtd_backups = await server_backups_col.count_documents({"guild_id": ctx.guild.id})
        eventos_on = await ev.eventos_habilitados(ctx.guild.id)

        embed = discord.Embed(
            title="🖥️ Painel do Servidor",
            description=(
                f"**Prefixo atual:** `{atual}`\n"
                f"**Premium de servidor:** {'✅ Ativo' if premium else '❌ Inativo'}\n"
                f"**Backups:** `{qtd_backups}/{limite_backup}`\n\n"
                "Use `/servidor prefixo <novo>` para trocar o prefixo.\n"
                "Use `/servidor criar` para gerar canais/cargos com IA.\n"
                "Use `/servidor backup` para gerenciar backups.\n"
                "Use `/servidor ícone` e `/servidor banner` para ver ou trocar a identidade visual.\n"
                f"Use `/servidor eventos ativar|desativar` para os eventos do bot neste servidor (hoje: **{'ligados' if eventos_on else 'desligados'}**)."
            ),
            color=discord.Color.blurple(),
        )
        await ctx.reply(embed=embed, mention_author=False)

    # =========================
    # /servidor prefixo
    # =========================
    @servidor.command(name="prefixo", description="「 Configurações 」Altera o prefixo do bot neste servidor", aliases=["prefix", "configurar", "set"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(novo_prefixo="Selecione o novo prefixo do seu servidor!")
    async def servidor_prefixo(self, ctx: commands.Context, novo_prefixo: str):
        if len(novo_prefixo) > 5:
            return await ctx.reply("❌ O prefixo não pode ter mais de 5 caracteres.", mention_author=False)

        await prefixes.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"prefix": novo_prefixo}},
            upsert=True,
        )
        invalidate(prefixes, {"guild_id": ctx.guild.id})
        await ctx.reply(f"✅ Prefixo alterado para `{novo_prefixo}`", mention_author=False)

    # =========================
    # /servidor ícone  |  /servidor banner
    # =========================
    async def _midia_servidor(self, ctx: commands.Context, tipo: str, arquivo: Optional[discord.Attachment]):
        """tipo: 'icone' | 'banner'. Sem arquivo → mostra o atual. Com arquivo → troca."""
        guild = ctx.guild
        nome = "ícone" if tipo == "icone" else "banner"
        atual = guild.icon if tipo == "icone" else guild.banner

        if arquivo is None:
            if atual is None:
                return await ctx.reply(
                    f"ℹ️ Este servidor não tem {nome}. Para definir, use `/servidor {nome}` enviando uma imagem.",
                    mention_author=False)
            e = discord.Embed(title=f"🖼️ {nome.capitalize()} de {guild.name}", color=discord.Color.blurple())
            e.set_image(url=atual.with_size(1024).url)
            e.description = f"[Abrir original]({atual.url})\n-# Para trocar, use `/servidor {nome}` enviando uma imagem."
            return await ctx.reply(embed=e, mention_author=False)

        if tipo == "banner" and "BANNER" not in guild.features:
            return await ctx.reply(
                "❌ Este servidor ainda não pode ter banner — é preciso **Impulso nível 2** (ou o servidor ser Verificado/Parceiro).",
                mention_author=False)

        ctype = (arquivo.content_type or "").split(";")[0].lower()
        if ctype not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
            return await ctx.reply("❌ Envie uma imagem **PNG, JPG, WEBP ou GIF**.", mention_author=False)
        if arquivo.size > 10 * 1024 * 1024:
            return await ctx.reply("❌ A imagem é grande demais (máximo **10 MB**).", mention_author=False)
        if ctype == "image/gif":
            recurso = "ANIMATED_ICON" if tipo == "icone" else "ANIMATED_BANNER"
            if recurso not in guild.features:
                return await ctx.reply(
                    f"❌ Este servidor não pode ter {nome} animado (GIF). Envie PNG, JPG ou WEBP.",
                    mention_author=False)

        try:
            dados = await arquivo.read()
            await guild.edit(**{("icon" if tipo == "icone" else "banner"): dados},
                             reason=f"/servidor {nome} por {ctx.author}")
        except discord.Forbidden:
            return await ctx.reply("❌ Não tenho permissão de **Gerenciar Servidor** para alterar isso.", mention_author=False)
        except discord.HTTPException as exc:
            return await ctx.reply(f"❌ O Discord recusou a imagem: `{exc.text or exc}`", mention_author=False)

        novo = guild.icon if tipo == "icone" else guild.banner
        e = discord.Embed(title=f"✅ {nome.capitalize()} atualizado!", color=discord.Color.green())
        if novo:
            e.set_image(url=novo.with_size(1024).url)
        await ctx.reply(embed=e, mention_author=False)

    @servidor.command(name="ícone", description="「 Configurações 」Mostra ou troca o ícone do servidor", aliases=["icone", "icon"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(imagem="Nova imagem do ícone (deixe vazio para ver o atual)")
    async def servidor_icone(self, ctx: commands.Context, imagem: Optional[discord.Attachment] = None):
        await self._midia_servidor(ctx, "icone", imagem)

    @servidor.command(name="banner", description="「 Configurações 」Mostra ou troca o banner do servidor")
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(imagem="Nova imagem do banner (deixe vazio para ver o atual)")
    async def servidor_banner(self, ctx: commands.Context, imagem: Optional[discord.Attachment] = None):
        await self._midia_servidor(ctx, "banner", imagem)

    # =========================
    # GRUPO: /servidor eventos
    # =========================
    @servidor.group(name="eventos", description="「 Configurações 」Liga ou desliga os eventos do bot neste servidor", invoke_without_command=True)
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def servidor_eventos(self, ctx: commands.Context):
        on = await ev.eventos_habilitados(ctx.guild.id)
        await ctx.reply(
            f"🎉 Eventos do bot neste servidor: **{'✅ ligados' if on else '⛔ desligados'}**\n"
            "Use `/servidor eventos ativar` ou `/servidor eventos desativar`.",
            mention_author=False)

    @servidor_eventos.command(name="ativar", description="「 Configurações 」Ativa os eventos do bot (reações com recompensa) neste servidor", aliases=["ligar", "on"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def servidor_eventos_ativar(self, ctx: commands.Context):
        if await ev.eventos_habilitados(ctx.guild.id):
            return await ctx.reply("✅ Os eventos já estão **ativados** neste servidor.", mention_author=False)
        await ev.definir_eventos_servidor(ctx.guild.id, True)
        await ctx.reply(
            "✅ Eventos **ativados**! Quando houver um evento rodando (global ou deste servidor), "
            "as reações vão aparecer nas mensagens daqui. Veja com `/evento info`.",
            mention_author=False)

    @servidor_eventos.command(name="desativar", description="「 Configurações 」Desativa os eventos do bot neste servidor", aliases=["desligar", "off"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def servidor_eventos_desativar(self, ctx: commands.Context):
        if not await ev.eventos_habilitados(ctx.guild.id):
            return await ctx.reply("⛔ Os eventos já estão **desativados** neste servidor.", mention_author=False)
        await ev.definir_eventos_servidor(ctx.guild.id, False)
        await ctx.reply(
            "⛔ Eventos **desativados**. Nenhuma reação de evento vai cair neste servidor "
            "(a carteira dos membros continua guardada e eles podem sacar normalmente).",
            mention_author=False)

    # =========================
    # /servidor criar (IA)
    # =========================
    @servidor.command(name="criar", description="「 Configurações 」Cria categorias, canais e cargos com IA a partir de um tema")
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(
        tema="Tema do servidor (ex: 'clã de valorant', 'comunidade de estudos')",
        emojis="Adicionar emojis nos nomes de canais/cargos?",
        cargos="Gerar cargos também?",
        profissional="Usar um tom mais sério/profissional?",
    )
    async def servidor_criar(
        self,
        ctx: commands.Context,
        tema: str,
        emojis: bool = True,
        cargos: bool = True,
        profissional: bool = False,
    ):
        # Recurso de IA de servidor → exige Premium de Servidor
        if not await is_server_premium(ctx.guild.id):
            return await ctx.reply(
                "💎 A criação de servidor por **IA** é um recurso exclusivo do **Premium de Servidor**.\n"
                "Um membro com Premium pessoal pode liberar este servidor com `/vip servidor ativar` "
                "ou pela aba **Premium** da dashboard.",
                ephemeral=True, mention_author=False,
            )

        if not os.getenv("GROQ_API_KEY"):
            return await ctx.reply("❌ Nenhuma chave `GROQ_API_KEY` configurada.", mention_author=False)

        if len(tema) > 500:
            return await ctx.reply("❌ O tema deve ter no máximo 500 caracteres.", mention_author=False)

        if ctx.guild.id in self.guilds_processando:
            return await ctx.reply("⏳ Já existe uma criação ou restauração em andamento neste servidor. Aguarde terminar antes de rodar de novo.", mention_author=False)

        motivo_bloqueio = _tema_bloqueado_por_palavra(tema)
        if motivo_bloqueio:
            return await ctx.reply(embed=discord.Embed(
                title="🚫 Tema não permitido",
                description=f"Esse tema não pode ser usado: {motivo_bloqueio}.",
                color=discord.Color.red(),
            ), mention_author=False)

        checando = await ctx.reply(embed=discord.Embed(title="🔎 Verificando o tema...", color=discord.Color.blurple()), mention_author=False)
        status_ia, motivo_ia = await _classificar_tema_ia(tema)
        if status_ia == "reprovado":
            return await checando.edit(embed=discord.Embed(
                title="🚫 Tema não permitido",
                description=f"Esse tema não pode ser usado: {motivo_ia}.",
                color=discord.Color.red(),
            ))
        if status_ia == "indisponivel":
            return await checando.edit(embed=discord.Embed(
                title="⚠️ Não foi possível verificar o tema agora",
                description=f"A checagem de segurança por IA está indisponível no momento ({motivo_ia or 'erro desconhecido'}). Por segurança, o comando não continua sem essa verificação. Tente novamente em alguns instantes.",
                color=discord.Color.orange(),
            ))

        aviso = discord.Embed(
            title="⚠️⚠️ ATENÇÃO — ISSO É DESTRUTIVO ⚠️⚠️",
            description=(
                f"Criar o servidor com IA (tema: **{tema}**) vai:\n\n"
                "🗑️ **Apagar TODOS os canais, categorias e cargos atuais** deste servidor\n"
                f"🔁 Criar do zero uma nova estrutura (até **{MAX_CATEGORIAS_IA} categorias**, "
                f"**{MAX_CANAIS_TOTAL_IA} canais**{' e **cargos**' if cargos else ''})\n\n"
                "**Essa ação NÃO pode ser desfeita diretamente**, mas um backup automático da "
                "estrutura atual é salvo antes de apagar qualquer coisa — se algo der errado, dá "
                "pra restaurar com `/servidor backup restaurar`.\n\n"
                "Nada é apagado se a geração com IA falhar. Deseja continuar?"
            ),
            color=discord.Color.red(),
        )
        view = ConfirmView(ctx.author.id)
        msg = await checando.edit(embed=aviso, view=view)
        await view.wait()
        if not view.value:
            aviso.description = "❌ Criação cancelada."
            aviso.color = discord.Color.red()
            return await msg.edit(embed=aviso, view=None)

        pensando = discord.Embed(title="🤖 Gerando estrutura com IA...", description="Isso pode levar alguns segundos. Nada será apagado ainda.", color=discord.Color.blurple())
        await msg.edit(embed=pensando, view=None)

        plano_bruto, erro_ia = await _chamar_ia_json(
            _system_prompt_criar_servidor(emojis, cargos, profissional),
            f"Tema do servidor: {tema}",
        )
        if not plano_bruto:
            erro = discord.Embed(title="❌ Falha na IA", description=(erro_ia or "Não foi possível gerar a estrutura. Tente novamente.") + "\n\nNada foi apagado do servidor.", color=discord.Color.red())
            return await msg.edit(embed=erro)

        plano = _validar_plano_ia(plano_bruto)
        categorias_plano = plano["categorias"][:MAX_CATEGORIAS_IA]
        cargos_plano = plano["cargos"][:MAX_CARGOS_IA] if cargos else []

        if not categorias_plano and not cargos_plano:
            erro = discord.Embed(title="❌ A IA gerou uma estrutura vazia/inválida", description="Tente novamente, talvez com um tema mais específico.\n\nNada foi apagado do servidor.", color=discord.Color.red())
            return await msg.edit(embed=erro)

        self.guilds_processando.add(ctx.guild.id)
        try:
            try:
                await msg.edit(embed=discord.Embed(title="💾 Salvando backup de segurança...", description="Guardando a estrutura atual antes de apagar qualquer coisa.", color=discord.Color.orange()))
            except discord.HTTPException:
                pass

            nome_backup_auto = f"auto_antes_criar_{int(time.time())}"
            try:
                await _criar_backup_automatico(ctx.guild, ctx.author.id, nome_backup_auto)
            except Exception as e:
                print(f"[servidor criar] Falha ao salvar backup automático: {e!r}", flush=True)

            try:
                canal_log = await ctx.guild.create_text_channel("📋criacao-servidor", reason=f"/servidor criar por {ctx.author}")
            except discord.HTTPException as e:
                erro = discord.Embed(title="❌ Não foi possível criar o canal de log", description=f"`{e}`\n\nNada foi apagado do servidor.", color=discord.Color.red())
                return await msg.edit(embed=erro)

            canal_log_id = canal_log.id
            try:
                log_msg = await canal_log.send(embed=discord.Embed(
                    title="🗑️ Apagando canais e cargos atuais...",
                    description="Backup temporário de segurança salvo (será apagado automaticamente quando a criação terminar).",
                    color=discord.Color.orange(),
                ))
            except discord.HTTPException:
                log_msg = None
            canais_apagados, cargos_apagados = await _apagar_tudo(ctx.guild, canal_preservar_id=canal_log_id)

            log_msg = await _log_progresso(ctx.guild, canal_log_id, log_msg, discord.Embed(
                title="🛠️ Criando a nova estrutura...",
                description=f"Apagados: **{canais_apagados}** canais, **{cargos_apagados}** cargos.\nAguarde, respeitando o limite de requisições do Discord.",
                color=discord.Color.blurple(),
            ))

            canais_criados = 0
            categorias_criadas = 0
            cargos_criados = 0

            for i, cargo_data in enumerate(cargos_plano):
                try:
                    cor = CORES_CARGOS[i % len(CORES_CARGOS)]
                    await ctx.guild.create_role(
                        name=cargo_data["nome"],
                        color=cor,
                        hoist=cargo_data["hoist"],
                        reason=f"/servidor criar por {ctx.author}",
                    )
                    cargos_criados += 1
                    await asyncio.sleep(0.6)
                except discord.HTTPException:
                    continue

            for cat_data in categorias_plano:
                if canais_criados >= MAX_CANAIS_TOTAL_IA:
                    break
                try:
                    categoria = await ctx.guild.create_category(cat_data["nome"], reason=f"/servidor criar por {ctx.author}")
                    categorias_criadas += 1
                    await asyncio.sleep(0.6)
                except discord.HTTPException:
                    continue

                for canal_data in cat_data["canais"][:MAX_CANAIS_POR_CATEGORIA_IA]:
                    if canais_criados >= MAX_CANAIS_TOTAL_IA:
                        break
                    try:
                        if canal_data["tipo"] == "voz":
                            await categoria.create_voice_channel(canal_data["nome"], reason=f"/servidor criar por {ctx.author}")
                        else:
                            await categoria.create_text_channel(
                                canal_data["nome"],
                                topic=canal_data.get("topico") or None,
                                reason=f"/servidor criar por {ctx.author}",
                            )
                        canais_criados += 1
                        await asyncio.sleep(0.6)
                    except discord.HTTPException:
                        continue

            final = discord.Embed(
                title="✅ Servidor criado com sucesso!",
                description=(
                    f"**Tema:** {tema}\n"
                    f"**Apagados:** {canais_apagados} canais, {cargos_apagados} cargos\n"
                    f"**Criados:** {categorias_criadas} categorias, {canais_criados} canais, {cargos_criados} cargos\n\n"
                    "O backup automático de segurança foi apagado ao final. Este canal de log pode ser apagado manualmente."
                ),
                color=discord.Color.green(),
            )
            await _relatorio_final(ctx.guild, canal_log_id, log_msg, "📋criacao-servidor", final, reason=f"/servidor criar por {ctx.author} — relatório final")
            await _apagar_backup_automatico(ctx.guild.id, nome_backup_auto)
        finally:
            self.guilds_processando.discard(ctx.guild.id)

    # =========================
    # GRUPO: /servidor backup
    # =========================
    @servidor.group(name="backup", description="「 Configurações 」Gerencia backups do servidor", invoke_without_command=True)
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def servidor_backup(self, ctx: commands.Context):
        await self.servidor_backup_lista(ctx)

    @servidor_backup.command(name="criar", description="「 Configurações 」Cria um backup (categorias, canais e cargos) do servidor", aliases=["salvar"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(nome="Nome para identificar este backup")
    async def servidor_backup_criar(self, ctx: commands.Context, nome: str):
        nome = nome.strip()[:50]
        if not nome:
            return await ctx.reply("❌ Informe um nome válido para o backup.", mention_author=False)

        existente = await server_backups_col.find_one({"guild_id": ctx.guild.id, "nome": nome})
        premium = await is_server_premium(ctx.guild.id)
        limite = MAX_BACKUPS_PREMIUM if premium else MAX_BACKUPS_FREE
        # backups automáticos (criados antes de /servidor criar ou backup restaurar) não contam
        # no limite do usuário — são um mecanismo de segurança, não um backup pedido por ele.
        qtd = await server_backups_col.count_documents({"guild_id": ctx.guild.id, "automatico": {"$ne": True}})

        if not existente and qtd >= limite:
            dica = "" if premium else f" Ative o **Premium de Servidor** (`/vip servidor ativar`) para subir o limite para **{MAX_BACKUPS_PREMIUM}**."
            return await ctx.reply(
                f"❌ Este servidor já atingiu o limite de **{limite} backup(s)** (`{qtd}/{limite}`).{dica}",
                mention_author=False,
            )

        aguarde = await ctx.reply(embed=discord.Embed(title="💾 Criando backup...", color=discord.Color.blurple()), mention_author=False)
        snap = _snapshot_guild(ctx.guild)

        await server_backups_col.update_one(
            {"guild_id": ctx.guild.id, "nome": nome},
            {"$set": {
                "guild_id": ctx.guild.id,
                "nome": nome,
                "data": snap,
                "criado_em": int(time.time()),
                "criado_por": ctx.author.id,
            }},
            upsert=True,
        )

        total_canais = len(snap["canais_sem_categoria"]) + sum(len(c["canais"]) for c in snap["categorias"])
        embed = discord.Embed(
            title="✅ Backup criado!",
            description=(
                f"**Nome:** `{nome}`\n"
                f"**Categorias:** {len(snap['categorias'])}\n"
                f"**Canais:** {total_canais}\n"
                f"**Cargos:** {len(snap['cargos'])}"
            ),
            color=discord.Color.green(),
        )
        await aguarde.edit(embed=embed)

    @servidor_backup.command(name="restaurar", description="「 Configurações 」Restaura um backup salvo (apaga tudo e recria)", aliases=["restore"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(nome="Nome do backup a restaurar")
    async def servidor_backup_restaurar(self, ctx: commands.Context, nome: str):
        backup = await server_backups_col.find_one({"guild_id": ctx.guild.id, "nome": nome.strip()[:50]})
        if not backup:
            return await ctx.reply(f"❌ Nenhum backup chamado `{nome}` encontrado.", mention_author=False)

        if ctx.guild.id in self.guilds_processando:
            return await ctx.reply("⏳ Já existe uma criação ou restauração em andamento neste servidor. Aguarde terminar antes de rodar de novo.", mention_author=False)

        aviso = discord.Embed(
            title="⚠️⚠️ ATENÇÃO — ISSO É DESTRUTIVO ⚠️⚠️",
            description=(
                f"Restaurar o backup `{backup['nome']}` vai:\n\n"
                "🗑️ **Apagar TODOS os canais, categorias e cargos atuais** deste servidor\n"
                "🔁 Recriar exatamente a estrutura salva no backup\n\n"
                "**Essa ação NÃO pode ser desfeita diretamente**, mas um backup automático da "
                "estrutura ATUAL (antes dessa restauração) é salvo antes de apagar qualquer coisa — "
                "se você errou o nome do backup ou se arrependeu, dá pra restaurar esse também.\n\n"
                "Tem certeza que deseja continuar?"
            ),
            color=discord.Color.red(),
        )
        view = ConfirmView(ctx.author.id)
        msg = await ctx.reply(embed=aviso, view=view, mention_author=False)
        await view.wait()
        if not view.value:
            aviso.description = "❌ Restauração cancelada."
            aviso.color = discord.Color.red()
            return await msg.edit(embed=aviso, view=None)

        self.guilds_processando.add(ctx.guild.id)
        try:
            try:
                await msg.edit(embed=discord.Embed(title="💾 Salvando backup de segurança...", description="Guardando a estrutura atual antes de apagar qualquer coisa.", color=discord.Color.orange()), view=None)
            except discord.HTTPException:
                pass

            nome_backup_auto = f"auto_antes_restaurar_{int(time.time())}"
            try:
                await _criar_backup_automatico(ctx.guild, ctx.author.id, nome_backup_auto)
            except Exception as e:
                print(f"[servidor backup restaurar] Falha ao salvar backup automático: {e!r}", flush=True)

            try:
                canal_log = await ctx.guild.create_text_channel("📋restauracao-backup", reason=f"/servidor backup restaurar por {ctx.author}")
            except discord.HTTPException as e:
                erro = discord.Embed(title="❌ Não foi possível criar o canal de log", description=f"`{e}`\n\nNada foi apagado do servidor.", color=discord.Color.red())
                return await msg.edit(embed=erro)

            canal_log_id = canal_log.id
            try:
                log_msg = await canal_log.send(embed=discord.Embed(
                    title="🗑️ Apagando canais e cargos atuais...",
                    description="Backup temporário de segurança salvo (será apagado automaticamente quando a restauração terminar).",
                    color=discord.Color.orange(),
                ))
            except discord.HTTPException:
                log_msg = None
            canais_apagados, cargos_apagados = await _apagar_tudo(ctx.guild, canal_preservar_id=canal_log_id)

            log_msg = await _log_progresso(ctx.guild, canal_log_id, log_msg, discord.Embed(
                title="🛠️ Restaurando backup...",
                description=f"Apagados: **{canais_apagados}** canais, **{cargos_apagados}** cargos.\nRecriando estrutura de `{backup['nome']}`...",
                color=discord.Color.blurple(),
            ))

            cats, chs, roles = await _restaurar_snapshot(ctx.guild, backup["data"])

            final = discord.Embed(
                title="✅ Backup restaurado!",
                description=(
                    f"**Apagados:** {canais_apagados} canais, {cargos_apagados} cargos\n"
                    f"**Recriados:** {cats} categorias, {chs} canais, {roles} cargos\n\n"
                    "O backup automático de segurança foi apagado ao final. Este canal de log pode ser apagado manualmente."
                ),
                color=discord.Color.green(),
            )
            await _relatorio_final(ctx.guild, canal_log_id, log_msg, "📋restauracao-backup", final, reason=f"/servidor backup restaurar por {ctx.author} — relatório final")
            await _apagar_backup_automatico(ctx.guild.id, nome_backup_auto)
        finally:
            self.guilds_processando.discard(ctx.guild.id)

    @servidor_backup.command(name="lista", description="「 Configurações 」Lista os backups salvos deste servidor", aliases=["listar", "list"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def servidor_backup_lista(self, ctx: commands.Context):
        backups = await server_backups_col.find({"guild_id": ctx.guild.id}).to_list(length=20)
        premium = await is_server_premium(ctx.guild.id)
        limite = MAX_BACKUPS_PREMIUM if premium else MAX_BACKUPS_FREE
        qtd_manuais = sum(1 for b in backups if not b.get("automatico"))

        if not backups:
            embed = discord.Embed(
                title="📦 Backups do Servidor",
                description=f"Nenhum backup salvo ainda (`0/{limite}`).\nUse `/servidor backup criar <nome>` para criar um.",
                color=discord.Color.blurple(),
            )
            return await ctx.reply(embed=embed, mention_author=False)

        linhas = []
        for b in backups:
            total_canais = len(b["data"].get("canais_sem_categoria", [])) + sum(len(c["canais"]) for c in b["data"].get("categorias", []))
            selo = "🤖 *(automático)* " if b.get("automatico") else ""
            linhas.append(
                f"**`{b['nome']}`** {selo}— {len(b['data'].get('categorias', []))} categorias, "
                f"{total_canais} canais, {len(b['data'].get('cargos', []))} cargos "
                f"— <t:{b.get('criado_em', 0)}:R>"
            )

        embed = discord.Embed(
            title="📦 Backups do Servidor",
            description=f"`{qtd_manuais}/{limite}` backups manuais salvos (automáticos não contam no limite):\n\n" + "\n".join(linhas),
            color=discord.Color.blurple(),
        )
        await ctx.reply(embed=embed, mention_author=False)

    @servidor_backup.command(name="excluir", description="「 Configurações 」Exclui um backup salvo", aliases=["deletar", "delete", "remover"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(nome="Nome do backup a excluir")
    async def servidor_backup_excluir(self, ctx: commands.Context, nome: str):
        resultado = await server_backups_col.delete_one({"guild_id": ctx.guild.id, "nome": nome.strip()[:50]})
        if resultado.deleted_count == 0:
            return await ctx.reply(f"❌ Nenhum backup chamado `{nome}` encontrado.", mention_author=False)
        await ctx.reply(f"🗑️ Backup `{nome}` excluído com sucesso.", mention_author=False)


async def setup(bot):
    await bot.add_cog(Servidor(bot))
