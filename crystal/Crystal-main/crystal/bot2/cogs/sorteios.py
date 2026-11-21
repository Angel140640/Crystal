"""
sorteios.py
Cog de sorteios para o Crystal (discord.py >= 2.4).

Comandos:
    /sorteio configurar
    /sorteio editar <nome ou id>
    /sorteio finalizar <nome ou id>
    /sorteio ressortear <nome ou id> [quantidade_ou_usuarios]
    /sorteio listar
    /sorteio participantes <nome ou id>

Como carregar:
    await bot.load_extension("sorteios")

Dependência: pip install motor
"""

from __future__ import annotations

import io
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.sorteios_db import SorteiosDB
from utils.ban_decorator import not_banned

CARGO_MENTION_RE = re.compile(r"<@&(\d+)>")
USER_MENTION_RE = re.compile(r"<@!?(\d+)>")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def fmt_ts(ts: Optional[int]) -> str:
    if not ts:
        return "não definido"
    return f"<t:{ts}:F> (<t:{ts}:R>)"


def parse_role_bonus_text(text: str) -> Dict[str, int]:
    """Aceita linhas tipo '@Cargo:2' ou '123456789012345678:3'."""
    resultado: Dict[str, int] = {}
    for linha in text.splitlines():
        linha = linha.strip()
        if not linha or ":" not in linha:
            continue
        esquerda, _, direita = linha.rpartition(":")
        direita = direita.strip()
        if not direita.lstrip("-").isdigit():
            continue
        qtd = int(direita)
        m = CARGO_MENTION_RE.search(esquerda)
        role_id = m.group(1) if m else esquerda.strip()
        if role_id.isdigit():
            resultado[role_id] = qtd
    return resultado


def build_embed(draft: dict, guild: discord.Guild) -> discord.Embed:
    status_cor = {
        "rascunho": discord.Color.greyple(),
        "ativo": discord.Color.green(),
        "finalizado": discord.Color.blurple(),
        "cancelado": discord.Color.red(),
    }
    embed = discord.Embed(
        title=draft.get("titulo") or "Sorteio",
        description=draft.get("descricao") or "*Sem descrição*",
        color=status_cor.get(draft.get("status", "rascunho"), discord.Color.gold()),
    )
    embed.add_field(name="🏆 Vencedores", value=str(draft.get("vencedores_qtd") or 1), inline=True)
    embed.add_field(name="⏰ Termina em", value=fmt_ts(draft.get("fim_ts")), inline=True)
    canal_id = draft.get("channel_id")
    embed.add_field(
        name="📢 Canal", value=f"<#{canal_id}>" if canal_id else "não definido", inline=True
    )

    modo = "Soma de todos os cargos bônus" if draft.get("modo_entradas") == "soma" else "Só o cargo bônus mais alto"
    bonus = draft.get("cargos_bonus") or {}
    bonus_txt = ", ".join(f"<@&{rid}>: +{qtd}" for rid, qtd in bonus.items()) or "nenhum"
    embed.add_field(name="➕ Entradas extra", value=f"{modo}\n{bonus_txt}", inline=False)

    permitidos = draft.get("cargos_permitidos") or []
    modo_p = "precisa ter TODOS" if draft.get("modo_permitidos") == "todos" else "precisa ter AO MENOS UM"
    permitidos_txt = ", ".join(f"<@&{r}>" for r in permitidos) or "qualquer pessoa pode participar"
    embed.add_field(name="🎭 Cargos permitidos", value=f"{permitidos_txt}\n({modo_p})" if permitidos else permitidos_txt, inline=False)

    bloqueados = draft.get("cargos_bloqueados") or []
    modo_b = "bloqueia com TODOS" if draft.get("modo_bloqueados") == "todos" else "bloqueia com AO MENOS UM"
    bloqueados_txt = ", ".join(f"<@&{r}>" for r in bloqueados) or "nenhum"
    embed.add_field(name="🚫 Cargos bloqueados", value=f"{bloqueados_txt}\n({modo_b})" if bloqueados else bloqueados_txt, inline=False)

    if draft.get("requer_tag"):
        tag_guild = draft.get("tag_guild_id") or guild.id
        embed.add_field(
            name="🏷️ Requisito de tag",
            value=f"Precisa ter a tag do servidor `{tag_guild}` ativa no perfil",
            inline=False,
        )

    embed.set_footer(text=f"ID: {draft.get('id', '—')} • Status: {draft.get('status', 'rascunho')}")
    return embed


async def check_requisitos(member: discord.Member, draft: dict) -> Optional[str]:
    """Retorna None se pode participar, ou uma mensagem de erro."""
    permitidos = draft.get("cargos_permitidos") or []
    if permitidos:
        ids_membro = {r.id for r in member.roles}
        alvo = {int(r) for r in permitidos}
        if draft.get("modo_permitidos") == "todos":
            if not alvo.issubset(ids_membro):
                return "Você não tem todos os cargos necessários para participar."
        else:
            if ids_membro.isdisjoint(alvo):
                return "Você não tem nenhum dos cargos permitidos para participar."

    bloqueados = draft.get("cargos_bloqueados") or []
    if bloqueados:
        ids_membro = {r.id for r in member.roles}
        alvo = {int(r) for r in bloqueados}
        if draft.get("modo_bloqueados") == "todos":
            if alvo.issubset(ids_membro):
                return "Você possui todos os cargos bloqueados e não pode participar."
        else:
            if not ids_membro.isdisjoint(alvo):
                return "Você possui um cargo bloqueado e não pode participar."

    if draft.get("requer_tag"):
        tag_guild_id = int(draft.get("tag_guild_id") or member.guild.id)
        primary = getattr(member, "primary_guild", None)
        ok = bool(
            primary
            and getattr(primary, "identity_enabled", False)
            and getattr(primary, "identity_guild_id", None) == tag_guild_id
        )
        if not ok:
            return f"Você precisa estar exibindo a tag do servidor `{tag_guild_id}` no seu perfil para participar."

    return None


def compute_entries(member: discord.Member, draft: dict) -> int:
    bonus: Dict[str, int] = draft.get("cargos_bonus") or {}
    if not bonus:
        return 1
    cargos_membro = {r.id: r for r in member.roles}
    correspondentes = [
        (cargos_membro[int(rid)], qtd) for rid, qtd in bonus.items() if int(rid) in cargos_membro
    ]
    if not correspondentes:
        return 1
    if draft.get("modo_entradas") == "maior_cargo":
        cargo, qtd = max(correspondentes, key=lambda par: par[0].position)
        total = 1 + qtd
    else:
        total = 1 + sum(qtd for _, qtd in correspondentes)
    return max(1, total)


# ---------------------------------------------------------------------------
# Modais
# ---------------------------------------------------------------------------

class TituloDescricaoModal(discord.ui.Modal, title="Título e descrição"):
    def __init__(self, view: "ConfigView"):
        super().__init__()
        self.view_ref = view
        self.titulo = discord.ui.TextInput(
            label="Título", default=view.draft.get("titulo") or "Sorteio", max_length=256
        )
        self.descricao = discord.ui.TextInput(
            label="Descrição", style=discord.TextStyle.paragraph, required=False,
            default=view.draft.get("descricao") or "", max_length=1000,
        )
        self.add_item(self.titulo)
        self.add_item(self.descricao)

    async def on_submit(self, interaction: discord.Interaction):
        self.view_ref.draft["titulo"] = str(self.titulo.value)
        self.view_ref.draft["descricao"] = str(self.descricao.value)
        await self.view_ref.refresh(interaction)


class DataHoraModal(discord.ui.Modal, title="Data e hora / vencedores"):
    def __init__(self, view: "ConfigView"):
        super().__init__()
        self.view_ref = view
        fim = view.draft.get("fim_ts")
        default_dt = ""
        if fim:
            dt = datetime.fromtimestamp(fim, tz=timezone.utc)
            default_dt = dt.strftime("%d/%m/%Y %H:%M")
        self.duracao = discord.ui.TextInput(
            label="Termina em (data ou duração)",
            placeholder="dd/mm/aaaa hh:mm (UTC) ou 2h / 30m / 1d",
            default=default_dt, max_length=32,
        )
        self.vencedores = discord.ui.TextInput(
            label="Quantidade de vencedores", default=str(view.draft.get("vencedores_qtd") or 1),
            max_length=4,
        )
        self.add_item(self.duracao)
        self.add_item(self.vencedores)

    async def on_submit(self, interaction: discord.Interaction):
        texto = str(self.duracao.value).strip()
        ts = self._parse_tempo(texto)
        if ts is None:
            await interaction.response.send_message(
                "Não consegui entender essa data/duração. Use `dd/mm/aaaa hh:mm` ou algo como `2h`, `30m`, `1d`.",
                ephemeral=True,
            )
            return
        try:
            qtd = max(1, int(str(self.vencedores.value).strip()))
        except ValueError:
            qtd = 1
        self.view_ref.draft["fim_ts"] = ts
        self.view_ref.draft["vencedores_qtd"] = qtd
        await self.view_ref.refresh(interaction)

    @staticmethod
    def _parse_tempo(texto: str) -> Optional[int]:
        m = re.fullmatch(r"(\d+)\s*([smhd])", texto.lower())
        if m:
            qtd, unidade = int(m.group(1)), m.group(2)
            segundos = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unidade]
            return int(time.time()) + qtd * segundos
        for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
            try:
                dt = datetime.strptime(texto, formato).replace(tzinfo=timezone.utc)
                return int(dt.timestamp())
            except ValueError:
                continue
        return None


class CargosBonusModal(discord.ui.Modal, title="Entradas extra por cargo"):
    def __init__(self, view: "ConfigView"):
        super().__init__()
        self.view_ref = view
        atual = view.draft.get("cargos_bonus") or {}
        exemplo = "\n".join(f"<@&{rid}>:{qtd}" for rid, qtd in atual.items())
        self.texto = discord.ui.TextInput(
            label="Uma linha por cargo: @cargo:quantidade",
            style=discord.TextStyle.paragraph,
            required=False,
            default=exemplo,
            placeholder="@VIP:2\n@Booster:3",
            max_length=1000,
        )
        self.add_item(self.texto)

    async def on_submit(self, interaction: discord.Interaction):
        self.view_ref.draft["cargos_bonus"] = parse_role_bonus_text(str(self.texto.value))
        await self.view_ref.refresh(interaction)


class SalvarTemplateModal(discord.ui.Modal, title="Salvar template"):
    def __init__(self, view: "ConfigView"):
        super().__init__()
        self.view_ref = view
        self.nome = discord.ui.TextInput(label="Nome do template", max_length=64)
        self.add_item(self.nome)

    async def on_submit(self, interaction: discord.Interaction):
        nome = str(self.nome.value).strip()
        # Salva apenas os campos configuráveis (sem id/status/etc)
        from utils.sorteios_db import DRAFT_FIELDS
        dados = {k: self.view_ref.draft.get(k) for k in DRAFT_FIELDS}
        await self.view_ref.db.save_template(interaction.guild_id, nome, dados)
        await interaction.response.send_message(f"Template **{nome}** salvo com sucesso.", ephemeral=True)


class TagGuildModal(discord.ui.Modal, title="ID do servidor da tag exigida"):
    def __init__(self, view: "ConfigView"):
        super().__init__()
        self.view_ref = view
        self.guild_id_input = discord.ui.TextInput(
            label="ID do servidor (vazio = este servidor)",
            required=False,
            default=str(view.draft.get("tag_guild_id") or ""),
            max_length=20,
        )
        self.add_item(self.guild_id_input)

    async def on_submit(self, interaction: discord.Interaction):
        valor = str(self.guild_id_input.value).strip()
        self.view_ref.draft["tag_guild_id"] = int(valor) if valor.isdigit() else interaction.guild_id
        self.view_ref.draft["requer_tag"] = True
        await self.view_ref.refresh(interaction)


# ---------------------------------------------------------------------------
# Sub-views (cargos permitidos/bloqueados, canal, templates)
# ---------------------------------------------------------------------------

class ModoToggleButton(discord.ui.Button):
    """Alterna entre 'qualquer' e 'todos' para permitidos/bloqueados."""

    def __init__(self, view: "ConfigView", campo: str):
        self.view_ref = view
        self.campo = campo
        atual = view.draft.get(campo, "qualquer")
        super().__init__(
            label=f"Modo: {'TODOS' if atual == 'todos' else 'QUALQUER UM'}",
            style=discord.ButtonStyle.secondary,
        )

    async def callback(self, interaction: discord.Interaction):
        atual = self.view_ref.draft.get(self.campo, "qualquer")
        novo = "todos" if atual == "qualquer" else "qualquer"
        self.view_ref.draft[self.campo] = novo
        self.label = f"Modo: {'TODOS' if novo == 'todos' else 'QUALQUER UM'}"
        await interaction.response.edit_message(view=self.view)
        await self.view_ref.refresh_main(interaction.guild)


class CargosSubView(discord.ui.View):
    def __init__(self, parent: "ConfigView", campo: str, modo_campo: str, titulo: str):
        super().__init__(timeout=180)
        self.parent = parent
        self.campo = campo
        self.titulo = titulo

        select = discord.ui.RoleSelect(
            placeholder=f"Selecione os cargos ({titulo})", min_values=0, max_values=25
        )
        select.callback = self._on_select
        self.add_item(select)
        self.add_item(ModoToggleButton(parent, modo_campo))

    async def _on_select(self, interaction: discord.Interaction):
        # discord.py injeta os valores resolvidos no próprio componente que disparou o callback
        for item in self.children:
            if isinstance(item, discord.ui.RoleSelect):
                self.parent.draft[self.campo] = [str(r.id) for r in item.values]
                break
        await interaction.response.edit_message(
            content=f"✅ Cargos ({self.titulo}) atualizados.", view=self
        )
        await self.parent.refresh_main(interaction.guild)


class TemplatesSubView(discord.ui.View):
    def __init__(self, parent: "ConfigView"):
        super().__init__(timeout=180)
        self.parent = parent
        self.add_item(TemplatesSubView._SalvarBtn(parent))

    class _SalvarBtn(discord.ui.Button):
        def __init__(self, parent: "ConfigView"):
            super().__init__(label="💾 Salvar como template", style=discord.ButtonStyle.success)
            self.parent = parent

        async def callback(self, interaction: discord.Interaction):
            await interaction.response.send_modal(SalvarTemplateModal(self.parent))

    @staticmethod
    async def build_with_load_select(parent: "ConfigView") -> "TemplatesSubView":
        view = TemplatesSubView(parent)
        nomes = await parent.db.list_templates(parent.guild_id)
        if nomes:
            options = [discord.SelectOption(label=n) for n in nomes[:25]]
            select = discord.ui.Select(placeholder="Carregar template salvo", options=options)

            async def _on_load(interaction: discord.Interaction):
                dados = await parent.db.get_template(parent.guild_id, select.values[0])
                if dados:
                    parent.draft.update(dados)
                    await interaction.response.edit_message(
                        content=f"✅ Template **{select.values[0]}** carregado.", view=None
                    )
                    await parent.refresh_main(interaction.guild)
                else:
                    await interaction.response.send_message("Template não encontrado.", ephemeral=True)

            select.callback = _on_load
            view.add_item(select)
        return view


class CanalSelectView(discord.ui.View):
    def __init__(self, parent: "ConfigView"):
        super().__init__(timeout=180)
        self.parent = parent
        select = discord.ui.ChannelSelect(
            placeholder="Selecione o canal do sorteio",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
        )
        select.callback = self._on_select
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction):
        for item in self.children:
            if isinstance(item, discord.ui.ChannelSelect):
                self.parent.draft["channel_id"] = item.values[0].id
                break
        canal_id = self.parent.draft["channel_id"]
        await interaction.response.edit_message(content=f"✅ Canal definido: <#{canal_id}>", view=None)
        await self.parent.refresh_main(interaction.guild)


# ---------------------------------------------------------------------------
# Painel principal de configuração
# ---------------------------------------------------------------------------

class ConfigView(discord.ui.View):
    def __init__(self, cog: "Sorteios", draft: dict, guild_id: int, is_edit: bool = False):
        super().__init__(timeout=600)
        self.cog = cog
        self.db = cog.db
        self.draft = draft
        self.guild_id = guild_id
        self.is_edit = is_edit
        self.message: Optional[discord.WebhookMessage] = None

    async def refresh(self, interaction: discord.Interaction):
        guild = interaction.guild
        embed = build_embed(self.draft, guild)
        if interaction.response.is_done():
            if self.message:
                await self.message.edit(embed=embed, view=self)
        else:
            await interaction.response.edit_message(embed=embed, view=self)

    async def refresh_main(self, guild: discord.Guild):
        """Atualiza a mensagem original do painel quando quem chamou foi uma
        sub-view em mensagem efêmera separada (canal, cargos, templates).
        Usar `refresh()` nesses casos edita a mensagem errada (a da sub-view)
        e deixa o painel principal desatualizado / duplicado."""
        if not self.message:
            return
        embed = build_embed(self.draft, guild)
        try:
            await self.message.edit(embed=embed, view=self)
        except discord.HTTPException:
            pass

    # -- linha 1 --
    @discord.ui.button(label="📝 Título/Descrição", style=discord.ButtonStyle.primary, row=0)
    async def btn_titulo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TituloDescricaoModal(self))

    @discord.ui.button(label="🕒 Data/Vencedores", style=discord.ButtonStyle.primary, row=0)
    async def btn_data(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(DataHoraModal(self))

    @discord.ui.button(label="📢 Canal", style=discord.ButtonStyle.primary, row=0)
    async def btn_canal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Selecione o canal:", view=CanalSelectView(self), ephemeral=True
        )

    # -- linha 2 --
    @discord.ui.button(label="➕ Entradas extra", style=discord.ButtonStyle.secondary, row=1)
    async def btn_entradas(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CargosBonusModal(self))

    @discord.ui.button(label="🔁 Modo entradas", style=discord.ButtonStyle.secondary, row=1)
    async def btn_modo_entradas(self, interaction: discord.Interaction, button: discord.ui.Button):
        atual = self.draft.get("modo_entradas", "soma")
        self.draft["modo_entradas"] = "maior_cargo" if atual == "soma" else "soma"
        await self.refresh(interaction)

    @discord.ui.button(label="🎭 Cargos permitidos", style=discord.ButtonStyle.secondary, row=1)
    async def btn_permitidos(self, interaction: discord.Interaction, button: discord.ui.Button):
        sub = CargosSubView(self, "cargos_permitidos", "modo_permitidos", "permitidos")
        await interaction.response.send_message("Configure os cargos permitidos:", view=sub, ephemeral=True)

    # -- linha 3 --
    @discord.ui.button(label="🚫 Cargos bloqueados", style=discord.ButtonStyle.secondary, row=2)
    async def btn_bloqueados(self, interaction: discord.Interaction, button: discord.ui.Button):
        sub = CargosSubView(self, "cargos_bloqueados", "modo_bloqueados", "bloqueados")
        await interaction.response.send_message("Configure os cargos bloqueados:", view=sub, ephemeral=True)

    @discord.ui.button(label="🏷️ Requisito de tag", style=discord.ButtonStyle.secondary, row=2)
    async def btn_tag(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.draft.get("requer_tag"):
            self.draft["requer_tag"] = False
            await self.refresh(interaction)
        else:
            await interaction.response.send_modal(TagGuildModal(self))

    @discord.ui.button(label="💾 Templates", style=discord.ButtonStyle.secondary, row=2)
    async def btn_templates(self, interaction: discord.Interaction, button: discord.ui.Button):
        sub = await TemplatesSubView.build_with_load_select(self)
        await interaction.response.send_message("Templates:", view=sub, ephemeral=True)

    # -- linha 4: ações --
    @discord.ui.button(label="✅ Publicar", style=discord.ButtonStyle.success, row=3)
    async def btn_publicar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.draft.get("channel_id"):
            await interaction.response.send_message("Selecione um canal antes de publicar.", ephemeral=True)
            return
        if not self.draft.get("fim_ts"):
            await interaction.response.send_message("Defina a data/hora de término antes de publicar.", ephemeral=True)
            return
        await self.cog.publicar_sorteio(interaction, self)

    @discord.ui.button(label="💾 Salvar alterações", style=discord.ButtonStyle.success, row=3)
    async def btn_salvar_edicao(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.salvar_edicao(interaction, self)

    @discord.ui.button(label="❌ Cancelar painel", style=discord.ButtonStyle.danger, row=3)
    async def btn_cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="Painel fechado.", view=self)
        self.stop()

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True


# ---------------------------------------------------------------------------
# View persistente de participação (botão 🎉)
# ---------------------------------------------------------------------------

class GiveawayEntryView(discord.ui.View):
    def __init__(self, cog: "Sorteios", giveaway_id: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.giveaway_id = giveaway_id
        self.participar.custom_id = f"sorteio_participar:{giveaway_id}"
        self.ver_participantes.custom_id = f"sorteio_verparticipantes:{giveaway_id}"

    @discord.ui.button(label="🎉 Participar", style=discord.ButtonStyle.success)
    async def participar(self, interaction: discord.Interaction, button: discord.ui.Button):
        draft = await self.cog.db.get(self.giveaway_id)
        if not draft or draft["status"] != "ativo":
            await interaction.response.send_message("Esse sorteio não está mais ativo.", ephemeral=True)
            return
        erro = await check_requisitos(interaction.user, draft)
        if erro:
            await interaction.response.send_message(f"❌ {erro}", ephemeral=True)
            return
        entradas = compute_entries(interaction.user, draft)
        novo = await self.cog.db.add_entry(self.giveaway_id, interaction.user.id, entradas)
        total = await self.cog.db.count_participants(self.giveaway_id)
        await self.cog.atualizar_contador_mensagem(draft, total)
        if novo:
            await interaction.response.send_message(
                f"✅ Você está participando com **{entradas}** entrada(s)!", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"🔄 Sua participação foi atualizada para **{entradas}** entrada(s).", ephemeral=True
            )

    @discord.ui.button(label="📋 Participantes", style=discord.ButtonStyle.secondary)
    async def ver_participantes(self, interaction: discord.Interaction, button: discord.ui.Button):
        # Só staff com "Gerenciar servidor" pode exportar a lista (mesma permissão exigida pelo grupo /sorteio)
        if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "❌ Você não tem permissão para ver a lista de participantes.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        draft = await self.cog.db.get(self.giveaway_id)
        entradas = await self.cog.db.get_entries(self.giveaway_id)
        if not entradas:
            await interaction.followup.send("Ainda não há participantes.", ephemeral=True)
            return

        entradas.sort(key=lambda e: e["entradas"], reverse=True)

        titulo = draft.get("titulo") if draft else None
        linhas = [f"Participantes do sorteio #{self.giveaway_id} — {titulo or 'Sorteio'}"]
        linhas.append(f"Total: {len(entradas)} participante(s)")
        linhas.append("-" * 40)
        for e in entradas:
            uid = e["user_id"]
            qtd = e.get("entradas", 1)
            membro = interaction.guild.get_member(uid) if interaction.guild else None
            nome = str(membro) if membro else "usuário não está mais no servidor"
            linhas.append(f"{nome} | ID: {uid} | {qtd} entrada(s)")

        conteudo = "\n".join(linhas)
        arquivo = discord.File(
            io.BytesIO(conteudo.encode("utf-8")),
            filename=f"participantes_sorteio_{self.giveaway_id}.txt",
        )
        await interaction.followup.send(
            content=f"📋 Lista de participantes ({len(entradas)}):", file=arquivo, ephemeral=True
        )


# ---------------------------------------------------------------------------
# Cog
# ---------------------------------------------------------------------------

class Sorteios(commands.Cog):
    sorteio = app_commands.Group(
        name="sorteio", description="Gerencia sorteios do servidor",
        default_permissions=discord.Permissions(manage_guild=True),
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db = SorteiosDB()

    async def cog_load(self):
        await self.db.init_db()
        self.checar_sorteios.start()
        for draft in await self.db.list_all_active_for_restore():
            if draft.get("message_id"):
                self.bot.add_view(
                    GiveawayEntryView(self, draft["id"]), message_id=draft["message_id"]
                )

    async def cog_unload(self):
        self.checar_sorteios.cancel()

    # ---------------- helpers internos ----------------

    async def atualizar_contador_mensagem(self, draft: dict, total_participantes: int):
        channel = self.bot.get_channel(draft["channel_id"])
        if not channel or not draft.get("message_id"):
            return
        try:
            msg = channel.get_partial_message(draft["message_id"])
            embed = build_embed(draft, channel.guild)
            embed.set_field_at(
                0, name="🏆 Vencedores",
                value=f"{draft.get('vencedores_qtd') or 1}  •  👥 {total_participantes} participante(s)",
                inline=True,
            )
            await msg.edit(embed=embed)
        except discord.HTTPException:
            pass

    async def publicar_sorteio(self, interaction: discord.Interaction, view: ConfigView):
        draft = view.draft
        channel = interaction.guild.get_channel(int(draft["channel_id"]))
        if channel is None:
            await interaction.response.send_message("Canal inválido.", ephemeral=True)
            return

        await self.db.update_fields(draft["id"], **{
            k: draft.get(k) for k in (
                "titulo", "descricao", "fim_ts", "vencedores_qtd", "channel_id",
                "modo_entradas", "cargos_permitidos", "modo_permitidos",
                "cargos_bloqueados", "modo_bloqueados", "cargos_bonus",
                "requer_tag", "tag_guild_id",
            )
        })
        await self.db.set_status(draft["id"], "ativo")
        draft["status"] = "ativo"

        embed = build_embed(draft, interaction.guild)
        entry_view = GiveawayEntryView(self, draft["id"])
        msg = await channel.send(embed=embed, view=entry_view)
        await self.db.set_message(draft["id"], channel.id, msg.id)

        for item in view.children:
            item.disabled = True
        await interaction.response.edit_message(
            content=f"🎉 Sorteio publicado em {channel.mention}! ID temporário: **`{draft['id']}`** "
                    f"(use esse ID em `/sorteio editar`, `finalizar` ou `ressortear` enquanto ele estiver ativo).",
            embed=embed, view=view,
        )
        view.stop()

    async def salvar_edicao(self, interaction: discord.Interaction, view: ConfigView):
        draft = view.draft
        await self.db.update_fields(draft["id"], **{
            k: draft.get(k) for k in (
                "titulo", "descricao", "fim_ts", "vencedores_qtd", "channel_id",
                "modo_entradas", "cargos_permitidos", "modo_permitidos",
                "cargos_bloqueados", "modo_bloqueados", "cargos_bonus",
                "requer_tag", "tag_guild_id",
            )
        })
        if draft.get("channel_id") and draft.get("message_id"):
            channel = interaction.guild.get_channel(int(draft["channel_id"]))
            if channel:
                try:
                    msg = channel.get_partial_message(int(draft["message_id"]))
                    await msg.edit(embed=build_embed(draft, interaction.guild))
                except discord.HTTPException:
                    pass
        await interaction.response.edit_message(
            content=f"✅ Sorteio **`{draft['id']}`** atualizado (o tempo original foi mantido).",
            embed=build_embed(draft, interaction.guild), view=view,
        )

    async def finalizar_e_sortear(self, draft: dict, guild: discord.Guild) -> List[int]:
        entradas = await self.db.get_entries(draft["id"])
        pool: List[int] = []
        for e in entradas:
            pool.extend([e["user_id"]] * max(1, e["entradas"]))
        qtd = min(draft.get("vencedores_qtd") or 1, len(set(pool)))
        vencedores: List[int] = []
        if qtd > 0 and pool:
            # sorteio ponderado por nº de entradas, sem repetir vencedor
            restante = pool[:]
            escolhidos = set()
            while len(vencedores) < qtd and restante:
                escolha = random.choice(restante)
                if escolha not in escolhidos:
                    escolhidos.add(escolha)
                    vencedores.append(escolha)
                restante = [uid for uid in restante if uid != escolha]
        await self.db.set_winners(draft["id"], vencedores)
        await self.db.set_status(draft["id"], "finalizado", finalizado_em=int(time.time()))

        channel = guild.get_channel(draft["channel_id"]) if draft.get("channel_id") else None
        if channel and draft.get("message_id"):
            try:
                msg = channel.get_partial_message(draft["message_id"])
                draft["status"] = "finalizado"
                embed = build_embed(draft, guild)
                venc_txt = ", ".join(f"<@{u}>" for u in vencedores) if vencedores else "ninguém participou 😢"
                embed.add_field(name="🏆 Vencedor(es)", value=venc_txt, inline=False)
                await msg.edit(embed=embed, view=None)
                if vencedores:
                    await channel.send(
                        f"🎉 Parabéns {venc_txt}! Você venceu o sorteio **{draft.get('titulo')}**!"
                    )
                else:
                    await channel.send(f"😢 Ninguém participou do sorteio **{draft.get('titulo')}**.")
            except discord.HTTPException:
                pass
        return vencedores

    # ---------------- background task ----------------

    @tasks.loop(seconds=30)
    async def checar_sorteios(self):
        for draft in await self.db.list_due():
            guild = self.bot.get_guild(draft["guild_id"])
            if guild:
                await self.finalizar_e_sortear(draft, guild)
            else:
                await self.db.set_status(draft["id"], "finalizado", finalizado_em=int(time.time()))

    @checar_sorteios.before_loop
    async def before_checar(self):
        await self.bot.wait_until_ready()

    # ---------------- comandos ----------------

    @sorteio.command(name="configurar", description="Abre o painel para criar um novo sorteio")
    @not_banned()
    async def configurar(self, interaction: discord.Interaction):
        giveaway_id = await self.db.create_draft(interaction.guild_id, interaction.user.id)
        draft = await self.db.get(giveaway_id)
        view = ConfigView(self, draft, interaction.guild_id, is_edit=False)
        view.btn_salvar_edicao.disabled = True
        view.remove_item(view.btn_salvar_edicao)
        embed = build_embed(draft, interaction.guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        view.message = await interaction.original_response()

    @sorteio.command(name="editar", description="Edita um sorteio existente (não reseta o tempo)")
    @app_commands.describe(identificador="Nome ou ID do sorteio")
    @not_banned()
    async def editar(self, interaction: discord.Interaction, identificador: str):
        draft = await self.db.find_by_name_or_id(interaction.guild_id, identificador)
        if not draft:
            await interaction.response.send_message("Sorteio não encontrado.", ephemeral=True)
            return
        view = ConfigView(self, draft, interaction.guild_id, is_edit=True)
        view.remove_item(view.btn_publicar)
        embed = build_embed(draft, interaction.guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        view.message = await interaction.original_response()

    @sorteio.command(name="finalizar", description="Finaliza um sorteio antes do tempo definido")
    @app_commands.describe(identificador="Nome ou ID do sorteio")
    @not_banned()
    async def finalizar(self, interaction: discord.Interaction, identificador: str):
        draft = await self.db.find_by_name_or_id(interaction.guild_id, identificador)
        if not draft or draft["status"] != "ativo":
            await interaction.response.send_message("Sorteio ativo não encontrado.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        vencedores = await self.finalizar_e_sortear(draft, interaction.guild)
        venc_txt = ", ".join(f"<@{u}>" for u in vencedores) if vencedores else "ninguém"
        await interaction.followup.send(f"Sorteio finalizado. Vencedor(es): {venc_txt}", ephemeral=True)

    @sorteio.command(name="ressortear", description="Rerrola os vencedores de um sorteio")
    @app_commands.describe(
        identificador="Nome ou ID do sorteio",
        quantidade_ou_usuarios="Número de vencedores a rerrolar, ou menções/IDs de usuários específicos",
    )
    @not_banned()
    async def ressortear(
        self, interaction: discord.Interaction, identificador: str,
        quantidade_ou_usuarios: Optional[str] = None,
    ):
        draft = await self.db.find_by_name_or_id(interaction.guild_id, identificador)
        if not draft or draft["status"] != "finalizado":
            await interaction.response.send_message("Sorteio finalizado não encontrado.", ephemeral=True)
            return

        vencedores_atuais = await self.db.get_winners(draft["id"])
        entradas = await self.db.get_entries(draft["id"])
        pool = []
        for e in entradas:
            pool.extend([e["user_id"]] * max(1, e["entradas"]))

        alvo_reroll: List[int]
        if quantidade_ou_usuarios and quantidade_ou_usuarios.strip().isdigit():
            qtd = min(int(quantidade_ou_usuarios.strip()), len(vencedores_atuais))
            alvo_reroll = random.sample(vencedores_atuais, qtd) if qtd > 0 else []
        elif quantidade_ou_usuarios and quantidade_ou_usuarios.strip():
            ids = USER_MENTION_RE.findall(quantidade_ou_usuarios)
            if not ids:
                ids = [t for t in re.split(r"[,\s]+", quantidade_ou_usuarios.strip()) if t.isdigit()]
            alvo_reroll = [int(i) for i in ids if int(i) in vencedores_atuais]
            if not alvo_reroll:
                await interaction.response.send_message(
                    "Nenhum dos usuários informados está entre os vencedores atuais.", ephemeral=True
                )
                return
        else:
            alvo_reroll = vencedores_atuais

        # Exclui TODOS os vencedores atuais (inclusive quem está sendo re-sorteado),
        # senão a mesma pessoa podia ser sorteada de novo para a própria vaga que perdeu.
        candidatos = [uid for uid in pool if uid not in set(vencedores_atuais)]
        novos_vencedores: List[int] = []
        restante = candidatos[:]
        while len(novos_vencedores) < len(alvo_reroll) and restante:
            escolha = random.choice(restante)
            if escolha not in novos_vencedores:
                novos_vencedores.append(escolha)
            restante = [uid for uid in restante if uid != escolha]

        await self.db.replace_winners(draft["id"], alvo_reroll, novos_vencedores)

        channel = interaction.guild.get_channel(draft["channel_id"]) if draft.get("channel_id") else None
        venc_txt = ", ".join(f"<@{u}>" for u in novos_vencedores) if novos_vencedores else "ninguém (poucos participantes)"
        if channel:
            await channel.send(
                f"🔁 Ressorteio do sorteio **{draft.get('titulo')}**! Novo(s) vencedor(es): {venc_txt}"
            )
        await interaction.response.send_message(f"Ressorteio concluído: {venc_txt}", ephemeral=True)

    @sorteio.command(name="listar", description="Lista os sorteios ativos do servidor")
    @not_banned()
    async def listar(self, interaction: discord.Interaction):
        ativos = await self.db.list_active(interaction.guild_id)
        if not ativos:
            await interaction.response.send_message("Nenhum sorteio ativo no momento.", ephemeral=True)
            return
        embed = discord.Embed(title="🎉 Sorteios ativos", color=discord.Color.green())
        for d in ativos:
            total = await self.db.count_participants(d["id"])
            canal_txt = f"<#{d['channel_id']}>" if d.get("channel_id") else "canal não definido"
            embed.add_field(
                name=f"#{d['id']} — {d.get('titulo') or 'Sorteio'}",
                value=f"Termina {fmt_ts(d.get('fim_ts'))} • 👥 {total} participante(s) • {canal_txt}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @sorteio.command(name="participantes", description="Mostra os participantes de um sorteio")
    @app_commands.describe(identificador="Nome ou ID do sorteio")
    @not_banned()
    async def participantes(self, interaction: discord.Interaction, identificador: str):
        draft = await self.db.find_by_name_or_id(interaction.guild_id, identificador)
        if not draft:
            await interaction.response.send_message("Sorteio não encontrado.", ephemeral=True)
            return
        entradas = await self.db.get_entries(draft["id"])
        if not entradas:
            await interaction.response.send_message("Ainda não há participantes.", ephemeral=True)
            return
        entradas.sort(key=lambda e: e["entradas"], reverse=True)
        linhas = [f"<@{e['user_id']}> — {e['entradas']} entrada(s)" for e in entradas[:25]]
        embed = discord.Embed(
            title=f"👥 Participantes — {draft.get('titulo') or draft['id']}",
            description="\n".join(linhas),
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"Total: {len(entradas)} participante(s) (mostrando até 25)")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Sorteios(bot))
