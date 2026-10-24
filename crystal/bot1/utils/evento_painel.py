"""
utils/evento_painel.py — painel interativo (Components V2) pra configurar o evento.

Aberto por `*cmdadmin evento configurar <global|servidor> [id_do_servidor]`.

  Painel principal ── Nome/Descrição · Reações · Drops · Iniciar/Acabar · Importar .json · Templates
  Painel de templates ── lista (cada template com botão "Ver") + [Salvar template] [Voltar] (fora do container)
  Ver template ── [Usar template] [Exportar] [Excluir]  (+ [Voltar] fora do container)

Tudo que é editado vai direto pro Mongo (evento_config) — o painel só mostra o estado atual.
"""
from __future__ import annotations

import asyncio
import io
import json
import math
import re
import time

import discord

from utils import evento as ev
from utils.erros import registrar, mensagem_usuario

COR_ATIVO = discord.Color.from_str("#ff7a1a")
COR_INATIVO = discord.Color.from_str("#4b4b55")
TEMPLATES_POR_PAGINA = 6
MAX_TEMPLATES = 100


class Sessao:
    """Estado de UM painel aberto."""

    def __init__(self, bot, owner_id: int, scope: str, tipo: str, guild_id):
        self.bot = bot
        self.owner_id = owner_id
        self.scope = scope
        self.tipo = tipo                  # "global" | "servidor"
        self.guild_id = guild_id
        self.mensagem: discord.Message | None = None

    @property
    def guild_nome(self) -> str | None:
        g = self.bot.get_guild(self.guild_id) if self.guild_id else None
        return g.name if g else None

    @property
    def escopo_txt(self) -> str:
        if self.tipo == "global":
            return "🌍 **Global** (todos os servidores)"
        nome = f" — {self.guild_nome}" if self.guild_nome else ""
        return f"🏠 **Servidor** `{self.guild_id}`{nome}"

    async def cfg(self) -> dict:
        return await ev.obter_ou_criar_config(self.scope, self.tipo, self.guild_id)


# ─────────────────────────────────────────────────────────────────────────────
# Base (dono + tratamento de erro padronizado do bot)
# ─────────────────────────────────────────────────────────────────────────────

async def _responder_erro(interaction: discord.Interaction, error: Exception, local: str):
    codigo, incidente = await registrar(
        interaction.client, local, error,
        extra={"user_id": interaction.user.id, "guild_id": interaction.guild_id},
    )
    texto = mensagem_usuario(codigo, incidente)
    try:
        if interaction.response.is_done():
            await interaction.followup.send(texto, ephemeral=True)
        else:
            await interaction.response.send_message(texto, ephemeral=True)
    except discord.HTTPException:
        pass


class PainelView(discord.ui.LayoutView):
    def __init__(self, sessao: Sessao):
        super().__init__(timeout=900)
        self.sessao = sessao

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.sessao.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usar estes botões.", ephemeral=True)
            return False
        self.sessao.mensagem = interaction.message or self.sessao.mensagem
        return True

    async def on_timeout(self):
        # desliga os botões da mensagem (sem apagar nada)
        for item in self.walk_children():
            if isinstance(item, (discord.ui.Button, discord.ui.Select)):
                item.disabled = True
        if self.sessao.mensagem is not None:
            try:
                await self.sessao.mensagem.edit(view=self)
            except discord.HTTPException:
                pass

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        await _responder_erro(interaction, error, f"painel de evento ({getattr(item, 'label', None) or type(item).__name__})")


class ModalBase(discord.ui.Modal):
    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await _responder_erro(interaction, error, f"modal do painel de evento ({self.title})")


class ConfirmarView(discord.ui.View):
    """Confirmação ephemeral (Confirmar / Cancelar) pra ações que não dá pra desfazer."""

    def __init__(self, owner_id: int, ao_confirmar, rotulo: str = "Confirmar"):
        super().__init__(timeout=60)
        self.owner_id = owner_id
        self.ao_confirmar = ao_confirmar
        self.confirmar.label = rotulo

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("❌ Isso não é pra você.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.danger)
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await self.ao_confirmar(interaction)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="Cancelado.", view=None)


def _btn(label, emoji, style, callback, disabled=False) -> discord.ui.Button:
    b = discord.ui.Button(label=label, emoji=emoji, style=style, disabled=disabled)
    b.callback = callback
    return b


def _row(*items) -> discord.ui.ActionRow:
    row = discord.ui.ActionRow()
    for it in items:
        row.add_item(it)
    return row


def _sep() -> discord.ui.Separator:
    return discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small)


async def _ir_para(interaction: discord.Interaction, atual: PainelView | None, nova: PainelView):
    await interaction.response.edit_message(view=nova)
    if atual is not None:
        atual.stop()


def _linhas_reacoes(reacoes: list) -> str:
    if not reacoes:
        return "*Nenhuma reação ainda — clique em **Reações** pra adicionar.*"
    chances = ev.pct_chance(reacoes)
    return "\n".join(
        f"`{i}.` {r['display']} · peso `{r['peso']:g}` (**{c:.1f}%**) · {ev.fmt(r['preco'])} 💎"
        for i, (r, c) in enumerate(zip(reacoes, chances), 1)
    )


def _arquivo_json(nome: str, data: dict) -> discord.File:
    seguro = re.sub(r"[^\w\-]+", "_", nome).strip("_")[:40] or "evento"
    buf = io.BytesIO(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
    return discord.File(buf, filename=f"{seguro}.json")


# ─────────────────────────────────────────────────────────────────────────────
# Painel PRINCIPAL
# ─────────────────────────────────────────────────────────────────────────────

async def painel_principal(s: Sessao) -> PainelView:
    cfg = await s.cfg()
    v = PainelView(s)
    ativo = bool(cfg.get("ativo"))

    if ativo:
        status = f"🟢 **Ativo** desde <t:{int(cfg['iniciado_em'])}:R>"
    elif cfg.get("encerrado_em"):
        status = f"🔴 **Inativo** (encerrado <t:{int(cfg['encerrado_em'])}:R>)"
    else:
        status = "🔴 **Inativo**"

    aviso = ""
    if s.tipo == "servidor":
        glob = await ev.config_cache("global")
        if glob and glob.get("ativo"):
            aviso = "\n-# ℹ️ Há um evento global ativo — neste servidor o evento do servidor tem prioridade enquanto estiver ativo."

    c = discord.ui.Container(accent_color=COR_ATIVO if ativo else COR_INATIVO)
    c.add_item(discord.ui.TextDisplay(f"## 🎃 Configurar evento\n{s.escopo_txt}\n{status}{aviso}"))
    c.add_item(_sep())
    c.add_item(discord.ui.TextDisplay(
        f"**Nome:** {cfg.get('nome') or '*(sem nome)*'}\n"
        f"**Descrição:** {cfg.get('descricao') or '*(sem descrição)*'}"
    ))
    c.add_item(_sep())
    reacoes = cfg.get("reacoes", [])
    c.add_item(discord.ui.TextDisplay(f"**Reações ({len(reacoes)}/{ev.MAX_REACOES})**\n{_linhas_reacoes(reacoes)}"))
    c.add_item(discord.ui.TextDisplay(
        f"-# 🎲 Drop: **{cfg.get('drop_chance', ev.DROP_PADRAO['chance']):g}%** de chance por mensagem · "
        f"cooldown **{cfg.get('drop_cooldown', ev.DROP_PADRAO['cooldown'])}s** por usuário · "
        f"dura **{cfg.get('drop_duracao', ev.DROP_PADRAO['duracao'])}s**"
    ))
    c.add_item(_sep())

    async def on_nome(interaction: discord.Interaction):
        await interaction.response.send_modal(ModalNomeDescricao(s, v, cfg))

    async def on_reacoes(interaction: discord.Interaction):
        await interaction.response.send_modal(ModalReacoes(s, v, cfg))

    async def on_drops(interaction: discord.Interaction):
        await interaction.response.send_modal(ModalDrops(s, v, cfg))

    async def on_toggle(interaction: discord.Interaction):
        atual = await s.cfg()
        if atual.get("ativo"):
            async def confirmado(i: discord.Interaction):
                await ev.encerrar_evento(s.scope)
                await i.response.edit_message(
                    content=f"🔴 Evento **{atual.get('nome') or s.scope}** encerrado. As carteiras dos jogadores foram mantidas.",
                    view=None)
                try:
                    if s.mensagem is not None:
                        await s.mensagem.edit(view=await painel_principal(s))
                        v.stop()
                except discord.HTTPException:
                    pass

            await interaction.response.send_message(
                f"⚠️ Acabar o evento **{atual.get('nome') or s.scope}**?\n"
                "Os drops param e a lista de participantes dessa rodada é encerrada "
                "(as carteiras e os rubis dos jogadores **não** são apagados).",
                view=ConfirmarView(s.owner_id, confirmado, "Acabar evento"), ephemeral=True)
            return

        ok, res = await ev.iniciar_evento(s.scope)
        if not ok:
            return await interaction.response.send_message(f"❌ {res}", ephemeral=True)
        await _ir_para(interaction, v, await painel_principal(s))

    async def on_importar(interaction: discord.Interaction):
        await interaction.response.send_message(
            "📥 Envie o arquivo **.json** do evento **neste canal** em até **90s** (ou digite `cancelar`).",
            ephemeral=True)

        def check(m: discord.Message):
            return (m.author.id == s.owner_id and m.channel.id == interaction.channel_id
                    and (m.attachments or m.content.strip().lower() == "cancelar"))

        try:
            msg = await s.bot.wait_for("message", timeout=90, check=check)
        except asyncio.TimeoutError:
            return await interaction.followup.send("⌛ Tempo esgotado, nada foi importado.", ephemeral=True)

        if not msg.attachments:
            return await interaction.followup.send("Importação cancelada.", ephemeral=True)

        anexo = msg.attachments[0]
        if anexo.size > 200_000:
            return await interaction.followup.send("❌ Arquivo grande demais (máx. 200 KB).", ephemeral=True)
        try:
            data = json.loads((await anexo.read()).decode("utf-8-sig"))
        except Exception:
            return await interaction.followup.send("❌ Não consegui ler o arquivo — é um .json válido (UTF-8)?", ephemeral=True)

        campos, erros = ev.json_para_config(data, s.bot.emojis)
        if erros:
            return await interaction.followup.send("❌ **Problemas no .json:**\n" + "\n".join(f"• {e}" for e in erros)[:1800], ephemeral=True)
        if not campos:
            return await interaction.followup.send("❌ O .json não tem nenhum campo conhecido (`nome`, `descricao`, `reacoes`, `drop`).", ephemeral=True)

        await ev.salvar_campos(s.scope, campos)
        try:
            await msg.delete()
        except discord.HTTPException:
            pass
        try:
            if s.mensagem is not None:
                await s.mensagem.edit(view=await painel_principal(s))
                v.stop()
        except discord.HTTPException:
            pass
        await interaction.followup.send(
            "✅ Importado: " + ", ".join(f"`{k.replace('drop_', '')}`" for k in campos) + ".", ephemeral=True)

    async def on_templates(interaction: discord.Interaction):
        await _ir_para(interaction, v, await painel_templates(s))

    c.add_item(_row(
        _btn("Nome / Descrição", "✏️", discord.ButtonStyle.secondary, on_nome),
        _btn("Reações", "😀", discord.ButtonStyle.secondary, on_reacoes),
        _btn("Drops", "⚙️", discord.ButtonStyle.secondary, on_drops),
    ))
    c.add_item(_row(
        _btn("Acabar evento" if ativo else "Iniciar evento", "⏹️" if ativo else "▶️",
             discord.ButtonStyle.danger if ativo else discord.ButtonStyle.success, on_toggle),
        _btn("Importar .json", "📥", discord.ButtonStyle.secondary, on_importar),
        _btn("Templates", "📁", discord.ButtonStyle.primary, on_templates),
    ))
    v.add_item(c)
    return v


# ── modais do painel principal ───────────────────────────────────────────────

class ModalNomeDescricao(ModalBase, title="Nome e descrição do evento"):
    def __init__(self, s: Sessao, view: PainelView, cfg: dict):
        super().__init__(timeout=600)
        self.s, self.view = s, view
        self.nome = discord.ui.TextInput(label="Nome do evento", max_length=100,
                                         default=cfg.get("nome") or None, placeholder="ex.: Halloween 2026")
        self.desc = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=1000,
                                         required=False, default=cfg.get("descricao") or None,
                                         placeholder="O que é o evento, como funciona, até quando vai...")
        self.add_item(self.nome)
        self.add_item(self.desc)

    async def on_submit(self, interaction: discord.Interaction):
        await ev.salvar_campos(self.s.scope, {"nome": self.nome.value.strip(), "descricao": self.desc.value.strip()})
        await _ir_para(interaction, self.view, await painel_principal(self.s))


class ModalReacoes(ModalBase, title="Reações do evento"):
    def __init__(self, s: Sessao, view: PainelView, cfg: dict):
        super().__init__(timeout=600)
        self.s, self.view = s, view
        atual = "\n".join(ev.reacao_para_linha(r) for r in cfg.get("reacoes", []))
        self.campo = discord.ui.TextInput(
            label=f"Reações (até {ev.MAX_REACOES}) — uma por linha", style=discord.TextStyle.paragraph,
            max_length=2000, default=atual or None,
            placeholder="<nome:id>%1$1k  ou  :jack_o_lantern:%2$500  ou  🎃%0.5$2k")
        self.add_item(self.campo)

    async def on_submit(self, interaction: discord.Interaction):
        reacoes, erros = ev.parse_reacoes(self.campo.value, self.s.bot.emojis)
        if erros:
            return await interaction.response.send_message(
                "❌ **Nada foi salvo.** Corrija:\n" + "\n".join(f"• {e}" for e in erros)[:1800]
                + "\n\n-# Formato: `<nome:id>%peso$preço` (personalizado) ou `:nome:%peso$preço` / `🎃%peso$preço` (padrão). "
                  "Preço aceita `1k`, `2.5k`, `1m`...", ephemeral=True)
        await ev.salvar_campos(self.s.scope, {"reacoes": reacoes})
        await _ir_para(interaction, self.view, await painel_principal(self.s))


class ModalDrops(ModalBase, title="Ajustes dos drops"):
    def __init__(self, s: Sessao, view: PainelView, cfg: dict):
        super().__init__(timeout=600)
        self.s, self.view = s, view
        self.chance = discord.ui.TextInput(
            label="Chance de cair por mensagem (%)", max_length=8,
            default=f"{cfg.get('drop_chance', ev.DROP_PADRAO['chance']):g}")
        self.cooldown = discord.ui.TextInput(
            label="Cooldown por usuário (segundos)", max_length=5,
            default=str(cfg.get("drop_cooldown", ev.DROP_PADRAO["cooldown"])))
        self.duracao = discord.ui.TextInput(
            label="Quanto tempo a reação fica disponível (s)", max_length=4,
            default=str(cfg.get("drop_duracao", ev.DROP_PADRAO["duracao"])))
        for it in (self.chance, self.cooldown, self.duracao):
            self.add_item(it)

    async def on_submit(self, interaction: discord.Interaction):
        erros: list = []
        campos = ev.validar_drop(self.chance.value, self.cooldown.value, self.duracao.value, erros)
        if erros:
            return await interaction.response.send_message(
                "❌ **Nada foi salvo:**\n" + "\n".join(f"• {e}" for e in erros), ephemeral=True)
        await ev.salvar_campos(self.s.scope, campos)
        await _ir_para(interaction, self.view, await painel_principal(self.s))


# ─────────────────────────────────────────────────────────────────────────────
# Painel de TEMPLATES
# ─────────────────────────────────────────────────────────────────────────────

async def painel_templates(s: Sessao, pagina: int = 0) -> PainelView:
    total = await ev.evento_templates.count_documents({"scope": s.scope})
    paginas = max(1, math.ceil(total / TEMPLATES_POR_PAGINA))
    pagina = max(0, min(pagina, paginas - 1))
    docs = await (ev.evento_templates.find({"scope": s.scope})
                  .sort("nome", 1).skip(pagina * TEMPLATES_POR_PAGINA)
                  .limit(TEMPLATES_POR_PAGINA).to_list(TEMPLATES_POR_PAGINA))

    v = PainelView(s)
    c = discord.ui.Container(accent_color=COR_INATIVO)
    c.add_item(discord.ui.TextDisplay(
        f"## 📁 Templates do evento\n{s.escopo_txt}\n-# {total} template(s) · página {pagina + 1}/{paginas}"))
    c.add_item(_sep())

    if not docs:
        c.add_item(discord.ui.TextDisplay(
            "*Nenhum template salvo ainda.*\nUse **Salvar template** (abaixo) pra guardar a configuração atual do evento."))

    for d in docs:
        nome = d["nome"]
        qtd = len(d.get("data", {}).get("reacoes", []))

        async def on_ver(interaction: discord.Interaction, _n=nome):
            await _ir_para(interaction, v, await painel_template_ver(s, _n))

        c.add_item(discord.ui.Section(
            discord.ui.TextDisplay(f"**{nome}**\n-# {qtd} reação(ões) · salvo <t:{int(d.get('atualizado_em') or d.get('criado_em') or time.time())}:R>"),
            accessory=_btn("Ver", "👁️", discord.ButtonStyle.primary, on_ver),
        ))

    if paginas > 1:
        async def on_ant(interaction: discord.Interaction):
            await _ir_para(interaction, v, await painel_templates(s, pagina - 1))

        async def on_prox(interaction: discord.Interaction):
            await _ir_para(interaction, v, await painel_templates(s, pagina + 1))

        c.add_item(_row(
            _btn("Anterior", "◀️", discord.ButtonStyle.secondary, on_ant, disabled=pagina <= 0),
            _btn("Próxima", "▶️", discord.ButtonStyle.secondary, on_prox, disabled=pagina >= paginas - 1),
        ))
    v.add_item(c)

    async def on_salvar(interaction: discord.Interaction):
        await interaction.response.send_modal(ModalSalvarTemplate(s, v))

    async def on_voltar(interaction: discord.Interaction):
        await _ir_para(interaction, v, await painel_principal(s))

    # fora do container
    v.add_item(_row(
        _btn("Salvar template", "💾", discord.ButtonStyle.success, on_salvar),
        _btn("Voltar", "↩️", discord.ButtonStyle.secondary, on_voltar),
    ))
    return v


class ModalSalvarTemplate(ModalBase, title="Salvar template"):
    def __init__(self, s: Sessao, view: PainelView):
        super().__init__(timeout=600)
        self.s, self.view = s, view
        self.nome = discord.ui.TextInput(label="Nome do template", max_length=50, placeholder="ex.: halloween-classico")
        self.add_item(self.nome)

    async def on_submit(self, interaction: discord.Interaction):
        nome = re.sub(r"\s+", " ", self.nome.value).strip()
        if not nome:
            return await interaction.response.send_message("❌ Dê um nome pro template.", ephemeral=True)

        cfg = await self.s.cfg()
        if not cfg.get("reacoes"):
            return await interaction.response.send_message(
                "❌ Configure pelo menos 1 reação antes de salvar um template.", ephemeral=True)

        existe = await ev.evento_templates.find_one({"scope": self.s.scope, "nome": nome}, {"_id": 1})
        if not existe and await ev.evento_templates.count_documents({"scope": self.s.scope}) >= MAX_TEMPLATES:
            return await interaction.response.send_message(
                f"❌ Limite de {MAX_TEMPLATES} templates atingido. Exclua algum antes.", ephemeral=True)

        agora = time.time()
        await ev.evento_templates.update_one(
            {"scope": self.s.scope, "nome": nome},
            {"$set": {"data": ev.config_para_json(cfg), "atualizado_em": agora, "autor_id": interaction.user.id},
             "$setOnInsert": {"criado_em": agora}},
            upsert=True,
        )
        await _ir_para(interaction, self.view, await painel_templates(self.s))
        await interaction.followup.send(
            f"✅ Template **{nome}** {'atualizado' if existe else 'salvo'}.", ephemeral=True)


async def painel_template_ver(s: Sessao, nome: str) -> PainelView:
    doc = await ev.evento_templates.find_one({"scope": s.scope, "nome": nome})
    if not doc:
        return await painel_templates(s)
    data = doc.get("data", {})

    reacoes, erros = ev.parse_reacoes(" ".join(data.get("reacoes", [])), s.bot.emojis)
    corpo = _linhas_reacoes(reacoes) if not erros else "\n".join(f"`{x}`" for x in data.get("reacoes", []))
    drop = data.get("drop", {})

    v = PainelView(s)
    c = discord.ui.Container(accent_color=COR_INATIVO)
    c.add_item(discord.ui.TextDisplay(f"## 📄 Template: {nome}\n{s.escopo_txt}"))
    c.add_item(_sep())
    c.add_item(discord.ui.TextDisplay(
        f"**Nome:** {data.get('nome') or '*(sem nome)*'}\n"
        f"**Descrição:** {data.get('descricao') or '*(sem descrição)*'}"))
    c.add_item(_sep())
    c.add_item(discord.ui.TextDisplay(f"**Reações ({len(data.get('reacoes', []))})**\n{corpo}"))
    c.add_item(discord.ui.TextDisplay(
        f"-# 🎲 Drop: {drop.get('chance', ev.DROP_PADRAO['chance'])}% · cooldown {drop.get('cooldown', ev.DROP_PADRAO['cooldown'])}s · "
        f"dura {drop.get('duracao', ev.DROP_PADRAO['duracao'])}s"))
    c.add_item(_sep())

    async def on_usar(interaction: discord.Interaction):
        campos, errs = ev.json_para_config(data, s.bot.emojis)
        if errs:
            return await interaction.response.send_message(
                "❌ **Não deu pra aplicar:**\n" + "\n".join(f"• {e}" for e in errs)[:1800], ephemeral=True)
        await ev.salvar_campos(s.scope, campos)
        await _ir_para(interaction, v, await painel_principal(s))
        await interaction.followup.send(f"✅ Template **{nome}** aplicado ao evento.", ephemeral=True)

    async def on_exportar(interaction: discord.Interaction):
        await interaction.response.send_message(file=_arquivo_json(nome, data), ephemeral=True)

    async def on_excluir(interaction: discord.Interaction):
        async def confirmado(i: discord.Interaction):
            await ev.evento_templates.delete_one({"scope": s.scope, "nome": nome})
            await i.response.edit_message(content=f"🗑️ Template **{nome}** excluído.", view=None)
            try:
                if s.mensagem is not None:
                    await s.mensagem.edit(view=await painel_templates(s))
                    v.stop()
            except discord.HTTPException:
                pass

        await interaction.response.send_message(
            f"⚠️ Excluir o template **{nome}**?",
            view=ConfirmarView(s.owner_id, confirmado, "Excluir"), ephemeral=True)

    async def on_voltar(interaction: discord.Interaction):
        await _ir_para(interaction, v, await painel_templates(s))

    c.add_item(_row(
        _btn("Usar template", "✅", discord.ButtonStyle.success, on_usar),
        _btn("Exportar", "📤", discord.ButtonStyle.secondary, on_exportar),
        _btn("Excluir", "🗑️", discord.ButtonStyle.danger, on_excluir),
    ))
    v.add_item(c)
    v.add_item(_row(_btn("Voltar", "↩️", discord.ButtonStyle.secondary, on_voltar)))
    return v


async def abrir_painel(ctx, tipo: str, guild_id) -> discord.Message:
    """Chamado pelo `*cmdadmin evento configurar`."""
    scope = ev.scope_id(tipo, guild_id)
    s = Sessao(ctx.bot, ctx.author.id, scope, tipo, guild_id)
    view = await painel_principal(s)
    msg = await ctx.send(view=view)
    s.mensagem = msg
    return msg
