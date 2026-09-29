"""
Cog: Moderação por IA
Comandos: /iamod ativar | desativar | configurar | armadilha | verificar
"""

import os
import re
import json
import aiohttp
from datetime import datetime, timezone, timedelta

import discord
from discord.ext import commands
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.vip_decorator import is_server_premium
from utils.db import (
    ia_mod_config,
    ia_mod_warns,
    ia_mod_traps,
)

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────

URL_REGEX = re.compile(
    r"(https?://[^\s]+|discord\.gg/[^\s]+|www\.[^\s]+)",
    re.IGNORECASE,
)

PUNICAO_OPCOES = {
    "mute":   "🔇 Silenciar (timeout)",
    "kick":   "👢 Expulsar",
    "ban":    "🔨 Banir",
    "nenhum": "✅ Apenas registrar aviso",
}

# ─────────────────────────────────────────────────────────────────────────────
# PREMIUM — todo recurso de IA de servidor exige Premium de Servidor
# ─────────────────────────────────────────────────────────────────────────────

MSG_SEM_PREMIUM = (
    "💎 Este recurso de **IA** é exclusivo do **Premium de Servidor**.\n"
    "Um membro com Premium pessoal pode liberar este servidor com `/vip servidor ativar` "
    "ou pela aba **Premium** da dashboard."
)


async def _exigir_premium_servidor(ctx: commands.Context) -> bool:
    """True se o servidor tem Premium. Se não tiver, avisa e retorna False
    (sem levantar CheckFailure, pra não disparar o ERR-010 do error_handler)."""
    if ctx.guild and await is_server_premium(ctx.guild.id):
        return True
    await ctx.reply(MSG_SEM_PREMIUM, ephemeral=True, mention_author=False)
    return False


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS DE IA
# ─────────────────────────────────────────────────────────────────────────────

async def _chamar_ia(mensagens_api: list[dict]) -> dict:
    """
    Chama a API de IA (Groq prioritário, depois OpenAI).
    Retorna {"safe": bool, "reason": str, "score": float}
    """
    groq_key  = os.getenv("GROQ_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")

    if groq_key:
        base_url = "https://api.groq.com/openai/v1/chat/completions"
        model    = "openai/gpt-oss-120b"
        api_key  = groq_key
    elif openai_key:
        base_url = "https://api.openai.com/v1/chat/completions"
        model    = "gpt-4o-mini"
        api_key  = openai_key
    else:
        return {"safe": True, "reason": "Sem chave de IA configurada.", "score": 0.0}

    payload = {
        "model": model,
        "messages": mensagens_api,
        "temperature": 0.1,
        "max_tokens": 200,
        "response_format": {"type": "json_object"},
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(base_url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return {"safe": True, "reason": "Erro na API de IA.", "score": 0.0}
                data = await resp.json()
                content = data["choices"][0]["message"]["content"]
                result  = json.loads(content)
                return {
                    "safe":   bool(result.get("safe", True)),
                    "reason": str(result.get("reason", "")),
                    "score":  float(result.get("score", 0.0)),
                }
    except Exception:
        return {"safe": True, "reason": "Falha ao conectar com a IA.", "score": 0.0}


def _system_prompt_moderacao(prompt_extra: str) -> str:
    base = (
        "Você é um moderador de servidor Discord. Analise a mensagem a seguir e responda "
        "EXCLUSIVAMENTE em JSON com o formato: {\"safe\": true/false, \"reason\": \"motivo\", \"score\": 0.0-1.0}. "
        "- safe: false se a mensagem contiver conteúdo inadequado (hate speech, assédio, spam, "
        "conteúdo sexual explícito, ameaças, doxxing, discriminação, etc.).\n"
        "- reason: motivo breve em português (máx 100 chars).\n"
        "- score: probabilidade de violação (0.0 = seguro, 1.0 = violação clara)."
    )
    if prompt_extra and prompt_extra.strip():
        base += f"\n\nInstruções extras do servidor:\n{prompt_extra.strip()}"
    return base


def _system_prompt_resumo() -> str:
    return (
        "Você é um assistente de moderação de servidor Discord. "
        "Vou te enviar o histórico de mensagens de um canal. "
        "Responda EXCLUSIVAMENTE em JSON com o formato: "
        "{\"resumo\": \"resumo geral\", \"alertas\": [\"alerta1\", \"alerta2\"], "
        "\"usuarios_suspeitos\": [\"user1\"], \"clima\": \"positivo/neutro/negativo\"}. "
        "Escreva tudo em português. Seja conciso e preciso."
    )


# ─────────────────────────────────────────────────────────────────────────────
# HELPER DE PUNIÇÃO
# ─────────────────────────────────────────────────────────────────────────────

async def _aplicar_punicao(guild: discord.Guild, membro: discord.Member, tipo: str, motivo: str, mute_minutos: int = 60) -> str:
    """Aplica a punição e retorna string descritiva da ação."""
    try:
        if tipo == "mute":
            duracao = timedelta(minutes=mute_minutos)
            await membro.timeout(duracao, reason=motivo)
            return f"silenciado por {mute_minutos} minutos"
        elif tipo == "kick":
            await membro.kick(reason=motivo)
            return "expulso do servidor"
        elif tipo == "ban":
            await membro.ban(reason=motivo, delete_message_days=0)
            return "banido do servidor"
        else:
            return "aviso registrado"
    except discord.Forbidden:
        return "punição falhou (sem permissão)"
    except Exception:
        return "punição falhou (erro interno)"


async def _get_ou_criar_warns(guild_id: int, user_id: int) -> dict:
    doc = await ia_mod_warns.find_one({"guild_id": guild_id, "user_id": user_id})
    if not doc:
        doc = {"guild_id": guild_id, "user_id": user_id, "warns": 0, "historico": []}
    return doc


async def _adicionar_warn(guild_id: int, user_id: int, motivo: str) -> int:
    """Adiciona 1 warn e retorna o total de warns."""
    entrada = {"motivo": motivo, "timestamp": datetime.now(timezone.utc).isoformat()}
    await ia_mod_warns.update_one(
        {"guild_id": guild_id, "user_id": user_id},
        {
            "$inc": {"warns": 1},
            "$push": {"historico": {"$each": [entrada], "$slice": -50}},
        },
        upsert=True,
    )
    doc = await ia_mod_warns.find_one({"guild_id": guild_id, "user_id": user_id})
    return doc["warns"]


# ─────────────────────────────────────────────────────────────────────────────
# MODAIS
# ─────────────────────────────────────────────────────────────────────────────

class ModalPrompt(discord.ui.Modal, title="Prompt Personalizado"):
    prompt = discord.ui.TextInput(
        label="Instruções para a IA",
        placeholder="Ex.: Bloquear linguagem ofensiva em relação a jogos...",
        style=discord.TextStyle.paragraph,
        max_length=4000,
        required=False,
    )

    def __init__(self, config_atual: str):
        super().__init__()
        self.prompt.default = config_atual or ""

    async def on_submit(self, interaction: discord.Interaction):
        await ia_mod_config.update_one(
            {"guild_id": interaction.guild_id},
            {"$set": {"prompt_personalizado": self.prompt.value}},
            upsert=True,
        )
        await interaction.response.send_message(
            "✅ Prompt personalizado salvo com sucesso!",
            ephemeral=True,
        )


class ModalPunicoes(discord.ui.Modal, title="Configurar Punições"):
    warn1 = discord.ui.TextInput(
        label="Punição no 1º aviso",
        placeholder="mute / kick / ban / nenhum",
        max_length=10,
        default="mute",
    )
    warn_max = discord.ui.TextInput(
        label="Total de avisos até punição máxima",
        placeholder="Ex.: 3",
        max_length=2,
        default="3",
    )
    punicao_max = discord.ui.TextInput(
        label="Punição máxima (ao atingir o limite)",
        placeholder="mute / kick / ban",
        max_length=10,
        default="ban",
    )
    mute_duracao = discord.ui.TextInput(
        label="Duração do mute (em minutos)",
        placeholder="Ex.: 60",
        max_length=6,
        default="60",
    )

    def __init__(self, config: dict):
        super().__init__()
        punicoes = config.get("punicoes", {})
        self.warn1.default     = punicoes.get("warn_1", "mute")
        self.warn_max.default  = str(punicoes.get("limite", 3))
        self.punicao_max.default = punicoes.get("punicao_limite", "ban")
        self.mute_duracao.default = str(config.get("mute_duracao", 60))

    async def on_submit(self, interaction: discord.Interaction):
        tipo1 = self.warn1.value.strip().lower()
        tipo_max = self.punicao_max.value.strip().lower()

        if tipo1 not in PUNICAO_OPCOES:
            return await interaction.response.send_message(
                f"❌ Tipo inválido: `{tipo1}`. Use: mute, kick, ban, nenhum.", ephemeral=True
            )
        if tipo_max not in ("mute", "kick", "ban"):
            return await interaction.response.send_message(
                f"❌ Tipo máximo inválido: `{tipo_max}`. Use: mute, kick, ban.", ephemeral=True
            )

        try:
            limite = max(1, int(self.warn_max.value.strip()))
        except ValueError:
            limite = 3

        try:
            mute_dur = max(1, int(self.mute_duracao.value.strip()))
        except ValueError:
            mute_dur = 60

        await ia_mod_config.update_one(
            {"guild_id": interaction.guild_id},
            {
                "$set": {
                    "punicoes.warn_1": tipo1,
                    "punicoes.limite": limite,
                    "punicoes.punicao_limite": tipo_max,
                    "mute_duracao": mute_dur,
                }
            },
            upsert=True,
        )
        await interaction.response.send_message(
            f"✅ Punições configuradas!\n"
            f"• 1º aviso: **{PUNICAO_OPCOES[tipo1]}**\n"
            f"• Ao atingir **{limite}** avisos: **{PUNICAO_OPCOES[tipo_max]}**\n"
            f"• Duração do mute: **{mute_dur} min**",
            ephemeral=True,
        )


class ModalCriacaoConta(discord.ui.Modal, title="Conta Nova — Verificação"):
    dias = discord.ui.TextInput(
        label="Mínimo de dias da conta para entrar",
        placeholder="Ex.: 7  (0 = desativar verificação)",
        max_length=5,
        default="7",
    )
    punicao = discord.ui.TextInput(
        label="Punição para conta nova",
        placeholder="mute / kick / ban",
        max_length=10,
        default="kick",
    )

    def __init__(self, config: dict):
        super().__init__()
        cc = config.get("criacao_conta", {})
        self.dias.default    = str(cc.get("dias", 7))
        self.punicao.default = cc.get("punicao", "kick")

    async def on_submit(self, interaction: discord.Interaction):
        tipo = self.punicao.value.strip().lower()
        if tipo not in ("mute", "kick", "ban"):
            return await interaction.response.send_message(
                f"❌ Tipo inválido: `{tipo}`. Use: mute, kick, ban.", ephemeral=True
            )

        try:
            dias_val = max(0, int(self.dias.value.strip()))
        except ValueError:
            dias_val = 7

        ativo = dias_val > 0

        await ia_mod_config.update_one(
            {"guild_id": interaction.guild_id},
            {
                "$set": {
                    "criacao_conta.ativo": ativo,
                    "criacao_conta.dias": dias_val,
                    "criacao_conta.punicao": tipo,
                }
            },
            upsert=True,
        )

        if ativo:
            await interaction.response.send_message(
                f"✅ Verificação de conta ativa!\n"
                f"• Contas com menos de **{dias_val} dias**: **{PUNICAO_OPCOES[tipo]}**",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "✅ Verificação de conta **desativada** (dias = 0).",
                ephemeral=True,
            )


class ModalArmadilha(discord.ui.Modal, title="Configurar Canal Armadilha"):
    punicao = discord.ui.TextInput(
        label="Punição ao enviar mensagem no canal",
        placeholder="mute / kick / ban",
        max_length=10,
        default="ban",
    )
    mute_minutos = discord.ui.TextInput(
        label="Duração do mute (se aplicável, em minutos)",
        placeholder="Ex.: 1440",
        max_length=6,
        default="1440",
    )
    motivo = discord.ui.TextInput(
        label="Motivo da punição",
        placeholder="Enviou mensagem em canal restrito.",
        max_length=200,
        default="Mensagem em canal armadilha.",
    )
    prompt_extra = discord.ui.TextInput(
        label="Prompt extra para IA (opcional)",
        placeholder="A IA analisará a mensagem antes de punir. Deixe em branco para punir sempre.",
        style=discord.TextStyle.paragraph,
        max_length=500,
        required=False,
    )

    def __init__(self, channel: discord.TextChannel, trap_atual: dict | None):
        super().__init__()
        self._channel = channel
        if trap_atual:
            self.punicao.default     = trap_atual.get("punicao", "ban")
            self.mute_minutos.default = str(trap_atual.get("mute_minutos", 1440))
            self.motivo.default      = trap_atual.get("motivo", "Mensagem em canal armadilha.")
            self.prompt_extra.default = trap_atual.get("prompt_extra", "")

    async def on_submit(self, interaction: discord.Interaction):
        tipo = self.punicao.value.strip().lower()
        if tipo not in ("mute", "kick", "ban"):
            return await interaction.response.send_message(
                f"❌ Tipo inválido: `{tipo}`. Use: mute, kick, ban.", ephemeral=True
            )

        try:
            dur = max(1, int(self.mute_minutos.value.strip()))
        except ValueError:
            dur = 1440

        await ia_mod_traps.update_one(
            {"guild_id": interaction.guild_id, "channel_id": self._channel.id},
            {
                "$set": {
                    "guild_id":     interaction.guild_id,
                    "channel_id":   self._channel.id,
                    "punicao":      tipo,
                    "mute_minutos": dur,
                    "motivo":       self.motivo.value.strip() or "Mensagem em canal armadilha.",
                    "prompt_extra": self.prompt_extra.value.strip(),
                    "ativo":        True,
                }
            },
            upsert=True,
        )
        usar_ia = "Sim" if self.prompt_extra.value.strip() else "Não (punir sempre)"
        await interaction.response.send_message(
            f"✅ Canal {self._channel.mention} configurado como **armadilha**!\n"
            f"• Punição: **{PUNICAO_OPCOES[tipo]}**\n"
            f"• Motivo: `{self.motivo.value.strip()}`\n"
            f"• Verificar com IA antes de punir: **{usar_ia}**",
            ephemeral=True,
        )


# ─────────────────────────────────────────────────────────────────────────────
# VIEW DE CONFIGURAÇÃO (Components V2 — Container)
# ─────────────────────────────────────────────────────────────────────────────

def _build_config_embed(config: dict) -> discord.Embed:
    """Constrói o embed principal do painel de configuração."""
    ativo      = config.get("ativo", False)
    bloq_links = config.get("bloqueador_links", False)
    prompt     = config.get("prompt_personalizado", "") or "*Padrão*"
    punicoes   = config.get("punicoes", {})
    cc         = config.get("criacao_conta", {})
    mute_dur   = config.get("mute_duracao", 60)

    warn_1     = punicoes.get("warn_1", "mute")
    limite     = punicoes.get("limite", 3)
    p_limite   = punicoes.get("punicao_limite", "ban")

    cc_ativo   = cc.get("ativo", False)
    cc_dias    = cc.get("dias", 7)
    cc_pun     = cc.get("punicao", "kick")

    embed = discord.Embed(
        title="⚙️ Moderação por IA — Configurações",
        color=0x5865F2,
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text="Use os botões abaixo para editar cada seção.")

    # ── Status ──
    embed.add_field(
        name="🔘 Status",
        value=f"{'🟢 Ativada' if ativo else '🔴 Desativada'}",
        inline=True,
    )

    # ── Bloqueador de Links ──
    embed.add_field(
        name="🔗 Bloqueador de Links",
        value=f"{'🟢 Ativo' if bloq_links else '🔴 Inativo'}\n*(admins com Gerenciar Servidor podem enviar links)*",
        inline=True,
    )

    embed.add_field(name="\u200b", value="\u200b", inline=True)  # spacer

    # ── Prompt ──
    preview_prompt = (prompt[:120] + "…") if len(prompt) > 120 else prompt
    embed.add_field(
        name="🧠 Prompt Personalizado",
        value=f"```{preview_prompt}```",
        inline=False,
    )

    # ── Punições ──
    embed.add_field(
        name="⚖️ Punições",
        value=(
            f"• **1º aviso:** {PUNICAO_OPCOES.get(warn_1, warn_1)}\n"
            f"• **Ao atingir {limite} avisos:** {PUNICAO_OPCOES.get(p_limite, p_limite)}\n"
            f"• **Duração do mute:** {mute_dur} minutos"
        ),
        inline=True,
    )

    # ── Criação de conta ──
    embed.add_field(
        name="📅 Verificação de Conta Nova",
        value=(
            f"{'🟢 Ativa' if cc_ativo else '🔴 Inativa'}\n"
            + (f"• Mínimo: **{cc_dias} dias**\n• Punição: **{PUNICAO_OPCOES.get(cc_pun, cc_pun)}**" if cc_ativo else "")
        ),
        inline=True,
    )

    return embed


class ConfigView(CrystalView):
    """View persistente do painel de configuração de IA."""

    def __init__(self, config: dict):
        super().__init__(timeout=300)
        self._config = config
        self._setup_link_button()

    def _setup_link_button(self):
        """Atualiza o label do botão de links conforme config."""
        ativo = self._config.get("bloqueador_links", False)
        for item in self.children:
            if getattr(item, "custom_id", None) == "toggle_links":
                item.label = "🔗 Desativar Bloqueio de Links" if ativo else "🔗 Ativar Bloqueio de Links"
                item.style = discord.ButtonStyle.danger if ativo else discord.ButtonStyle.success
                break

    # ── Botão: Prompt ──
    @discord.ui.button(label="🧠 Editar Prompt", style=discord.ButtonStyle.primary, row=0)
    async def btn_prompt(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await is_server_premium(interaction.guild_id):
            return await interaction.response.send_message(MSG_SEM_PREMIUM, ephemeral=True)
        modal = ModalPrompt(self._config.get("prompt_personalizado", ""))
        # O modal cuida da própria resposta; o painel atualiza ao reabrir.
        await interaction.response.send_modal(modal)

    # ── Botão: Toggle Links ──
    @discord.ui.button(label="🔗 Ativar Bloqueio de Links", style=discord.ButtonStyle.success, custom_id="toggle_links", row=0)
    async def btn_links(self, interaction: discord.Interaction, button: discord.ui.Button):
        atual = self._config.get("bloqueador_links", False)
        novo  = not atual
        await ia_mod_config.update_one(
            {"guild_id": interaction.guild_id},
            {"$set": {"bloqueador_links": novo}},
            upsert=True,
        )
        self._config["bloqueador_links"] = novo
        # Atualiza o label/estilo do botão e a embed em uma única edição
        self._setup_link_button()
        estado = "ativado" if novo else "desativado"
        await interaction.response.edit_message(
            content=f"{'🟢' if novo else '🔴'} Bloqueador de links **{estado}**!",
            embed=_build_config_embed(self._config),
            view=self,
        )

    # ── Botão: Punições ──
    @discord.ui.button(label="⚖️ Punições", style=discord.ButtonStyle.secondary, row=1)
    async def btn_punicoes(self, interaction: discord.Interaction, button: discord.ui.Button):
        modal = ModalPunicoes(self._config)
        await interaction.response.send_modal(modal)

    # ── Botão: Criação de conta ──
    @discord.ui.button(label="📅 Conta Nova", style=discord.ButtonStyle.secondary, row=1)
    async def btn_conta(self, interaction: discord.Interaction, button: discord.ui.Button):
        modal = ModalCriacaoConta(self._config)
        await interaction.response.send_modal(modal)

    # ── Botão: Fechar ──
    @discord.ui.button(label="✖ Fechar", style=discord.ButtonStyle.danger, row=1)
    async def btn_fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await interaction.message.delete()
        self.stop()


# ─────────────────────────────────────────────────────────────────────────────
# VIEW DE ARMADILHA
# ─────────────────────────────────────────────────────────────────────────────

class ArmadilhaView(CrystalView):
    def __init__(self, guild: discord.Guild, canais_trap: list[dict]):
        super().__init__(timeout=120)
        self._guild = guild
        self._canais = canais_trap

        # Select para remover/ver traps
        if canais_trap:
            opts = []
            for t in canais_trap[:25]:
                ch = guild.get_channel(t["channel_id"])
                nome = ch.name if ch else f"Canal {t['channel_id']}"
                pun  = t.get("punicao", "ban")
                opts.append(discord.SelectOption(
                    label=f"#{nome}",
                    value=str(t["channel_id"]),
                    description=f"Punição: {pun} | Clique para remover",
                    emoji="🪤",
                ))
            self.select_remover.options = opts
        else:
            self.remove_item(self.select_remover)

    @discord.ui.select(placeholder="🗑️ Selecione um canal para remover da armadilha...", row=0)
    async def select_remover(self, interaction: discord.Interaction, select: discord.ui.Select):
        ch_id = int(select.values[0])
        await ia_mod_traps.delete_one({"guild_id": interaction.guild_id, "channel_id": ch_id})
        ch = interaction.guild.get_channel(ch_id)
        nome = ch.mention if ch else f"`{ch_id}`"
        await interaction.response.send_message(
            f"🗑️ Canal {nome} removido das armadilhas.",
            ephemeral=True,
        )


# ─────────────────────────────────────────────────────────────────────────────
# COG PRINCIPAL
# ─────────────────────────────────────────────────────────────────────────────

class IAModeracao(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── Subgrupo hybrid ──────────────────────────────────────────────────────

    @commands.hybrid_group(
        name="iamod",
        description="「 IA 」Gerencia o sistema de moderação por inteligência artificial.",
        invoke_without_command=True,
        with_app_command=True,
    )
    @not_banned()
    async def iamod(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🤖 Moderação por IA",
            description=(
                "Use os subcomandos abaixo para gerenciar a moderação automática.\n\n"
                "`/iamod ativar` — Ativa a IA de moderação\n"
                "`/iamod desativar` — Desativa a IA de moderação\n"
                "`/iamod configurar` — Abre o painel de configurações\n"
                "`/iamod armadilha` — Gerencia canais armadilha\n"
                "`/iamod verificar` — Analisa o histórico do canal"
            ),
            color=0x5865F2,
        )
        await ctx.reply(embed=embed, ephemeral=True)

    # ── /iamod ativar ────────────────────────────────────────────────────────

    @iamod.command(
        name="ativar",
        description="「 IA 」Ativa a moderação automática por IA neste servidor.",
    )
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def iamod_ativar(self, ctx: commands.Context):
        await ia_mod_config.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"ativo": True}},
            upsert=True,
        )
        embed = discord.Embed(
            title="🟢 Moderação por IA — Ativada",
            description=(
                "A moderação agora está ativa neste servidor.\n\n"
                "Use `/iamod configurar` para personalizar as regras e punições."
                + (
                    "" if await is_server_premium(ctx.guild.id) else
                    "\n\n💎 A **análise de mensagens por IA** é exclusiva do **Premium de Servidor**. "
                    "Sem ele, ficam ativos o bloqueio de links e a checagem de conta nova."
                )
            ),
            color=discord.Color.green(),
        )
        embed.set_footer(text="Crystal IA Mod")
        await ctx.reply(embed=embed, ephemeral=True)

    # ── /iamod desativar ─────────────────────────────────────────────────────

    @iamod.command(
        name="desativar",
        description="「 IA 」Desativa a moderação automática por IA neste servidor.",
    )
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def iamod_desativar(self, ctx: commands.Context):
        await ia_mod_config.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"ativo": False}},
            upsert=True,
        )
        embed = discord.Embed(
            title="🔴 Moderação por IA — Desativada",
            description="A IA não irá mais monitorar as mensagens deste servidor.",
            color=discord.Color.red(),
        )
        embed.set_footer(text="Crystal IA Mod")
        await ctx.reply(embed=embed, ephemeral=True)

    # ── /iamod configurar ────────────────────────────────────────────────────

    @iamod.command(
        name="configurar",
        description="「 IA 」Abre o painel interativo de configuração da moderação por IA.",
    )
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def iamod_configurar(self, ctx: commands.Context):
        await ctx.defer(ephemeral=True)

        config = await ia_mod_config.find_one({"guild_id": ctx.guild.id}) or {}

        # Garantir valores padrão caso a config ainda não exista
        defaults = {
            "ativo": False,
            "bloqueador_links": False,
            "prompt_personalizado": "",
            "punicoes": {"warn_1": "mute", "limite": 3, "punicao_limite": "ban"},
            "mute_duracao": 60,
            "criacao_conta": {"ativo": False, "dias": 7, "punicao": "kick"},
        }
        for k, v in defaults.items():
            config.setdefault(k, v)

        embed = _build_config_embed(config)
        view  = ConfigView(config)

        await ctx.reply(embed=embed, view=view, ephemeral=True)

    # ── /iamod armadilha ─────────────────────────────────────────────────────

    @iamod.command(
        name="armadilha",
        description="「 IA 」Configure canais armadilha que punem automaticamente quem enviar mensagens.",
    )
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(canal="Canal que será configurado como armadilha")
    async def iamod_armadilha(
        self,
        ctx: commands.Context,
        canal: discord.TextChannel | None = None,
    ):
        # /iamod armadilha é liberado sem Premium (as demais funções de IA Mod exigem)

        # ── Caso 1: canal passado via slash → enviar modal ANTES de qualquer defer ──
        if canal is not None and ctx.interaction is not None:
            trap_atual = await ia_mod_traps.find_one(
                {"guild_id": ctx.guild.id, "channel_id": canal.id}
            )
            modal = ModalArmadilha(canal, trap_atual)
            await ctx.interaction.response.send_modal(modal)
            return

        # ── Caso 2: prefixo com canal → informar que é slash-only para modais ──
        if canal is not None:
            return await ctx.reply(
                "⚠️ Use o comando como slash (`/iamod armadilha #canal`) para configurar o canal.",
                ephemeral=True,
            )

        # ── Caso 3: sem canal → listar armadilhas existentes ──
        await ctx.defer(ephemeral=True)

        cursor      = ia_mod_traps.find({"guild_id": ctx.guild.id})
        canais_trap = await cursor.to_list(length=50)

        if not canais_trap:
            embed = discord.Embed(
                title="🪤 Canais Armadilha",
                description=(
                    "Nenhum canal armadilha configurado.\n\n"
                    "Use `/iamod armadilha #canal` para adicionar um."
                ),
                color=0xFFA500,
            )
            return await ctx.reply(embed=embed, ephemeral=True)

        linhas = []
        for t in canais_trap:
            ch = ctx.guild.get_channel(t["channel_id"])
            nome = ch.mention if ch else f"`{t['channel_id']}`"
            pun  = PUNICAO_OPCOES.get(t.get("punicao", "ban"), t.get("punicao", "ban"))
            usa_ia = "🤖 IA" if t.get("prompt_extra") else "⚡ Sempre"
            linhas.append(f"• {nome} → {pun} | {usa_ia}")

        embed = discord.Embed(
            title="🪤 Canais Armadilha",
            description="\n".join(linhas),
            color=0xFFA500,
        )
        embed.set_footer(text="Selecione um canal no menu abaixo para remover.")
        view = ArmadilhaView(ctx.guild, canais_trap)
        await ctx.reply(embed=embed, view=view, ephemeral=True)

    # ── /iamod verificar ─────────────────────────────────────────────────────

    @iamod.command(
        name="verificar",
        description="「 IA 」Analisa o histórico de mensagens do canal e envia um resumo.",
    )
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(
        quantidade="Quantidade de mensagens a analisar (padrão: 50, máximo: 200)",
        canal="Canal a analisar (padrão: canal atual)",
    )
    async def iamod_verificar(
        self,
        ctx: commands.Context,
        quantidade: int = 50,
        canal: discord.TextChannel | None = None,
    ):
        if not await _exigir_premium_servidor(ctx):
            return

        await ctx.defer(ephemeral=True)

        quantidade = max(5, min(200, quantidade))
        alvo = canal or ctx.channel

        # Coletar mensagens
        msgs = []
        async for msg in alvo.history(limit=quantidade, oldest_first=False):
            if msg.author.bot:
                continue
            msgs.append(msg)

        msgs.reverse()  # cronológico

        if not msgs:
            return await ctx.reply(
                "❌ Nenhuma mensagem encontrada para analisar.", ephemeral=True
            )

        # Montar histórico para a IA
        historico_txt = "\n".join(
            f"[{m.author.display_name}] {m.content[:300]}"
            for m in msgs if m.content
        )

        if not historico_txt.strip():
            return await ctx.reply(
                "❌ As mensagens encontradas não possuem conteúdo de texto.", ephemeral=True
            )

        # Chamar IA
        ia_msgs = [
            {"role": "system", "content": _system_prompt_resumo()},
            {"role": "user",   "content": f"Analise o seguinte histórico do canal #{alvo.name}:\n\n{historico_txt[:6000]}"},
        ]
        resultado = await _chamar_ia(ia_msgs)

        # resultado aqui é {"safe", "reason", "score"} mas o resumo usa formato diferente
        # Vamos tratar: se vier no formato de moderação, adaptar; se vier no formato de resumo, usar direto
        # Rechamar com parse de JSON bruto
        groq_key   = os.getenv("GROQ_API_KEY")
        openai_key = os.getenv("OPENAI_API_KEY")

        if not groq_key and not openai_key:
            return await ctx.reply(
                "❌ Nenhuma chave de API de IA configurada (`GROQ_API_KEY` ou `OPENAI_API_KEY`).",
                ephemeral=True,
            )

        if groq_key:
            base_url = "https://api.groq.com/openai/v1/chat/completions"
            model    = "llama3-70b-8192"
            api_key  = groq_key
        else:
            base_url = "https://api.openai.com/v1/chat/completions"
            model    = "gpt-4o-mini"
            api_key  = openai_key

        payload = {
            "model": model,
            "messages": ia_msgs,
            "temperature": 0.2,
            "max_tokens": 500,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

        resumo_data = {}
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(base_url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        content = data["choices"][0]["message"]["content"]
                        resumo_data = json.loads(content)
        except Exception:
            resumo_data = {}

        resumo          = resumo_data.get("resumo", "Não foi possível gerar um resumo.")
        alertas         = resumo_data.get("alertas", [])
        usuarios_sus    = resumo_data.get("usuarios_suspeitos", [])
        clima           = resumo_data.get("clima", "neutro")

        clima_emoji = {"positivo": "😊", "negativo": "😡", "neutro": "😐"}.get(clima, "😐")

        embed = discord.Embed(
            title=f"🔍 Análise de #{alvo.name}",
            description=resumo,
            color=0x5865F2,
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(
            name="📊 Clima do Canal",
            value=f"{clima_emoji} {clima.capitalize()}",
            inline=True,
        )
        embed.add_field(
            name="📨 Mensagens Analisadas",
            value=str(len(msgs)),
            inline=True,
        )

        if alertas:
            embed.add_field(
                name="⚠️ Alertas Encontrados",
                value="\n".join(f"• {a}" for a in alertas[:10]),
                inline=False,
            )
        if usuarios_sus:
            embed.add_field(
                name="🚨 Usuários Suspeitos",
                value="\n".join(f"• {u}" for u in usuarios_sus[:10]),
                inline=False,
            )

        embed.set_footer(text=f"Analisado por Crystal IA Mod • Solicitado por {ctx.author.display_name}")
        await ctx.reply(embed=embed, ephemeral=True)

    # ─────────────────────────────────────────────────────────────────────────
    # LISTENER: on_member_join — verificação de conta nova
    # ─────────────────────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return

        config = await ia_mod_config.find_one({"guild_id": member.guild.id})
        if not config or not config.get("ativo", False):
            return

        cc = config.get("criacao_conta", {})
        if not cc.get("ativo", False):
            return

        dias_min   = cc.get("dias", 7)
        tipo_pun   = cc.get("punicao", "kick")
        mute_dur   = config.get("mute_duracao", 60)
        guild      = member.guild

        conta_idade = (datetime.now(timezone.utc) - member.created_at).days

        if conta_idade < dias_min:
            motivo = f"Conta criada há {conta_idade} dias (mínimo: {dias_min} dias)."
            resultado = await _aplicar_punicao(guild, member, tipo_pun, motivo, mute_dur)

            # Log
            await self._enviar_log(
                guild,
                titulo="📅 Conta Nova Bloqueada",
                descricao=(
                    f"**Membro:** {member.mention} (`{member.id}`)\n"
                    f"**Conta criada:** {conta_idade} dias atrás\n"
                    f"**Mínimo:** {dias_min} dias\n"
                    f"**Ação:** {resultado}"
                ),
                cor=discord.Color.orange(),
            )

    # ─────────────────────────────────────────────────────────────────────────
    # LISTENER: on_message — moderação e canais armadilha
    # ─────────────────────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        if not message.guild:
            return
        if not isinstance(message.author, discord.Member):
            return

        guild_id = message.guild.id

        # ── 1. Canal armadilha ────────────────────────────────────────────────
        trap = await ia_mod_traps.find_one(
            {"guild_id": guild_id, "channel_id": message.channel.id, "ativo": True}
        )
        if trap:
            deve_punir = True

            # Se tiver prompt extra, a IA decide se deve punir
            if trap.get("prompt_extra"):
                ia_msgs = [
                    {"role": "system", "content": _system_prompt_moderacao(trap["prompt_extra"])},
                    {"role": "user",   "content": message.content or "[mensagem sem texto]"},
                ]
                analise = await _chamar_ia(ia_msgs)
                deve_punir = not analise.get("safe", True)

            if deve_punir:
                motivo  = trap.get("motivo", "Mensagem em canal armadilha.")
                tipo    = trap.get("punicao", "ban")
                dur     = trap.get("mute_minutos", 1440)
                resultado = await _aplicar_punicao(message.guild, message.author, tipo, motivo, dur)

                try:
                    await message.delete()
                except Exception:
                    pass

                await self._enviar_log(
                    message.guild,
                    titulo="🪤 Canal Armadilha Ativado",
                    descricao=(
                        f"**Usuário:** {message.author.mention} (`{message.author.id}`)\n"
                        f"**Canal:** {message.channel.mention}\n"
                        f"**Ação:** {resultado}\n"
                        f"**Conteúdo:** {message.content[:200] or '*[sem texto]*'}"
                    ),
                    cor=discord.Color.dark_red(),
                )
                return  # Não continuar com as outras verificações

        # ── 2. Verificar se mod IA está ativa ────────────────────────────────
        config = await ia_mod_config.find_one({"guild_id": guild_id})
        if not config or not config.get("ativo", False):
            return

        conteudo = message.content.strip()
        if not conteudo:
            return

        # ── 3. Bloqueador de links ────────────────────────────────────────────
        if config.get("bloqueador_links", False):
            tem_link = bool(URL_REGEX.search(conteudo))
            pode_enviar_link = message.author.guild_permissions.manage_guild

            if tem_link and not pode_enviar_link:
                try:
                    await message.delete()
                except Exception:
                    pass

                total_warns = await _adicionar_warn(guild_id, message.author.id, "Envio de link não autorizado.")
                await self._processar_punicao(message, config, total_warns, "Envio de link não autorizado.")
                return

        # ── 4. Análise de conteúdo pela IA (única etapa que exige Premium) ───
        if not await is_server_premium(guild_id):
            return

        prompt_extra = config.get("prompt_personalizado", "")
        ia_msgs = [
            {"role": "system", "content": _system_prompt_moderacao(prompt_extra)},
            {"role": "user",   "content": conteudo[:2000]},
        ]

        analise = await _chamar_ia(ia_msgs)

        if analise.get("safe", True):
            return  # Mensagem segura

        motivo_ia = analise.get("reason", "Conteúdo inadequado detectado pela IA.")

        # Deletar mensagem
        try:
            await message.delete()
        except Exception:
            pass

        total_warns = await _adicionar_warn(guild_id, message.author.id, motivo_ia)
        await self._processar_punicao(message, config, total_warns, motivo_ia)

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS INTERNOS
    # ─────────────────────────────────────────────────────────────────────────

    async def _processar_punicao(
        self,
        message: discord.Message,
        config: dict,
        total_warns: int,
        motivo: str,
    ):
        """
        Escada de punição:
          - warn 1      → warn_1 (ex.: mute)
          - warn 2..n-1 → apenas aviso textual (sem punição extra)
          - warn >= n   → punicao_limite (ex.: ban)
        """
        punicoes = config.get("punicoes", {})
        warn_1   = punicoes.get("warn_1", "mute")
        limite   = punicoes.get("limite", 3)
        p_limite = punicoes.get("punicao_limite", "ban")
        mute_dur = config.get("mute_duracao", 60)

        if total_warns >= limite:
            tipo   = p_limite
            sufixo = f"limite de **{limite}** avisos atingido"
        elif total_warns == 1:
            tipo   = warn_1
            sufixo = f"1º aviso — próximos avisos resultarão em punição maior"
        else:
            # Intermediário: apenas avisar, sem punição automática adicional
            tipo   = "nenhum"
            sufixo = f"aviso {total_warns}/{limite}"

        resultado = await _aplicar_punicao(message.guild, message.author, tipo, motivo, mute_dur)

        # Notificar no canal
        try:
            await message.channel.send(
                f"⚠️ {message.author.mention}, sua mensagem foi removida pela moderação de IA.\n"
                f"**Motivo:** {motivo}\n"
                f"**Status:** {sufixo}",
                delete_after=10,
            )
        except Exception:
            pass

        await self._enviar_log(
            message.guild,
            titulo="🤖 Moderação por IA",
            descricao=(
                f"**Usuário:** {message.author.mention} (`{message.author.id}`)\n"
                f"**Canal:** {message.channel.mention}\n"
                f"**Motivo:** {motivo}\n"
                f"**Avisos totais:** {total_warns}/{limite}\n"
                f"**Ação:** {resultado}\n"
                f"**Conteúdo removido:** {message.content[:300] or '*[sem texto]*'}"
            ),
            cor=discord.Color.red(),
        )

    async def _enviar_log(
        self,
        guild: discord.Guild,
        titulo: str,
        descricao: str,
        cor: discord.Color = discord.Color.red(),
    ):
        """Envia log para o canal de logs configurado."""
        config = await ia_mod_config.find_one({"guild_id": guild.id})
        if not config:
            return

        log_ch_id = config.get("log_channel")
        if not log_ch_id:
            # Tenta usar o log_channel da mod_config compartilhada
            from utils.db import mod_config as mod_cfg_col
            mod_data = await mod_cfg_col.find_one({"guild_id": guild.id})
            if mod_data:
                log_ch_id = mod_data.get("log_channel")

        if not log_ch_id:
            return

        channel = guild.get_channel(log_ch_id)
        if not channel:
            return

        embed = discord.Embed(
            title=titulo,
            description=descricao,
            color=cor,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text="Crystal IA Mod")

        try:
            await channel.send(embed=embed)
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────────────────────────────────────

async def setup(bot: commands.Bot):
    await bot.add_cog(IAModeracao(bot))

