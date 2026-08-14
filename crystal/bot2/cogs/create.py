"""
Cog: Create
Comandos: /criar embed | /criar container

Cada comando monta um CONJUNTO de itens (até 10 embeds ou até 3 containers)
que são enviados juntos, na mesma mensagem. Fluxo:

  painel principal (mostra o conjunto inteiro, é o preview real)
      -> seleciona um item no dropdown
      -> painel de edição DAQUELE item (título, cor, campos, blocos, etc.)
      -> "⬅️ Voltar" retorna pro painel principal já atualizado
      -> "✅ Enviar" manda o conjunto inteiro pro canal escolhido

Os conjuntos ficam salvos no Mongo (`embeds_col` / `containers_col`) por
servidor+nome — os mesmos dados usados pela dashboard do site.
"""

import io
import json
import time

import discord
from discord.ext import commands
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.db import embeds_col, containers_col
from utils.base_view import CrystalView

DEFAULT_COLOR = "#5865F2"
MAX_FIELDS = 25
MAX_EMBEDS_PER_SET = 10
MAX_CONTAINERS_PER_SET = 3
MAX_BLOCKS_PER_CONTAINER = 6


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


async def setup(bot):
    await bot.add_cog(Create(bot))
