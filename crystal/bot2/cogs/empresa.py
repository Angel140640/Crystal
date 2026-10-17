"""
cogs/empresa.py — Sistema de Empresas profissional para o Crystal.

Recursos
--------
- /empresa criar | painel | info | ranking | extrato
- Caixa da empresa: /empresa depositar | sacar
- Equipe: /empresa contratar | demitir | cargo | salario | sair | transferir
- Economia: /empresa trabalhar | pagar | melhorar | pagamento_auto
- Gestão: /empresa renomear | descricao | cor | fechar
- Painel interativo com botões e modais
- Folha de pagamento automática (a cada 24h) via task em background
- Níveis (limite de funcionários + multiplicador de renda)
- Extrato de transações por empresa

Banco: MongoDB via utils/db.py (Motor). Collections usadas:
  - empresas       (uma por empresa; membros ficam em `members.<user_id>`)
  - empresas_logs  (extrato de transações)
  - economy        (já existente; rubis ficam em `wallet`)
Adicione `empresas` e `empresas_logs` no utils/db.py (veja o comentário no
import logo abaixo). Se esquecer, a cog cria as duas mesmo assim pelo `db`.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks
from pymongo import ReturnDocument

from utils.ban_decorator import not_banned
from utils.db import economy

# No utils/db.py adicione:
#   empresas      = db["empresas"]
#   empresas_logs = db["empresas_logs"]
try:
    from utils.db import empresas, empresas_logs
except ImportError:  # ainda não adicionou no utils/db.py → usa o mesmo db
    from utils.db import db as _db
    empresas, empresas_logs = _db["empresas"], _db["empresas_logs"]

# ════════════════════════════════════════════════════════════════════════════
# CONFIG — ajuste aqui
# ════════════════════════════════════════════════════════════════════════════

# Rubis ficam na collection `economy` (utils/db.py): {"user_id": ..., "wallet": ...}
RUBIS_KEY = "user_id"
RUBIS_FIELD = "wallet"

CUSTO_CRIAR = 100_000
TRABALHO_COOLDOWN = 60 * 60          # 1 hora
FOLHA_INTERVALO = 24 * 60 * 60       # 24 horas
COMISSAO_TRABALHO = 0.15             # % da renda gerada que vai pro funcionário
RENDA_BASE = (800, 2500)             # renda por /empresa trabalhar (antes dos multiplicadores)
COR_PADRAO = 0x7C5CFF
EMOJI_RUBI = "💎"

# nível: (custo p/ chegar, máx. membros, multiplicador de renda)
NIVEIS = {
    1: (0, 5, 1.00),
    2: (150_000, 8, 1.15),
    3: (400_000, 12, 1.30),
    4: (900_000, 16, 1.50),
    5: (2_000_000, 20, 1.75),
    6: (4_500_000, 25, 2.00),
    7: (10_000_000, 30, 2.40),
    8: (25_000_000, 40, 3.00),
}

# setor: (emoji, multiplicador, frases de trabalho)
SETORES = {
    "tecnologia": ("💻", 1.20, [
        "entregou uma feature crítica antes do prazo",
        "corrigiu um bug em produção às pressas",
        "fechou um contrato de software sob medida",
    ]),
    "comercio": ("🛒", 1.00, [
        "atendeu uma fila enorme de clientes",
        "bateu a meta de vendas do dia",
        "organizou uma liquidação de sucesso",
    ]),
    "alimentacao": ("🍔", 0.95, [
        "serviu o horário de pico sem errar um pedido",
        "criou um prato novo que viralizou",
        "fechou um grande evento de buffet",
    ]),
    "mineracao": ("⛏️", 1.30, [
        "extraiu um veio raro de minério",
        "operou a perfuratriz o turno inteiro",
        "descobriu uma nova galeria promissora",
    ]),
    "financas": ("🏦", 1.25, [
        "fechou uma carteira de investimentos lucrativa",
        "aprovou um financiamento de alto valor",
        "renegociou uma grande dívida corporativa",
    ]),
    "saude": ("🏥", 1.10, [
        "atendeu um plantão cheio com excelência",
        "fechou convênio com uma rede de clínicas",
        "conduziu uma campanha de check-up",
    ]),
    "entretenimento": ("🎮", 1.05, [
        "organizou um torneio com ingressos esgotados",
        "lançou um conteúdo exclusivo que bombou",
        "fechou patrocínio para um evento ao vivo",
    ]),
}

CARGOS = {"dono": 3, "gerente": 2, "funcionario": 1}
CARGO_NOME = {"dono": "👑 Dono", "gerente": "🛡️ Gerente", "funcionario": "👷 Funcionário"}
NOME_REGEX = re.compile(r"^[\w\s\-\.&']{3,24}$", re.UNICODE)


# ════════════════════════════════════════════════════════════════════════════
# Utilidades
# ════════════════════════════════════════════════════════════════════════════

def fmt(n: float | int) -> str:
    return f"{int(n):,}".replace(",", ".")


def money(n: float | int) -> str:
    return f"{EMOJI_RUBI} **{fmt(n)}**"


def agora() -> int:
    return int(time.time())


def barra(valor: int, total: int, tam: int = 10) -> str:
    total = max(total, 1)
    cheio = min(tam, int(tam * valor / total))
    return "█" * cheio + "░" * (tam - cheio)


class Col:
    """Wrapper que funciona igual com motor (async) e pymongo (sync)."""

    def __init__(self, col):
        self.c = col
        self.is_async = "motor" in type(col).__module__

    async def _run(self, nome, *a, **k):
        fn = getattr(self.c, nome)
        if self.is_async:
            return await fn(*a, **k)
        return await asyncio.to_thread(fn, *a, **k)

    async def find_one(self, *a, **k):
        return await self._run("find_one", *a, **k)

    async def insert_one(self, *a, **k):
        return await self._run("insert_one", *a, **k)

    async def update_one(self, *a, **k):
        return await self._run("update_one", *a, **k)

    async def delete_one(self, *a, **k):
        return await self._run("delete_one", *a, **k)

    async def delete_many(self, *a, **k):
        return await self._run("delete_many", *a, **k)

    async def find_one_and_update(self, *a, **k):
        return await self._run("find_one_and_update", *a, **k)

    async def count(self, filtro=None):
        return await self._run("count_documents", filtro or {})

    async def find(self, filtro=None, sort=None, limit=0):
        if self.is_async:
            cur = self.c.find(filtro or {})
            if sort:
                cur = cur.sort(sort)
            if limit:
                cur = cur.limit(limit)
            return await cur.to_list(length=limit or None)

        def _f():
            cur = self.c.find(filtro or {})
            if sort:
                cur = cur.sort(sort)
            if limit:
                cur = cur.limit(limit)
            return list(cur)

        return await asyncio.to_thread(_f)


# ════════════════════════════════════════════════════════════════════════════
# Embeds
# ════════════════════════════════════════════════════════════════════════════

def cor_empresa(emp: dict) -> int:
    return emp.get("color", COR_PADRAO)


def embed_info(emp: dict, guild: discord.Guild) -> discord.Embed:
    emoji, _, _ = SETORES[emp["sector"]]
    nivel = emp["level"]
    _, max_membros, mult = NIVEIS[nivel]
    membros = emp["members"]
    dono = guild.get_member(emp["owner_id"])
    e = discord.Embed(
        title=f"{emoji} {emp['name']}",
        description=emp.get("description") or "*Sem descrição definida.*",
        color=cor_empresa(emp),
    )
    e.add_field(name="👑 Dono", value=dono.mention if dono else f"<@{emp['owner_id']}>", inline=True)
    e.add_field(name="🏭 Setor", value=emp["sector"].capitalize(), inline=True)
    e.add_field(name="⭐ Nível", value=f"**{nivel}** ({barra(nivel, max(NIVEIS))})", inline=True)
    e.add_field(name="💰 Caixa", value=money(emp["balance"]), inline=True)
    e.add_field(name="📈 Faturamento total", value=money(emp.get("total_revenue", 0)), inline=True)
    e.add_field(name="👥 Equipe", value=f"**{len(membros)}/{max_membros}**", inline=True)
    folha = sum(m["salary"] for k, m in membros.items() if m["role"] != "dono")
    e.add_field(name="🧾 Folha diária", value=money(folha), inline=True)
    e.add_field(name="⚙️ Multiplicador", value=f"**x{mult:.2f}**", inline=True)
    auto = "✅ Ativado" if emp.get("auto_payroll", True) else "❌ Desativado"
    e.add_field(name="🤖 Pagamento automático", value=auto, inline=True)
    e.add_field(
        name="⏳ Próxima folha",
        value=f"<t:{emp['next_payroll']}:R>" if emp.get("auto_payroll", True) else "—",
        inline=True,
    )
    e.set_footer(text="Fundada em")
    e.timestamp = datetime.fromtimestamp(emp["created_at"], tz=timezone.utc)
    return e


def embed_equipe(emp: dict) -> discord.Embed:
    membros = sorted(
        emp["members"].items(),
        key=lambda kv: (-CARGOS[kv[1]["role"]], kv[1]["joined_at"]),
    )
    linhas = []
    for uid, m in membros:
        sal = f" • {money(m['salary'])}/dia" if m["role"] != "dono" else ""
        linhas.append(f"{CARGO_NOME[m['role']]} <@{uid}>{sal}")
    e = discord.Embed(
        title=f"👥 Equipe — {emp['name']}",
        description="\n".join(linhas) or "Ninguém por aqui.",
        color=cor_empresa(emp),
    )
    return e


def embed_extrato(emp: dict, logs: list[dict]) -> discord.Embed:
    if not logs:
        desc = "Nenhuma transação registrada ainda."
    else:
        desc = "\n".join(
            f"<t:{l['ts']}:d> <t:{l['ts']}:t> — {l['text']}" for l in logs
        )
    return discord.Embed(
        title=f"🧾 Extrato — {emp['name']}",
        description=desc,
        color=cor_empresa(emp),
    )


# ════════════════════════════════════════════════════════════════════════════
# Views / Modals
# ════════════════════════════════════════════════════════════════════════════

class ConfirmarView(discord.ui.View):
    def __init__(self, autor_id: int, callback, timeout: float = 60):
        super().__init__(timeout=timeout)
        self.autor_id = autor_id
        self.callback_fn = callback

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Isso não é pra você.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.success, emoji="✅")
    async def ok(self, interaction: discord.Interaction, _):
        self.stop()
        await self.callback_fn(interaction)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary, emoji="✖️")
    async def cancelar(self, interaction: discord.Interaction, _):
        self.stop()
        await interaction.response.edit_message(content="Ação cancelada.", embed=None, view=None)


class ConviteView(discord.ui.View):
    def __init__(self, cog: "Empresa", emp_id, alvo: discord.Member, cargo: str, salario: int):
        super().__init__(timeout=300)
        self.cog, self.emp_id, self.alvo, self.cargo, self.salario = cog, emp_id, alvo, cargo, salario

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.alvo.id:
            await interaction.response.send_message("Esse convite não é pra você.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Aceitar", style=discord.ButtonStyle.success, emoji="🤝")
    async def aceitar(self, interaction: discord.Interaction, _):
        emp = await self.cog.col.find_one({"_id": self.emp_id})
        if not emp:
            return await interaction.response.edit_message(content="Essa empresa não existe mais.", embed=None, view=None)
        if await self.cog.empresa_do_membro(interaction.guild_id, self.alvo.id):
            return await interaction.response.edit_message(
                content="Você já faz parte de uma empresa. Saia dela primeiro.", embed=None, view=None
            )
        if len(emp["members"]) >= NIVEIS[emp["level"]][1]:
            return await interaction.response.edit_message(
                content="A empresa atingiu o limite de funcionários.", embed=None, view=None
            )
        await self.cog.col.update_one(
            {"_id": self.emp_id},
            {"$set": {f"members.{self.alvo.id}": {
                "role": self.cargo, "salary": self.salario, "joined_at": agora(), "last_work": 0,
            }}},
        )
        await self.cog.log(self.emp_id, f"🤝 <@{self.alvo.id}> entrou como **{self.cargo}** ({fmt(self.salario)}/dia)")
        self.stop()
        await interaction.response.edit_message(
            content=f"🎉 {self.alvo.mention} agora trabalha na **{emp['name']}**!", embed=None, view=None
        )

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.danger, emoji="✖️")
    async def recusar(self, interaction: discord.Interaction, _):
        self.stop()
        await interaction.response.edit_message(content="Convite recusado.", embed=None, view=None)


class ValorModal(discord.ui.Modal):
    valor = discord.ui.TextInput(label="Valor em rubis", placeholder="Ex: 5000", max_length=12)

    def __init__(self, cog: "Empresa", emp_id, tipo: str, painel: "PainelView"):
        super().__init__(title="Depositar no caixa" if tipo == "dep" else "Sacar do caixa")
        self.cog, self.emp_id, self.tipo, self.painel = cog, emp_id, tipo, painel

    async def on_submit(self, interaction: discord.Interaction):
        txt = re.sub(r"[.\s,]", "", self.valor.value)
        if not txt.isdigit() or int(txt) <= 0:
            return await interaction.response.send_message("Valor inválido.", ephemeral=True)
        v = int(txt)
        if self.tipo == "dep":
            msg = await self.cog.fazer_deposito(interaction.guild_id, interaction.user.id, self.emp_id, v)
        else:
            msg = await self.cog.fazer_saque(interaction.guild_id, interaction.user.id, self.emp_id, v)
        await interaction.response.send_message(msg, ephemeral=True)
        await self.painel.atualizar_mensagem()


class PainelView(discord.ui.View):
    def __init__(self, cog: "Empresa", emp_id, autor_id: int, guild: discord.Guild):
        super().__init__(timeout=300)
        self.cog, self.emp_id, self.autor_id, self.guild = cog, emp_id, autor_id, guild
        self.message: Optional[discord.Message] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message(
                "Esse painel é de outra pessoa. Use `/empresa painel`.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def _emp(self, interaction: discord.Interaction):
        emp = await self.cog.col.find_one({"_id": self.emp_id})
        if not emp:
            await interaction.response.edit_message(content="Empresa encerrada.", embed=None, view=None)
        return emp

    async def atualizar_mensagem(self):
        emp = await self.cog.col.find_one({"_id": self.emp_id})
        if emp and self.message:
            try:
                await self.message.edit(embed=embed_info(emp, self.guild), view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Visão geral", style=discord.ButtonStyle.primary, emoji="🏢", row=0)
    async def b_info(self, interaction: discord.Interaction, _):
        emp = await self._emp(interaction)
        if emp:
            await interaction.response.edit_message(embed=embed_info(emp, self.guild), view=self)

    @discord.ui.button(label="Equipe", style=discord.ButtonStyle.secondary, emoji="👥", row=0)
    async def b_equipe(self, interaction: discord.Interaction, _):
        emp = await self._emp(interaction)
        if emp:
            await interaction.response.edit_message(embed=embed_equipe(emp), view=self)

    @discord.ui.button(label="Extrato", style=discord.ButtonStyle.secondary, emoji="🧾", row=0)
    async def b_extrato(self, interaction: discord.Interaction, _):
        emp = await self._emp(interaction)
        if emp:
            logs = await self.cog.ultimos_logs(self.emp_id, 10)
            await interaction.response.edit_message(embed=embed_extrato(emp, logs), view=self)

    @discord.ui.button(label="Depositar", style=discord.ButtonStyle.success, emoji="📥", row=1)
    async def b_dep(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(ValorModal(self.cog, self.emp_id, "dep", self))

    @discord.ui.button(label="Sacar", style=discord.ButtonStyle.danger, emoji="📤", row=1)
    async def b_saq(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(ValorModal(self.cog, self.emp_id, "saq", self))

    @discord.ui.button(label="Trabalhar", style=discord.ButtonStyle.primary, emoji="🔨", row=2)
    async def b_trab(self, interaction: discord.Interaction, _):
        msg_embed = await self.cog.fazer_trabalho(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(embed=msg_embed, ephemeral=True)
        await self.atualizar_mensagem()

    @discord.ui.button(label="Pagar folha", style=discord.ButtonStyle.secondary, emoji="💸", row=2)
    async def b_folha(self, interaction: discord.Interaction, _):
        msg = await self.cog.fazer_folha_manual(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(msg, ephemeral=True)
        await self.atualizar_mensagem()

    @discord.ui.button(label="Melhorar", style=discord.ButtonStyle.success, emoji="⭐", row=2)
    async def b_up(self, interaction: discord.Interaction, _):
        msg = await self.cog.fazer_upgrade(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(msg, ephemeral=True)
        await self.atualizar_mensagem()


# ════════════════════════════════════════════════════════════════════════════
# Cog
# ════════════════════════════════════════════════════════════════════════════

SETOR_CHOICES = [
    app_commands.Choice(name=f"{v[0]} {k.capitalize()}", value=k) for k, v in SETORES.items()
]


class Empresa(commands.Cog):
    """Sistema de empresas: caixa, equipe, folha de pagamento, níveis e ranking."""

    empresa = app_commands.Group(
        name="empresa",
        description="Sistema de empresas",
        guild_only=True,
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.col: Col = None  # type: ignore
        self.logs_col: Col = None  # type: ignore
        self.rubis_col: Col = None  # type: ignore

    # ── ciclo de vida ───────────────────────────────────────────────────────
    async def cog_load(self):
        self.col = Col(empresas)
        self.logs_col = Col(empresas_logs)
        self.rubis_col = Col(economy)
        self.folha_loop.start()

    async def cog_unload(self):
        self.folha_loop.cancel()

    # ── rubis ───────────────────────────────────────────────────────────────
    async def rubis_add(self, uid: int, n: int):
        await self.rubis_col.update_one(
            {RUBIS_KEY: uid}, {"$inc": {RUBIS_FIELD: n}}, upsert=True
        )

    async def rubis_remove(self, uid: int, n: int) -> bool:
        """Remove rubis de forma atômica. False se não tiver saldo."""
        r = await self.rubis_col.update_one(
            {RUBIS_KEY: uid, RUBIS_FIELD: {"$gte": n}}, {"$inc": {RUBIS_FIELD: -n}}
        )
        return r.modified_count == 1

    # ── helpers de dados ────────────────────────────────────────────────────
    async def empresa_do_membro(self, guild_id: int, uid: int) -> Optional[dict]:
        return await self.col.find_one({"guild_id": guild_id, f"members.{uid}": {"$exists": True}})

    async def empresa_por_nome(self, guild_id: int, nome: str) -> Optional[dict]:
        return await self.col.find_one({"guild_id": guild_id, "name_lower": nome.lower().strip()})

    async def log(self, emp_id, texto: str):
        await self.logs_col.insert_one({"emp_id": emp_id, "ts": agora(), "text": texto})

    async def ultimos_logs(self, emp_id, n: int = 10) -> list[dict]:
        return await self.logs_col.find({"emp_id": emp_id}, sort=[("ts", -1)], limit=n)

    @staticmethod
    def cargo_de(emp: dict, uid: int) -> Optional[str]:
        m = emp["members"].get(str(uid))
        return m["role"] if m else None

    # ── operações compartilhadas (slash + botões) ───────────────────────────
    async def fazer_deposito(self, guild_id: int, uid: int, emp_id, valor: int) -> str:
        emp = await self.col.find_one({"_id": emp_id})
        if not emp or self.cargo_de(emp, uid) is None:
            return "❌ Você não faz parte dessa empresa."
        if not await self.rubis_remove(uid, valor):
            return "❌ Você não tem rubis suficientes."
        await self.col.update_one({"_id": emp_id}, {"$inc": {"balance": valor}})
        await self.log(emp_id, f"📥 <@{uid}> depositou {fmt(valor)}")
        return f"✅ Você depositou {money(valor)} no caixa da **{emp['name']}**."

    async def fazer_saque(self, guild_id: int, uid: int, emp_id, valor: int) -> str:
        emp = await self.col.find_one({"_id": emp_id})
        if not emp or emp["owner_id"] != uid:
            return "❌ Só o dono pode sacar do caixa."
        r = await self.col.update_one(
            {"_id": emp_id, "balance": {"$gte": valor}}, {"$inc": {"balance": -valor}}
        )
        if r.modified_count != 1:
            return "❌ O caixa não tem esse valor."
        await self.rubis_add(uid, valor)
        await self.log(emp_id, f"📤 <@{uid}> sacou {fmt(valor)}")
        return f"✅ Você sacou {money(valor)} do caixa."

    async def fazer_upgrade(self, guild_id: int, uid: int) -> str:
        emp = await self.empresa_do_membro(guild_id, uid)
        if not emp or emp["owner_id"] != uid:
            return "❌ Só o dono pode melhorar a empresa."
        prox = emp["level"] + 1
        if prox not in NIVEIS:
            return "🏆 Sua empresa já está no nível máximo!"
        custo = NIVEIS[prox][0]
        r = await self.col.update_one(
            {"_id": emp["_id"], "level": emp["level"], "balance": {"$gte": custo}},
            {"$inc": {"balance": -custo}, "$set": {"level": prox}},
        )
        if r.modified_count != 1:
            return f"❌ O caixa precisa de {money(custo)} para o nível {prox}."
        _, maxm, mult = NIVEIS[prox]
        await self.log(emp["_id"], f"⭐ Empresa evoluiu para o nível **{prox}** (-{fmt(custo)})")
        return f"⭐ **{emp['name']}** subiu para o **nível {prox}**! Equipe até {maxm} • renda x{mult:.2f}."

    async def fazer_trabalho(self, guild_id: int, uid: int) -> discord.Embed:
        emp = await self.empresa_do_membro(guild_id, uid)
        if not emp:
            return discord.Embed(description="❌ Você não trabalha em nenhuma empresa.", color=0xE74C3C)
        m = emp["members"][str(uid)]
        espera = m.get("last_work", 0) + TRABALHO_COOLDOWN - agora()
        if espera > 0:
            return discord.Embed(
                description=f"⏳ Você está cansado! Volte <t:{agora() + espera}:R>.", color=0xF1C40F
            )
        emoji, mult_setor, frases = SETORES[emp["sector"]]
        mult_nivel = NIVEIS[emp["level"]][2]
        renda = int(random.randint(*RENDA_BASE) * mult_setor * mult_nivel)
        comissao = int(renda * COMISSAO_TRABALHO)
        para_caixa = renda - comissao
        # marca o cooldown de forma atômica (evita duplo clique)
        r = await self.col.update_one(
            {"_id": emp["_id"], f"members.{uid}.last_work": m.get("last_work", 0)},
            {
                "$set": {f"members.{uid}.last_work": agora()},
                "$inc": {"balance": para_caixa, "total_revenue": renda},
            },
        )
        if r.modified_count != 1:
            return discord.Embed(description="⚠️ Tente novamente.", color=0xF1C40F)
        await self.rubis_add(uid, comissao)
        await self.log(emp["_id"], f"🔨 <@{uid}> {random.choice(frases)} (+{fmt(para_caixa)} no caixa)")
        e = discord.Embed(
            title=f"{emoji} Expediente concluído!",
            description=(
                f"Você {random.choice(frases)}.\n\n"
                f"📈 Renda gerada: {money(renda)}\n"
                f"🏢 Para o caixa: {money(para_caixa)}\n"
                f"💼 Sua comissão: {money(comissao)}"
            ),
            color=cor_empresa(emp),
        )
        return e

    async def pagar_folha(self, emp: dict) -> tuple[int, int, int]:
        """Paga os salários. Retorna (pagos, não_pagos, total_pago)."""
        pagos = nao = total = 0
        for uid, m in emp["members"].items():
            if m["role"] == "dono" or m["salary"] <= 0:
                continue
            r = await self.col.update_one(
                {"_id": emp["_id"], "balance": {"$gte": m["salary"]}},
                {"$inc": {"balance": -m["salary"]}},
            )
            if r.modified_count == 1:
                await self.rubis_add(int(uid), m["salary"])
                pagos += 1
                total += m["salary"]
            else:
                nao += 1
        await self.log(
            emp["_id"],
            f"🧾 Folha: {pagos} pago(s), {nao} sem saldo — total {fmt(total)}",
        )
        return pagos, nao, total

    async def fazer_folha_manual(self, guild_id: int, uid: int) -> str:
        emp = await self.empresa_do_membro(guild_id, uid)
        if not emp or CARGOS[self.cargo_de(emp, uid)] < CARGOS["gerente"]:
            return "❌ Só dono ou gerente podem pagar a folha."
        pagos, nao, total = await self.pagar_folha(emp)
        await self.col.update_one(
            {"_id": emp["_id"]}, {"$set": {"next_payroll": agora() + FOLHA_INTERVALO}}
        )
        extra = f"\n⚠️ {nao} funcionário(s) ficaram sem pagar (caixa insuficiente)." if nao else ""
        return f"💸 Folha paga: **{pagos}** funcionário(s) • {money(total)}.{extra}"

    # ── folha automática ────────────────────────────────────────────────────
    @tasks.loop(minutes=5)
    async def folha_loop(self):
        while True:
            # "reivindica" a empresa atomicamente para não pagar duas vezes
            emp = await self.col.find_one_and_update(
                {"auto_payroll": True, "next_payroll": {"$lte": agora()}},
                {"$set": {"next_payroll": agora() + FOLHA_INTERVALO}},
                return_document=ReturnDocument.AFTER,
            )
            if not emp:
                break
            try:
                await self.pagar_folha(emp)
            except Exception as exc:  # não derruba a task
                print(f"[empresa] erro na folha de {emp.get('name')}: {exc}")

    @folha_loop.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    # ── autocomplete ────────────────────────────────────────────────────────
    async def ac_empresas(self, interaction: discord.Interaction, atual: str):
        docs = await self.col.find({"guild_id": interaction.guild_id}, limit=100)
        atual = atual.lower()
        return [
            app_commands.Choice(name=d["name"], value=d["name"])
            for d in docs if atual in d["name_lower"]
        ][:25]

    # ════════════════════════════════════════════════════════════════════════
    # Comandos
    # ════════════════════════════════════════════════════════════════════════

    @empresa.command(name="criar", description="Abre a sua própria empresa")
    @not_banned()
    @app_commands.describe(nome="Nome da empresa (3-24 caracteres)", setor="Área de atuação")
    @app_commands.choices(setor=SETOR_CHOICES)
    async def criar(self, interaction: discord.Interaction, nome: str, setor: app_commands.Choice[str]):
        nome = nome.strip()
        if not NOME_REGEX.match(nome):
            return await interaction.response.send_message(
                "❌ Nome inválido. Use de 3 a 24 caracteres (letras, números, espaço, `- . & '`).",
                ephemeral=True,
            )
        if await self.empresa_do_membro(interaction.guild_id, interaction.user.id):
            return await interaction.response.send_message(
                "❌ Você já faz parte de uma empresa neste servidor.", ephemeral=True
            )
        if await self.empresa_por_nome(interaction.guild_id, nome):
            return await interaction.response.send_message("❌ Já existe uma empresa com esse nome.", ephemeral=True)

        if not await self.rubis_remove(interaction.user.id, CUSTO_CRIAR):
            return await interaction.response.send_message(
                f"❌ Abrir uma empresa custa {money(CUSTO_CRIAR)}.", ephemeral=True
            )
        agora_ts = agora()
        doc = {
            "guild_id": interaction.guild_id,
            "name": nome,
            "name_lower": nome.lower(),
            "owner_id": interaction.user.id,
            "sector": setor.value,
            "description": "",
            "color": COR_PADRAO,
            "level": 1,
            "balance": 0,
            "total_revenue": 0,
            "auto_payroll": True,
            "next_payroll": agora_ts + FOLHA_INTERVALO,
            "created_at": agora_ts,
            "members": {
                str(interaction.user.id): {
                    "role": "dono", "salary": 0, "joined_at": agora_ts, "last_work": 0,
                }
            },
        }
        r = await self.col.insert_one(doc)
        await self.log(r.inserted_id, f"🏁 Empresa fundada por <@{interaction.user.id}>")
        emoji = SETORES[setor.value][0]
        e = discord.Embed(
            title="🎉 Empresa fundada!",
            description=(
                f"{emoji} **{nome}** nasceu no setor de **{setor.value}**.\n\n"
                "Próximos passos:\n"
                "• `/empresa painel` — gerencie tudo\n"
                "• `/empresa contratar` — monte sua equipe\n"
                "• `/empresa trabalhar` — gere renda"
            ),
            color=COR_PADRAO,
        )
        await interaction.response.send_message(embed=e)

    @empresa.command(name="painel", description="Abre o painel da sua empresa")
    @not_banned()
    async def painel(self, interaction: discord.Interaction):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        view = PainelView(self, emp["_id"], interaction.user.id, interaction.guild)
        await interaction.response.send_message(embed=embed_info(emp, interaction.guild), view=view)
        view.message = await interaction.original_response()

    @empresa.command(name="info", description="Mostra informações de uma empresa")
    @not_banned()
    @app_commands.describe(empresa="Nome da empresa (padrão: a sua)")
    @app_commands.autocomplete(empresa=ac_empresas)
    async def info(self, interaction: discord.Interaction, empresa: Optional[str] = None):
        if empresa:
            emp = await self.empresa_por_nome(interaction.guild_id, empresa)
        else:
            emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Empresa não encontrada.", ephemeral=True)
        await interaction.response.send_message(embed=embed_info(emp, interaction.guild))

    @empresa.command(name="extrato", description="Últimas transações da sua empresa")
    @not_banned()
    async def extrato(self, interaction: discord.Interaction):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        logs = await self.ultimos_logs(emp["_id"], 15)
        await interaction.response.send_message(embed=embed_extrato(emp, logs), ephemeral=True)

    @empresa.command(name="ranking", description="Ranking das maiores empresas do servidor")
    @not_banned()
    @app_commands.describe(ordem="Critério do ranking")
    @app_commands.choices(ordem=[
        app_commands.Choice(name="💰 Caixa", value="balance"),
        app_commands.Choice(name="📈 Faturamento", value="total_revenue"),
        app_commands.Choice(name="⭐ Nível", value="level"),
    ])
    async def ranking(self, interaction: discord.Interaction, ordem: Optional[app_commands.Choice[str]] = None):
        campo = ordem.value if ordem else "total_revenue"
        docs = await self.col.find({"guild_id": interaction.guild_id}, sort=[(campo, -1)], limit=10)
        if not docs:
            return await interaction.response.send_message("Nenhuma empresa criada ainda.", ephemeral=True)
        medalhas = ["🥇", "🥈", "🥉"]
        linhas = []
        for i, d in enumerate(docs):
            pos = medalhas[i] if i < 3 else f"`#{i + 1}`"
            valor = d.get(campo, 0)
            txt = f"nível {valor}" if campo == "level" else f"{EMOJI_RUBI} {fmt(valor)}"
            linhas.append(f"{pos} {SETORES[d['sector']][0]} **{d['name']}** — {txt}")
        e = discord.Embed(title="🏆 Ranking de Empresas", description="\n".join(linhas), color=COR_PADRAO)
        await interaction.response.send_message(embed=e)

    # ── caixa ───────────────────────────────────────────────────────────────
    @empresa.command(name="depositar", description="Deposita rubis no caixa da empresa")
    @not_banned()
    @app_commands.describe(valor="Quantidade de rubis")
    async def depositar(self, interaction: discord.Interaction, valor: app_commands.Range[int, 1]):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        msg = await self.fazer_deposito(interaction.guild_id, interaction.user.id, emp["_id"], valor)
        await interaction.response.send_message(msg)

    @empresa.command(name="sacar", description="Saca rubis do caixa (só o dono)")
    @not_banned()
    @app_commands.describe(valor="Quantidade de rubis")
    async def sacar(self, interaction: discord.Interaction, valor: app_commands.Range[int, 1]):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        msg = await self.fazer_saque(interaction.guild_id, interaction.user.id, emp["_id"], valor)
        await interaction.response.send_message(msg, ephemeral=True)

    # ── equipe ──────────────────────────────────────────────────────────────
    @empresa.command(name="contratar", description="Convida alguém para a sua empresa")
    @not_banned()
    @app_commands.describe(usuario="Quem será contratado", salario="Salário diário em rubis", cargo="Cargo inicial")
    @app_commands.choices(cargo=[
        app_commands.Choice(name="👷 Funcionário", value="funcionario"),
        app_commands.Choice(name="🛡️ Gerente", value="gerente"),
    ])
    async def contratar(
        self, interaction: discord.Interaction, usuario: discord.Member,
        salario: app_commands.Range[int, 0, 1_000_000], cargo: Optional[app_commands.Choice[str]] = None,
    ):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or CARGOS[self.cargo_de(emp, interaction.user.id)] < CARGOS["gerente"]:
            return await interaction.response.send_message("❌ Só dono ou gerente podem contratar.", ephemeral=True)
        cargo_v = cargo.value if cargo else "funcionario"
        if cargo_v == "gerente" and emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono contrata gerentes.", ephemeral=True)
        if usuario.bot or usuario.id == interaction.user.id:
            return await interaction.response.send_message("❌ Alvo inválido.", ephemeral=True)
        if len(emp["members"]) >= NIVEIS[emp["level"]][1]:
            return await interaction.response.send_message(
                "❌ Limite de funcionários atingido. Melhore a empresa com `/empresa melhorar`.", ephemeral=True
            )
        if await self.empresa_do_membro(interaction.guild_id, usuario.id):
            return await interaction.response.send_message("❌ Essa pessoa já trabalha em uma empresa.", ephemeral=True)

        view = ConviteView(self, emp["_id"], usuario, cargo_v, salario)
        e = discord.Embed(
            title="📨 Proposta de emprego",
            description=(
                f"{usuario.mention}, a **{emp['name']}** quer você no time!\n\n"
                f"**Cargo:** {CARGO_NOME[cargo_v]}\n**Salário:** {money(salario)}/dia"
            ),
            color=cor_empresa(emp),
        )
        await interaction.response.send_message(content=usuario.mention, embed=e, view=view)

    @empresa.command(name="demitir", description="Demite um funcionário")
    @not_banned()
    async def demitir(self, interaction: discord.Interaction, usuario: discord.Member):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        meu = self.cargo_de(emp, interaction.user.id)
        alvo = self.cargo_de(emp, usuario.id)
        if not alvo:
            return await interaction.response.send_message("❌ Essa pessoa não é da sua empresa.", ephemeral=True)
        if CARGOS[meu] < CARGOS["gerente"] or CARGOS[meu] <= CARGOS[alvo]:
            return await interaction.response.send_message("❌ Você não tem autoridade para isso.", ephemeral=True)
        await self.col.update_one({"_id": emp["_id"]}, {"$unset": {f"members.{usuario.id}": ""}})
        await self.log(emp["_id"], f"🚪 <@{usuario.id}> foi demitido por <@{interaction.user.id}>")
        await interaction.response.send_message(f"🚪 {usuario.mention} foi demitido da **{emp['name']}**.")

    @empresa.command(name="sair", description="Pede demissão da empresa")
    @not_banned()
    async def sair(self, interaction: discord.Interaction):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        if emp["owner_id"] == interaction.user.id:
            return await interaction.response.send_message(
                "❌ Você é o dono. Use `/empresa transferir` ou `/empresa fechar`.", ephemeral=True
            )
        await self.col.update_one({"_id": emp["_id"]}, {"$unset": {f"members.{interaction.user.id}": ""}})
        await self.log(emp["_id"], f"🚪 <@{interaction.user.id}> pediu demissão")
        await interaction.response.send_message(f"👋 Você saiu da **{emp['name']}**.")

    @empresa.command(name="cargo", description="Promove ou rebaixa alguém (só o dono)")
    @not_banned()
    @app_commands.choices(cargo=[
        app_commands.Choice(name="🛡️ Gerente", value="gerente"),
        app_commands.Choice(name="👷 Funcionário", value="funcionario"),
    ])
    async def cargo(self, interaction: discord.Interaction, usuario: discord.Member, cargo: app_commands.Choice[str]):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode alterar cargos.", ephemeral=True)
        if usuario.id == interaction.user.id or not self.cargo_de(emp, usuario.id):
            return await interaction.response.send_message("❌ Alvo inválido.", ephemeral=True)
        await self.col.update_one({"_id": emp["_id"]}, {"$set": {f"members.{usuario.id}.role": cargo.value}})
        await self.log(emp["_id"], f"🔄 <@{usuario.id}> agora é **{cargo.value}**")
        await interaction.response.send_message(f"🔄 {usuario.mention} agora é {CARGO_NOME[cargo.value]}.")

    @empresa.command(name="salario", description="Altera o salário diário de alguém")
    @not_banned()
    async def salario(
        self, interaction: discord.Interaction, usuario: discord.Member,
        valor: app_commands.Range[int, 0, 1_000_000],
    ):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or CARGOS[self.cargo_de(emp, interaction.user.id)] < CARGOS["gerente"]:
            return await interaction.response.send_message("❌ Só dono ou gerente podem fazer isso.", ephemeral=True)
        alvo = self.cargo_de(emp, usuario.id)
        if not alvo or alvo == "dono":
            return await interaction.response.send_message("❌ Alvo inválido.", ephemeral=True)
        if CARGOS[alvo] >= CARGOS[self.cargo_de(emp, interaction.user.id)]:
            return await interaction.response.send_message("❌ Você não tem autoridade para isso.", ephemeral=True)
        await self.col.update_one({"_id": emp["_id"]}, {"$set": {f"members.{usuario.id}.salary": valor}})
        await self.log(emp["_id"], f"💼 Salário de <@{usuario.id}> agora é {fmt(valor)}/dia")
        await interaction.response.send_message(f"💼 Salário de {usuario.mention}: {money(valor)}/dia.")

    # ── economia ────────────────────────────────────────────────────────────
    @empresa.command(name="trabalhar", description="Trabalhe e gere renda para a empresa")
    @not_banned()
    async def trabalhar(self, interaction: discord.Interaction):
        e = await self.fazer_trabalho(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(embed=e)

    @empresa.command(name="pagar", description="Paga a folha de pagamento agora")
    @not_banned()
    async def pagar(self, interaction: discord.Interaction):
        msg = await self.fazer_folha_manual(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(msg)

    @empresa.command(name="melhorar", description="Evolui a empresa para o próximo nível")
    @not_banned()
    async def melhorar(self, interaction: discord.Interaction):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp:
            return await interaction.response.send_message("❌ Você não faz parte de nenhuma empresa.", ephemeral=True)
        prox = emp["level"] + 1
        if prox in NIVEIS:
            custo, maxm, mult = NIVEIS[prox]
            if emp["owner_id"] == interaction.user.id:
                async def go(i: discord.Interaction):
                    msg = await self.fazer_upgrade(i.guild_id, i.user.id)
                    await i.response.edit_message(content=msg, embed=None, view=None)

                e = discord.Embed(
                    title=f"⭐ Evoluir para o nível {prox}?",
                    description=(
                        f"**Custo:** {money(custo)} (do caixa)\n"
                        f"**Equipe até:** {maxm}\n**Renda:** x{mult:.2f}"
                    ),
                    color=cor_empresa(emp),
                )
                return await interaction.response.send_message(
                    embed=e, view=ConfirmarView(interaction.user.id, go), ephemeral=True
                )
        msg = await self.fazer_upgrade(interaction.guild_id, interaction.user.id)
        await interaction.response.send_message(msg, ephemeral=True)

    @empresa.command(name="pagamento_auto", description="Liga/desliga a folha automática diária")
    @not_banned()
    async def pagamento_auto(self, interaction: discord.Interaction):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode alterar isso.", ephemeral=True)
        novo = not emp.get("auto_payroll", True)
        await self.col.update_one(
            {"_id": emp["_id"]},
            {"$set": {"auto_payroll": novo, "next_payroll": agora() + FOLHA_INTERVALO}},
        )
        await interaction.response.send_message(
            f"🤖 Pagamento automático **{'ativado' if novo else 'desativado'}**.", ephemeral=True
        )

    # ── gestão ──────────────────────────────────────────────────────────────
    @empresa.command(name="renomear", description="Renomeia a empresa (só o dono)")
    @not_banned()
    async def renomear(self, interaction: discord.Interaction, nome: str):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode renomear.", ephemeral=True)
        nome = nome.strip()
        if not NOME_REGEX.match(nome):
            return await interaction.response.send_message("❌ Nome inválido.", ephemeral=True)
        existente = await self.empresa_por_nome(interaction.guild_id, nome)
        if existente and existente["_id"] != emp["_id"]:
            return await interaction.response.send_message("❌ Já existe uma empresa com esse nome.", ephemeral=True)
        await self.col.update_one({"_id": emp["_id"]}, {"$set": {"name": nome, "name_lower": nome.lower()}})
        await self.log(emp["_id"], f"✏️ Renomeada de **{emp['name']}** para **{nome}**")
        await interaction.response.send_message(f"✏️ Agora a empresa se chama **{nome}**.")

    @empresa.command(name="descricao", description="Define a descrição da empresa")
    @not_banned()
    async def descricao(self, interaction: discord.Interaction, texto: app_commands.Range[str, 1, 300]):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode alterar a descrição.", ephemeral=True)
        await self.col.update_one({"_id": emp["_id"]}, {"$set": {"description": texto}})
        await interaction.response.send_message("📝 Descrição atualizada!", ephemeral=True)

    @empresa.command(name="cor", description="Define a cor do embed da empresa (hex, ex: #7C5CFF)")
    @not_banned()
    async def cor(self, interaction: discord.Interaction, hex: str):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode alterar a cor.", ephemeral=True)
        h = hex.strip().lstrip("#")
        if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
            return await interaction.response.send_message("❌ Use um hex válido, ex: `#7C5CFF`.", ephemeral=True)
        await self.col.update_one({"_id": emp["_id"]}, {"$set": {"color": int(h, 16)}})
        await interaction.response.send_message(f"🎨 Cor atualizada para `#{h.upper()}`.", ephemeral=True)

    @empresa.command(name="transferir", description="Transfere a posse da empresa para um membro")
    @not_banned()
    async def transferir(self, interaction: discord.Interaction, usuario: discord.Member):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode transferir.", ephemeral=True)
        if usuario.id == interaction.user.id or not self.cargo_de(emp, usuario.id):
            return await interaction.response.send_message("❌ O novo dono precisa ser da equipe.", ephemeral=True)

        async def go(i: discord.Interaction):
            await self.col.update_one(
                {"_id": emp["_id"], "owner_id": interaction.user.id},
                {"$set": {
                    "owner_id": usuario.id,
                    f"members.{usuario.id}.role": "dono",
                    f"members.{usuario.id}.salary": 0,
                    f"members.{interaction.user.id}.role": "gerente",
                }},
            )
            await self.log(emp["_id"], f"👑 Posse transferida para <@{usuario.id}>")
            await i.response.edit_message(
                content=f"👑 {usuario.mention} é o novo dono da **{emp['name']}**!", embed=None, view=None
            )

        await interaction.response.send_message(
            f"Transferir a **{emp['name']}** para {usuario.mention}? Você vira gerente.",
            view=ConfirmarView(interaction.user.id, go), ephemeral=True,
        )

    @empresa.command(name="fechar", description="Encerra a empresa (o caixa vai para o dono)")
    @not_banned()
    async def fechar(self, interaction: discord.Interaction):
        emp = await self.empresa_do_membro(interaction.guild_id, interaction.user.id)
        if not emp or emp["owner_id"] != interaction.user.id:
            return await interaction.response.send_message("❌ Só o dono pode fechar a empresa.", ephemeral=True)

        async def go(i: discord.Interaction):
            atual = await self.col.find_one_and_update(
                {"_id": emp["_id"], "owner_id": i.user.id}, {"$set": {"balance": 0}},
                return_document=ReturnDocument.BEFORE,
            )
            if not atual:
                return await i.response.edit_message(content="❌ Algo mudou. Tente de novo.", view=None)
            if atual["balance"] > 0:
                await self.rubis_add(i.user.id, atual["balance"])
            await self.col.delete_one({"_id": emp["_id"]})
            await self.logs_col.delete_many({"emp_id": emp["_id"]})
            await i.response.edit_message(
                content=f"🏚️ **{emp['name']}** foi encerrada. {fmt(atual['balance'])} rubis do caixa voltaram pra você.",
                embed=None, view=None,
            )

        await interaction.response.send_message(
            f"⚠️ Fechar **{emp['name']}**? Isso demite todos e **não pode ser desfeito**.",
            view=ConfirmarView(interaction.user.id, go), ephemeral=True,
        )

    # ── erros ───────────────────────────────────────────────────────────────
    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        msg = "❌ Algo deu errado no sistema de empresas. Tente novamente."
        print(f"[empresa] erro: {error!r}")
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Empresa(bot))
