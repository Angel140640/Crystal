"""
Sapinho — Tamagotchi
Cog de bichinho virtual (um sapinho!) com fome, sono, alegria, saúde,
higiene, sistema de nível/xp, loja integrada à economia (Rubis), roupas
equipáveis e lembretes por DM. Se ninguém cuidar dele... ele morre. 🐸💀
"""
import os
import time
import random
import asyncio

import discord
from discord.ext import commands, tasks
from discord import app_commands

from utils.db import sapinhos, economy
from utils.ban_decorator import not_banned
from utils.vip_decorator import is_premium
from utils.base_view import CrystalView

COR_PRINCIPAL = discord.Color.from_str("#4ade80")
COR_ALERTA    = discord.Color.orange()
COR_ERRO      = discord.Color.red()
COR_MORTE     = discord.Color.from_str("#4b5563")
COR_LOJA      = discord.Color.from_str("#a78bfa")

THUMB_PATH     = "images/sapos/principal.png"
THUMB_FILENAME = "sapinho.png"

# ─────────────────────────────────────────────────────────────────────────────
# BALANCEAMENTO
# ─────────────────────────────────────────────────────────────────────────────
FOME_DECAY_HORA    = 4.0
SONO_DECAY_HORA    = 3.0
ALEGRIA_DECAY_HORA = 2.5
HIGIENE_DECAY_HORA = 3.0
SONO_REGEN_HORA    = 12.0   # recupera dormindo

COOLDOWN_BRINCAR = 15 * 60   # 15 min
COOLDOWN_LIMPAR  = 30 * 60   # 30 min

RECOMPENSA_NIVEL_MULTIPLO = 10
RECOMPENSA_NIVEL_RUBIS = 25_000

# ─────────────────────────────────────────────────────────────────────────────
# COMIDINHAS — 12 itens, energia (restauração de Fome) entre 10 e 25
# ─────────────────────────────────────────────────────────────────────────────
COMIDAS = {
    "mosquito":        {"nome": "Mosquito Crocante",          "emoji": "🦟", "preco": 50,   "energia": 10, "raridade": "Comum"},
    "minhoca":         {"nome": "Minhoca Fresquinha",         "emoji": "🪱", "preco": 70,   "energia": 12, "raridade": "Comum"},
    "alface":          {"nome": "Folha de Alface",            "emoji": "🥬", "preco": 60,   "energia": 10, "raridade": "Comum",   "higiene_bonus": 3},
    "grilo":           {"nome": "Grilo Assado",                "emoji": "🦗", "preco": 90,   "energia": 14, "raridade": "Comum"},
    "mosca_dourada":   {"nome": "Mosca Dourada",               "emoji": "🪰", "preco": 110,  "energia": 15, "raridade": "Comum"},
    "pacoca_lodo":     {"nome": "Pacoquinha de Lodo",          "emoji": "🍡", "preco": 130,  "energia": 16, "raridade": "Comum",   "alegria_bonus": 3},
    "sushi_lirio":     {"nome": "Sushi de Lírio",              "emoji": "🍣", "preco": 180,  "energia": 18, "raridade": "Especial", "alegria_bonus": 5},
    "nectar_lotus":    {"nome": "Néctar de Flor-de-Lótus",     "emoji": "🌸", "preco": 220,  "energia": 20, "raridade": "Especial", "alegria_bonus": 8, "higiene_bonus": 5},
    "torta_libelula":  {"nome": "Torta de Libélula",           "emoji": "🥧", "preco": 260,  "energia": 20, "raridade": "Especial", "alegria_bonus": 10, "higiene_bonus": 6},
    "pocao_cura":      {"nome": "Poção de Cura Aquática",      "emoji": "🧪", "preco": 320,  "energia": 12, "raridade": "Especial", "cura": True, "saude_bonus": 20},
    "cristal_comestivel": {"nome": "Cristal de Rubis Comestível", "emoji": "💎", "preco": 550, "energia": 25, "raridade": "Lendária", "alegria_bonus": 10, "saude_bonus": 10, "higiene_bonus": 10, "xp_bonus": 15},
    "banquete_real":   {"nome": "Banquete Real do Pântano",    "emoji": "👑", "preco": 1000, "energia": 25, "raridade": "Lendária", "restaura_tudo": True, "xp_bonus": 25},
}

# ─────────────────────────────────────────────────────────────────────────────
# ROUPINHAS — caminhos relativos à raiz do bot (a pasta /home/container do
# painel É a raiz do projeto, então NÃO entra no caminho aqui).
#
# "principal" não entra aqui: é o visual padrão do sapinho, já vem
# desbloqueado e não é comprável.
# ─────────────────────────────────────────────────────────────────────────────
ROUPAS = {
    "descolado": {
        "nome": "Sapo Descolado",
        "emoji": "😎",
        "preco": 50_000,
        "path": "images/sapos/descolado.png",
        "descricao": "Um sapo descolado com um óculos maneiro.",
    },
    "sapo_aranha": {
        "nome": "Sapo-Aranha",
        "emoji": "🕷️",
        "preco": 70_000,
        "path": "images/sapos/sapo_aranha.png",
        "descricao": "Sapo aranha, sapo aranha, é um sapo, e é aranha.",
    },
    "terno": {
        "nome": "Sapo de Terno",
        "emoji": "🤵",
        "preco": 85_000,
        "path": "images/sapos/terno.png",
        "descricao": "Um sapo elegante com um terno elegante.",
    },
    "vip": {
        "nome": "Sapo VIP",
        "emoji": "👑",
        "preco": 100_000,
        "path": "images/sapos/vip.png",
        "descricao": "Um sapo elegante com um terno rico. Somente VIPs podem ter acesso!",
        "vip_only": True,
    },
}



def _clamp(valor: float, minimo: float = 0.0, maximo: float = 100.0) -> float:
    return max(minimo, min(maximo, valor))


def _xp_para_nivel(nivel: int) -> int:
    return 50 + (nivel - 1) * 25


def _barra(valor: float) -> str:
    valor = _clamp(valor)
    preenchido = round(valor / 10)
    cor = "🟩" if valor >= 60 else ("🟨" if valor >= 30 else "🟥")
    return cor * preenchido + "⬛" * (10 - preenchido)


def _novo_sapinho(user_id: int) -> dict:
    agora = time.time()
    return {
        "user_id": user_id,
        "vivo": True,
        "criado_em": agora,
        "last_update": agora,
        "nivel": 1,
        "xp": 0,
        "alegria": 100.0,
        "fome": 100.0,
        "sono": 100.0,
        "saude": 100.0,
        "higiene": 100.0,
        "doente": False,
        "dormindo": False,
        "dormindo_desde": None,
        "last_brincar": 0,
        "last_limpar": 0,
        "roupa_equipada": None,
        "inventario_roupas": [],
        "inventario_comidas": {},
        "lembrete_ativo": False,
        "last_lembrete": agora,
        "morreu_em": None,
        "causa_morte": None,
    }


def _adicionar_xp(doc: dict, quantidade: int) -> list[int]:
    """Adiciona XP e retorna a lista de níveis alcançados (pode subir mais de um de uma vez)."""
    niveis_ganhos = []
    doc["xp"] = doc.get("xp", 0) + max(0, quantidade)
    while doc["xp"] >= _xp_para_nivel(doc.get("nivel", 1)):
        doc["xp"] -= _xp_para_nivel(doc["nivel"])
        doc["nivel"] = doc.get("nivel", 1) + 1
        niveis_ganhos.append(doc["nivel"])
    return niveis_ganhos


def aplicar_decaimento(doc: dict) -> tuple[dict, list[str]]:
    """
    Aplica o tempo real que passou desde a última atualização nos status
    do sapinho (fome, sono, alegria, higiene, saúde) — inclusive podendo
    matá-lo, se ele ficar tempo demais sem cuidados. Retorna o doc
    atualizado e uma lista de eventos (mensagens) que aconteceram nesse
    intervalo, pra mostrar pro usuário.
    """
    eventos = []
    agora = time.time()
    ultimo = doc.get("last_update", agora)
    horas = max(0.0, (agora - ultimo) / 3600)

    if not doc.get("vivo", True) or horas <= 0:
        doc["last_update"] = agora
        return doc, eventos

    dormindo = doc.get("dormindo", False)
    fator = 0.5 if dormindo else 1.0

    doc["fome"] = _clamp(doc.get("fome", 100) - FOME_DECAY_HORA * horas * fator)
    doc["higiene"] = _clamp(doc.get("higiene", 100) - HIGIENE_DECAY_HORA * horas * fator)

    if dormindo:
        doc["sono"] = _clamp(doc.get("sono", 100) + SONO_REGEN_HORA * horas)
        doc["alegria"] = _clamp(doc.get("alegria", 100) - ALEGRIA_DECAY_HORA * horas * 0.3)
        if doc["sono"] >= 100:
            doc["dormindo"] = False
            doc["dormindo_desde"] = None
            eventos.append("☀️ Seu sapinho acordou sozinho, todo descansado!")
    else:
        doc["sono"] = _clamp(doc.get("sono", 100) - SONO_DECAY_HORA * horas)
        doc["alegria"] = _clamp(doc.get("alegria", 100) - ALEGRIA_DECAY_HORA * horas)

    # chance de ficar doente por negligência
    if not doc.get("doente") and (doc["fome"] <= 20 or doc["higiene"] <= 20 or doc["sono"] <= 10):
        chance = min(0.85, 0.06 * horas)
        if random.random() < chance:
            doc["doente"] = True
            eventos.append("🤒 Seu sapinho ficou **doente**! Use `/sapinho acao remedio` para curá-lo.")

    # saúde reage ao estado geral
    if doc.get("doente"):
        doc["saude"] = _clamp(doc.get("saude", 100) - 3.0 * horas)
    elif doc["fome"] <= 15 or doc["sono"] <= 15 or doc["higiene"] <= 15:
        doc["saude"] = _clamp(doc.get("saude", 100) - 1.5 * horas)
    elif doc["fome"] >= 60 and doc["sono"] >= 60 and doc["higiene"] >= 60 and doc["alegria"] >= 60:
        doc["saude"] = _clamp(doc.get("saude", 100) + 1.0 * horas)

    if doc["saude"] <= 0 and doc.get("vivo", True):
        doc["vivo"] = False
        doc["dormindo"] = False
        doc["morreu_em"] = agora
        causas = []
        if doc["fome"] <= 5:
            causas.append("fome extrema")
        if doc["higiene"] <= 5:
            causas.append("falta de higiene")
        if doc.get("doente"):
            causas.append("uma doença não tratada")
        if not causas:
            causas.append("negligência")
        doc["causa_morte"] = " e ".join(causas)
        eventos.append(
            f"💀 Seu sapinho **morreu** por causa de: **{doc['causa_morte']}**... "
            f"Descanse em paz. Use `/sapinho criar` para começar de novo."
        )

    doc["last_update"] = agora
    return doc, eventos


class Sapinho(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.checar_sapinhos.start()

    def cog_unload(self):
        self.checar_sapinhos.cancel()

    # ─────────────────────────────────────────────────────────────────
    # LOOP DE FUNDO — decaimento + lembretes a cada 12h + aviso de morte
    # ─────────────────────────────────────────────────────────────────
    @tasks.loop(minutes=20)
    async def checar_sapinhos(self):
        agora = time.time()
        try:
            cursor = sapinhos.find({"vivo": True})
            async for doc in cursor:
                estava_vivo = doc.get("vivo", True)
                doc, eventos = aplicar_decaimento(doc)
                update = dict(doc)
                update.pop("_id", None)
                await sapinhos.update_one({"user_id": doc["user_id"]}, {"$set": update})

                # morreu agora, nesse tick — avisa o dono por DM
                if estava_vivo and not doc.get("vivo", True):
                    try:
                        user = self.bot.get_user(doc["user_id"]) or await self.bot.fetch_user(doc["user_id"])
                        if user:
                            embed = discord.Embed(
                                title="💀 Seu sapinho morreu...",
                                description=(
                                    f"Enquanto você estava fora, seu sapinho não resistiu.\n"
                                    f"**Causa:** {doc.get('causa_morte', 'negligência')}\n\n"
                                    f"Use `/sapinho criar` quando quiser adotar um novo."
                                ),
                                color=COR_MORTE,
                            )
                            await user.send(embed=embed)
                            await asyncio.sleep(0.5)
                    except Exception:
                        pass
                    continue

                # lembrete a cada 12h
                if doc.get("lembrete_ativo") and doc.get("vivo", True):
                    if agora - doc.get("last_lembrete", 0) >= LEMBRETE_INTERVALO:
                        try:
                            user = self.bot.get_user(doc["user_id"]) or await self.bot.fetch_user(doc["user_id"])
                            if user:
                                embed = discord.Embed(
                                    title="🐸 Seu sapinho está sentindo sua falta!",
                                    description=(
                                        f"😄 Alegria: `{doc['alegria']:.0f}/100`\n"
                                        f"🍗 Fome: `{doc['fome']:.0f}/100`\n"
                                        f"😴 Sono: `{doc['sono']:.0f}/100`\n"
                                        f"❤️ Saúde: `{doc['saude']:.0f}/100`\n\n"
                                        f"Use `/sapinho ver` para conferir e `/sapinho acao` para cuidar dele!"
                                    ),
                                    color=COR_PRINCIPAL,
                                )
                                embed.set_footer(text="Você pode desativar isso com /sapinho lembrete")
                                await user.send(embed=embed)
                                await sapinhos.update_one({"user_id": doc["user_id"]}, {"$set": {"last_lembrete": agora}})
                                await asyncio.sleep(0.5)
                        except Exception:
                            pass
        except Exception as e:
            print(f"⚠️ Erro no loop de sapinhos: {e}")

    @checar_sapinhos.before_loop
    async def _antes_de_checar(self):
        await self.bot.wait_until_ready()

    # ─────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────
    async def _carregar(self, user_id: int):
        """Busca o sapinho do usuário já com o decaimento de tempo aplicado e salvo."""
        doc = await sapinhos.find_one({"user_id": user_id})
        if not doc:
            return None, []
        doc, eventos = aplicar_decaimento(doc)
        update = dict(doc)
        update.pop("_id", None)
        await sapinhos.update_one({"user_id": user_id}, {"$set": update})
        return doc, eventos

    async def _salvar(self, doc: dict):
        update = dict(doc)
        update.pop("_id", None)
        await sapinhos.update_one({"user_id": doc["user_id"]}, {"$set": update}, upsert=True)

    async def _get_wallet(self, user_id: int) -> int:
        user = await economy.find_one({"user_id": user_id})
        return user.get("wallet", 0) if user else 0

    async def _debitar(self, user_id: int, valor: int) -> bool:
        saldo = await self._get_wallet(user_id)
        if saldo < valor:
            return False
        await economy.update_one({"user_id": user_id}, {"$inc": {"wallet": -valor}}, upsert=True)
        return True

    async def _recompensar_niveis(self, user_id: int, niveis: list) -> list:
        """A cada 10 níveis alcançados, credita 25k de Rubis. Retorna as mensagens do que rolou."""
        marcos = [n for n in niveis if n % RECOMPENSA_NIVEL_MULTIPLO == 0]
        if not marcos:
            return []
        total = len(marcos) * RECOMPENSA_NIVEL_RUBIS
        await economy.update_one({"user_id": user_id}, {"$inc": {"wallet": total}}, upsert=True)
        return [
            f"🏆 Seu sapinho atingiu o **nível {n}** e ganhou **{RECOMPENSA_NIVEL_RUBIS:,}** 💎 de recompensa!"
            for n in marcos
        ]

    def _thumb_file(self, doc: dict = None):
        """Escolhe a imagem certa: a roupa equipada (se houver) ou o sapo padrão."""
        path = THUMB_PATH
        if doc:
            equipada = doc.get("roupa_equipada")
            if equipada and equipada in ROUPAS:
                path = ROUPAS[equipada].get("path", THUMB_PATH)
        if os.path.isfile(path):
            return discord.File(path, filename=THUMB_FILENAME)
        return None

    def _sem_sapinho_embed(self) -> discord.Embed:
        return discord.Embed(
            title="🐸 Você ainda não tem um sapinho!",
            description="Use `/sapinho criar` para adotar o seu.",
            color=COR_ERRO,
        )

    def _morto_embed(self, doc: dict) -> discord.Embed:
        embed = discord.Embed(
            title="⚰️ Seu sapinho não está mais entre nós...",
            description=(
                f"Ele faleceu por causa de: **{doc.get('causa_morte', 'negligência')}**.\n\n"
                f"Use `/sapinho criar` para adotar um novo sapinho."
            ),
            color=COR_MORTE,
        )
        return embed

    def _status_embed(self, membro: discord.abc.User, doc: dict, mostrar_roupas=False, mostrar_comidas=False) -> discord.Embed:
        nivel = doc.get("nivel", 1)
        xp = doc.get("xp", 0)
        xp_meta = _xp_para_nivel(nivel)

        if doc.get("dormindo"):
            estado = "😴 Dormindo"
        elif doc.get("doente"):
            estado = "🤒 Doente"
        else:
            estado = "✅ Saudável"

        roupa = doc.get("roupa_equipada")
        roupa_nome = ROUPAS.get(roupa, {}).get("nome") if roupa else None

        embed = discord.Embed(
            title=f"🐸 Sapinho de {membro.display_name} — Nível {nivel}",
            description=f"Estado: {estado}" + (f" • 👕 {roupa_nome}" if roupa_nome else ""),
            color=COR_PRINCIPAL,
        )
        embed.add_field(name="😄 Alegria", value=f"{_barra(doc['alegria'])}\n`{doc['alegria']:.0f}/100`", inline=True)
        embed.add_field(name="🍗 Fome", value=f"{_barra(doc['fome'])}\n`{doc['fome']:.0f}/100`", inline=True)
        embed.add_field(name="😴 Sono", value=f"{_barra(doc['sono'])}\n`{doc['sono']:.0f}/100`", inline=True)
        embed.add_field(name="❤️ Saúde", value=f"{_barra(doc['saude'])}\n`{doc['saude']:.0f}/100`", inline=True)
        embed.add_field(name="🧼 Higiene", value=f"{_barra(doc['higiene'])}\n`{doc['higiene']:.0f}/100`", inline=True)
        embed.add_field(name="⭐ XP", value=f"`{xp}/{xp_meta}`", inline=True)

        if mostrar_comidas:
            inv = doc.get("inventario_comidas", {})
            if inv:
                linhas = [
                    f"{COMIDAS[k]['emoji']} {COMIDAS[k]['nome']} — `x{q}`"
                    for k, q in inv.items() if k in COMIDAS and q > 0
                ]
                embed.add_field(name="🎒 Comidas guardadas", value="\n".join(linhas) or "Nenhuma", inline=False)
            else:
                embed.add_field(name="🎒 Comidas guardadas", value="Nenhuma. Use `/sapinho loja`!", inline=False)

        if mostrar_roupas:
            posse = doc.get("inventario_roupas", [])
            if posse:
                linhas = [
                    f"{ROUPAS[k]['emoji']} {ROUPAS[k]['nome']}" + (" *(equipada)*" if k == roupa else "")
                    for k in posse if k in ROUPAS
                ]
                embed.add_field(name="👕 Roupas", value="\n".join(linhas) or "Nenhuma", inline=False)
            else:
                embed.add_field(name="👕 Roupas", value="Nenhuma ainda.", inline=False)

        embed.set_footer(text=f"Fome/Sono/Higiene: 100 = ótimo, 0 = crítico  •  ID {membro.id}")
        return embed

    async def _enviar_status(self, ctx_ou_interaction, membro, doc, eventos, **kwargs):
        embed = self._status_embed(membro, doc, **kwargs)
        arquivo = self._thumb_file(doc)
        if arquivo:
            embed.set_thumbnail(url=f"attachment://{THUMB_FILENAME}")

        conteudo_eventos = "\n".join(eventos) if eventos else None
        if isinstance(ctx_ou_interaction, discord.Interaction):
            send = ctx_ou_interaction.followup.send if ctx_ou_interaction.response.is_done() else ctx_ou_interaction.response.send_message
            if arquivo:
                await send(content=conteudo_eventos, embed=embed, file=arquivo)
            else:
                await send(content=conteudo_eventos, embed=embed)
        else:
            if arquivo:
                await ctx_ou_interaction.reply(content=conteudo_eventos, embed=embed, file=arquivo, mention_author=False)
            else:
                await ctx_ou_interaction.reply(content=conteudo_eventos, embed=embed, mention_author=False)

    # ═════════════════════════════════════════════════════════════════
    # GRUPO: SAPINHO
    # ═════════════════════════════════════════════════════════════════
    @commands.hybrid_group(
        name="sapinho",
        description="「 Sapinho 」Cuide do seu bichinho virtual",
        aliases=["sapo", "tamagochi", "tama"],
        invoke_without_command=True,
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def sapinho(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🐸 Comandos do Sapinho",
            description=(
                f"`/sapinho criar` — Adote o seu sapinho\n"
                f"`/sapinho ver` — Veja as informações dele\n"
                f"`/sapinho acao` — Brinque, alimente, limpe e mais\n"
                f"`/sapinho loja` — Compre comidas e roupinhas\n"
                f"`/sapinho lembrete` — Ative lembretes a cada 12h na DM\n\n"
                f"*Cuide bem dele... se ele for negligenciado por tempo demais, ele pode morrer!* 💀"
            ),
            color=COR_PRINCIPAL,
        )
        arquivo = self._thumb_file()
        if arquivo:
            embed.set_thumbnail(url=f"attachment://{THUMB_FILENAME}")
            await ctx.reply(embed=embed, file=arquivo, mention_author=False)
        else:
            await ctx.reply(embed=embed, mention_author=False)

    # ─────────────────────────────────────────────────────────────────
    # /sapinho criar
    # ─────────────────────────────────────────────────────────────────
    @sapinho.command(name="criar", description="「 Sapinho 」Adote o seu próprio sapinho", aliases=["nascer", "adotar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def sapinho_criar(self, ctx: commands.Context):
        existente = await sapinhos.find_one({"user_id": ctx.author.id})
        if existente and existente.get("vivo", True):
            embed = discord.Embed(
                title="🐸 Você já tem um sapinho!",
                description="Use `/sapinho ver` para conferir como ele está.",
                color=COR_ALERTA,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        aviso_anterior = None
        if existente and not existente.get("vivo", True):
            aviso_anterior = existente.get("causa_morte", "negligência")

        novo = _novo_sapinho(ctx.author.id)
        await sapinhos.update_one({"user_id": ctx.author.id}, {"$set": novo}, upsert=True)

        descricao = (
            f"Parabéns, {ctx.author.mention}! Seu novo sapinho acabou de nascer. 🎉\n\n"
            f"😄 Alegria: `100/100`\n🍗 Fome: `100/100`\n😴 Sono: `100/100`\n"
            f"❤️ Saúde: `100/100`\n🧼 Higiene: `100/100`\n⭐ Nível: `1`\n\n"
            f"Use `/sapinho acao` para cuidar dele e `/sapinho loja` para comprar comidinhas!"
        )
        if aviso_anterior:
            descricao = f"*(Seu sapinho anterior morreu de {aviso_anterior}, mas a vida continua...)*\n\n" + descricao

        embed = discord.Embed(title="🐣 Um novo sapinho nasceu!", description=descricao, color=COR_PRINCIPAL)
        arquivo = self._thumb_file()
        if arquivo:
            embed.set_thumbnail(url=f"attachment://{THUMB_FILENAME}")
            await ctx.reply(embed=embed, file=arquivo, mention_author=False)
        else:
            await ctx.reply(embed=embed, mention_author=False)

    # ─────────────────────────────────────────────────────────────────
    # /sapinho ver
    # ─────────────────────────────────────────────────────────────────
    @sapinho.command(name="ver", description="「 Sapinho 」Veja as informações do seu sapinho", aliases=["status", "info"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(roupas="Mostrar também as roupas que você possui", comidas="Mostrar também as comidas guardadas")
    async def sapinho_ver(self, ctx: commands.Context, roupas: bool = False, comidas: bool = False):
        doc, eventos = await self._carregar(ctx.author.id)
        if doc is None:
            return await ctx.reply(embed=self._sem_sapinho_embed(), mention_author=False)
        if not doc.get("vivo", True):
            return await ctx.reply(embed=self._morto_embed(doc), mention_author=False)

        await self._enviar_status(ctx, ctx.author, doc, eventos, mostrar_roupas=roupas, mostrar_comidas=comidas)

    # ═════════════════════════════════════════════════════════════════
    # GRUPO: SAPINHO AÇÃO
    # ═════════════════════════════════════════════════════════════════
    @sapinho.group(
        name="acao",
        description="「 Sapinho 」Brinque, alimente, limpe e cuide do seu sapinho",
        aliases=["ação", "fazer"],
        invoke_without_command=True,
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🐸 Ações do Sapinho",
            description=(
                f"`/sapinho acao brincar` — 🤾 Brincar\n"
                f"`/sapinho acao alimentar` — 🍽️ Alimentar\n"
                f"`/sapinho acao dormir` — 😴 Dormir\n"
                f"`/sapinho acao acordar` — ⏰ Acordar\n"
                f"`/sapinho acao remedio` — 💊 Tomar Remédio\n"
                f"`/sapinho acao limpar` — 🧼 Limpar\n"
                f"`/sapinho acao roupa` — 👕 Trocar de Roupa"
            ),
            color=COR_PRINCIPAL,
        )
        await ctx.reply(embed=embed, mention_author=False)

    async def _preparar_acao(self, ctx: commands.Context):
        """Carrega o sapinho já com decaimento aplicado. Retorna None se não puder prosseguir (já respondeu ao usuário)."""
        doc, eventos = await self._carregar(ctx.author.id)
        if doc is None:
            await ctx.reply(embed=self._sem_sapinho_embed(), mention_author=False)
            return None, None
        if not doc.get("vivo", True):
            await ctx.reply(embed=self._morto_embed(doc), mention_author=False)
            return None, None
        return doc, eventos

    @acao.command(name="brincar", description="「 Sapinho 」Brinque com o seu sapinho", aliases=["play"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_brincar(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        agora = time.time()
        restante = COOLDOWN_BRINCAR - (agora - doc.get("last_brincar", 0))
        if restante > 0:
            embed = discord.Embed(
                title="⏳ Seu sapinho está cansado de brincar",
                description=f"Espere mais **{int(restante // 60)}min {int(restante % 60)}s**.",
                color=COR_ALERTA,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        doc["last_brincar"] = agora
        doc["alegria"] = _clamp(doc["alegria"] + 20)
        doc["fome"] = _clamp(doc["fome"] - 4)
        doc["sono"] = _clamp(doc["sono"] - 4)
        niveis = _adicionar_xp(doc, 8)
        for n in niveis:
            eventos.append(f"🎉 Seu sapinho subiu para o **nível {n}**!")
        eventos.extend(await self._recompensar_niveis(ctx.author.id, niveis))
        eventos.insert(0, "🤾 Vocês brincaram bastante! Alegria +20.")

        await self._salvar(doc)
        await self._enviar_status(ctx, ctx.author, doc, eventos)

    @acao.command(name="alimentar", description="「 Sapinho 」Alimente o seu sapinho com uma comida do inventário", aliases=["comer", "feed"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_alimentar(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        if doc.get("dormindo"):
            embed = discord.Embed(title="😴 Ele está dormindo, deixe-o descansar!", color=COR_ALERTA)
            return await ctx.reply(embed=embed, mention_author=False)
        if doc["fome"] >= 98:
            embed = discord.Embed(title="🍽️ Ele não está com fome agora!", color=COR_ALERTA)
            return await ctx.reply(embed=embed, mention_author=False)

        inventario = doc.get("inventario_comidas", {})
        posse = {k: q for k, q in inventario.items() if k in COMIDAS and q > 0}
        if not posse:
            embed = discord.Embed(
                title="🎒 Você não tem nenhuma comida!",
                description="Use `/sapinho loja` para comprar comidinhas para o seu sapinho.",
                color=COR_ALERTA,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        await self._salvar(doc)
        view = _AlimentarView(self, ctx.author.id, posse)
        embed = discord.Embed(
            title="🍽️ O que ele vai comer?",
            description="Escolha uma comidinha do seu inventário abaixo.",
            color=COR_PRINCIPAL,
        )
        await ctx.reply(embed=embed, view=view, mention_author=False)

    @acao.command(name="dormir", description="「 Sapinho 」Coloque o seu sapinho para dormir", aliases=["sleep"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_dormir(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        if doc.get("dormindo"):
            embed = discord.Embed(title="😴 Ele já está dormindo!", color=COR_ALERTA)
            return await ctx.reply(embed=embed, mention_author=False)

        doc["dormindo"] = True
        doc["dormindo_desde"] = time.time()
        eventos.insert(0, "😴 Seu sapinho foi dormir. Use `/sapinho acao acordar` quando quiser acordá-lo.")

        await self._salvar(doc)
        await self._enviar_status(ctx, ctx.author, doc, eventos)

    @acao.command(name="acordar", description="「 Sapinho 」Acorde o seu sapinho", aliases=["wake"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_acordar(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        if not doc.get("dormindo"):
            embed = discord.Embed(title="⏰ Ele já está acordado!", color=COR_ALERTA)
            return await ctx.reply(embed=embed, mention_author=False)

        agora = time.time()
        dormiu_desde = doc.get("dormindo_desde") or agora
        horas_dormindo = max(0.0, (agora - dormiu_desde) / 3600)
        doc["dormindo"] = False
        doc["dormindo_desde"] = None
        niveis = _adicionar_xp(doc, min(30, int(horas_dormindo * 3)))
        for n in niveis:
            eventos.append(f"🎉 Seu sapinho subiu para o **nível {n}**!")
        eventos.extend(await self._recompensar_niveis(ctx.author.id, niveis))
        eventos.insert(0, f"⏰ Seu sapinho acordou depois de {horas_dormindo:.1f}h dormindo. Sono: `{doc['sono']:.0f}/100`.")

        await self._salvar(doc)
        await self._enviar_status(ctx, ctx.author, doc, eventos)

    @acao.command(name="remedio", description="「 Sapinho 」Dê remédio no seu sapinho quando ele estiver doente", aliases=["remédio", "curar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_remedio(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        if not doc.get("doente"):
            embed = discord.Embed(title="💊 Ele não está doente!", description="Não precisa de remédio agora.", color=COR_ALERTA)
            return await ctx.reply(embed=embed, mention_author=False)

        doc["doente"] = False
        doc["saude"] = _clamp(doc["saude"] + 15)
        niveis = _adicionar_xp(doc, 10)
        for n in niveis:
            eventos.append(f"🎉 Seu sapinho subiu para o **nível {n}**!")
        eventos.extend(await self._recompensar_niveis(ctx.author.id, niveis))
        eventos.insert(0, "💊 Remédio aplicado! Seu sapinho está curado.")

        await self._salvar(doc)
        await self._enviar_status(ctx, ctx.author, doc, eventos)

    @acao.command(name="limpar", description="「 Sapinho 」Dê um banho no seu sapinho", aliases=["banho", "clean"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_limpar(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        if doc.get("dormindo"):
            embed = discord.Embed(title="😴 Ele está dormindo, deixe-o descansar!", color=COR_ALERTA)
            return await ctx.reply(embed=embed, mention_author=False)

        agora = time.time()
        restante = COOLDOWN_LIMPAR - (agora - doc.get("last_limpar", 0))
        if restante > 0:
            embed = discord.Embed(
                title="🧼 Ele ainda está limpinho",
                description=f"Espere mais **{int(restante // 60)}min** para limpar de novo.",
                color=COR_ALERTA,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        doc["last_limpar"] = agora
        doc["higiene"] = _clamp(doc["higiene"] + 35)
        doc["alegria"] = _clamp(doc["alegria"] + 5)
        niveis = _adicionar_xp(doc, 6)
        for n in niveis:
            eventos.append(f"🎉 Seu sapinho subiu para o **nível {n}**!")
        eventos.extend(await self._recompensar_niveis(ctx.author.id, niveis))
        eventos.insert(0, "🧼 Banho tomado! Higiene +35.")

        await self._salvar(doc)
        await self._enviar_status(ctx, ctx.author, doc, eventos)

    @acao.command(name="roupa", description="「 Sapinho 」Troque a roupa do seu sapinho", aliases=["vestir", "roupas"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def acao_roupa(self, ctx: commands.Context):
        doc, eventos = await self._preparar_acao(ctx)
        if doc is None:
            return

        posse = doc.get("inventario_roupas", [])
        if not posse or not ROUPAS:
            embed = discord.Embed(
                title="👕 Você ainda não tem roupinhas",
                description="Fique de olho na `/sapinho loja` — em breve teremos roupas para o seu sapinho!",
                color=COR_ALERTA,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        await self._salvar(doc)
        view = _TrocarRoupaView(self, ctx.author.id, posse, doc.get("roupa_equipada"))
        embed = discord.Embed(
            title="👕 Qual roupa ele vai vestir?",
            description="Escolha uma roupa do seu guarda-roupa abaixo.",
            color=COR_PRINCIPAL,
        )
        await ctx.reply(embed=embed, view=view, mention_author=False)

    # ─────────────────────────────────────────────────────────────────
    # /sapinho loja
    # ─────────────────────────────────────────────────────────────────
    @sapinho.command(name="loja", description="「 Sapinho 」Compre comidas e roupinhas para o seu sapinho", aliases=["shop", "mercado"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def sapinho_loja(self, ctx: commands.Context):
        doc = await sapinhos.find_one({"user_id": ctx.author.id})
        if doc is None or not doc.get("vivo", True):
            embed = discord.Embed(
                title="🐸 Você precisa de um sapinho vivo!",
                description="Use `/sapinho criar` antes de visitar a loja.",
                color=COR_ERRO,
            )
            return await ctx.reply(embed=embed, mention_author=False)

        saldo = await self._get_wallet(ctx.author.id)
        embed = discord.Embed(
            title="🏪 Lojinha do Sapinho",
            description=(
                f"Seu saldo: **{saldo:,}** 💎\n\n"
                f"Escolha uma categoria abaixo para comprar."
            ),
            color=COR_LOJA,
        )
        view = _LojaView(self, ctx.author.id)
        await ctx.reply(embed=embed, view=view, mention_author=False)

    # ─────────────────────────────────────────────────────────────────
    # /sapinho lembrete
    # ─────────────────────────────────────────────────────────────────
    @sapinho.command(name="lembrete", description="「 Sapinho 」Ative ou desative lembretes na DM a cada 12h", aliases=["lembretes", "notificar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(ativo="True para ativar, False para desativar")
    async def sapinho_lembrete(self, ctx: commands.Context, ativo: bool):
        doc = await sapinhos.find_one({"user_id": ctx.author.id})
        if doc is None:
            return await ctx.reply(embed=self._sem_sapinho_embed(), mention_author=False)

        await sapinhos.update_one(
            {"user_id": ctx.author.id},
            {"$set": {"lembrete_ativo": ativo, "last_lembrete": time.time()}},
        )
        if ativo:
            embed = discord.Embed(
                title="🔔 Lembretes ativados!",
                description="Vou te mandar uma DM a cada **12 horas** lembrando de cuidar do seu sapinho.",
                color=COR_PRINCIPAL,
            )
        else:
            embed = discord.Embed(
                title="🔕 Lembretes desativados",
                description="Você não vai mais receber lembretes na DM.",
                color=COR_ALERTA,
            )
        await ctx.reply(embed=embed, mention_author=False)


# ═════════════════════════════════════════════════════════════════════
# VIEWS
# ═════════════════════════════════════════════════════════════════════
class _AlimentarView(CrystalView):
    def __init__(self, cog: Sapinho, user_id: int, posse: dict):
        super().__init__(timeout=60)
        self.cog = cog
        self.user_id = user_id

        options = [
            discord.SelectOption(
                label=f"{COMIDAS[k]['nome']} (x{q})",
                value=k,
                emoji=COMIDAS[k]["emoji"],
                description=f"+{COMIDAS[k]['energia']} de fome",
            )
            for k, q in posse.items()
        ][:25]
        select = discord.ui.Select(placeholder="Escolha a comida", options=options)
        select.callback = self._on_select
        self.add_item(select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Esse não é o seu sapinho!", ephemeral=True)
            return False
        return True

    async def _on_select(self, interaction: discord.Interaction):
        chave = interaction.data["values"][0]
        doc = await sapinhos.find_one({"user_id": self.user_id})
        if not doc or not doc.get("vivo", True):
            return await interaction.response.edit_message(content="🐸 Seu sapinho não está mais disponível.", embed=None, view=None)

        inventario = doc.get("inventario_comidas", {})
        if inventario.get(chave, 0) <= 0:
            return await interaction.response.edit_message(content="🎒 Você não tem mais essa comida.", embed=None, view=None)

        item = COMIDAS[chave]
        inventario[chave] -= 1
        if inventario[chave] <= 0:
            inventario.pop(chave)
        doc["inventario_comidas"] = inventario

        if item.get("restaura_tudo"):
            doc["alegria"] = doc["fome"] = doc["sono"] = doc["saude"] = doc["higiene"] = 100.0
            doc["doente"] = False
        else:
            doc["fome"] = _clamp(doc["fome"] + item["energia"])
            doc["alegria"] = _clamp(doc["alegria"] + item.get("alegria_bonus", 0))
            doc["higiene"] = _clamp(doc["higiene"] + item.get("higiene_bonus", 0))
            doc["saude"] = _clamp(doc["saude"] + item.get("saude_bonus", 0))
            if item.get("cura"):
                doc["doente"] = False

        niveis = _adicionar_xp(doc, 4 + item.get("xp_bonus", 0))
        update = dict(doc)
        update.pop("_id", None)
        await sapinhos.update_one({"user_id": self.user_id}, {"$set": update})

        texto = f"{item['emoji']} Seu sapinho comeu **{item['nome']}**!"
        for n in niveis:
            texto += f"\n🎉 Subiu para o **nível {n}**!"
        for msg in await self.cog._recompensar_niveis(self.user_id, niveis):
            texto += f"\n{msg}"

        embed = self.cog._status_embed(interaction.user, doc)
        await interaction.response.edit_message(content=texto, embed=embed, view=None)
        self.stop()


class _TrocarRoupaView(CrystalView):
    def __init__(self, cog: Sapinho, user_id: int, posse: list, equipada):
        super().__init__(timeout=60)
        self.cog = cog
        self.user_id = user_id

        options = [
            discord.SelectOption(label="Nenhuma (tirar roupa)", value="__nenhuma__", emoji="🚫", default=(equipada is None))
        ]
        for k in posse:
            if k in ROUPAS:
                options.append(discord.SelectOption(
                    label=ROUPAS[k]["nome"], value=k, emoji=ROUPAS[k]["emoji"], default=(k == equipada)
                ))
        select = discord.ui.Select(placeholder="Escolha a roupa", options=options[:25])
        select.callback = self._on_select
        self.add_item(select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Esse não é o seu sapinho!", ephemeral=True)
            return False
        return True

    async def _on_select(self, interaction: discord.Interaction):
        chave = interaction.data["values"][0]
        doc = await sapinhos.find_one({"user_id": self.user_id})
        if not doc or not doc.get("vivo", True):
            return await interaction.response.edit_message(content="🐸 Seu sapinho não está mais disponível.", embed=None, view=None)

        if chave == "__nenhuma__":
            doc["roupa_equipada"] = None
            texto = "🚫 Roupa removida."
        else:
            doc["roupa_equipada"] = chave
            texto = f"{ROUPAS[chave]['emoji']} Seu sapinho agora está vestindo **{ROUPAS[chave]['nome']}**!"

        update = dict(doc)
        update.pop("_id", None)
        await sapinhos.update_one({"user_id": self.user_id}, {"$set": update})

        embed = self.cog._status_embed(interaction.user, doc)
        arquivo = self.cog._thumb_file(doc)
        if arquivo:
            embed.set_thumbnail(url=f"attachment://{THUMB_FILENAME}")
            await interaction.response.edit_message(content=texto, embed=embed, view=None, attachments=[arquivo])
        else:
            await interaction.response.edit_message(content=texto, embed=embed, view=None)
        self.stop()


class _LojaView(CrystalView):
    def __init__(self, cog: Sapinho, user_id: int):
        super().__init__(timeout=90)
        self.cog = cog
        self.user_id = user_id

        roupa_btn = discord.ui.Button(
            label="👕 Roupas" if ROUPAS else "👕 Roupas (em breve)",
            style=discord.ButtonStyle.blurple,
            disabled=not ROUPAS,
        )
        roupa_btn.callback = self._abrir_roupas
        self.add_item(roupa_btn)

        comida_btn = discord.ui.Button(label="🍽️ Comidas", style=discord.ButtonStyle.green)
        comida_btn.callback = self._abrir_comidas
        self.add_item(comida_btn)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Essa loja não é sua!", ephemeral=True)
            return False
        return True

    async def _abrir_comidas(self, interaction: discord.Interaction):
        saldo = await self.cog._get_wallet(self.user_id)
        embed = discord.Embed(
            title="🍽️ Comidas — Lojinha do Sapinho",
            description=f"Seu saldo: **{saldo:,}** 💎\nCada comida restaura uma quantidade diferente de Fome!",
            color=COR_LOJA,
        )
        for item in COMIDAS.values():
            embed.add_field(
                name=f"{item['emoji']} {item['nome']} — {item['preco']:,} 💎",
                value=f"`{item['raridade']}` • +{item['energia']} de fome",
                inline=True,
            )
        _view = _ComidaCompraView(self.cog, self.user_id)
        _view.message = interaction.message
        await interaction.response.edit_message(embed=embed, view=_view)

    async def _abrir_roupas(self, interaction: discord.Interaction):
        saldo = await self.cog._get_wallet(self.user_id)
        embed = discord.Embed(
            title="👕 Roupas — Lojinha do Sapinho",
            description=f"Seu saldo: **{saldo:,}** 💎",
            color=COR_LOJA,
        )
        for item in ROUPAS.values():
            nome = f"{item['emoji']} {item['nome']} — {item['preco']:,} 💎"
            if item.get("vip_only"):
                nome += " 🔒VIP"
            embed.add_field(name=nome, value=item.get("descricao", "\u200b"), inline=False)
        _view = _RoupaCompraView(self.cog, self.user_id)
        _view.message = interaction.message
        await interaction.response.edit_message(embed=embed, view=_view)


class _ComidaCompraView(CrystalView):
    def __init__(self, cog: Sapinho, user_id: int):
        super().__init__(timeout=90)
        self.cog = cog
        self.user_id = user_id

        options = [
            discord.SelectOption(
                label=f"{item['nome']} — {item['preco']:,} 💎",
                value=chave,
                emoji=item["emoji"],
                description=f"{item['raridade']} • +{item['energia']} de fome",
            )
            for chave, item in COMIDAS.items()
        ][:25]
        select = discord.ui.Select(placeholder="Escolha a comida para comprar", options=options)
        select.callback = self._comprar
        self.add_item(select)

        voltar = discord.ui.Button(label="↩️ Voltar", style=discord.ButtonStyle.grey)
        voltar.callback = self._voltar
        self.add_item(voltar)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Essa loja não é sua!", ephemeral=True)
            return False
        return True

    async def _comprar(self, interaction: discord.Interaction):
        chave = interaction.data["values"][0]
        item = COMIDAS[chave]

        doc = await sapinhos.find_one({"user_id": self.user_id})
        if not doc or not doc.get("vivo", True):
            return await interaction.response.edit_message(content="🐸 Você precisa de um sapinho vivo para comprar itens.", embed=None, view=None)

        pago = await self.cog._debitar(self.user_id, item["preco"])
        if not pago:
            return await interaction.response.send_message(
                f"❌ Saldo insuficiente! Você precisa de **{item['preco']:,}** 💎.", ephemeral=True
            )

        inventario = doc.get("inventario_comidas", {})
        inventario[chave] = inventario.get(chave, 0) + 1
        await sapinhos.update_one({"user_id": self.user_id}, {"$set": {"inventario_comidas": inventario}})

        saldo = await self.cog._get_wallet(self.user_id)
        embed = discord.Embed(
            title="✅ Compra realizada!",
            description=f"Você comprou {item['emoji']} **{item['nome']}**!\nSaldo restante: **{saldo:,}** 💎",
            color=COR_PRINCIPAL,
        )
        _view = _ComidaCompraView(self.cog, self.user_id)
        _view.message = interaction.message
        await interaction.response.edit_message(embed=embed, view=_view)

    async def _voltar(self, interaction: discord.Interaction):
        saldo = await self.cog._get_wallet(self.user_id)
        embed = discord.Embed(
            title="🏪 Lojinha do Sapinho",
            description=f"Seu saldo: **{saldo:,}** 💎\n\nEscolha uma categoria abaixo para comprar.",
            color=COR_LOJA,
        )
        await interaction.response.edit_message(embed=embed, view=_LojaView(self.cog, self.user_id))


class _RoupaCompraView(CrystalView):
    def __init__(self, cog: Sapinho, user_id: int):
        super().__init__(timeout=90)
        self.cog = cog
        self.user_id = user_id

        options = [
            discord.SelectOption(
                label=f"{item['nome']} — {item['preco']:,} 💎" + (" 🔒VIP" if item.get("vip_only") else ""),
                value=chave,
                emoji=item["emoji"],
                description=item.get("descricao", "")[:100],
            )
            for chave, item in ROUPAS.items()
        ][:25]
        if options:
            select = discord.ui.Select(placeholder="Escolha a roupa para comprar", options=options)
            select.callback = self._comprar
            self.add_item(select)

        voltar = discord.ui.Button(label="↩️ Voltar", style=discord.ButtonStyle.grey)
        voltar.callback = self._voltar
        self.add_item(voltar)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Essa loja não é sua!", ephemeral=True)
            return False
        return True

    async def _comprar(self, interaction: discord.Interaction):
        chave = interaction.data["values"][0]
        item = ROUPAS[chave]

        doc = await sapinhos.find_one({"user_id": self.user_id})
        if not doc or not doc.get("vivo", True):
            return await interaction.response.edit_message(content="🐸 Você precisa de um sapinho vivo para comprar itens.", embed=None, view=None)

        if chave in doc.get("inventario_roupas", []):
            return await interaction.response.send_message("👕 Você já tem essa roupa!", ephemeral=True)

        if item.get("vip_only") and not await is_premium(self.user_id):
            return await interaction.response.send_message(
                "🔒 Essa roupa é **exclusiva para VIPs**! Use `/vip status` para saber mais.", ephemeral=True
            )

        pago = await self.cog._debitar(self.user_id, item["preco"])
        if not pago:
            return await interaction.response.send_message(
                f"❌ Saldo insuficiente! Você precisa de **{item['preco']:,}** 💎.", ephemeral=True
            )

        posse = doc.get("inventario_roupas", [])
        posse.append(chave)
        await sapinhos.update_one({"user_id": self.user_id}, {"$set": {"inventario_roupas": posse}})

        saldo = await self.cog._get_wallet(self.user_id)
        embed = discord.Embed(
            title="✅ Compra realizada!",
            description=f"Você comprou {item['emoji']} **{item['nome']}**!\nSaldo restante: **{saldo:,}** 💎",
            color=COR_PRINCIPAL,
        )
        _view = _RoupaCompraView(self.cog, self.user_id)
        _view.message = interaction.message
        await interaction.response.edit_message(embed=embed, view=_view)

    async def _voltar(self, interaction: discord.Interaction):
        saldo = await self.cog._get_wallet(self.user_id)
        embed = discord.Embed(
            title="🏪 Lojinha do Sapinho",
            description=f"Seu saldo: **{saldo:,}** 💎\n\nEscolha uma categoria abaixo para comprar.",
            color=COR_LOJA,
        )
        await interaction.response.edit_message(embed=embed, view=_LojaView(self.cog, self.user_id))


async def setup(bot):
    await bot.add_cog(Sapinho(bot))
