"""
Cog: Create
Comandos: /criar embed | /criar container | /criar enquete | /criar formulário

Embed/Container: cada comando monta um CONJUNTO de itens (até 10 embeds ou
até 3 containers) que são enviados juntos, na mesma mensagem. Fluxo:

  painel principal (mostra o conjunto inteiro, é o preview real)
      -> seleciona um item no dropdown
      -> painel de edição DAQUELE item (título, cor, campos, blocos, etc.)
      -> "⬅️ Voltar" retorna pro painel principal já atualizado
      -> "✅ Enviar" manda o conjunto inteiro pro canal escolhido

Enquete: painel de criação (título, descrição, cor, até 10 opções com emoji
personalizado, votação única ou múltipla, anônima ou não) -> ao enviar, cria
uma mensagem com botões de voto persistentes (sobrevivem a restart do bot,
via DynamicItem). Ao encerrar, a Crystal anuncia no canal quem venceu e com
qual %; um botão "Ver Votantes" mostra quem votou em quê (bloqueado se a
enquete for anônima). Votos ficam no Mongo (`poll_votes_col`).

Formulário: painel de criação (título, descrição, cor, até 25 perguntas —
texto curto/parágrafo ou múltipla escolha) -> ao publicar, cria uma mensagem
com o botão "Preencher Formulário". Cada usuário responde uma pergunta por
vez em uma sessão ephemeral (com setas ⏮️◀️▶️⏭️ pra navegar, botão de
responder ou menu de seleção conforme o tipo da pergunta, e Enviar/Cancelar),
exatamente como um formulário de candidatura profissional. Ao enviar, a
resposta vai pro canal de respostas com botões "Aceitar"/"Recusar" pra
staff (pede um motivo e avisa o autor por DM). Rascunhos ficam em
`form_drafts_col` e respostas em `form_respostas_col`.

Os conjuntos/enquetes/formulários ficam salvos no Mongo (`embeds_col` /
`containers_col` / `polls_col` / `forms_col`) por servidor+nome — os mesmos
dados usados pela dashboard do site.
"""

import io
import json
import re
import time

import discord
from bson import ObjectId
from discord.ext import commands
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.db import (
    embeds_col, containers_col,
    # NOVO — precisam existir em utils/db.py, ex: polls_col = db["polls"]
    polls_col, poll_votes_col, forms_col, form_respostas_col, form_drafts_col,
)
from utils.base_view import CrystalView

DEFAULT_COLOR = "#5865F2"
MAX_FIELDS = 25
MAX_EMBEDS_PER_SET = 10
MAX_CONTAINERS_PER_SET = 3
MAX_BLOCKS_PER_CONTAINER = 6
MAX_POLL_OPTIONS = 10
MAX_FORM_FIELDS = 25  # agora é um formulário multi-etapas (uma pergunta por vez), não um modal único
MAX_FORM_OPTIONS = 25  # opções por pergunta de múltipla escolha


def _parse_color(cor: str, fallback: int = 0x5865F2) -> int:
    if not cor:
        return fallback
    try:
        return int(cor.lstrip("#"), 16)
    except ValueError:
        return fallback


def _valida_url(url: str) -> bool:
    return not url or url.startswith("http://") or url.startswith("https://")


def _bool_pt(valor: str, default: bool = False) -> bool:
    if valor is None:
        return default
    return valor.strip().lower() in ("sim", "s", "true", "1", "yes", "y")


def _parse_emoji(valor: str) -> discord.PartialEmoji | None:
    """Aceita emoji unicode (😀) ou emoji personalizado (<:nome:id> / <a:nome:id>)."""
    valor = (valor or "").strip()
    if not valor:
        return None
    try:
        return discord.PartialEmoji.from_str(valor)
    except Exception:
        return None


def _barra(pct: float, tamanho: int = 12) -> str:
    cheio = round((pct / 100) * tamanho)
    return "█" * cheio + "░" * (tamanho - cheio)


# ══════════════════════════════════════════════════════════════════
# EMBED — item + conjunto (sessão)
# ══════════════════════════════════════════════════════════════════

class EmbedItem:
    def __init__(self):
        self.title = ""
        self.description = ""
        self.color = DEFAULT_COLOR
        self.footer = ""
        self.footer_icon = ""
        self.thumbnail = ""
        self.image = ""
        self.author_name = ""
        self.author_icon = ""
        self.fields: list[dict] = []

    def to_dict(self) -> dict:
        return {
            "title": self.title, "description": self.description, "color": self.color,
            "footer": self.footer, "footer_icon": self.footer_icon,
            "thumbnail": self.thumbnail, "image": self.image,
            "author_name": self.author_name, "author_icon": self.author_icon,
            "fields": self.fields,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EmbedItem":
        item = cls()
        item.title = d.get("title", "")
        item.description = d.get("description", "")
        item.color = d.get("color", DEFAULT_COLOR)
        item.footer = d.get("footer", "")
        item.footer_icon = d.get("footer_icon", "")
        item.thumbnail = d.get("thumbnail", "")
        item.image = d.get("image", "")
        item.author_name = d.get("author_name", "")
        item.author_icon = d.get("author_icon", "")
        item.fields = d.get("fields", [])[:MAX_FIELDS]
        return item

    def to_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title=self.title[:256] or None,
            description=self.description[:4096] or None,
            color=_parse_color(self.color),
        )
        if self.footer:
            embed.set_footer(text=self.footer[:2048], icon_url=self.footer_icon or None)
        if self.thumbnail:
            embed.set_thumbnail(url=self.thumbnail)
        if self.image:
            embed.set_image(url=self.image)
        if self.author_name:
            embed.set_author(name=self.author_name[:256], icon_url=self.author_icon or None)
        for f in self.fields[:MAX_FIELDS]:
            embed.add_field(name=f.get("name", "​")[:256] or "​", value=f.get("value", "​")[:1024] or "​", inline=f.get("inline", False))
        if not self.title and not self.description and not self.fields and not self.image:
            embed.description = "*Embed vazio — selecione-o no menu abaixo para editar.*"
        return embed


class EmbedSession:
    def __init__(self, guild_id: int, owner_id: int):
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.nome: str | None = None
        self.items: list[EmbedItem] = [EmbedItem()]
        self.channel_id: int | None = None

    def to_dict(self) -> dict:
        return {"embeds": [i.to_dict() for i in self.items]}

    def load_dict(self, d: dict):
        itens = [EmbedItem.from_dict(x) for x in d.get("embeds", [])]
        self.items = itens or [EmbedItem()]

    def embeds_preview(self) -> list[discord.Embed]:
        return [i.to_embed() for i in self.items][:MAX_EMBEDS_PER_SET]


# ══════════════════════════════════════════════════════════════════
# EMBED — modais (todos operam sobre session.items[idx])
# ══════════════════════════════════════════════════════════════════

class EmbedContentModal(discord.ui.Modal, title="📝 Título & Descrição"):
    title_input = discord.ui.TextInput(label="Título", max_length=256, required=False)
    description_input = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=4000, required=False)

    def __init__(self, session: EmbedSession, idx: int):
        super().__init__()
        self.session, self.idx = session, idx
        item = session.items[idx]
        self.title_input.default = item.title
        self.description_input.default = item.description

    async def on_submit(self, interaction: discord.Interaction):
        item = self.session.items[self.idx]
        item.title = self.title_input.value
        item.description = self.description_input.value
        await interaction.response.edit_message(embed=item.to_embed(), view=await EmbedEditView.build(self.session, self.idx))


class EmbedColorFooterModal(discord.ui.Modal, title="🎨 Cor & Rodapé"):
    color_input = discord.ui.TextInput(label="Cor (hex, ex: #5865F2)", max_length=7, required=False)
    footer_input = discord.ui.TextInput(label="Texto do rodapé", max_length=2048, required=False)
    footer_icon_input = discord.ui.TextInput(label="Ícone do rodapé (URL)", max_length=500, required=False)

    def __init__(self, session: EmbedSession, idx: int):
        super().__init__()
        self.session, self.idx = session, idx
        item = session.items[idx]
        self.color_input.default = item.color
        self.footer_input.default = item.footer
        self.footer_icon_input.default = item.footer_icon

    async def on_submit(self, interaction: discord.Interaction):
        if not _valida_url(self.footer_icon_input.value.strip()):
            return await interaction.response.send_message("❌ URL do ícone do rodapé inválida.", ephemeral=True)
        item = self.session.items[self.idx]
        cor = self.color_input.value.strip() or DEFAULT_COLOR
        item.color = cor if cor.startswith("#") else f"#{cor}"
        item.footer = self.footer_input.value
        item.footer_icon = self.footer_icon_input.value.strip()
        await interaction.response.edit_message(embed=item.to_embed(), view=await EmbedEditView.build(self.session, self.idx))


class EmbedImagesModal(discord.ui.Modal, title="🖼️ Imagens"):
    thumbnail_input = discord.ui.TextInput(label="Thumbnail (URL)", placeholder="https://...", max_length=500, required=False)
    image_input = discord.ui.TextInput(label="Imagem grande (URL)", placeholder="https://...", max_length=500, required=False)

    def __init__(self, session: EmbedSession, idx: int):
        super().__init__()
        self.session, self.idx = session, idx
        item = session.items[idx]
        self.thumbnail_input.default = item.thumbnail
        self.image_input.default = item.image

    async def on_submit(self, interaction: discord.Interaction):
        thumb, img = self.thumbnail_input.value.strip(), self.image_input.value.strip()
        if not _valida_url(thumb) or not _valida_url(img):
            return await interaction.response.send_message("❌ As URLs precisam começar com http/https.", ephemeral=True)
        item = self.session.items[self.idx]
        item.thumbnail, item.image = thumb, img
        await interaction.response.edit_message(embed=item.to_embed(), view=await EmbedEditView.build(self.session, self.idx))


class EmbedAuthorModal(discord.ui.Modal, title="👤 Autor"):
    name_input = discord.ui.TextInput(label="Nome do autor", max_length=256, required=False)
    icon_input = discord.ui.TextInput(label="Ícone do autor (URL)", max_length=500, required=False)

    def __init__(self, session: EmbedSession, idx: int):
        super().__init__()
        self.session, self.idx = session, idx
        item = session.items[idx]
        self.name_input.default = item.author_name
        self.icon_input.default = item.author_icon

    async def on_submit(self, interaction: discord.Interaction):
        if not _valida_url(self.icon_input.value.strip()):
            return await interaction.response.send_message("❌ URL do ícone inválida.", ephemeral=True)
        item = self.session.items[self.idx]
        item.author_name = self.name_input.value
        item.author_icon = self.icon_input.value.strip()
        await interaction.response.edit_message(embed=item.to_embed(), view=await EmbedEditView.build(self.session, self.idx))


class FieldModal(discord.ui.Modal):
    name_input = discord.ui.TextInput(label="Nome do field", max_length=256)
    value_input = discord.ui.TextInput(label="Valor do field", style=discord.TextStyle.paragraph, max_length=1024)
    inline_input = discord.ui.TextInput(label="Inline? (sim/não)", max_length=5, required=False)

    def __init__(self, session: EmbedSession, idx: int, field_idx: int | None = None):
        super().__init__(title="✏️ Editar Field" if field_idx is not None else "➕ Adicionar Field")
        self.session, self.idx, self.field_idx = session, idx, field_idx
        if field_idx is not None:
            f = session.items[idx].fields[field_idx]
            self.name_input.default = f.get("name", "")
            self.value_input.default = f.get("value", "")
            self.inline_input.default = "sim" if f.get("inline") else "não"
        else:
            self.inline_input.default = "não"

    async def on_submit(self, interaction: discord.Interaction):
        item = self.session.items[self.idx]
        data = {"name": self.name_input.value, "value": self.value_input.value, "inline": _bool_pt(self.inline_input.value, False)}
        if self.field_idx is not None:
            item.fields[self.field_idx] = data
        else:
            if len(item.fields) >= MAX_FIELDS:
                return await interaction.response.send_message(f"❌ Limite de {MAX_FIELDS} fields atingido.", ephemeral=True)
            item.fields.append(data)
        await interaction.response.edit_message(embed=item.to_embed(), view=await EmbedEditView.build(self.session, self.idx))


class SaveEmbedSetModal(discord.ui.Modal, title="💾 Salvar Conjunto de Embeds"):
    nome_input = discord.ui.TextInput(label="Nome do conjunto", max_length=50, placeholder="ex: regras, boas-vindas...")

    def __init__(self, session: EmbedSession):
        super().__init__()
        self.session = session
        self.nome_input.default = session.nome or ""

    async def on_submit(self, interaction: discord.Interaction):
        nome = self.nome_input.value.strip()[:50]
        if not nome:
            return await interaction.response.send_message("❌ Nome inválido.", ephemeral=True)
        self.session.nome = nome
        await embeds_col.update_one(
            {"guild_id": self.session.guild_id, "nome": nome},
            {"$set": {
                "guild_id": self.session.guild_id, "nome": nome, **self.session.to_dict(),
                "atualizado_em": int(time.time()), "atualizado_por": interaction.user.id,
            }, "$setOnInsert": {"criado_em": int(time.time())}},
            upsert=True,
        )
        await interaction.response.edit_message(
            content=f"💾 Conjunto salvo como `{nome}` ({len(self.session.items)} embed(s)).",
            embeds=self.session.embeds_preview(), view=await EmbedMainView.build(self.session),
        )


class ImportEmbedsJsonModal(discord.ui.Modal, title="📥 Importar JSON"):
    json_input = discord.ui.TextInput(label="Cole o JSON do conjunto (ou de 1 embed)", style=discord.TextStyle.paragraph, max_length=4000)

    def __init__(self, session: EmbedSession):
        super().__init__()
        self.session = session

    async def on_submit(self, interaction: discord.Interaction):
        try:
            data = json.loads(self.json_input.value)
        except json.JSONDecodeError:
            return await interaction.response.send_message("❌ JSON inválido.", ephemeral=True)
        if not isinstance(data, dict):
            return await interaction.response.send_message("❌ O JSON precisa ser um objeto.", ephemeral=True)
        if "embeds" in data:
            self.session.load_dict(data)
        else:
            # aceita também um único embed solto, adiciona ao conjunto
            if len(self.session.items) >= MAX_EMBEDS_PER_SET:
                return await interaction.response.send_message(f"❌ Limite de {MAX_EMBEDS_PER_SET} embeds por conjunto.", ephemeral=True)
            self.session.items.append(EmbedItem.from_dict(data))
        await interaction.response.edit_message(content="📥 JSON importado.", embeds=self.session.embeds_preview(), view=await EmbedMainView.build(self.session))


# ══════════════════════════════════════════════════════════════════
# EMBED — seletores auxiliares (dentro do painel de edição)
# ══════════════════════════════════════════════════════════════════

class FieldEditSelect(discord.ui.Select):
    def __init__(self, session: EmbedSession, idx: int):
        self.session, self.idx = session, idx
        options = [discord.SelectOption(label=f"{i+1}. {f.get('name','(sem nome)')[:90]}", value=str(i)) for i, f in enumerate(session.items[idx].fields[:25])]
        super().__init__(placeholder="✏️ Editar um field existente...", options=options, row=2)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(FieldModal(self.session, self.idx, int(self.values[0])))


class FieldRemoveSelect(discord.ui.Select):
    def __init__(self, session: EmbedSession, idx: int):
        self.session, self.idx = session, idx
        options = [discord.SelectOption(label=f"{i+1}. {f.get('name','(sem nome)')[:90]}", value=str(i)) for i, f in enumerate(session.items[idx].fields[:25])]
        super().__init__(placeholder="🗑️ Remover um field existente...", options=options, row=3)

    async def callback(self, interaction: discord.Interaction):
        item = self.session.items[self.idx]
        item.fields.pop(int(self.values[0]))
        await interaction.response.edit_message(embed=item.to_embed(), view=await EmbedEditView.build(self.session, self.idx))


class ChannelPickSelect(discord.ui.ChannelSelect):
    def __init__(self, session: EmbedSession):
        self.session = session
        super().__init__(placeholder="Selecione o canal de destino...", channel_types=[discord.ChannelType.text, discord.ChannelType.news])

    async def callback(self, interaction: discord.Interaction):
        self.session.channel_id = self.values[0].id
        await interaction.response.edit_message(content=f"📤 Canal de destino definido: {self.values[0].mention}", view=None)


class ChannelPickView(CrystalView):
    def __init__(self, session: EmbedSession):
        super().__init__(timeout=120)
        self.add_item(ChannelPickSelect(session))


class EmbedPickerSelect(discord.ui.Select):
    """Seleciona um CONJUNTO salvo (ou começa um novo) — fica no painel principal."""
    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(placeholder="📚 Selecionar / novo conjunto salvo...", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        session: EmbedSession = self.view.session
        valor = self.values[0]
        if valor == "__novo__":
            novo = EmbedSession(session.guild_id, session.owner_id)
            return await interaction.response.edit_message(content=None, embeds=novo.embeds_preview(), view=await EmbedMainView.build(novo))
        doc = await embeds_col.find_one({"guild_id": session.guild_id, "nome": valor})
        if not doc:
            return await interaction.response.send_message("❌ Conjunto não encontrado.", ephemeral=True)
        session.nome = valor
        session.load_dict(doc)
        await interaction.response.edit_message(content=f"📚 Editando conjunto `{valor}`.", embeds=session.embeds_preview(), view=await EmbedMainView.build(session))


class EmbedTargetSelect(discord.ui.Select):
    """Seleciona QUAL embed do conjunto editar — abre o painel de edição dele."""
    def __init__(self, session: EmbedSession):
        options = [
            discord.SelectOption(label=f"Embed {i+1}: {(it.title or 'sem título')[:80]}", value=str(i))
            for i, it in enumerate(session.items)
        ]
        super().__init__(placeholder="🔧 Selecionar embed para editar...", options=options, row=1)

    async def callback(self, interaction: discord.Interaction):
        session: EmbedSession = self.view.session
        idx = int(self.values[0])
        item = session.items[idx]
        await interaction.response.edit_message(content=f"✏️ Editando **Embed {idx+1}** — clique em ⬅️ Voltar quando terminar.", embed=item.to_embed(), view=await EmbedEditView.build(session, idx))


# ══════════════════════════════════════════════════════════════════
# EMBED — painel principal (mostra o CONJUNTO inteiro = preview real)
# ══════════════════════════════════════════════════════════════════

class EmbedMainView(CrystalView):
    def __init__(self, session: EmbedSession):
        super().__init__(timeout=600)
        self.session = session

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.session.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usar estes botões.", ephemeral=True)
            return False
        return True

    @classmethod
    async def build(cls, session: EmbedSession) -> "EmbedMainView":
        view = cls(session)
        cursor = embeds_col.find({"guild_id": session.guild_id}, {"nome": 1}).limit(24)
        salvos = [doc["nome"] async for doc in cursor]
        options = [discord.SelectOption(label="➕ Novo conjunto", value="__novo__", default=session.nome is None)]
        options += [discord.SelectOption(label=n, value=n, default=(n == session.nome)) for n in salvos]
        view.add_item(EmbedPickerSelect(options))
        view.add_item(EmbedTargetSelect(session))
        return view

    @discord.ui.button(label="Novo Embed", emoji="➕", style=discord.ButtonStyle.green, row=2)
    async def btn_novo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if len(self.session.items) >= MAX_EMBEDS_PER_SET:
            return await interaction.response.send_message(f"❌ Limite de {MAX_EMBEDS_PER_SET} embeds por conjunto (é o máximo do Discord por mensagem).", ephemeral=True)
        self.session.items.append(EmbedItem())
        await interaction.response.edit_message(embeds=self.session.embeds_preview(), view=await EmbedMainView.build(self.session))

    @discord.ui.button(label="Canal", emoji="📤", style=discord.ButtonStyle.grey, row=2)
    async def btn_canal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(view=ChannelPickView(self.session), ephemeral=True)

    @discord.ui.button(label="Salvar Conjunto", emoji="💾", style=discord.ButtonStyle.green, row=2)
    async def btn_salvar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SaveEmbedSetModal(self.session))

    @discord.ui.button(label="Importar JSON", emoji="📥", style=discord.ButtonStyle.grey, row=3)
    async def btn_importar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ImportEmbedsJsonModal(self.session))

    @discord.ui.button(label="Exportar JSON", emoji="📤", style=discord.ButtonStyle.grey, row=3)
    async def btn_exportar(self, interaction: discord.Interaction, button: discord.ui.Button):
        buf = io.BytesIO(json.dumps(self.session.to_dict(), ensure_ascii=False, indent=2).encode())
        await interaction.response.send_message(file=discord.File(buf, filename=f"{self.session.nome or 'embeds'}.json"), ephemeral=True)

    @discord.ui.button(label="Enviar Conjunto", emoji="✅", style=discord.ButtonStyle.success, row=4)
    async def btn_enviar(self, interaction: discord.Interaction, button: discord.ui.Button):
        canal = interaction.guild.get_channel(self.session.channel_id) if self.session.channel_id else interaction.channel
        if canal is None:
            return await interaction.response.send_message("❌ Canal de destino inválido.", ephemeral=True)
        try:
            await canal.send(embeds=self.session.embeds_preview())
        except discord.HTTPException as e:
            return await interaction.response.send_message(f"❌ Erro ao enviar: {e}", ephemeral=True)
        await interaction.response.send_message(f"✅ {len(self.session.items)} embed(s) enviado(s) em {canal.mention}!", ephemeral=True)


# ══════════════════════════════════════════════════════════════════
# EMBED — painel de edição (de UM item do conjunto)
# ══════════════════════════════════════════════════════════════════

class EmbedEditView(CrystalView):
    def __init__(self, session: EmbedSession, idx: int):
        super().__init__(timeout=600)
        self.session, self.idx = session, idx

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.session.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usar estes botões.", ephemeral=True)
            return False
        return True

    @classmethod
    async def build(cls, session: EmbedSession, idx: int) -> "EmbedEditView":
        view = cls(session, idx)
        item = session.items[idx]
        if item.fields:
            view.add_item(FieldEditSelect(session, idx))
            view.add_item(FieldRemoveSelect(session, idx))
        return view

    @discord.ui.button(label="Título/Descrição", emoji="📝", style=discord.ButtonStyle.blurple, row=0)
    async def btn_conteudo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedContentModal(self.session, self.idx))

    @discord.ui.button(label="Cor/Rodapé", emoji="🎨", style=discord.ButtonStyle.blurple, row=0)
    async def btn_cor(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedColorFooterModal(self.session, self.idx))

    @discord.ui.button(label="Imagens", emoji="🖼️", style=discord.ButtonStyle.blurple, row=0)
    async def btn_imagens(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedImagesModal(self.session, self.idx))

    @discord.ui.button(label="Autor", emoji="👤", style=discord.ButtonStyle.blurple, row=0)
    async def btn_autor(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedAuthorModal(self.session, self.idx))

    @discord.ui.button(label="Add Field", emoji="➕", style=discord.ButtonStyle.green, row=0)
    async def btn_add_field(self, interaction: discord.Interaction, button: discord.ui.Button):
        if len(self.session.items[self.idx].fields) >= MAX_FIELDS:
            return await interaction.response.send_message(f"❌ Limite de {MAX_FIELDS} fields atingido.", ephemeral=True)
        await interaction.response.send_modal(FieldModal(self.session, self.idx))

    @discord.ui.button(label="Excluir Este Embed", emoji="🗑️", style=discord.ButtonStyle.red, row=4)
    async def btn_excluir(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.session.items.pop(self.idx)
        if not self.session.items:
            self.session.items.append(EmbedItem())
        await interaction.response.edit_message(content=f"🗑️ Embed removido do conjunto.", embeds=self.session.embeds_preview(), view=await EmbedMainView.build(self.session))

    @discord.ui.button(label="Voltar", emoji="⬅️", style=discord.ButtonStyle.grey, row=4)
    async def btn_voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content=None, embeds=self.session.embeds_preview(), view=await EmbedMainView.build(self.session))


# ══════════════════════════════════════════════════════════════════
# CONTAINER (Components V2) — item + conjunto (sessão)
# ══════════════════════════════════════════════════════════════════

class ContainerItem:
    def __init__(self):
        self.accent_color = DEFAULT_COLOR
        self.blocks: list[dict] = []  # {"tipo": "texto"|"imagem"|"separador", ...}

    def to_dict(self) -> dict:
        return {"accent_color": self.accent_color, "blocks": self.blocks}

    @classmethod
    def from_dict(cls, d: dict) -> "ContainerItem":
        item = cls()
        item.accent_color = d.get("accent_color", DEFAULT_COLOR)
        item.blocks = d.get("blocks", [])[:MAX_BLOCKS_PER_CONTAINER]
        return item

    def build_component(self) -> discord.ui.Container:
        """Monta o Container DE VERDADE (Components V2) — é o preview real."""
        container = discord.ui.Container(accent_color=_parse_color(self.accent_color))
        if not self.blocks:
            container.add_item(discord.ui.TextDisplay("*Container vazio — selecione-o no menu abaixo para editar.*"))
        for b in self.blocks[:MAX_BLOCKS_PER_CONTAINER]:
            tipo = b.get("tipo")
            if tipo == "texto" and b.get("conteudo"):
                container.add_item(discord.ui.TextDisplay(b["conteudo"][:4000]))
            elif tipo == "imagem" and b.get("url"):
                gallery = discord.ui.MediaGallery()
                gallery.add_item(media=b["url"])
                container.add_item(gallery)
            elif tipo == "separador":
                spacing = discord.SeparatorSpacing.large if b.get("espaco") == "grande" else discord.SeparatorSpacing.small
                container.add_item(discord.ui.Separator(visible=bool(b.get("divisor", True)), spacing=spacing))
        return container


class ContainerSession:
    def __init__(self, guild_id: int, owner_id: int):
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.nome: str | None = None
        self.items: list[ContainerItem] = [ContainerItem()]
        self.channel_id: int | None = None

    def to_dict(self) -> dict:
        return {"containers": [i.to_dict() for i in self.items]}

    def load_dict(self, d: dict):
        itens = [ContainerItem.from_dict(x) for x in d.get("containers", [])]
        self.items = itens or [ContainerItem()]


# ══════════════════════════════════════════════════════════════════
# CONTAINER — view base com dono + helpers p/ montar itens dinâmicos
# ══════════════════════════════════════════════════════════════════

class OwnedLayoutView(discord.ui.LayoutView):
    def __init__(self, owner_id: int):
        super().__init__(timeout=600)
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usar estes botões.", ephemeral=True)
            return False
        return True


def _btn(label: str, emoji: str, style: discord.ButtonStyle, callback, disabled: bool = False) -> discord.ui.Button:
    b = discord.ui.Button(label=label, emoji=emoji, style=style, disabled=disabled)
    b.callback = callback
    return b


def _row(*items) -> discord.ui.ActionRow:
    row = discord.ui.ActionRow()
    for it in items:
        row.add_item(it)
    return row


def _block_label(b: dict) -> str:
    tipo = b.get("tipo")
    if tipo == "texto":
        return (b.get("conteudo", "") or "(vazio)")[:70].replace("\n", " ")
    if tipo == "imagem":
        return (b.get("url", "") or "(vazio)")[:70]
    if tipo == "separador":
        return f"separador ({b.get('espaco', 'pequeno')})"
    return "?"


def _block_emoji(b: dict) -> str:
    return {"texto": "📝", "imagem": "🖼️", "separador": "➖"}.get(b.get("tipo"), "❓")


# ══════════════════════════════════════════════════════════════════
# CONTAINER — modais de bloco
# ══════════════════════════════════════════════════════════════════

class TextBlockModal(discord.ui.Modal):
    conteudo_input = discord.ui.TextInput(label="Texto (aceita markdown)", style=discord.TextStyle.paragraph, max_length=4000)

    def __init__(self, session: ContainerSession, idx: int, block_idx: int | None = None):
        super().__init__(title="✏️ Editar Texto" if block_idx is not None else "➕ Adicionar Texto")
        self.session, self.idx, self.block_idx = session, idx, block_idx
        if block_idx is not None:
            self.conteudo_input.default = session.items[idx].blocks[block_idx].get("conteudo", "")

    async def on_submit(self, interaction: discord.Interaction):
        item = self.session.items[self.idx]
        bloco = {"tipo": "texto", "conteudo": self.conteudo_input.value}
        if self.block_idx is not None:
            item.blocks[self.block_idx] = bloco
        else:
            if len(item.blocks) >= MAX_BLOCKS_PER_CONTAINER:
                return await interaction.response.send_message(f"❌ Limite de {MAX_BLOCKS_PER_CONTAINER} blocos por container.", ephemeral=True)
            item.blocks.append(bloco)
        await interaction.response.edit_message(view=await build_container_edit_view(self.session, self.idx))


class ImageBlockModal(discord.ui.Modal):
    url_input = discord.ui.TextInput(label="URL da imagem", placeholder="https://...", max_length=500)

    def __init__(self, session: ContainerSession, idx: int, block_idx: int | None = None):
        super().__init__(title="✏️ Editar Imagem" if block_idx is not None else "➕ Adicionar Imagem")
        self.session, self.idx, self.block_idx = session, idx, block_idx
        if block_idx is not None:
            self.url_input.default = session.items[idx].blocks[block_idx].get("url", "")

    async def on_submit(self, interaction: discord.Interaction):
        url = self.url_input.value.strip()
        if not url or not _valida_url(url):
            return await interaction.response.send_message("❌ URL inválida.", ephemeral=True)
        item = self.session.items[self.idx]
        bloco = {"tipo": "imagem", "url": url}
        if self.block_idx is not None:
            item.blocks[self.block_idx] = bloco
        else:
            if len(item.blocks) >= MAX_BLOCKS_PER_CONTAINER:
                return await interaction.response.send_message(f"❌ Limite de {MAX_BLOCKS_PER_CONTAINER} blocos por container.", ephemeral=True)
            item.blocks.append(bloco)
        await interaction.response.edit_message(view=await build_container_edit_view(self.session, self.idx))


class ContainerColorModal(discord.ui.Modal, title="🎨 Cor de destaque"):
    color_input = discord.ui.TextInput(label="Cor (hex, ex: #5865F2)", max_length=7, required=False)

    def __init__(self, session: ContainerSession, idx: int):
        super().__init__()
        self.session, self.idx = session, idx
        self.color_input.default = session.items[idx].accent_color

    async def on_submit(self, interaction: discord.Interaction):
        cor = self.color_input.value.strip() or DEFAULT_COLOR
        self.session.items[self.idx].accent_color = cor if cor.startswith("#") else f"#{cor}"
        await interaction.response.edit_message(view=await build_container_edit_view(self.session, self.idx))


class SaveContainerSetModal(discord.ui.Modal, title="💾 Salvar Conjunto de Containers"):
    nome_input = discord.ui.TextInput(label="Nome do conjunto", max_length=50, placeholder="ex: regras, anuncio...")

    def __init__(self, session: ContainerSession):
        super().__init__()
        self.session = session
        self.nome_input.default = session.nome or ""

    async def on_submit(self, interaction: discord.Interaction):
        nome = self.nome_input.value.strip()[:50]
        if not nome:
            return await interaction.response.send_message("❌ Nome inválido.", ephemeral=True)
        self.session.nome = nome
        await containers_col.update_one(
            {"guild_id": self.session.guild_id, "nome": nome},
            {"$set": {
                "guild_id": self.session.guild_id, "nome": nome, **self.session.to_dict(),
                "atualizado_em": int(time.time()), "atualizado_por": interaction.user.id,
            }, "$setOnInsert": {"criado_em": int(time.time())}},
            upsert=True,
        )
        await interaction.response.edit_message(view=await build_container_main_view(self.session))
        await interaction.followup.send(f"💾 Conjunto salvo como `{nome}` ({len(self.session.items)} container(s)).", ephemeral=True)


class ImportContainersJsonModal(discord.ui.Modal, title="📥 Importar JSON"):
    json_input = discord.ui.TextInput(label="Cole o JSON do conjunto aqui", style=discord.TextStyle.paragraph, max_length=4000)

    def __init__(self, session: ContainerSession):
        super().__init__()
        self.session = session

    async def on_submit(self, interaction: discord.Interaction):
        try:
            data = json.loads(self.json_input.value)
        except json.JSONDecodeError:
            return await interaction.response.send_message("❌ JSON inválido.", ephemeral=True)
        if not isinstance(data, dict):
            return await interaction.response.send_message("❌ O JSON precisa ser um objeto.", ephemeral=True)
        self.session.load_dict(data)
        await interaction.response.edit_message(view=await build_container_main_view(self.session))
        await interaction.followup.send("📥 JSON importado.", ephemeral=True)


# ══════════════════════════════════════════════════════════════════
# CONTAINER — canal (popup simples, classic View)
# ══════════════════════════════════════════════════════════════════

class ContainerChannelPickSelect(discord.ui.ChannelSelect):
    def __init__(self, session: ContainerSession):
        self.session = session
        super().__init__(placeholder="Selecione o canal de destino...", channel_types=[discord.ChannelType.text, discord.ChannelType.news])

    async def callback(self, interaction: discord.Interaction):
        self.session.channel_id = self.values[0].id
        await interaction.response.edit_message(content=f"📤 Canal de destino definido: {self.values[0].mention}", view=None)


class ContainerChannelPickView(CrystalView):
    def __init__(self, session: ContainerSession):
        super().__init__(timeout=120)
        self.add_item(ContainerChannelPickSelect(session))


# ══════════════════════════════════════════════════════════════════
# CONTAINER — painel principal (LayoutView com preview real do conjunto inteiro)
# ══════════════════════════════════════════════════════════════════

async def build_container_main_view(session: ContainerSession) -> OwnedLayoutView:
    view = OwnedLayoutView(session.owner_id)
    view.session = session

    # preview real: cada item do conjunto como um Container de verdade
    for item in session.items:
        view.add_item(item.build_component())
    view.add_item(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))

    # seleção de conjunto salvo
    cursor = containers_col.find({"guild_id": session.guild_id}, {"nome": 1}).limit(24)
    salvos = [doc["nome"] async for doc in cursor]
    conjunto_select = discord.ui.Select(
        placeholder="📚 Selecionar / novo conjunto salvo...",
        options=[discord.SelectOption(label="➕ Novo conjunto", value="__novo__", default=session.nome is None)]
        + [discord.SelectOption(label=n, value=n, default=(n == session.nome)) for n in salvos],
    )

    async def _on_conjunto(interaction: discord.Interaction):
        valor = conjunto_select.values[0]
        if valor == "__novo__":
            novo = ContainerSession(session.guild_id, session.owner_id)
            return await interaction.response.edit_message(view=await build_container_main_view(novo))
        doc = await containers_col.find_one({"guild_id": session.guild_id, "nome": valor})
        if not doc:
            return await interaction.response.send_message("❌ Conjunto não encontrado.", ephemeral=True)
        session.nome = valor
        session.load_dict(doc)
        await interaction.response.edit_message(view=await build_container_main_view(session))

    conjunto_select.callback = _on_conjunto
    view.add_item(_row(conjunto_select))

    # seleção de qual container editar
    editar_select = discord.ui.Select(
        placeholder="🔧 Selecionar container para editar...",
        options=[discord.SelectOption(label=f"Container {i+1} ({len(it.blocks)} bloco(s))", value=str(i)) for i, it in enumerate(session.items)],
    )

    async def _on_editar(interaction: discord.Interaction):
        idx = int(editar_select.values[0])
        await interaction.response.edit_message(view=await build_container_edit_view(session, idx))

    editar_select.callback = _on_editar
    view.add_item(_row(editar_select))

    # botões: novo / canal / salvar
    async def _on_novo(interaction: discord.Interaction):
        if len(session.items) >= MAX_CONTAINERS_PER_SET:
            return await interaction.response.send_message(f"❌ Limite de {MAX_CONTAINERS_PER_SET} containers por conjunto (limite de componentes do Discord).", ephemeral=True)
        session.items.append(ContainerItem())
        await interaction.response.edit_message(view=await build_container_main_view(session))

    async def _on_canal(interaction: discord.Interaction):
        await interaction.response.send_message(view=ContainerChannelPickView(session), ephemeral=True)

    async def _on_salvar(interaction: discord.Interaction):
        await interaction.response.send_modal(SaveContainerSetModal(session))

    view.add_item(_row(
        _btn("Novo Container", "➕", discord.ButtonStyle.green, _on_novo),
        _btn("Canal", "📤", discord.ButtonStyle.grey, _on_canal),
        _btn("Salvar Conjunto", "💾", discord.ButtonStyle.green, _on_salvar),
    ))

    # botões: importar / exportar / enviar
    async def _on_importar(interaction: discord.Interaction):
        await interaction.response.send_modal(ImportContainersJsonModal(session))

    async def _on_exportar(interaction: discord.Interaction):
        buf = io.BytesIO(json.dumps(session.to_dict(), ensure_ascii=False, indent=2).encode())
        await interaction.response.send_message(file=discord.File(buf, filename=f"{session.nome or 'containers'}.json"), ephemeral=True)

    async def _on_enviar(interaction: discord.Interaction):
        canal = interaction.guild.get_channel(session.channel_id) if session.channel_id else interaction.channel
        if canal is None:
            return await interaction.response.send_message("❌ Canal de destino inválido.", ephemeral=True)
        envio = discord.ui.LayoutView(timeout=None)
        for it in session.items:
            envio.add_item(it.build_component())
        try:
            await canal.send(view=envio)
        except discord.HTTPException as e:
            return await interaction.response.send_message(f"❌ Erro ao enviar: {e}", ephemeral=True)
        await interaction.response.send_message(f"✅ {len(session.items)} container(s) enviado(s) em {canal.mention}!", ephemeral=True)

    view.add_item(_row(
        _btn("Importar JSON", "📥", discord.ButtonStyle.grey, _on_importar),
        _btn("Exportar JSON", "📤", discord.ButtonStyle.grey, _on_exportar),
        _btn("Enviar Conjunto", "✅", discord.ButtonStyle.success, _on_enviar),
    ))

    return view


# ══════════════════════════════════════════════════════════════════
# CONTAINER — painel de edição (de UM container do conjunto, preview real dele)
# ══════════════════════════════════════════════════════════════════

async def build_container_edit_view(session: ContainerSession, idx: int) -> OwnedLayoutView:
    view = OwnedLayoutView(session.owner_id)
    view.session = session
    item = session.items[idx]

    view.add_item(item.build_component())
    view.add_item(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))

    async def _on_add_texto(interaction: discord.Interaction):
        if len(item.blocks) >= MAX_BLOCKS_PER_CONTAINER:
            return await interaction.response.send_message(f"❌ Limite de {MAX_BLOCKS_PER_CONTAINER} blocos por container.", ephemeral=True)
        await interaction.response.send_modal(TextBlockModal(session, idx))

    async def _on_add_imagem(interaction: discord.Interaction):
        if len(item.blocks) >= MAX_BLOCKS_PER_CONTAINER:
            return await interaction.response.send_message(f"❌ Limite de {MAX_BLOCKS_PER_CONTAINER} blocos por container.", ephemeral=True)
        await interaction.response.send_modal(ImageBlockModal(session, idx))

    async def _on_add_separador(interaction: discord.Interaction):
        if len(item.blocks) >= MAX_BLOCKS_PER_CONTAINER:
            return await interaction.response.send_message(f"❌ Limite de {MAX_BLOCKS_PER_CONTAINER} blocos por container.", ephemeral=True)
        await interaction.response.edit_message(view=build_separator_picker_view(session, idx))

    async def _on_cor(interaction: discord.Interaction):
        await interaction.response.send_modal(ContainerColorModal(session, idx))

    view.add_item(_row(
        _btn("Texto", "📝", discord.ButtonStyle.green, _on_add_texto),
        _btn("Imagem", "🖼️", discord.ButtonStyle.green, _on_add_imagem),
        _btn("Separador", "➖", discord.ButtonStyle.green, _on_add_separador),
        _btn("Cor", "🎨", discord.ButtonStyle.blurple, _on_cor),
    ))

    if item.blocks:
        editar_bloco_select = discord.ui.Select(
            placeholder="✏️ Editar um bloco existente...",
            options=[discord.SelectOption(label=f"{i+1}. {_block_label(b)}", value=str(i), emoji=_block_emoji(b)) for i, b in enumerate(item.blocks[:25])],
        )

        async def _on_editar_bloco(interaction: discord.Interaction):
            bidx = int(editar_bloco_select.values[0])
            bloco = item.blocks[bidx]
            tipo = bloco.get("tipo")
            if tipo == "texto":
                await interaction.response.send_modal(TextBlockModal(session, idx, bidx))
            elif tipo == "imagem":
                await interaction.response.send_modal(ImageBlockModal(session, idx, bidx))
            else:
                await interaction.response.edit_message(view=build_separator_picker_view(session, idx, bidx))

        editar_bloco_select.callback = _on_editar_bloco
        view.add_item(_row(editar_bloco_select))

        remover_bloco_select = discord.ui.Select(
            placeholder="🗑️ Remover um bloco existente...",
            options=[discord.SelectOption(label=f"{i+1}. {_block_label(b)}", value=str(i), emoji=_block_emoji(b)) for i, b in enumerate(item.blocks[:25])],
        )

        async def _on_remover_bloco(interaction: discord.Interaction):
            item.blocks.pop(int(remover_bloco_select.values[0]))
            await interaction.response.edit_message(view=await build_container_edit_view(session, idx))

        remover_bloco_select.callback = _on_remover_bloco
        view.add_item(_row(remover_bloco_select))

    async def _on_excluir(interaction: discord.Interaction):
        session.items.pop(idx)
        if not session.items:
            session.items.append(ContainerItem())
        await interaction.response.edit_message(view=await build_container_main_view(session))

    async def _on_voltar(interaction: discord.Interaction):
        await interaction.response.edit_message(view=await build_container_main_view(session))

    view.add_item(_row(
        _btn("Excluir Este Container", "🗑️", discord.ButtonStyle.red, _on_excluir),
        _btn("Voltar", "⬅️", discord.ButtonStyle.grey, _on_voltar),
    ))

    return view


def build_separator_picker_view(session: ContainerSession, idx: int, block_idx: int | None = None) -> OwnedLayoutView:
    """Painel temporário só com os botões de espaçamento do separador (sem texto livre)."""
    view = OwnedLayoutView(session.owner_id)
    item = session.items[idx]
    view.add_item(discord.ui.TextDisplay("**Escolha o espaçamento do separador:**"))

    async def _aplicar(interaction: discord.Interaction, espaco: str, divisor: bool):
        bloco = {"tipo": "separador", "espaco": espaco, "divisor": divisor}
        if block_idx is not None:
            item.blocks[block_idx] = bloco
        else:
            item.blocks.append(bloco)
        await interaction.response.edit_message(view=await build_container_edit_view(session, idx))

    async def _pequeno(interaction: discord.Interaction):
        await _aplicar(interaction, "pequeno", False)

    async def _grande(interaction: discord.Interaction):
        await _aplicar(interaction, "grande", False)

    async def _pequeno_linha(interaction: discord.Interaction):
        await _aplicar(interaction, "pequeno", True)

    async def _grande_linha(interaction: discord.Interaction):
        await _aplicar(interaction, "grande", True)

    async def _cancelar(interaction: discord.Interaction):
        await interaction.response.edit_message(view=await build_container_edit_view(session, idx))

    view.add_item(_row(
        _btn("Pequeno", "▫️", discord.ButtonStyle.grey, _pequeno),
        _btn("Grande", "⬜", discord.ButtonStyle.grey, _grande),
    ))
    view.add_item(_row(
        _btn("Pequeno c/ linha", "➖", discord.ButtonStyle.grey, _pequeno_linha),
        _btn("Grande c/ linha", "➖", discord.ButtonStyle.grey, _grande_linha),
    ))
    view.add_item(_row(_btn("Cancelar", "✖️", discord.ButtonStyle.red, _cancelar)))
    return view


# ══════════════════════════════════════════════════════════════════
# ENQUETE — item + sessão
# ══════════════════════════════════════════════════════════════════

class PollSession:
    def __init__(self, guild_id: int, owner_id: int):
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.nome: str | None = None
        self.titulo = ""
        self.descricao = ""
        self.cor = DEFAULT_COLOR
        self.opcoes: list[dict] = []  # {"emoji": str, "texto": str}
        self.multipla = False
        self.anonima = False
        self.channel_id: int | None = None

    def to_dict(self) -> dict:
        return {
            "titulo": self.titulo, "descricao": self.descricao, "cor": self.cor,
            "opcoes": self.opcoes, "multipla": self.multipla, "anonima": self.anonima,
        }

    def load_dict(self, d: dict):
        self.titulo = d.get("titulo", "")
        self.descricao = d.get("descricao", "")
        self.cor = d.get("cor", DEFAULT_COLOR)
        self.opcoes = d.get("opcoes", [])[:MAX_POLL_OPTIONS]
        self.multipla = d.get("multipla", False)
        self.anonima = d.get("anonima", False)

    def to_embed(self, votos: dict | None = None, encerrada: bool = False) -> discord.Embed:
        return _build_poll_embed(self.titulo, self.descricao, self.cor, self.opcoes, votos, self.anonima, self.multipla, encerrada)


def _build_poll_embed(titulo: str, descricao: str, cor: str, opcoes: list[dict], votos: dict | None, anonima: bool, multipla: bool, encerrada: bool = False) -> discord.Embed:
    votos = votos or {}
    embed = discord.Embed(title=(titulo or "📊 Enquete")[:256], description=descricao[:4096] or None, color=_parse_color(cor))
    total = sum(len(v) for v in votos.values())
    if not opcoes:
        embed.add_field(name="​", value="*Nenhuma opção adicionada ainda — clique em ➕ Adicionar Opção.*", inline=False)
    for i, op in enumerate(opcoes[:MAX_POLL_OPTIONS]):
        qtd = len(votos.get(str(i), []))
        pct = (qtd / total * 100) if total else 0
        nome = f"{op.get('emoji', '') or ''} {op.get('texto', '')}".strip()[:256]
        embed.add_field(name=nome or "​", value=f"{_barra(pct)} `{pct:.0f}%` — **{qtd}** voto(s)", inline=False)
    tags = []
    tags.append("🔓 Múltipla escolha" if multipla else "🔒 Escolha única")
    tags.append("🙈 Anônima" if anonima else "👁️ Pública")
    if encerrada:
        tags.append("⛔ Encerrada")
    embed.set_footer(text=" • ".join(tags) + (f" • {total} voto(s) no total" if total else ""))
    return embed


# ══════════════════════════════════════════════════════════════════
# ENQUETE — modais
# ══════════════════════════════════════════════════════════════════

class PollContentModal(discord.ui.Modal, title="📝 Título & Descrição"):
    titulo_input = discord.ui.TextInput(label="Título da enquete", max_length=256, required=False)
    descricao_input = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=1000, required=False)

    def __init__(self, session: PollSession):
        super().__init__()
        self.session = session
        self.titulo_input.default = session.titulo
        self.descricao_input.default = session.descricao

    async def on_submit(self, interaction: discord.Interaction):
        self.session.titulo = self.titulo_input.value
        self.session.descricao = self.descricao_input.value
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await PollMainView.build(self.session))


class PollColorModal(discord.ui.Modal, title="🎨 Cor da Enquete"):
    color_input = discord.ui.TextInput(label="Cor (hex, ex: #5865F2)", max_length=7, required=False)

    def __init__(self, session: PollSession):
        super().__init__()
        self.session = session
        self.color_input.default = session.cor

    async def on_submit(self, interaction: discord.Interaction):
        cor = self.color_input.value.strip() or DEFAULT_COLOR
        self.session.cor = cor if cor.startswith("#") else f"#{cor}"
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await PollMainView.build(self.session))


class PollOptionModal(discord.ui.Modal):
    emoji_input = discord.ui.TextInput(label="Emoji (opcional, padrão ou personalizado)", max_length=60, required=False, placeholder="🔥 ou <:nome:id>")
    texto_input = discord.ui.TextInput(label="Texto da opção", max_length=150)

    def __init__(self, session: PollSession, idx: int | None = None):
        super().__init__(title="✏️ Editar Opção" if idx is not None else "➕ Adicionar Opção")
        self.session, self.idx = session, idx
        if idx is not None:
            op = session.opcoes[idx]
            self.emoji_input.default = op.get("emoji", "")
            self.texto_input.default = op.get("texto", "")

    async def on_submit(self, interaction: discord.Interaction):
        emoji_raw = self.emoji_input.value.strip()
        if emoji_raw and _parse_emoji(emoji_raw) is None:
            return await interaction.response.send_message("❌ Emoji inválido — use um emoji padrão ou um emoji personalizado deste servidor.", ephemeral=True)
        op = {"emoji": emoji_raw, "texto": self.texto_input.value}
        if self.idx is not None:
            self.session.opcoes[self.idx] = op
        else:
            if len(self.session.opcoes) >= MAX_POLL_OPTIONS:
                return await interaction.response.send_message(f"❌ Limite de {MAX_POLL_OPTIONS} opções por enquete.", ephemeral=True)
            self.session.opcoes.append(op)
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await PollMainView.build(self.session))


class SavePollModal(discord.ui.Modal, title="💾 Salvar Enquete"):
    nome_input = discord.ui.TextInput(label="Nome da enquete", max_length=50, placeholder="ex: feedback-evento...")

    def __init__(self, session: PollSession):
        super().__init__()
        self.session = session
        self.nome_input.default = session.nome or ""

    async def on_submit(self, interaction: discord.Interaction):
        nome = self.nome_input.value.strip().replace(":", "-")[:50]
        if not nome:
            return await interaction.response.send_message("❌ Nome inválido.", ephemeral=True)
        self.session.nome = nome
        await polls_col.update_one(
            {"guild_id": self.session.guild_id, "nome": nome},
            {"$set": {
                "guild_id": self.session.guild_id, "nome": nome, **self.session.to_dict(),
                "atualizado_em": int(time.time()), "atualizado_por": interaction.user.id,
            }, "$setOnInsert": {"criado_em": int(time.time())}},
            upsert=True,
        )
        await interaction.response.edit_message(
            content=f"💾 Enquete salva como `{nome}`.", embed=self.session.to_embed(), view=await PollMainView.build(self.session),
        )


# ══════════════════════════════════════════════════════════════════
# ENQUETE — seletores auxiliares
# ══════════════════════════════════════════════════════════════════

class PollOptionEditSelect(discord.ui.Select):
    def __init__(self, session: PollSession):
        self.session = session
        options = [discord.SelectOption(label=f"{i+1}. {op.get('texto','(sem texto)')[:90]}", value=str(i)) for i, op in enumerate(session.opcoes[:25])]
        super().__init__(placeholder="✏️ Editar uma opção existente...", options=options, row=1)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(PollOptionModal(self.session, int(self.values[0])))


class PollOptionRemoveSelect(discord.ui.Select):
    def __init__(self, session: PollSession):
        self.session = session
        options = [discord.SelectOption(label=f"{i+1}. {op.get('texto','(sem texto)')[:90]}", value=str(i)) for i, op in enumerate(session.opcoes[:25])]
        super().__init__(placeholder="🗑️ Remover uma opção existente...", options=options, row=2)

    async def callback(self, interaction: discord.Interaction):
        self.session.opcoes.pop(int(self.values[0]))
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await PollMainView.build(self.session))


class PollPickerSelect(discord.ui.Select):
    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(placeholder="📚 Selecionar / nova enquete salva...", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        session: PollSession = self.view.session
        valor = self.values[0]
        if valor == "__novo__":
            novo = PollSession(session.guild_id, session.owner_id)
            return await interaction.response.edit_message(content=None, embed=novo.to_embed(), view=await PollMainView.build(novo))
        doc = await polls_col.find_one({"guild_id": session.guild_id, "nome": valor})
        if not doc:
            return await interaction.response.send_message("❌ Enquete não encontrada.", ephemeral=True)
        session.nome = valor
        session.load_dict(doc)
        await interaction.response.edit_message(content=f"📚 Editando enquete `{valor}`.", embed=session.to_embed(), view=await PollMainView.build(session))


class PollChannelPickSelect(discord.ui.ChannelSelect):
    def __init__(self, session: PollSession):
        self.session = session
        super().__init__(placeholder="Selecione o canal de destino...", channel_types=[discord.ChannelType.text, discord.ChannelType.news])

    async def callback(self, interaction: discord.Interaction):
        self.session.channel_id = self.values[0].id
        await interaction.response.edit_message(content=f"📤 Canal de destino definido: {self.values[0].mention}", view=None)


class PollChannelPickView(CrystalView):
    def __init__(self, session: PollSession):
        super().__init__(timeout=120)
        self.add_item(PollChannelPickSelect(session))


# ══════════════════════════════════════════════════════════════════
# ENQUETE — painel principal
# ══════════════════════════════════════════════════════════════════

class PollMainView(CrystalView):
    def __init__(self, session: PollSession):
        super().__init__(timeout=600)
        self.session = session

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.session.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usar estes botões.", ephemeral=True)
            return False
        return True

    @classmethod
    async def build(cls, session: PollSession) -> "PollMainView":
        view = cls(session)
        cursor = polls_col.find({"guild_id": session.guild_id}, {"nome": 1}).limit(24)
        salvos = [doc["nome"] async for doc in cursor]
        options = [discord.SelectOption(label="➕ Nova enquete", value="__novo__", default=session.nome is None)]
        options += [discord.SelectOption(label=n, value=n, default=(n == session.nome)) for n in salvos]
        view.add_item(PollPickerSelect(options))
        if session.opcoes:
            view.add_item(PollOptionEditSelect(session))
            view.add_item(PollOptionRemoveSelect(session))
        return view

    @discord.ui.button(label="Título/Descrição", emoji="📝", style=discord.ButtonStyle.blurple, row=3)
    async def btn_conteudo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PollContentModal(self.session))

    @discord.ui.button(label="Cor", emoji="🎨", style=discord.ButtonStyle.blurple, row=3)
    async def btn_cor(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PollColorModal(self.session))

    @discord.ui.button(label="Adicionar Opção", emoji="➕", style=discord.ButtonStyle.green, row=3)
    async def btn_add_opcao(self, interaction: discord.Interaction, button: discord.ui.Button):
        if len(self.session.opcoes) >= MAX_POLL_OPTIONS:
            return await interaction.response.send_message(f"❌ Limite de {MAX_POLL_OPTIONS} opções por enquete.", ephemeral=True)
        await interaction.response.send_modal(PollOptionModal(self.session))

    @discord.ui.button(label="Múltipla Escolha", emoji="🔓", style=discord.ButtonStyle.grey, row=3)
    async def btn_multipla(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.session.multipla = not self.session.multipla
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await PollMainView.build(self.session))

    @discord.ui.button(label="Anônima", emoji="🙈", style=discord.ButtonStyle.grey, row=3)
    async def btn_anonima(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.session.anonima = not self.session.anonima
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await PollMainView.build(self.session))

    @discord.ui.button(label="Canal", emoji="📤", style=discord.ButtonStyle.grey, row=4)
    async def btn_canal(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(view=PollChannelPickView(self.session), ephemeral=True)

    @discord.ui.button(label="Salvar Enquete", emoji="💾", style=discord.ButtonStyle.green, row=4)
    async def btn_salvar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SavePollModal(self.session))

    @discord.ui.button(label="Enviar Enquete", emoji="✅", style=discord.ButtonStyle.success, row=4)
    async def btn_enviar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.session.opcoes:
            return await interaction.response.send_message("❌ Adicione pelo menos uma opção antes de enviar.", ephemeral=True)
        canal = interaction.guild.get_channel(self.session.channel_id) if self.session.channel_id else interaction.channel
        if canal is None:
            return await interaction.response.send_message("❌ Canal de destino inválido.", ephemeral=True)
        try:
            msg = await canal.send(embed=self.session.to_embed())
        except discord.HTTPException as e:
            return await interaction.response.send_message(f"❌ Erro ao enviar: {e}", ephemeral=True)
        await poll_votes_col.insert_one({
            "message_id": msg.id, "channel_id": canal.id, "guild_id": self.session.guild_id,
            "owner_id": self.session.owner_id, "titulo": self.session.titulo, "descricao": self.session.descricao,
            "cor": self.session.cor, "opcoes": self.session.opcoes, "multipla": self.session.multipla,
            "anonima": self.session.anonima, "votos": {}, "encerrada": False, "criado_em": int(time.time()),
        })
        view = _build_poll_vote_view(msg.id, self.session.opcoes, {}, encerrada=False)
        await msg.edit(view=view)
        await interaction.response.send_message(f"✅ Enquete enviada em {canal.mention}!", ephemeral=True)


# ══════════════════════════════════════════════════════════════════
# ENQUETE — votação ao vivo (persistente, sobrevive a restart)
# ══════════════════════════════════════════════════════════════════

def _build_poll_vote_view(message_id: int, opcoes: list[dict], votos: dict, encerrada: bool) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for i, op in enumerate(opcoes[:MAX_POLL_OPTIONS]):
        view.add_item(PollVoteButton(message_id, i, op.get("texto", f"Opção {i+1}"), op.get("emoji", ""), disabled=encerrada))
    if not encerrada:
        view.add_item(PollCloseButton(message_id))
    view.add_item(PollVotersButton(message_id))
    return view


def _poll_resultado_texto(doc: dict, votos: dict) -> str:
    opcoes = doc.get("opcoes", [])
    contagem = [len(votos.get(str(i), [])) for i in range(len(opcoes))]
    total = sum(contagem)
    titulo = doc.get("titulo") or "Enquete"
    if total == 0:
        return f"📊 A enquete **{titulo}** encerrou sem nenhum voto registrado."
    maior = max(contagem)
    pct = maior / total * 100
    vencedores = [i for i, c in enumerate(contagem) if c == maior]
    if len(vencedores) == 1:
        op = opcoes[vencedores[0]]
        nome_op = f"{op.get('emoji', '')} {op.get('texto', '')}".strip()
        return f"🏆 A enquete **{titulo}** encerrou!\nVencedor: **{nome_op}** com **{pct:.0f}%** dos votos ({maior} de {total})."
    nomes = ", ".join(f"**{opcoes[i].get('emoji', '')} {opcoes[i].get('texto', '')}**".strip() for i in vencedores)
    return f"🤝 A enquete **{titulo}** encerrou em **empate** entre: {nomes} — cada uma com **{pct:.0f}%** dos votos ({maior} de {total})."


class PollVoteButton(discord.ui.DynamicItem[discord.ui.Button], template=r"poll:vote:(?P<msg_id>[0-9]+):(?P<opt_idx>[0-9]+)"):
    def __init__(self, message_id: int, opt_idx: int, label: str = "", emoji: str = "", disabled: bool = False):
        super().__init__(discord.ui.Button(
            label=(label or "Opção")[:80], emoji=_parse_emoji(emoji), style=discord.ButtonStyle.blurple,
            custom_id=f"poll:vote:{message_id}:{opt_idx}", disabled=disabled,
        ))
        self.message_id, self.opt_idx = message_id, opt_idx

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["msg_id"]), int(match["opt_idx"]))

    async def callback(self, interaction: discord.Interaction):
        doc = await poll_votes_col.find_one({"message_id": self.message_id})
        if not doc:
            return await interaction.response.send_message("❌ Esta enquete não foi encontrada (pode ter sido apagada).", ephemeral=True)
        if doc.get("encerrada"):
            return await interaction.response.send_message("⛔ Esta enquete já foi encerrada.", ephemeral=True)
        votos = doc.get("votos", {})
        uid = str(interaction.user.id)
        chave = str(self.opt_idx)
        ja_votou_aqui = uid in votos.get(chave, [])
        if not doc.get("multipla"):
            for k in list(votos.keys()):
                if uid in votos[k]:
                    votos[k].remove(uid)
        if ja_votou_aqui:
            votos.setdefault(chave, [])
            if uid in votos[chave]:
                votos[chave].remove(uid)
        else:
            votos.setdefault(chave, []).append(uid)
        await poll_votes_col.update_one({"message_id": self.message_id}, {"$set": {"votos": votos}})
        embed = _build_poll_embed(doc["titulo"], doc["descricao"], doc["cor"], doc["opcoes"], votos, doc["anonima"], doc["multipla"])
        view = _build_poll_vote_view(self.message_id, doc["opcoes"], votos, encerrada=False)
        await interaction.response.edit_message(embed=embed, view=view)


class PollCloseButton(discord.ui.DynamicItem[discord.ui.Button], template=r"poll:fechar:(?P<msg_id>[0-9]+)"):
    def __init__(self, message_id: int):
        super().__init__(discord.ui.Button(label="Encerrar Enquete", emoji="🔒", style=discord.ButtonStyle.red, custom_id=f"poll:fechar:{message_id}"))
        self.message_id = message_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["msg_id"]))

    async def callback(self, interaction: discord.Interaction):
        doc = await poll_votes_col.find_one({"message_id": self.message_id})
        if not doc:
            return await interaction.response.send_message("❌ Esta enquete não foi encontrada.", ephemeral=True)
        if interaction.user.id != doc.get("owner_id") and not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("❌ Só quem criou a enquete (ou um moderador) pode encerrá-la.", ephemeral=True)
        await poll_votes_col.update_one({"message_id": self.message_id}, {"$set": {"encerrada": True}})
        votos = doc.get("votos", {})
        embed = _build_poll_embed(doc["titulo"], doc["descricao"], doc["cor"], doc["opcoes"], votos, doc["anonima"], doc["multipla"], encerrada=True)
        view = _build_poll_vote_view(self.message_id, doc["opcoes"], votos, encerrada=True)
        await interaction.response.edit_message(embed=embed, view=view)
        # Anuncia o vencedor (ou o empate) no canal da enquete
        canal = interaction.guild.get_channel(doc.get("channel_id")) or interaction.channel
        if canal is not None:
            try:
                await canal.send(_poll_resultado_texto(doc, votos))
            except discord.HTTPException:
                pass


class PollVotersButton(discord.ui.DynamicItem[discord.ui.Button], template=r"poll:votantes:(?P<msg_id>[0-9]+)"):
    def __init__(self, message_id: int):
        super().__init__(discord.ui.Button(label="Ver Votantes", emoji="👥", style=discord.ButtonStyle.grey, custom_id=f"poll:votantes:{message_id}"))
        self.message_id = message_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["msg_id"]))

    async def callback(self, interaction: discord.Interaction):
        doc = await poll_votes_col.find_one({"message_id": self.message_id})
        if not doc:
            return await interaction.response.send_message("❌ Esta enquete não foi encontrada.", ephemeral=True)
        if doc.get("anonima"):
            return await interaction.response.send_message("🙈 Indisponível — o criador da enquete tornou esta enquete anônima.", ephemeral=True)
        votos = doc.get("votos", {})
        opcoes = doc.get("opcoes", [])
        if not any(votos.values()):
            return await interaction.response.send_message("Ainda não há nenhum voto registrado nesta enquete.", ephemeral=True)
        linhas = []
        for i, op in enumerate(opcoes[:MAX_POLL_OPTIONS]):
            ids = votos.get(str(i), [])
            nomes = ", ".join(f"<@{uid}>" for uid in ids) if ids else "*ninguém ainda*"
            nome_op = f"{op.get('emoji', '')} {op.get('texto', '')}".strip()
            linhas.append(f"**{nome_op}** ({len(ids)}): {nomes}")
        embed = discord.Embed(title="👥 Quem votou em quê", description="\n\n".join(linhas)[:4096], color=_parse_color(doc.get("cor", DEFAULT_COLOR)))
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ══════════════════════════════════════════════════════════════════
# FORMULÁRIO — item + sessão
# ══════════════════════════════════════════════════════════════════

class FormSession:
    def __init__(self, guild_id: int, owner_id: int):
        self.guild_id = guild_id
        self.owner_id = owner_id
        self.nome: str | None = None
        self.titulo = ""
        self.descricao = ""
        self.cor = DEFAULT_COLOR
        self.campos: list[dict] = []  # {"label","estilo","obrigatorio","placeholder","max_length"}
        self.channel_id: int | None = None       # canal onde o botão é publicado
        self.respostas_channel_id: int | None = None  # canal onde as respostas caem

    def to_dict(self) -> dict:
        return {
            "titulo": self.titulo, "descricao": self.descricao, "cor": self.cor, "campos": self.campos,
            "respostas_channel_id": self.respostas_channel_id,
        }

    def load_dict(self, d: dict):
        self.titulo = d.get("titulo", "")
        self.descricao = d.get("descricao", "")
        self.cor = d.get("cor", DEFAULT_COLOR)
        self.campos = d.get("campos", [])[:MAX_FORM_FIELDS]
        self.respostas_channel_id = d.get("respostas_channel_id")

    def to_embed(self) -> discord.Embed:
        embed = discord.Embed(title=(self.titulo or "📋 Formulário")[:256], description=self.descricao[:4096] or None, color=_parse_color(self.cor))
        if not self.campos:
            embed.add_field(name="​", value="*Nenhuma pergunta adicionada ainda — clique em ➕ Adicionar Pergunta.*", inline=False)
        for i, c in enumerate(self.campos[:MAX_FORM_FIELDS]):
            obrig = "obrigatória" if c.get("obrigatorio") else "opcional"
            if c.get("tipo") == "escolha":
                detalhe = f"múltipla escolha, {obrig} — opções: {', '.join(c.get('opcoes', [])) or '*nenhuma*'}"
            else:
                estilo = "parágrafo" if c.get("estilo") == "paragrafo" else "curto"
                detalhe = f"resposta {estilo}, {obrig}"
            embed.add_field(name=f"{i+1}. {c.get('label','(sem nome)')[:200]}", value=f"*{detalhe}*"[:1024], inline=False)
        embed.set_footer(text=f"{len(self.campos)}/{MAX_FORM_FIELDS} pergunta(s)")
        return embed


# ══════════════════════════════════════════════════════════════════
# FORMULÁRIO — modais
# ══════════════════════════════════════════════════════════════════

class FormInfoModal(discord.ui.Modal, title="📝 Título, Descrição & Cor"):
    titulo_input = discord.ui.TextInput(label="Título do formulário", max_length=256, required=False)
    descricao_input = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=1000, required=False)
    color_input = discord.ui.TextInput(label="Cor (hex, ex: #5865F2)", max_length=7, required=False)

    def __init__(self, session: FormSession):
        super().__init__()
        self.session = session
        self.titulo_input.default = session.titulo
        self.descricao_input.default = session.descricao
        self.color_input.default = session.cor

    async def on_submit(self, interaction: discord.Interaction):
        self.session.titulo = self.titulo_input.value
        self.session.descricao = self.descricao_input.value
        cor = self.color_input.value.strip() or DEFAULT_COLOR
        self.session.cor = cor if cor.startswith("#") else f"#{cor}"
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await FormMainView.build(self.session))


class FormFieldModal(discord.ui.Modal):
    label_input = discord.ui.TextInput(label="Pergunta", max_length=200)
    tipo_input = discord.ui.TextInput(label="Tipo (curto/paragrafo/escolha)", max_length=10, required=False, placeholder="curto")
    obrigatorio_input = discord.ui.TextInput(label="Obrigatória? (sim/não)", max_length=5, required=False, placeholder="sim")
    extra_input = discord.ui.TextInput(
        label="Placeholder (texto) OU Opções (separe por ;)", max_length=400, required=False,
        placeholder="Se for 'escolha': Opção 1; Opção 2; Opção 3...",
    )
    max_length_input = discord.ui.TextInput(label="Tamanho máx. da resposta (só p/ texto)", max_length=4, required=False, placeholder="ex: 500")

    def __init__(self, session: FormSession, idx: int | None = None):
        super().__init__(title="✏️ Editar Pergunta" if idx is not None else "➕ Adicionar Pergunta")
        self.session, self.idx = session, idx
        if idx is not None:
            c = session.campos[idx]
            self.label_input.default = c.get("label", "")
            self.tipo_input.default = c.get("tipo") or c.get("estilo", "curto")
            self.obrigatorio_input.default = "sim" if c.get("obrigatorio", True) else "não"
            self.extra_input.default = "; ".join(c.get("opcoes", [])) if c.get("tipo") == "escolha" else c.get("placeholder", "")
            self.max_length_input.default = str(c.get("max_length") or "")
        else:
            self.tipo_input.default = "curto"
            self.obrigatorio_input.default = "sim"

    async def on_submit(self, interaction: discord.Interaction):
        tipo_raw = self.tipo_input.value.strip().lower() or "curto"
        if tipo_raw.startswith("esc"):
            tipo, estilo = "escolha", None
        elif tipo_raw.startswith("par"):
            tipo, estilo = "texto", "paragrafo"
        else:
            tipo, estilo = "texto", "curto"

        campo = {"label": self.label_input.value, "tipo": tipo, "obrigatorio": _bool_pt(self.obrigatorio_input.value, True)}
        if tipo == "escolha":
            opcoes = [o.strip() for o in self.extra_input.value.split(";") if o.strip()][:MAX_FORM_OPTIONS]
            if not opcoes:
                return await interaction.response.send_message("❌ Informe pelo menos uma opção, separadas por `;` (ex: `Sim; Não; Talvez`).", ephemeral=True)
            campo["opcoes"] = opcoes
        else:
            max_len_raw = self.max_length_input.value.strip()
            max_len = max(1, min(int(max_len_raw), 4000)) if max_len_raw.isdigit() else None
            campo.update({"estilo": estilo, "placeholder": self.extra_input.value, "max_length": max_len})

        if self.idx is not None:
            self.session.campos[self.idx] = campo
        else:
            if len(self.session.campos) >= MAX_FORM_FIELDS:
                return await interaction.response.send_message(f"❌ Limite de {MAX_FORM_FIELDS} perguntas por formulário.", ephemeral=True)
            self.session.campos.append(campo)
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await FormMainView.build(self.session))



class SaveFormModal(discord.ui.Modal, title="💾 Salvar Formulário"):
    nome_input = discord.ui.TextInput(label="Nome do formulário", max_length=50, placeholder="ex: candidatura-staff...")

    def __init__(self, session: FormSession):
        super().__init__()
        self.session = session
        self.nome_input.default = session.nome or ""

    async def on_submit(self, interaction: discord.Interaction):
        nome = self.nome_input.value.strip().replace(":", "-")[:50]
        if not nome:
            return await interaction.response.send_message("❌ Nome inválido.", ephemeral=True)
        self.session.nome = nome
        await forms_col.update_one(
            {"guild_id": self.session.guild_id, "nome": nome},
            {"$set": {
                "guild_id": self.session.guild_id, "nome": nome, **self.session.to_dict(),
                "atualizado_em": int(time.time()), "atualizado_por": interaction.user.id,
            }, "$setOnInsert": {"criado_em": int(time.time())}},
            upsert=True,
        )
        await interaction.response.edit_message(
            content=f"💾 Formulário salvo como `{nome}`.", embed=self.session.to_embed(), view=await FormMainView.build(self.session),
        )


# ══════════════════════════════════════════════════════════════════
# FORMULÁRIO — seletores auxiliares
# ══════════════════════════════════════════════════════════════════

class FormFieldEditSelect(discord.ui.Select):
    def __init__(self, session: FormSession):
        self.session = session
        options = [discord.SelectOption(label=f"{i+1}. {c.get('label','(sem nome)')[:90]}", value=str(i)) for i, c in enumerate(session.campos)]
        super().__init__(placeholder="✏️ Editar um campo existente...", options=options, row=1)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(FormFieldModal(self.session, int(self.values[0])))


class FormFieldRemoveSelect(discord.ui.Select):
    def __init__(self, session: FormSession):
        self.session = session
        options = [discord.SelectOption(label=f"{i+1}. {c.get('label','(sem nome)')[:90]}", value=str(i)) for i, c in enumerate(session.campos)]
        super().__init__(placeholder="🗑️ Remover um campo existente...", options=options, row=2)

    async def callback(self, interaction: discord.Interaction):
        self.session.campos.pop(int(self.values[0]))
        await interaction.response.edit_message(embed=self.session.to_embed(), view=await FormMainView.build(self.session))


class FormPickerSelect(discord.ui.Select):
    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(placeholder="📚 Selecionar / novo formulário salvo...", options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        session: FormSession = self.view.session
        valor = self.values[0]
        if valor == "__novo__":
            novo = FormSession(session.guild_id, session.owner_id)
            return await interaction.response.edit_message(content=None, embed=novo.to_embed(), view=await FormMainView.build(novo))
        doc = await forms_col.find_one({"guild_id": session.guild_id, "nome": valor})
        if not doc:
            return await interaction.response.send_message("❌ Formulário não encontrado.", ephemeral=True)
        session.nome = valor
        session.load_dict(doc)
        await interaction.response.edit_message(content=f"📚 Editando formulário `{valor}`.", embed=session.to_embed(), view=await FormMainView.build(session))


class FormChannelPickSelect(discord.ui.ChannelSelect):
    def __init__(self, session: FormSession, alvo: str):
        self.session, self.alvo = session, alvo
        super().__init__(placeholder="Selecione o canal...", channel_types=[discord.ChannelType.text, discord.ChannelType.news])

    async def callback(self, interaction: discord.Interaction):
        if self.alvo == "publicacao":
            self.session.channel_id = self.values[0].id
            texto = f"📤 Canal de publicação definido: {self.values[0].mention}"
        else:
            self.session.respostas_channel_id = self.values[0].id
            texto = f"📥 Canal de respostas definido: {self.values[0].mention}"
        await interaction.response.edit_message(content=texto, view=None)


class FormChannelPickView(CrystalView):
    def __init__(self, session: FormSession, alvo: str):
        super().__init__(timeout=120)
        self.add_item(FormChannelPickSelect(session, alvo))


# ══════════════════════════════════════════════════════════════════
# FORMULÁRIO — painel principal
# ══════════════════════════════════════════════════════════════════

class FormMainView(CrystalView):
    def __init__(self, session: FormSession):
        super().__init__(timeout=600)
        self.session = session

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        await super().interaction_check(interaction)
        if interaction.user.id != self.session.owner_id:
            await interaction.response.send_message("❌ Só quem abriu o painel pode usar estes botões.", ephemeral=True)
            return False
        return True

    @classmethod
    async def build(cls, session: FormSession) -> "FormMainView":
        view = cls(session)
        cursor = forms_col.find({"guild_id": session.guild_id}, {"nome": 1}).limit(24)
        salvos = [doc["nome"] async for doc in cursor]
        options = [discord.SelectOption(label="➕ Novo formulário", value="__novo__", default=session.nome is None)]
        options += [discord.SelectOption(label=n, value=n, default=(n == session.nome)) for n in salvos]
        view.add_item(FormPickerSelect(options))
        if session.campos:
            view.add_item(FormFieldEditSelect(session))
            view.add_item(FormFieldRemoveSelect(session))
        return view

    @discord.ui.button(label="Título/Descrição/Cor", emoji="📝", style=discord.ButtonStyle.blurple, row=3)
    async def btn_info(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(FormInfoModal(self.session))

    @discord.ui.button(label="Adicionar Campo", emoji="➕", style=discord.ButtonStyle.green, row=3)
    async def btn_add_campo(self, interaction: discord.Interaction, button: discord.ui.Button):
        if len(self.session.campos) >= MAX_FORM_FIELDS:
            return await interaction.response.send_message(f"❌ Limite de {MAX_FORM_FIELDS} campos por formulário.", ephemeral=True)
        await interaction.response.send_modal(FormFieldModal(self.session))

    @discord.ui.button(label="Canal de Publicação", emoji="📤", style=discord.ButtonStyle.grey, row=3)
    async def btn_canal_pub(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(view=FormChannelPickView(self.session, "publicacao"), ephemeral=True)

    @discord.ui.button(label="Canal de Respostas", emoji="📥", style=discord.ButtonStyle.grey, row=3)
    async def btn_canal_resp(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(view=FormChannelPickView(self.session, "respostas"), ephemeral=True)

    @discord.ui.button(label="Salvar Formulário", emoji="💾", style=discord.ButtonStyle.green, row=4)
    async def btn_salvar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SaveFormModal(self.session))

    @discord.ui.button(label="Publicar Formulário", emoji="✅", style=discord.ButtonStyle.success, row=4)
    async def btn_publicar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.session.campos:
            return await interaction.response.send_message("❌ Adicione pelo menos um campo antes de publicar.", ephemeral=True)
        if not self.session.nome:
            return await interaction.response.send_message("❌ Salve o formulário (💾) antes de publicar — o botão precisa de um nome fixo.", ephemeral=True)
        canal = interaction.guild.get_channel(self.session.channel_id) if self.session.channel_id else interaction.channel
        if canal is None:
            return await interaction.response.send_message("❌ Canal de publicação inválido.", ephemeral=True)
        view = discord.ui.View(timeout=None)
        view.add_item(FormOpenButton(self.session.guild_id, self.session.nome))
        try:
            await canal.send(embed=self.session.to_embed(), view=view)
        except discord.HTTPException as e:
            return await interaction.response.send_message(f"❌ Erro ao publicar: {e}", ephemeral=True)
        await interaction.response.send_message(f"✅ Formulário publicado em {canal.mention}!", ephemeral=True)


# ══════════════════════════════════════════════════════════════════
# FORMULÁRIO — preenchimento ao vivo, multi-etapas (persistente, sobrevive a restart)
# ══════════════════════════════════════════════════════════════════

async def _render_form_step(form_doc: dict, draft: dict) -> tuple[discord.Embed, discord.ui.View]:
    campos = form_doc.get("campos", [])
    total = len(campos)
    idx = max(0, min(draft.get("index", 0), max(total - 1, 0)))
    respostas = draft.get("respostas", {})
    campo = campos[idx] if campos else None
    gid, nome, uid = form_doc["guild_id"], form_doc["nome"], draft["user_id"]

    embed = discord.Embed(title=f"📋 {form_doc.get('titulo') or form_doc['nome']}", color=_parse_color(form_doc.get("cor", DEFAULT_COLOR)))
    if campo:
        obrig = "*obrigatória*" if campo.get("obrigatorio") else "*opcional*"
        embed.add_field(name=f"Pergunta {idx + 1} de {total}", value=f"**{campo['label']}**\n{obrig}", inline=False)
        if campo.get("tipo") == "escolha":
            embed.add_field(name="Opções disponíveis", value=", ".join(campo.get("opcoes", []))[:1024] or "*nenhuma*", inline=False)
        resp_atual = respostas.get(str(idx))
        embed.add_field(name="Sua resposta", value=f"```{str(resp_atual)[:1000]}```" if resp_atual else "⚠️ Não respondida ainda", inline=False)
        embed.set_footer(text="Use as setas pra navegar entre as perguntas e Enviar quando terminar.")
    else:
        embed.description = "⚠️ Este formulário ainda não tem nenhuma pergunta configurada."
    respondidas = sum(1 for i in range(total) if respostas.get(str(i)))
    if campo:
        embed.add_field(name="Progresso", value=f"{respondidas}/{total} pergunta(s) respondida(s)", inline=False)

    view = discord.ui.View(timeout=None)
    view.add_item(FormNavButton(gid, nome, uid, "first", disabled=idx <= 0))
    view.add_item(FormNavButton(gid, nome, uid, "prev", disabled=idx <= 0))
    view.add_item(FormNavButton(gid, nome, uid, "next", disabled=idx >= total - 1))
    view.add_item(FormNavButton(gid, nome, uid, "last", disabled=idx >= total - 1))
    if campo:
        if campo.get("tipo") == "escolha":
            view.add_item(FormChoiceSelect(gid, nome, uid, campo.get("opcoes", []), respostas.get(str(idx))))
        else:
            view.add_item(FormAnswerButton(gid, nome, uid))
    view.add_item(FormSubmitButton(gid, nome, uid))
    view.add_item(FormCancelButton(gid, nome, uid))
    return embed, view


class FormOpenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"form:abrir:(?P<guild_id>[0-9]+):(?P<nome>.+)"):
    def __init__(self, guild_id: int, nome: str):
        super().__init__(discord.ui.Button(
            label="Preencher Formulário", emoji="📋", style=discord.ButtonStyle.blurple,
            custom_id=f"form:abrir:{guild_id}:{nome}",
        ))
        self.guild_id, self.nome = guild_id, nome

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["nome"])

    async def callback(self, interaction: discord.Interaction):
        doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": self.nome})
        if not doc:
            return await interaction.response.send_message("❌ Este formulário não foi encontrado (pode ter sido apagado).", ephemeral=True)
        if not doc.get("campos"):
            return await interaction.response.send_message("❌ Este formulário ainda não tem perguntas configuradas.", ephemeral=True)
        pendente = await form_respostas_col.find_one({"guild_id": self.guild_id, "nome_formulario": self.nome, "user_id": interaction.user.id, "status": "pendente"})
        if pendente:
            return await interaction.response.send_message("⏳ Você já tem uma resposta pendente de avaliação para este formulário.", ephemeral=True)
        await form_drafts_col.update_one(
            {"guild_id": self.guild_id, "nome": self.nome, "user_id": interaction.user.id},
            {"$setOnInsert": {"respostas": {}, "index": 0}}, upsert=True,
        )
        draft = await form_drafts_col.find_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": interaction.user.id})
        embed, view = await _render_form_step(doc, draft)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


class FormNavButton(discord.ui.DynamicItem[discord.ui.Button], template=r"form:nav:(?P<guild_id>[0-9]+):(?P<nome>.+):(?P<user_id>[0-9]+):(?P<acao>first|prev|next|last)"):
    _ICONES = {"first": "⏮️", "prev": "◀️", "next": "▶️", "last": "⏭️"}

    def __init__(self, guild_id: int, nome: str, user_id: int, acao: str, disabled: bool = False):
        super().__init__(discord.ui.Button(
            emoji=self._ICONES[acao], style=discord.ButtonStyle.grey, row=0, disabled=disabled,
            custom_id=f"form:nav:{guild_id}:{nome}:{user_id}:{acao}",
        ))
        self.guild_id, self.nome, self.user_id, self.acao = guild_id, nome, user_id, acao

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["nome"], int(match["user_id"]), match["acao"])

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("❌ Este formulário não é seu.", ephemeral=True)
        form_doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": self.nome})
        draft = await form_drafts_col.find_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id})
        if not form_doc or not draft:
            return await interaction.response.send_message("❌ Sessão expirada, clique em Preencher Formulário novamente.", ephemeral=True)
        total = len(form_doc.get("campos", []))
        idx = draft.get("index", 0)
        idx = {"first": 0, "prev": max(0, idx - 1), "next": min(total - 1, idx + 1), "last": total - 1}[self.acao]
        await form_drafts_col.update_one({"_id": draft["_id"]}, {"$set": {"index": idx}})
        draft["index"] = idx
        embed, view = await _render_form_step(form_doc, draft)
        await interaction.response.edit_message(embed=embed, view=view)


class FormAnswerButton(discord.ui.DynamicItem[discord.ui.Button], template=r"form:responder:(?P<guild_id>[0-9]+):(?P<nome>.+):(?P<user_id>[0-9]+)"):
    def __init__(self, guild_id: int, nome: str, user_id: int):
        super().__init__(discord.ui.Button(
            label="Responder Pergunta", emoji="✍️", style=discord.ButtonStyle.blurple, row=1,
            custom_id=f"form:responder:{guild_id}:{nome}:{user_id}",
        ))
        self.guild_id, self.nome, self.user_id = guild_id, nome, user_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["nome"], int(match["user_id"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("❌ Este formulário não é seu.", ephemeral=True)
        form_doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": self.nome})
        draft = await form_drafts_col.find_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id})
        if not form_doc or not draft:
            return await interaction.response.send_message("❌ Sessão expirada, clique em Preencher Formulário novamente.", ephemeral=True)
        campos = form_doc.get("campos", [])
        idx = draft.get("index", 0)
        if idx >= len(campos):
            return await interaction.response.send_message("❌ Pergunta inválida.", ephemeral=True)
        atual = draft.get("respostas", {}).get(str(idx), "")
        await interaction.response.send_modal(FormAnswerModal(self.guild_id, self.nome, self.user_id, idx, campos[idx], atual))


class FormAnswerModal(discord.ui.Modal):
    def __init__(self, guild_id: int, nome: str, user_id: int, idx: int, campo: dict, atual: str):
        super().__init__(title=campo["label"][:45])
        self.guild_id, self.nome, self.user_id, self.idx = guild_id, nome, user_id, idx
        estilo = discord.TextStyle.paragraph if campo.get("estilo") == "paragrafo" else discord.TextStyle.short
        self.resposta_input = discord.ui.TextInput(
            label="Sua resposta", style=estilo, required=campo.get("obrigatorio", True),
            placeholder=campo.get("placeholder") or None, max_length=campo.get("max_length") or None,
        )
        self.resposta_input.default = atual or ""
        self.add_item(self.resposta_input)

    async def on_submit(self, interaction: discord.Interaction):
        await form_drafts_col.update_one(
            {"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id},
            {"$set": {f"respostas.{self.idx}": self.resposta_input.value}}, upsert=True,
        )
        form_doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": self.nome})
        draft = await form_drafts_col.find_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id})
        if not form_doc or not draft:
            return await interaction.response.send_message("❌ Sessão expirada.", ephemeral=True)
        embed, view = await _render_form_step(form_doc, draft)
        await interaction.response.edit_message(embed=embed, view=view)


class FormChoiceSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"form:escolha:(?P<guild_id>[0-9]+):(?P<nome>.+):(?P<user_id>[0-9]+)"):
    def __init__(self, guild_id: int, nome: str, user_id: int, opcoes: list[str] | None = None, atual: str | None = None):
        opcoes = opcoes or ["Opção 1"]
        select = discord.ui.Select(
            placeholder="Selecione uma opção...", row=1, custom_id=f"form:escolha:{guild_id}:{nome}:{user_id}",
            options=[discord.SelectOption(label=o[:100], value=o[:100], default=(o == atual)) for o in opcoes[:MAX_FORM_OPTIONS]],
        )
        super().__init__(select)
        self.guild_id, self.nome, self.user_id = guild_id, nome, user_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Select, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["nome"], int(match["user_id"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("❌ Este formulário não é seu.", ephemeral=True)
        form_doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": self.nome})
        draft = await form_drafts_col.find_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id})
        if not form_doc or not draft:
            return await interaction.response.send_message("❌ Sessão expirada.", ephemeral=True)
        idx = draft.get("index", 0)
        valor = self.item.values[0]
        await form_drafts_col.update_one({"_id": draft["_id"]}, {"$set": {f"respostas.{idx}": valor}})
        draft.setdefault("respostas", {})[str(idx)] = valor
        embed, view = await _render_form_step(form_doc, draft)
        await interaction.response.edit_message(embed=embed, view=view)


class FormSubmitButton(discord.ui.DynamicItem[discord.ui.Button], template=r"form:enviar:(?P<guild_id>[0-9]+):(?P<nome>.+):(?P<user_id>[0-9]+)"):
    def __init__(self, guild_id: int, nome: str, user_id: int):
        super().__init__(discord.ui.Button(
            label="Enviar Formulário", emoji="✅", style=discord.ButtonStyle.success, row=2,
            custom_id=f"form:enviar:{guild_id}:{nome}:{user_id}",
        ))
        self.guild_id, self.nome, self.user_id = guild_id, nome, user_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["nome"], int(match["user_id"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("❌ Este formulário não é seu.", ephemeral=True)
        form_doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": self.nome})
        draft = await form_drafts_col.find_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id})
        if not form_doc or not draft:
            return await interaction.response.send_message("❌ Sessão expirada, clique em Preencher Formulário novamente.", ephemeral=True)
        campos = form_doc.get("campos", [])
        respostas = draft.get("respostas", {})
        faltando = [c["label"] for i, c in enumerate(campos) if c.get("obrigatorio") and not respostas.get(str(i))]
        if faltando:
            return await interaction.response.send_message(
                "⚠️ Responda as perguntas obrigatórias antes de enviar:\n• " + "\n• ".join(faltando[:10]), ephemeral=True,
            )

        respostas_final = {campos[i]["label"]: respostas.get(str(i)) or "*(não respondida)*" for i in range(len(campos))}
        sub = {
            "guild_id": self.guild_id, "nome_formulario": self.nome, "user_id": self.user_id,
            "respostas": respostas_final, "status": "pendente", "enviado_em": int(time.time()),
        }
        resultado = await form_respostas_col.insert_one(sub)
        await form_drafts_col.delete_one({"_id": draft["_id"]})

        embed = discord.Embed(
            title=f"📋 Formulário — {form_doc.get('titulo') or self.nome}",
            color=_parse_color(form_doc.get("cor", DEFAULT_COLOR)), timestamp=discord.utils.utcnow(),
        )
        embed.set_author(name=str(interaction.user), icon_url=interaction.user.display_avatar.url)
        for label, valor in respostas_final.items():
            embed.add_field(name=label[:256], value=str(valor)[:1024], inline=False)
        embed.set_footer(text=f"ID do usuário: {self.user_id}")

        resp_channel_id = form_doc.get("respostas_channel_id")
        canal = interaction.guild.get_channel(resp_channel_id) if resp_channel_id else interaction.channel
        if canal is not None:
            review_view = discord.ui.View(timeout=None)
            review_view.add_item(FormReviewButton(self.guild_id, str(resultado.inserted_id), True))
            review_view.add_item(FormReviewButton(self.guild_id, str(resultado.inserted_id), False))
            try:
                await canal.send(embed=embed, view=review_view)
            except discord.HTTPException:
                pass

        final_embed = discord.Embed(
            description="✅ **Formulário enviado com sucesso!**\nAguarde um de nossos administradores avaliarem sua resposta — "
                        "você será avisado por DM se ela foi aceita ou recusada.",
            color=discord.Color.green(),
        )
        await interaction.response.edit_message(embed=final_embed, view=None)


class FormCancelButton(discord.ui.DynamicItem[discord.ui.Button], template=r"form:cancelar:(?P<guild_id>[0-9]+):(?P<nome>.+):(?P<user_id>[0-9]+)"):
    def __init__(self, guild_id: int, nome: str, user_id: int):
        super().__init__(discord.ui.Button(
            label="Cancelar", emoji="🚫", style=discord.ButtonStyle.red, row=2,
            custom_id=f"form:cancelar:{guild_id}:{nome}:{user_id}",
        ))
        self.guild_id, self.nome, self.user_id = guild_id, nome, user_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["nome"], int(match["user_id"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("❌ Este formulário não é seu.", ephemeral=True)
        await form_drafts_col.delete_one({"guild_id": self.guild_id, "nome": self.nome, "user_id": self.user_id})
        embed = discord.Embed(description="🚫 Preenchimento cancelado. Você pode começar de novo quando quiser.", color=discord.Color.red())
        await interaction.response.edit_message(embed=embed, view=None)


# ══════════════════════════════════════════════════════════════════
# FORMULÁRIO — revisão da staff (aceitar/recusar)
# ══════════════════════════════════════════════════════════════════

class FormReviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"form:revisar:(?P<guild_id>[0-9]+):(?P<sub_id>[0-9a-fA-F]+):(?P<decisao>aceitar|recusar)"):
    def __init__(self, guild_id: int, sub_id: str, aceitar: bool):
        decisao = "aceitar" if aceitar else "recusar"
        super().__init__(discord.ui.Button(
            label="Aceitar" if aceitar else "Recusar", emoji="✅" if aceitar else "❌",
            style=discord.ButtonStyle.success if aceitar else discord.ButtonStyle.danger,
            custom_id=f"form:revisar:{guild_id}:{sub_id}:{decisao}",
        ))
        self.guild_id, self.sub_id, self.decisao = guild_id, sub_id, decisao

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["guild_id"]), match["sub_id"], match["decisao"] == "aceitar")

    async def callback(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("❌ Só administradores podem avaliar formulários.", ephemeral=True)
        await interaction.response.send_modal(FormReviewReasonModal(self.guild_id, self.sub_id, self.decisao))


class FormReviewReasonModal(discord.ui.Modal):
    motivo_input = discord.ui.TextInput(label="Motivo (opcional)", style=discord.TextStyle.paragraph, max_length=500, required=False)

    def __init__(self, guild_id: int, sub_id: str, decisao: str):
        super().__init__(title="✅ Aceitar Formulário" if decisao == "aceitar" else "❌ Recusar Formulário")
        self.guild_id, self.sub_id, self.decisao = guild_id, sub_id, decisao

    async def on_submit(self, interaction: discord.Interaction):
        try:
            sub = await form_respostas_col.find_one({"_id": ObjectId(self.sub_id)})
        except Exception:
            sub = None
        if not sub:
            return await interaction.response.send_message("❌ Esta resposta não foi encontrada (pode ter sido removida).", ephemeral=True)
        if sub.get("status") != "pendente":
            return await interaction.response.send_message(f"⚠️ Esta resposta já foi avaliada ({sub.get('status')}).", ephemeral=True)

        motivo = self.motivo_input.value.strip() or "Nenhum motivo informado."
        aceito = self.decisao == "aceitar"
        await form_respostas_col.update_one({"_id": sub["_id"]}, {"$set": {
            "status": "aceito" if aceito else "recusado", "motivo": motivo,
            "revisado_por": interaction.user.id, "revisado_em": int(time.time()),
        }})

        form_doc = await forms_col.find_one({"guild_id": self.guild_id, "nome": sub["nome_formulario"]})
        titulo_form = (form_doc.get("titulo") if form_doc else None) or sub["nome_formulario"]

        # atualiza a mensagem de revisão original: embed marcado + botões desabilitados
        sub_embed = interaction.message.embeds[0] if interaction.message.embeds else discord.Embed()
        sub_embed.color = discord.Color.green() if aceito else discord.Color.red()
        sub_embed.add_field(name="Resultado", value=f"{'✅ Aceito' if aceito else '❌ Recusado'} por {interaction.user.mention}\n**Motivo:** {motivo}", inline=False)
        disabled_view = discord.ui.View(timeout=None)
        disabled_view.add_item(discord.ui.Button(
            label="Aceito" if aceito else "Recusado", emoji="✅" if aceito else "❌",
            style=discord.ButtonStyle.success if aceito else discord.ButtonStyle.danger, disabled=True,
        ))
        await interaction.response.edit_message(embed=sub_embed, view=disabled_view)

        # avisa o autor por DM
        resultado_embed = discord.Embed(
            title="✅ Formulário Aceito" if aceito else "❌ Formulário Recusado",
            description=f"Sua resposta para **{titulo_form}** foi {'aceita' if aceito else 'recusada'} por {interaction.user.mention}.\n**Motivo:** {motivo}",
            color=discord.Color.green() if aceito else discord.Color.red(), timestamp=discord.utils.utcnow(),
        )
        try:
            usuario = await interaction.client.fetch_user(sub["user_id"])
            await usuario.send(embed=resultado_embed)
            aviso = ""
        except discord.HTTPException:
            aviso = " (não consegui enviar DM pro usuário — deve estar com DMs fechadas)"
        await interaction.followup.send(f"{'✅ Aceito' if aceito else '❌ Recusado'} com sucesso!{aviso}", ephemeral=True)


# ══════════════════════════════════════════════════════════════════
# COG
# ══════════════════════════════════════════════════════════════════

class Create(commands.Cog, name="Create"):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_group(name="criar", description="「 Utilidades 」Cria embeds e containers personalizados", invoke_without_command=True)
    @not_banned()
    @commands.has_permissions(manage_guild=True)
    async def criar(self, ctx: commands.Context):
        await ctx.reply("Use `/criar embed` ou `/criar container`.", mention_author=False)

    @criar.command(name="embed", description="「 Utilidades 」Abre o painel de criação de embeds")
    @not_banned()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(nome="Nome de um conjunto já salvo para editar (opcional)")
    async def criar_embed(self, ctx: commands.Context, nome: str = None):
        session = EmbedSession(ctx.guild.id, ctx.author.id)
        conteudo = None
        if nome:
            doc = await embeds_col.find_one({"guild_id": ctx.guild.id, "nome": nome})
            if not doc:
                return await ctx.reply(f"❌ Nenhum conjunto chamado `{nome}` encontrado. Abrindo um novo painel.", mention_author=False)
            session.nome = nome
            session.load_dict(doc)
            conteudo = f"📚 Editando conjunto `{nome}`."
        view = await EmbedMainView.build(session)
        await ctx.reply(content=conteudo, embeds=session.embeds_preview(), view=view, mention_author=False)

    @criar.command(name="container", description="「 Utilidades 」Abre o painel de criação de containers (Components V2)")
    @not_banned()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(nome="Nome de um conjunto já salvo para editar (opcional)")
    async def criar_container(self, ctx: commands.Context, nome: str = None):
        session = ContainerSession(ctx.guild.id, ctx.author.id)
        if nome:
            doc = await containers_col.find_one({"guild_id": ctx.guild.id, "nome": nome})
            if not doc:
                return await ctx.reply(f"❌ Nenhum conjunto chamado `{nome}` encontrado. Abrindo um novo painel.", mention_author=False)
            session.nome = nome
            session.load_dict(doc)
        view = await build_container_main_view(session)
        await ctx.reply(view=view, mention_author=False)

    @criar.command(name="enquete", description="「 Utilidades 」Abre o painel de criação de enquetes personalizadas")
    @not_banned()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(nome="Nome de uma enquete já salva para editar (opcional)")
    async def criar_enquete(self, ctx: commands.Context, nome: str = None):
        session = PollSession(ctx.guild.id, ctx.author.id)
        conteudo = None
        if nome:
            doc = await polls_col.find_one({"guild_id": ctx.guild.id, "nome": nome})
            if not doc:
                return await ctx.reply(f"❌ Nenhuma enquete chamada `{nome}` encontrada. Abrindo um novo painel.", mention_author=False)
            session.nome = nome
            session.load_dict(doc)
            conteudo = f"📚 Editando enquete `{nome}`."
        view = await PollMainView.build(session)
        await ctx.reply(content=conteudo, embed=session.to_embed(), view=view, mention_author=False)

    @criar.command(name="formulario", description="「 Utilidades 」Abre o painel de criação de formulários personalizados")
    @not_banned()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(nome="Nome de um formulário já salvo para editar (opcional)")
    async def criar_formulario(self, ctx: commands.Context, nome: str = None):
        session = FormSession(ctx.guild.id, ctx.author.id)
        conteudo = None
        if nome:
            doc = await forms_col.find_one({"guild_id": ctx.guild.id, "nome": nome})
            if not doc:
                return await ctx.reply(f"❌ Nenhum formulário chamado `{nome}` encontrado. Abrindo um novo painel.", mention_author=False)
            session.nome = nome
            session.load_dict(doc)
            conteudo = f"📚 Editando formulário `{nome}`."
        view = await FormMainView.build(session)
        await ctx.reply(content=conteudo, embed=session.to_embed(), view=view, mention_author=False)


async def setup(bot):
    # Registra os botões/selects persistentes (votação de enquete, preenchimento de
    # formulário multi-etapas, revisão da staff) para que continuem funcionando
    # mesmo depois de um restart do bot. Isso exige discord.py >= 2.4
    # (discord.ui.DynamicItem) — se não existir, não derruba a cog inteira,
    # só perde a persistência dos botões após restart.
    try:
        bot.add_dynamic_items(
            PollVoteButton, PollCloseButton, PollVotersButton,
            FormOpenButton, FormNavButton, FormAnswerButton, FormChoiceSelect,
            FormSubmitButton, FormCancelButton, FormReviewButton,
        )
    except Exception as e:
        print(f"[Create] Aviso: não consegui registrar os botões persistentes ({e}). "
              f"Enquetes/formulários publicados antes de um restart deixam de funcionar até serem recriados.")
    await bot.add_cog(Create(bot))
