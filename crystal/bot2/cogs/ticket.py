import discord
from discord.ext import commands
from discord import app_commands
from utils.db import tickets_db, ticket_config
from utils.ban_decorator import not_banned
from utils.vip_decorator import is_server_premium
from utils.base_view import CrystalView
import asyncio
import time
import io
import secrets
import traceback

try:
    import chat_exporter
except ImportError:
    chat_exporter = None

async def _novo_numero_ticket(guild_id: int) -> int:
    """Número sequencial do ticket dentro do servidor (usado em {ticket.numero}
    na Crystal Codes). Tickets nunca são apagados do banco, só marcados como
    fechados, então a contagem só cresce."""
    return await tickets_db.count_documents({"guild_id": guild_id}) + 1


def _avisar_crystal_codes(bot, evento: str, guild, doc: dict, usuario=None):
    """Avisa o motor da Crystal Codes (cogs/crystal_codes_engine.py) que algo
    aconteceu num ticket. É um dispatch comum do discord.py: se o motor não
    estiver carregado, ninguém escuta e nada acontece. Nunca levanta erro —
    um problema aqui não pode atrapalhar o ticket em si."""
    try:
        bot.dispatch(f"crystal_{evento}", guild, doc, usuario)
    except Exception as e:
        print(f"⚠️ Tickets: não consegui avisar a Crystal Codes ({evento}): {e}")


# Limite de painéis de ticket por servidor (servidor sem Premium x com Premium)
MAX_PAINEIS_FREE = 3
MAX_PAINEIS_PREMIUM = 7


# ══════════════════════════════════════════════════════════════════
# PANEL STATE
# ══════════════════════════════════════════════════════════════════

class PanelState:
    def __init__(self):
        self.title = "🎫 Suporte"
        self.description = "Clique abaixo para abrir um ticket."
        self.color = "#5865F2"
        self.footer = "Crystal Tickets"
        self.thumbnail = ""
        self.image = ""
        self.panel_type = "buttons"
        self.buttons: list[dict] = []
        self.select_options: list[dict] = []

    def to_dict(self):
        return {
            "title": self.title,
            "description": self.description,
            "color": self.color,
            "footer": self.footer,
            "thumbnail": self.thumbnail,
            "image": self.image,
            "panel_type": self.panel_type,
            "buttons": self.buttons,
            "select_options": self.select_options,
        }

    def to_embed(self):
        color_str = self.color.lstrip("#")
        try:
            color = int(color_str, 16)
        except ValueError:
            color = 0x5865F2
        embed = discord.Embed(title=self.title, description=self.description, color=color)
        if self.footer:
            embed.set_footer(text=self.footer)
        if self.thumbnail:
            embed.set_thumbnail(url=self.thumbnail)
        if self.image:
            embed.set_image(url=self.image)
        return embed

    @classmethod
    def from_dict(cls, d: dict):
        s = cls()
        for k in ("title", "description", "color", "footer", "thumbnail", "image", "panel_type"):
            if k in d:
                setattr(s, k, d[k])
        s.buttons = d.get("buttons", [])
        s.select_options = d.get("select_options", [])
        return s


# ══════════════════════════════════════════════════════════════════
# PANEL VIEW BUILDER
# ══════════════════════════════════════════════════════════════════

def _builder_embed(state: PanelState) -> discord.Embed:
    items = state.select_options if state.panel_type == "select" else state.buttons
    tipo = "Select Menu" if state.panel_type == "select" else "Botões"
    lines = [f"• **{b['label']}**" + (f" — {b.get('categoria','?')}" if state.panel_type == "buttons" else "") for b in items]
    desc = "\n".join(lines) if lines else "*Nenhum item adicionado ainda.*"
    embed = discord.Embed(
        title="🛠️ Construtor de Painel",
        description=f"**Modo:** {tipo}\n\n**Itens ({len(items)}):**\n{desc}",
        color=0x5865F2,
    )
    embed.set_footer(text="Configure o painel e clique em 'Enviar Painel' quando terminar.")
    return embed


class _PersistentPanelView(CrystalView):
    """View dos painéis já enviados (persistente, timeout=None). O tratamento
    de erro (log no console + aviso padronizado com código pro usuário) vem
    de CrystalView — sem isso, um erro depois do clique aparecia pro usuário
    só como "não respondeu a tempo", sem nenhuma pista de onde quebrou."""

    def __init__(self):
        super().__init__(timeout=None)


def _build_panel_view(panel_data: dict, guild_id: int, panel_id: str = "legacy", idv: int = 1) -> discord.ui.View:
    """idv=1: custom_id baseado no label (painéis antigos). idv=2: baseado na posição,
    sempre único e estável (painéis novos)."""
    panel_type = panel_data.get("panel_type", "buttons")
    if panel_type == "select":
        view = _PersistentPanelView()
        opts = panel_data.get("select_options", [])
        if opts:
            view.add_item(_TicketPanelSelect(opts, guild_id, panel_id))
        return view
    else:
        view = _PersistentPanelView()
        for pos, btn_data in enumerate(panel_data.get("buttons", [])[:25]):
            cid = (f"ticket_btn_{guild_id}_{panel_id}_{pos}" if idv >= 2
                   else f"ticket_btn_{guild_id}_{panel_id}_{btn_data['label'][:20]}")
            btn = discord.ui.Button(
                label=btn_data["label"][:80],
                style=discord.ButtonStyle.blurple,
                emoji=btn_data.get("emoji") or None,
                custom_id=cid[:100],
            )

            async def _cb(interaction: discord.Interaction, _cat=btn_data.get("categoria"), _label=btn_data["label"]):
                await _open_ticket(interaction, motivo=_label, categoria_override=_cat)

            btn.callback = _cb
            view.add_item(btn)
        return view


class _TicketPanelSelect(discord.ui.Select):
    def __init__(self, options: list[dict], guild_id: int, panel_id: str = "legacy"):
        self.guild_id = guild_id
        usados: set = set()

        def _valor_unico(rotulo: str) -> str:
            v, i = rotulo[:100], 2
            while v in usados:
                sufixo = f" ({i})"
                v, i = rotulo[:100 - len(sufixo)] + sufixo, i + 1
            usados.add(v)
            return v

        opts = [
            discord.SelectOption(
                label=o["label"][:100],
                value=_valor_unico(o["label"]),
                emoji=o.get("emoji") or "🎫",
                description=(o.get("description") or "")[:100] or None,
            )
            for o in options[:25]
        ]
        super().__init__(placeholder="Selecione o tipo de suporte...", options=opts, custom_id=f"ticket_select_{guild_id}_{panel_id}")

    async def callback(self, interaction: discord.Interaction):
        await _open_ticket(interaction, motivo=self.values[0])


async def _open_ticket(interaction: discord.Interaction, motivo: str = "Sem motivo", categoria_override: str | None = None):
    # Defer IMEDIATAMENTE: criar categoria/canal + gravar no banco pode passar
    # dos 3 segundos que o Discord dá pra responder uma interação, o que fazia
    # aparecer "não respondeu a tempo" pro usuário. Com o defer, o Discord já
    # considera a interação respondida e esperamos o followup com calma.
    await interaction.response.defer(ephemeral=True)

    guild = interaction.guild
    author = interaction.user
    safe_name = author.name.lower().replace(" ", "-")[:20]
    canal_existente = discord.utils.get(guild.text_channels, name=f"ticket-{safe_name}")
    if canal_existente:
        return await interaction.followup.send(
            f"❌ Você já tem um ticket aberto: {canal_existente.mention}", ephemeral=True
        )
    cfg = await ticket_config.find_one({"guild_id": guild.id})
    cat_name = categoria_override or (cfg.get("category_name") if cfg else None) or "Tickets"
    categoria = discord.utils.get(guild.categories, name=cat_name)
    if not categoria:
        categoria = await guild.create_category(cat_name)
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        author: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
    }
    if cfg and cfg.get("staff_roles"):
        for role_id in cfg["staff_roles"]:
            role = guild.get_role(role_id)
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    canal = await guild.create_text_channel(
        name=f"ticket-{safe_name}", category=categoria,
        overwrites=overwrites, topic=f"Ticket de {author} ({author.id})",
    )
    ts = int(time.time())
    ticket_doc = {
        "guild_id": guild.id, "channel_id": canal.id, "user_id": author.id,
        "numero": await _novo_numero_ticket(guild.id),
        "motivo": motivo, "status": "aberto", "opened_at": ts, "claimed_by": None,
    }
    await tickets_db.insert_one(ticket_doc)
    embed = discord.Embed(
        title="🎫 Ticket Criado",
        description=f"Olá {author.mention}! Nossa equipe irá te atender.\n\n**Motivo:** {motivo}",
        color=discord.Color.green(),
    )
    embed.add_field(name="👤 Usuário", value=f"{author.mention} (`{author.id}`)", inline=True)
    embed.add_field(name="📅 Aberto em", value=f"<t:{ts}:F>", inline=True)
    embed.set_thumbnail(url=author.display_avatar.url)
    embed.set_footer(text="Crystal Tickets")
    await canal.send(content=author.mention, embed=embed, view=CloseTicketView())
    await interaction.followup.send(f"✅ Ticket criado: {canal.mention}", ephemeral=True)
    # Crystal Codes: evento `ticket_aberto` (depois da mensagem de boas-vindas,
    # pra mensagem do script cair depois dela no canal do ticket)
    _avisar_crystal_codes(interaction.client, "ticket_aberto", guild, ticket_doc, author)


# ══════════════════════════════════════════════════════════════════
# PANEL BUILDER VIEW
# ══════════════════════════════════════════════════════════════════

class AddButtonModal(discord.ui.Modal, title="➕ Adicionar Botão"):
    label_input = discord.ui.TextInput(label="Texto do botão", max_length=80)
    emoji_input = discord.ui.TextInput(label="Emoji (opcional)", required=False, max_length=10)
    categoria = discord.ui.TextInput(label="Categoria dos tickets (opcional)", required=False, max_length=100)

    def __init__(self, state: PanelState):
        super().__init__()
        self.state = state

    async def on_submit(self, interaction: discord.Interaction):
        self.state.buttons.append({
            "label": self.label_input.value,
            "emoji": self.emoji_input.value or None,
            "categoria": self.categoria.value or None,
        })
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class AddSelectOptionModal(discord.ui.Modal, title="➕ Adicionar Opção"):
    label_input = discord.ui.TextInput(label="Texto da opção", max_length=100)
    emoji_input = discord.ui.TextInput(label="Emoji (opcional)", required=False, max_length=10)
    description_input = discord.ui.TextInput(label="Descrição (opcional)", required=False, max_length=100)

    def __init__(self, state: PanelState):
        super().__init__()
        self.state = state

    async def on_submit(self, interaction: discord.Interaction):
        self.state.select_options.append({
            "label": self.label_input.value,
            "emoji": self.emoji_input.value or None,
            "description": self.description_input.value or None,
        })
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class EditButtonModal(discord.ui.Modal, title="✏️ Editar Botão"):
    label_input = discord.ui.TextInput(label="Novo texto")
    emoji_input = discord.ui.TextInput(label="Novo emoji (opcional)", required=False)
    categoria = discord.ui.TextInput(label="Nova categoria (opcional)", required=False)

    def __init__(self, state: PanelState, idx: int):
        super().__init__()
        self.state = state
        self.idx = idx
        btn = state.buttons[idx]
        self.label_input.default = btn["label"]
        self.emoji_input.default = btn.get("emoji") or ""
        self.categoria.default = btn.get("categoria") or ""

    async def on_submit(self, interaction: discord.Interaction):
        self.state.buttons[self.idx] = {
            "label": self.label_input.value,
            "emoji": self.emoji_input.value or None,
            "categoria": self.categoria.value or None,
        }
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class EditSelectOptionModal(discord.ui.Modal, title="✏️ Editar Opção"):
    label_input = discord.ui.TextInput(label="Novo texto")
    emoji_input = discord.ui.TextInput(label="Novo emoji", required=False)
    description_input = discord.ui.TextInput(label="Nova descrição", required=False)

    def __init__(self, state: PanelState, idx: int):
        super().__init__()
        self.state = state
        self.idx = idx
        o = state.select_options[idx]
        self.label_input.default = o["label"]
        self.emoji_input.default = o.get("emoji") or ""
        self.description_input.default = o.get("description") or ""

    async def on_submit(self, interaction: discord.Interaction):
        self.state.select_options[self.idx] = {
            "label": self.label_input.value,
            "emoji": self.emoji_input.value or None,
            "description": self.description_input.value or None,
        }
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class EditPanelEmbedModal(discord.ui.Modal, title="✏️ Editar Embed do Painel"):
    title_input = discord.ui.TextInput(label="Título", max_length=256, required=False)
    description_input = discord.ui.TextInput(
        label="Descrição", style=discord.TextStyle.paragraph, max_length=4000, required=False,
    )
    footer_input = discord.ui.TextInput(label="Rodapé", max_length=2048, required=False)

    def __init__(self, state: PanelState):
        super().__init__()
        self.state = state
        self.title_input.default = state.title
        self.description_input.default = state.description
        self.footer_input.default = state.footer

    async def on_submit(self, interaction: discord.Interaction):
        self.state.title = self.title_input.value or "🎫 Suporte"
        self.state.description = self.description_input.value or "Clique abaixo para abrir um ticket."
        self.state.footer = self.footer_input.value or ""
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class EditPanelImagesModal(discord.ui.Modal, title="🖼️ Imagens do Painel"):
    thumbnail_input = discord.ui.TextInput(
        label="Thumbnail (URL)", placeholder="https://...", required=False, max_length=500,
    )
    image_input = discord.ui.TextInput(
        label="Imagem (URL)", placeholder="https://...", required=False, max_length=500,
    )

    def __init__(self, state: PanelState):
        super().__init__()
        self.state = state
        self.thumbnail_input.default = state.thumbnail
        self.image_input.default = state.image

    async def on_submit(self, interaction: discord.Interaction):
        thumb = self.thumbnail_input.value.strip()
        img = self.image_input.value.strip()
        if thumb and not thumb.startswith("http"):
            return await interaction.response.send_message("❌ A URL da thumbnail precisa começar com http/https.", ephemeral=True)
        if img and not img.startswith("http"):
            return await interaction.response.send_message("❌ A URL da imagem precisa começar com http/https.", ephemeral=True)
        self.state.thumbnail = thumb
        self.state.image = img
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class PanelBuilderView(CrystalView):
    def __init__(self, state: PanelState):
        super().__init__(timeout=300)
        self.state = state

    @discord.ui.button(label="➕ Adicionar Item", style=discord.ButtonStyle.green, row=0)
    async def adicionar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.state.panel_type == "select":
            await interaction.response.send_modal(AddSelectOptionModal(self.state))
        else:
            await interaction.response.send_modal(AddButtonModal(self.state))

    @discord.ui.button(label="✏️ Editar Item", style=discord.ButtonStyle.blurple, row=0)
    async def editar(self, interaction: discord.Interaction, button: discord.ui.Button):
        items = self.state.select_options if self.state.panel_type == "select" else self.state.buttons
        if not items:
            return await interaction.response.send_message("❌ Nenhum item para editar.", ephemeral=True)
        if self.state.panel_type == "select":
            await interaction.response.send_message(view=_SelectItemView(self.state, "edit"), ephemeral=True)
        else:
            await interaction.response.send_message(view=_SelectButtonView(self.state, "edit"), ephemeral=True)

    @discord.ui.button(label="🗑️ Remover Item", style=discord.ButtonStyle.red, row=0)
    async def remover(self, interaction: discord.Interaction, button: discord.ui.Button):
        items = self.state.select_options if self.state.panel_type == "select" else self.state.buttons
        if not items:
            return await interaction.response.send_message("❌ Nenhum item para remover.", ephemeral=True)
        if self.state.panel_type == "select":
            await interaction.response.send_message(view=_SelectItemView(self.state, "remove"), ephemeral=True)
        else:
            await interaction.response.send_message(view=_SelectButtonView(self.state, "remove"), ephemeral=True)

    @discord.ui.button(label="🔀 Modo: Botões", style=discord.ButtonStyle.grey, row=1)
    async def toggle_type(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.state.panel_type == "buttons":
            self.state.panel_type = "select"
        else:
            self.state.panel_type = "buttons"
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))

    @discord.ui.button(label="🔄 Limpar Tudo", style=discord.ButtonStyle.grey, row=1)
    async def limpar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.state.buttons.clear()
        self.state.select_options.clear()
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=self)

    @discord.ui.button(label="📝 Editar Embed", style=discord.ButtonStyle.blurple, row=2)
    async def editar_embed(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EditPanelEmbedModal(self.state))

    @discord.ui.button(label="🖼️ Imagens", style=discord.ButtonStyle.blurple, row=2)
    async def imagens(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EditPanelImagesModal(self.state))

    @discord.ui.button(label="👁️ Preview", style=discord.ButtonStyle.grey, row=1)
    async def preview(self, interaction: discord.Interaction, button: discord.ui.Button):
        items = self.state.select_options if self.state.panel_type == "select" else self.state.buttons
        if not items:
            return await interaction.response.send_message("❌ Adicione pelo menos 1 item antes de fazer preview.", ephemeral=True)
        pv = _build_panel_view(self.state.to_dict(), interaction.guild_id)
        await interaction.response.send_message(content="**👁️ Preview:**", embed=self.state.to_embed(), view=pv, ephemeral=True)

    @discord.ui.button(label="✅ Enviar Painel", style=discord.ButtonStyle.green, row=1)
    async def enviar(self, interaction: discord.Interaction, button: discord.ui.Button):
        items = self.state.select_options if self.state.panel_type == "select" else self.state.buttons
        if not items:
            return await interaction.response.send_message("❌ Adicione pelo menos 1 item antes de enviar.", ephemeral=True)

        # A partir daqui tem DB + criação de mensagem no canal — pode passar
        # dos 3s que o Discord dá pra responder, então já confirmamos a
        # interação aqui e usamos followup/edit_original_response depois.
        await interaction.response.defer()

        cfg = await ticket_config.find_one({"guild_id": interaction.guild_id}) or {}
        paineis_atuais = cfg.get("paineis", [])
        # Painel legado (de antes da versão com múltiplos painéis) também conta.
        if not paineis_atuais and cfg.get("panel"):
            paineis_atuais = [{"id": "legacy"}]

        premium = await is_server_premium(interaction.guild_id)
        limite = MAX_PAINEIS_PREMIUM if premium else MAX_PAINEIS_FREE
        if len(paineis_atuais) >= limite:
            dica = "" if premium else f" Ative o **Premium de Servidor** (`/vip servidor ativar`) para subir o limite para **{MAX_PAINEIS_PREMIUM}**."
            return await interaction.followup.send(
                f"❌ Este servidor já atingiu o limite de **{limite} painéis de ticket**.{dica}",
                ephemeral=True,
            )

        panel_data = self.state.to_dict()
        panel_id = secrets.token_hex(4)
        pv = _build_panel_view(panel_data, interaction.guild_id, panel_id, idv=2)
        msg = await interaction.channel.send(embed=self.state.to_embed(), view=pv)

        await ticket_config.update_one(
            {"guild_id": interaction.guild_id},
            {"$push": {"paineis": {
                "id": panel_id,
                "idv": 2,
                "panel": panel_data,
                "channel_id": interaction.channel_id,
                "message_id": msg.id,
                "criado_em": int(time.time()),
                "criado_por": interaction.user.id,
            }}},
            upsert=True,
        )
        # Registra o painel EXATAMENTE como o "🔧 Corrigir Painel" faz: uma view
        # nova, ligada ao message_id da mensagem, aplicada via edit. Só mandar a
        # view no send + add_view(pv) deixava o painel recém-criado sem handler
        # até alguém corrigir manualmente.
        try:
            view_final = _build_panel_view(panel_data, interaction.guild_id, panel_id, idv=2)
            await msg.edit(view=view_final)
            interaction.client.add_view(view_final, message_id=msg.id)
        except Exception as e:
            print(f"[Tickets] Falha ao registrar painel {panel_id}: {e}")
            interaction.client.add_view(pv)
        await interaction.edit_original_response(
            content=f"✅ **Painel enviado com sucesso!** (ID: `{panel_id}` — {len(paineis_atuais) + 1}/{limite})",
            embed=None, view=None,
        )


class _SelectButtonView(CrystalView):
    def __init__(self, state: PanelState, mode: str):
        super().__init__(timeout=60)
        self.state = state
        self.mode = mode
        options = [
            discord.SelectOption(label=b["label"][:100], value=str(i), emoji=b.get("emoji") or "🔘")
            for i, b in enumerate(state.buttons)
        ]
        placeholder = "Escolha o botão para editar" if mode == "edit" else "Escolha o botão para remover"
        select = discord.ui.Select(placeholder=placeholder, options=options)
        select.callback = self._on_select
        self.add_item(select)
        cancel = discord.ui.Button(label="↩️ Cancelar", style=discord.ButtonStyle.grey)
        cancel.callback = self._cancel
        self.add_item(cancel)

    async def _on_select(self, interaction: discord.Interaction):
        idx = int(interaction.data["values"][0])
        if self.mode == "remove":
            removed = self.state.buttons.pop(idx)
            await interaction.response.edit_message(
                content=f"✅ Botão **{removed['label']}** removido.",
                embed=_builder_embed(self.state), view=PanelBuilderView(self.state),
            )
        else:
            await interaction.response.send_modal(EditButtonModal(self.state, idx))

    async def _cancel(self, interaction: discord.Interaction):
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


class _SelectItemView(CrystalView):
    def __init__(self, state: PanelState, mode: str):
        super().__init__(timeout=60)
        self.state = state
        self.mode = mode
        options = [
            discord.SelectOption(
                label=o["label"][:100], value=str(i),
                emoji=o.get("emoji") or "🔽",
                description=(o.get("description") or "")[:100] or None,
            )
            for i, o in enumerate(state.select_options)
        ]
        placeholder = "Escolha a opção para editar" if mode == "edit" else "Escolha a opção para remover"
        select = discord.ui.Select(placeholder=placeholder, options=options)
        select.callback = self._on_select
        self.add_item(select)
        cancel = discord.ui.Button(label="↩️ Cancelar", style=discord.ButtonStyle.grey)
        cancel.callback = self._cancel
        self.add_item(cancel)

    async def _on_select(self, interaction: discord.Interaction):
        idx = int(interaction.data["values"][0])
        if self.mode == "remove":
            removed = self.state.select_options.pop(idx)
            await interaction.response.edit_message(
                content=f"✅ Opção **{removed['label']}** removida.",
                embed=_builder_embed(self.state), view=PanelBuilderView(self.state),
            )
        else:
            await interaction.response.send_modal(EditSelectOptionModal(self.state, idx))

    async def _cancel(self, interaction: discord.Interaction):
        await interaction.response.edit_message(embed=_builder_embed(self.state), view=PanelBuilderView(self.state))


# ══════════════════════════════════════════════════════════════════
# CLOSE TICKET VIEW
# ══════════════════════════════════════════════════════════════════

class CloseTicketView(CrystalView):
    def __init__(self):
        super().__init__(timeout=None)

    async def _is_staff(self, interaction: discord.Interaction, ticket_data: dict) -> bool:
        if interaction.user.guild_permissions.administrator:
            return True
        if ticket_data and interaction.user.id == ticket_data.get("user_id"):
            return True
        cfg = await ticket_config.find_one({"guild_id": interaction.guild_id})
        if cfg and cfg.get("staff_roles"):
            user_role_ids = {r.id for r in interaction.user.roles}
            if user_role_ids & set(cfg["staff_roles"]):
                return True
        return False

    @discord.ui.button(label="🔒 Fechar Ticket", style=discord.ButtonStyle.red, custom_id="crystal_ticket_fechar", row=0)
    async def fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = await tickets_db.find_one({"channel_id": interaction.channel_id})
        if not await self._is_staff(interaction, ticket):
            return await interaction.response.send_message("❌ Sem permissão para fechar.", ephemeral=True)
        await interaction.response.send_message("⚠️ Tem certeza que deseja fechar este ticket?", view=ConfirmCloseView(), ephemeral=True)

    @discord.ui.button(label="👤 Claim", style=discord.ButtonStyle.blurple, custom_id="crystal_ticket_claim", row=0)
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = await tickets_db.find_one({"channel_id": interaction.channel_id})
        if not ticket:
            return await interaction.response.send_message("❌ Ticket não encontrado.", ephemeral=True)
        if not await self._is_staff(interaction, ticket):
            return await interaction.response.send_message("❌ Apenas staff pode dar claim.", ephemeral=True)
        if ticket.get("claimed_by"):
            claimer = interaction.guild.get_member(ticket["claimed_by"])
            name = claimer.display_name if claimer else "outro membro da equipe"
            return await interaction.response.send_message(f"❌ Ticket já claimado por **{name}**.", ephemeral=True)
        # Update + envio de mensagem no canal — confirma a interação antes
        # pra não correr risco de estourar os 3s do Discord.
        await interaction.response.defer(ephemeral=True)
        await tickets_db.update_one({"channel_id": interaction.channel_id}, {"$set": {"claimed_by": interaction.user.id}})
        embed = discord.Embed(description=f"✅ {interaction.user.mention} assumiu este ticket.", color=discord.Color.blurple())
        await interaction.channel.send(embed=embed)
        await interaction.followup.send("✅ Você assumiu este ticket!", ephemeral=True)
        _avisar_crystal_codes(
            interaction.client, "ticket_reivindicado", interaction.guild,
            {**ticket, "claimed_by": interaction.user.id}, interaction.user,
        )

    @discord.ui.button(label="➕ Add Membro", style=discord.ButtonStyle.grey, custom_id="crystal_ticket_add", row=0)
    async def add_membro(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = await tickets_db.find_one({"channel_id": interaction.channel_id})
        if not await self._is_staff(interaction, ticket):
            return await interaction.response.send_message("❌ Apenas staff pode adicionar membros.", ephemeral=True)
        await interaction.response.send_modal(AddMemberModal())

    @discord.ui.button(label="📄 Transcript", style=discord.ButtonStyle.grey, custom_id="crystal_ticket_transcript", row=0)
    async def transcript_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = await tickets_db.find_one({"channel_id": interaction.channel_id})
        if not await self._is_staff(interaction, ticket):
            return await interaction.response.send_message("❌ Apenas staff pode gerar transcript.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        file_bytes, ext = await _build_transcript_file(interaction.channel, interaction.client)
        file = discord.File(io.BytesIO(file_bytes), filename=f"transcript-{interaction.channel.name}.{ext}")
        await interaction.followup.send(f"📄 Transcript de **{interaction.channel.name}**:", file=file, ephemeral=True)


class AddMemberModal(discord.ui.Modal, title="➕ Adicionar Membro ao Ticket"):
    user_id = discord.ui.TextInput(label="ID do usuário", placeholder="Ex: 123456789012345678", max_length=100)

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.user_id.value.strip().replace("<@", "").replace(">", "").replace("!", "")
        try:
            member = interaction.guild.get_member(int(raw))
        except ValueError:
            member = None
        if not member:
            return await interaction.response.send_message("❌ Usuário não encontrado.", ephemeral=True)
        # set_permissions + envio de mensagem — confirma a interação antes.
        await interaction.response.defer(ephemeral=True)
        await interaction.channel.set_permissions(member, view_channel=True, send_messages=True, read_message_history=True)
        embed = discord.Embed(description=f"✅ {member.mention} foi adicionado ao ticket.", color=discord.Color.green())
        await interaction.channel.send(embed=embed)
        await interaction.followup.send("✅ Membro adicionado!", ephemeral=True)


class ConfirmCloseView(CrystalView):
    def __init__(self):
        super().__init__(timeout=30)

    @discord.ui.button(label="✅ Confirmar", style=discord.ButtonStyle.green)
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.defer()
        channel = interaction.channel
        ticket = await tickets_db.find_one({"channel_id": channel.id})
        transcript_bytes, transcript_ext = await _build_transcript_file(channel, interaction.client)
        await tickets_db.update_one(
            {"channel_id": channel.id},
            {"$set": {"status": "fechado", "closed_at": int(time.time()), "closed_by": interaction.user.id}},
        )
        if ticket:
            # Crystal Codes: evento `ticket_fechado` (o canal ainda existe
            # aqui — só é apagado ~5s depois, no fim desta função)
            _avisar_crystal_codes(
                interaction.client, "ticket_fechado", interaction.guild,
                {**ticket, "status": "fechado", "closed_by": interaction.user.id}, interaction.user,
            )
        cfg = await ticket_config.find_one({"guild_id": interaction.guild_id})
        if cfg and cfg.get("log_channel"):
            log_ch = interaction.guild.get_channel(cfg["log_channel"])
            if log_ch:
                log_embed = discord.Embed(title="🔒 Ticket Fechado", color=discord.Color.red())
                if ticket:
                    user = interaction.guild.get_member(ticket["user_id"])
                    log_embed.add_field(name="Usuário", value=f"{user.mention if user else ticket['user_id']}", inline=True)
                log_embed.add_field(name="Fechado por", value=interaction.user.mention, inline=True)
                log_embed.add_field(name="Canal", value=channel.name, inline=True)
                log_embed.timestamp = discord.utils.utcnow()
                file = discord.File(io.BytesIO(transcript_bytes), filename=f"transcript-{channel.name}.{transcript_ext}")
                await log_ch.send(embed=log_embed, file=file)
        if ticket:
            user = interaction.guild.get_member(ticket["user_id"])
            if user:
                try:
                    dm_embed = discord.Embed(
                        title="🔒 Seu Ticket foi Fechado",
                        description=f"Seu ticket no servidor **{interaction.guild.name}** foi fechado.",
                        color=discord.Color.orange(),
                    )
                    dm_embed.add_field(name="Fechado por", value=str(interaction.user), inline=True)
                    file = discord.File(io.BytesIO(transcript_bytes), filename=f"transcript-{channel.name}.{transcript_ext}")
                    await user.send(embed=dm_embed, file=file)
                except Exception:
                    pass
        closing_embed = discord.Embed(description="🔒 Ticket fechado. Canal será deletado em **5 segundos**...", color=discord.Color.red())
        await channel.send(embed=closing_embed)
        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Ticket fechado por {interaction.user}")
        except Exception:
            pass

    @discord.ui.button(label="❌ Cancelar", style=discord.ButtonStyle.red)
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="❌ Cancelado.", view=None)


async def generate_transcript(channel: discord.TextChannel) -> str:
    lines = [
        f"╔══ Transcript: #{channel.name} ══╗",
        f"Servidor : {channel.guild.name} ({channel.guild.id})",
        f"Canal    : {channel.name} ({channel.id})",
        f"Gerado em: {discord.utils.utcnow().strftime('%d/%m/%Y %H:%M:%S')} UTC",
        "─" * 60, "",
    ]
    async for msg in channel.history(limit=1000, oldest_first=True):
        ts = msg.created_at.strftime("%d/%m/%Y %H:%M")
        content = msg.content or ""
        if msg.embeds:
            titles = ", ".join(e.title or "sem título" for e in msg.embeds)
            content += f" [Embed: {titles}]"
        if msg.attachments:
            urls = ", ".join(a.url for a in msg.attachments)
            content += f" [Anexo: {urls}]"
        lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {content}")
    return "\n".join(lines)


async def generate_transcript_html(channel: discord.TextChannel, bot: commands.Bot | None = None) -> str | None:
    """Gera um transcript em HTML no estilo do próprio chat do Discord: avatar, nick,
    cor do cargo, embeds, anexos, reações, comandos de barra, etc. Retorna None se a
    lib `chat-exporter` não estiver disponível ou se a geração falhar (nesse caso o
    chamador deve cair pro fallback em texto)."""
    if chat_exporter is None:
        return None
    try:
        return await chat_exporter.export(
            channel,
            limit=1000,
            tz_info="America/Sao_Paulo",
            guild=channel.guild,
            bot=bot,
            military_time=True,
            fancy_times=True,
        )
    except Exception:
        traceback.print_exc()
        return None


async def _build_transcript_file(channel: discord.TextChannel, bot: commands.Bot | None = None) -> tuple[bytes, str]:
    """Tenta gerar o transcript em HTML (estilo Discord); se falhar, cai pro .txt
    simples. Retorna (bytes_do_arquivo, extensao)."""
    html = await generate_transcript_html(channel, bot)
    if html:
        return html.encode("utf-8"), "html"
    content = await generate_transcript(channel)
    return content.encode("utf-8"), "txt"


# ══════════════════════════════════════════════════════════════════
# COG
# ══════════════════════════════════════════════════════════════════

class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.panel_builders: dict[int, PanelState] = {}
        self.bot.add_view(CloseTicketView())
        self.bot.loop.create_task(self._load_persistent_panels())

        # Comando de contexto (botão direito numa mensagem → Apps) pra
        # reconectar painéis antigos cujo custom_id ficou desatualizado —
        # edita a mensagem já existente com componentes no formato atual,
        # sem precisar apagar e mandar um painel novo.
        self.fix_panel_ctx = app_commands.ContextMenu(
            name="🔧 Corrigir Painel de Ticket",
            callback=self._fix_panel_context_menu,
        )
        self.bot.tree.add_command(self.fix_panel_ctx)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.fix_panel_ctx.name, type=self.fix_panel_ctx.type)

    async def _fix_panel_context_menu(self, interaction: discord.Interaction, message: discord.Message):
        if not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message(
                "❌ Apenas administradores podem corrigir painéis.", ephemeral=True
            )
        if message.author.id != self.bot.user.id:
            return await interaction.response.send_message(
                "❌ Essa mensagem não é um painel da Crystal.", ephemeral=True
            )

        await interaction.response.defer(ephemeral=True)

        cfg = await ticket_config.find_one({"guild_id": interaction.guild_id}) or {}
        panel = None
        panel_id = "legacy"
        eh_novo = False

        # Procura primeiro nos painéis novos (múltiplos), casando pelo message_id.
        for entrada in cfg.get("paineis", []):
            if entrada.get("message_id") == message.id:
                panel = entrada.get("panel")
                panel_id = entrada.get("id", "legacy")
                eh_novo = True
                break

        # Se não achou ali, tenta o painel legado (só existe 1 por servidor).
        if not panel and cfg.get("panel"):
            panel = cfg["panel"]
            panel_id = "legacy"

        if not panel:
            return await interaction.followup.send(
                "❌ Não encontrei os dados desse painel salvos na configuração — ele já deve ter sido "
                "removido do banco. Nesse caso é preciso mandar um painel novo mesmo (`/ticket painel`).",
                ephemeral=True,
            )

        # Reconstrói já com custom_ids novos (idv=2: por posição, sempre únicos)
        # e grava isso, assim o painel não precisa mais ser corrigido depois.
        new_view = _build_panel_view(panel, interaction.guild_id, panel_id, idv=2 if eh_novo else 1)
        try:
            await message.edit(view=new_view)
        except discord.Forbidden:
            return await interaction.followup.send("❌ Sem permissão para editar essa mensagem.", ephemeral=True)
        except Exception as e:
            return await interaction.followup.send(f"❌ Erro ao editar a mensagem: {e}", ephemeral=True)

        self.bot.add_view(new_view, message_id=message.id)
        if eh_novo:
            await ticket_config.update_one(
                {"guild_id": interaction.guild_id, "paineis.id": panel_id},
                {"$set": {"paineis.$.idv": 2}},
            )

        # Aproveita e grava channel_id/message_id do painel legado, se ainda
        # não estiverem salvos — assim remoções futuras já acham a mensagem.
        if panel_id == "legacy" and not cfg.get("panel_message_id"):
            await ticket_config.update_one(
                {"guild_id": interaction.guild_id},
                {"$set": {"panel_channel_id": message.channel.id, "panel_message_id": message.id}},
            )

        await interaction.followup.send(
            "✅ Painel corrigido! Os botões/menu dessa mensagem já foram reconectados — pode testar abrir um ticket nela agora.",
            ephemeral=True,
        )

    async def _load_persistent_panels(self):
        await self.bot.wait_until_ready()
        registrados = 0
        async for cfg in ticket_config.find({}):
            guild_id = cfg["guild_id"]
            try:
                # Painéis novos (múltiplos, um por entrada de `paineis`)
                for entrada in cfg.get("paineis", []):
                    panel = entrada.get("panel")
                    if panel:
                        panel_id = entrada.get("id", "legacy")
                        view = _build_panel_view(panel, guild_id, panel_id, entrada.get("idv", 1))
                        self.bot.add_view(view)
                        registrados += 1
                        custom_ids = [i.custom_id for i in view.children]
                        print(f"[Tickets] Painel registrado: guild={guild_id} id={panel_id} custom_ids={custom_ids}")

                # Compat: painel único antigo, de antes da migração para múltiplos painéis
                if not cfg.get("paineis"):
                    panel = cfg.get("panel")
                    if panel:
                        view = _build_panel_view(panel, guild_id, "legacy")
                        self.bot.add_view(view)
                        registrados += 1
                        custom_ids = [i.custom_id for i in view.children]
                        print(f"[Tickets] Painel legado registrado: guild={guild_id} id=legacy custom_ids={custom_ids}")
                    elif cfg.get("select_options"):
                        view = _PersistentPanelView()
                        view.add_item(_TicketPanelSelect(cfg["select_options"], guild_id, "legacy"))
                        self.bot.add_view(view)
                        registrados += 1
                        custom_ids = [i.custom_id for i in view.children]
                        print(f"[Tickets] Painel legado (só select) registrado: guild={guild_id} id=legacy custom_ids={custom_ids}")
            except Exception as e:
                print(f"[Tickets] Erro ao carregar painel(éis) do servidor {guild_id}: {e}")
                traceback.print_exc()
        print(f"[Tickets] {registrados} painel(éis) persistente(s) registrado(s) no total.")

    # =========================
    # GRUPO: TICKET
    # =========================

    @commands.hybrid_group(
        name="ticket",
        description="「 Ticket 」Comandos de ticket",
        aliases=["tkt", "tickets"],
        invoke_without_command=True
    )
    @not_banned()
    async def ticket(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🎫 Sistema de Tickets",
            description=(
                "`/ticket criar` — Criar ticket manualmente\n"
                "`/ticket fechar` — Fechar ticket atual\n"
                "`/ticket claim` — Assumir ticket\n"
                "`/ticket adicionar` — Adicionar membro\n"
                "`/ticket remover` — Remover membro\n"
                "`/ticket renomear` — Renomear ticket\n"
                "`/ticket transcript` — Gerar transcript\n"
                "`/ticket painel` — Construtor de painel 🛡️\n"
                "`/ticket paineis` — Lista os painéis criados 🛡️\n"
                "`/ticket painelremover` — Remove um painel 🛡️\n"
                "`/ticket setup` — Configuração rápida 🛡️\n"
                "`/ticket setstaff` — Definir Staff 🛡️\n"
                "`/ticket removerstaff` — Remover Staff 🛡️\n"
                "`/ticket setlogs` — Canal de logs 🛡️\n"
                "`/ticket setcategoria` — Categoria 🛡️\n"
            ),
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @ticket.command(name="criar", description="「 Ticket 」Cria um ticket manualmente", aliases=["create", "open", "abrir"])
    @not_banned()
    @app_commands.describe(motivo="Motivo do ticket")
    async def ticket_criar(self, ctx: commands.Context, *, motivo: str = "Sem motivo especificado"):
        await ctx.defer(ephemeral=True)
        guild = ctx.guild
        author = ctx.author
        safe_name = author.name.lower().replace(" ", "-")[:20]
        canal_existente = discord.utils.get(guild.text_channels, name=f"ticket-{safe_name}")
        if canal_existente:
            return await ctx.reply(f"❌ Você já tem um ticket aberto: {canal_existente.mention}", ephemeral=True)
        cfg = await ticket_config.find_one({"guild_id": guild.id})
        cat_name = (cfg.get("category_name") if cfg else None) or "Tickets"
        categoria = discord.utils.get(guild.categories, name=cat_name)
        if not categoria:
            categoria = await guild.create_category(cat_name)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            author: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        if cfg and cfg.get("staff_roles"):
            for role_id in cfg["staff_roles"]:
                role = guild.get_role(role_id)
                if role:
                    overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        canal = await guild.create_text_channel(
            name=f"ticket-{safe_name}", category=categoria,
            overwrites=overwrites, topic=f"Ticket de {author} ({author.id})",
        )
        ts = int(time.time())
        ticket_doc = {
            "guild_id": guild.id, "channel_id": canal.id, "user_id": author.id,
            "numero": await _novo_numero_ticket(guild.id),
            "motivo": motivo, "status": "aberto", "opened_at": ts, "claimed_by": None,
        }
        await tickets_db.insert_one(ticket_doc)
        embed = discord.Embed(
            title="🎫 Ticket Criado",
            description=f"Olá {author.mention}! Nossa equipe irá te atender.\n\n**Motivo:**\n{motivo}",
            color=discord.Color.green(),
        )
        embed.add_field(name="👤 Usuário", value=f"{author.mention} (`{author.id}`)", inline=True)
        embed.add_field(name="📅 Aberto em", value=f"<t:{ts}:F>", inline=True)
        embed.set_thumbnail(url=author.display_avatar.url)
        embed.set_footer(text="Crystal Tickets")
        await canal.send(content=author.mention, embed=embed, view=CloseTicketView())
        await ctx.reply(f"✅ Ticket criado: {canal.mention}", ephemeral=True)
        _avisar_crystal_codes(self.bot, "ticket_aberto", guild, ticket_doc, author)

    @ticket.command(name="fechar", description="「 Ticket 」Fecha o ticket atual", aliases=["close", "finalizar"])
    @not_banned()
    async def ticket_fechar(self, ctx: commands.Context):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        cfg = await ticket_config.find_one({"guild_id": ctx.guild.id})
        is_staff = ctx.author.guild_permissions.administrator or ctx.author.id == ticket["user_id"]
        if not is_staff and cfg and cfg.get("staff_roles"):
            is_staff = bool({r.id for r in ctx.author.roles} & set(cfg["staff_roles"]))
        if not is_staff:
            return await ctx.reply("❌ Sem permissão para fechar.", ephemeral=True)
        await ctx.reply("⚠️ Tem certeza que deseja fechar este ticket?", view=ConfirmCloseView(), ephemeral=True)

    @ticket.command(name="claim", description="「 Ticket 」Assume a responsabilidade pelo ticket atual", aliases=["assumir"])
    @not_banned()
    async def ticket_claim(self, ctx: commands.Context):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        cfg = await ticket_config.find_one({"guild_id": ctx.guild.id})
        is_staff = ctx.author.guild_permissions.administrator
        if not is_staff and cfg and cfg.get("staff_roles"):
            is_staff = bool({r.id for r in ctx.author.roles} & set(cfg["staff_roles"]))
        if not is_staff:
            return await ctx.reply("❌ Apenas staff pode dar claim.", ephemeral=True)
        if ticket.get("claimed_by"):
            claimer = ctx.guild.get_member(ticket["claimed_by"])
            name = claimer.display_name if claimer else "outro membro"
            return await ctx.reply(f"❌ Ticket já claimado por **{name}**.", ephemeral=True)
        await tickets_db.update_one({"channel_id": ctx.channel.id}, {"$set": {"claimed_by": ctx.author.id}})
        embed = discord.Embed(description=f"✅ {ctx.author.mention} assumiu este ticket.", color=discord.Color.blurple())
        await ctx.reply(embed=embed, mention_author=False)
        _avisar_crystal_codes(
            self.bot, "ticket_reivindicado", ctx.guild,
            {**ticket, "claimed_by": ctx.author.id}, ctx.author,
        )

    @ticket.command(name="adicionar", description="「 Ticket 」Adiciona um membro ao ticket atual", aliases=["add", "addmembro"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(membro="Membro a ser adicionado")
    async def ticket_adicionar(self, ctx: commands.Context, membro: discord.Member):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        await ctx.channel.set_permissions(membro, view_channel=True, send_messages=True, read_message_history=True)
        embed = discord.Embed(description=f"✅ {membro.mention} foi adicionado ao ticket.", color=discord.Color.green())
        await ctx.reply(embed=embed, mention_author=False)

    @ticket.command(name="remover", description="「 Ticket 」Remove um membro do ticket atual", aliases=["remove", "kick"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(membro="Membro a ser removido")
    async def ticket_remover(self, ctx: commands.Context, membro: discord.Member):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        await ctx.channel.set_permissions(membro, overwrite=None)
        embed = discord.Embed(description=f"✅ {membro.mention} foi removido do ticket.", color=discord.Color.orange())
        await ctx.reply(embed=embed, mention_author=False)

    @ticket.command(name="renomear", description="「 Ticket 」Renomeia o canal do ticket atual", aliases=["rename", "nome"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(nome="Novo nome")
    async def ticket_renomear(self, ctx: commands.Context, *, nome: str):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        novo_nome = f"ticket-{nome.lower().replace(' ', '-')}"
        await ctx.channel.edit(name=novo_nome)
        await ctx.reply(f"✅ Ticket renomeado para **{novo_nome}**.", mention_author=False)

    @ticket.command(name="transcript", description="「 Ticket 」Gera o transcript do ticket atual", aliases=["log", "historico"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    async def ticket_transcript(self, ctx: commands.Context):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket.", ephemeral=True)
        await ctx.defer(ephemeral=True)
        file_bytes, ext = await _build_transcript_file(ctx.channel, ctx.bot)
        file = discord.File(io.BytesIO(file_bytes), filename=f"transcript-{ctx.channel.name}.{ext}")
        await ctx.reply(f"📄 Transcript de **{ctx.channel.name}**:", file=file, ephemeral=True)

    @ticket.command(name="painel", description="「 Ticket 」Abre o construtor interativo de painel de tickets", aliases=["panel", "builder"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def ticket_painel(self, ctx: commands.Context):
        premium = await is_server_premium(ctx.guild.id)
        limite = MAX_PAINEIS_PREMIUM if premium else MAX_PAINEIS_FREE
        cfg = await ticket_config.find_one({"guild_id": ctx.guild.id}) or {}
        atuais = len(cfg.get("paineis", [])) or (1 if cfg.get("panel") else 0)
        if atuais >= limite:
            dica = "" if premium else f" Ative o **Premium de Servidor** (`/vip servidor ativar`) para subir o limite para **{MAX_PAINEIS_PREMIUM}**."
            return await ctx.reply(
                f"❌ Este servidor já atingiu o limite de **{limite} painéis de ticket** (`{atuais}/{limite}`).{dica}",
                ephemeral=True,
            )
        state = PanelState()
        self.panel_builders[ctx.author.id] = state
        await ctx.reply(embed=_builder_embed(state), view=PanelBuilderView(state), ephemeral=True)

    @ticket.command(name="paineis", description="「 Ticket 」Lista os painéis de ticket deste servidor", aliases=["panels", "listapaineis"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    async def ticket_paineis(self, ctx: commands.Context):
        cfg = await ticket_config.find_one({"guild_id": ctx.guild.id}) or {}
        paineis = list(cfg.get("paineis", []))
        if not paineis and cfg.get("panel"):
            paineis = [{"id": "legacy", "channel_id": cfg.get("panel_channel_id")}]

        premium = await is_server_premium(ctx.guild.id)
        limite = MAX_PAINEIS_PREMIUM if premium else MAX_PAINEIS_FREE

        if not paineis:
            return await ctx.reply("📭 Nenhum painel de ticket criado ainda. Use `/ticket painel` para criar um.", ephemeral=True)

        linhas = []
        for p in paineis:
            canal = ctx.guild.get_channel(p.get("channel_id")) if p.get("channel_id") else None
            linhas.append(f"`{p.get('id')}` — {canal.mention if canal else '*canal não encontrado*'}")

        embed = discord.Embed(
            title=f"🎫 Painéis de Ticket ({len(paineis)}/{limite})",
            description="\n".join(linhas),
            color=discord.Color.blurple(),
        )
        embed.set_footer(text="Use /ticket painelremover <id> para remover um painel.")
        await ctx.reply(embed=embed, ephemeral=True)

    @ticket.command(name="painelremover", description="「 Ticket 」Remove um painel de ticket pelo ID", aliases=["panelremove", "removerpainel"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(id="ID do painel (veja em /ticket paineis)")
    async def ticket_painelremover(self, ctx: commands.Context, id: str):
        cfg = await ticket_config.find_one({"guild_id": ctx.guild.id}) or {}
        paineis = cfg.get("paineis", [])
        alvo = next((p for p in paineis if p.get("id") == id), None)

        if not alvo:
            if id == "legacy" and cfg.get("panel"):
                # Também tenta apagar a mensagem do painel legado no Discord —
                # antes só limpava o banco e deixava a mensagem órfã no canal.
                canal_id = cfg.get("panel_channel_id")
                msg_id = cfg.get("panel_message_id")
                if canal_id and msg_id:
                    canal = ctx.guild.get_channel(canal_id)
                    if canal:
                        try:
                            msg = await canal.fetch_message(msg_id)
                            await msg.delete()
                        except Exception:
                            pass
                await ticket_config.update_one(
                    {"guild_id": ctx.guild.id},
                    {"$unset": {"panel": "", "panel_message_id": "", "panel_channel_id": ""}},
                )
                return await ctx.reply("✅ Painel legado removido.", ephemeral=True)
            return await ctx.reply(f"❌ Nenhum painel encontrado com o ID `{id}`.", ephemeral=True)

        # Tenta apagar a mensagem do painel no Discord (melhor esforço).
        canal = ctx.guild.get_channel(alvo.get("channel_id"))
        if canal and alvo.get("message_id"):
            try:
                msg = await canal.fetch_message(alvo["message_id"])
                await msg.delete()
            except Exception:
                pass

        await ticket_config.update_one(
            {"guild_id": ctx.guild.id},
            {"$pull": {"paineis": {"id": id}}},
        )
        await ctx.reply(f"✅ Painel `{id}` removido.", ephemeral=True)

    @ticket.command(name="setup", description="「 Ticket 」Configuração rápida do sistema de tickets", aliases=["configurar", "config"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(categoria="Nome da categoria onde os tickets serão criados", canal_logs="Canal de logs")
    async def ticket_setup(self, ctx: commands.Context, categoria: str = "Tickets", canal_logs: discord.TextChannel = None):
        update_data = {"category_name": categoria}
        if canal_logs:
            update_data["log_channel"] = canal_logs.id
        await ticket_config.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": update_data},
            upsert=True
        )
        embed = discord.Embed(
            title="✅ Tickets Configurados",
            description=(
                f"**Categoria:** `{categoria}`\n"
                f"**Logs:** {canal_logs.mention if canal_logs else '*Não definido*'}\n\n"
                f"Use `/ticket painel` para criar o painel de abertura de tickets.\n"
                f"Use `/ticket setstaff` para definir a equipe de suporte."
            ),
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, ephemeral=True)

    @ticket.command(name="setstaff", description="「 Ticket 」Define um cargo como Staff de Tickets", aliases=["staff", "adicionarstaff"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(cargo="Cargo que terá acesso aos tickets")
    async def ticket_setstaff(self, ctx: commands.Context, cargo: discord.Role):
        await ticket_config.update_one({"guild_id": ctx.guild.id}, {"$addToSet": {"staff_roles": cargo.id}}, upsert=True)
        await ctx.reply(f"✅ {cargo.mention} definido como Staff de Tickets.", ephemeral=True)

    @ticket.command(name="removerstaff", description="「 Ticket 」Remove um cargo do Staff de Tickets", aliases=["rmstaff", "deletestaff"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(cargo="Cargo a remover do Staff")
    async def ticket_removerstaff(self, ctx: commands.Context, cargo: discord.Role):
        await ticket_config.update_one({"guild_id": ctx.guild.id}, {"$pull": {"staff_roles": cargo.id}})
        await ctx.reply(f"✅ {cargo.mention} removido do Staff de Tickets.", ephemeral=True)

    @ticket.command(name="setlogs", description="「 Ticket 」Define o canal de logs dos tickets", aliases=["logs", "logchannel"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(canal="Canal de logs")
    async def ticket_setlogs(self, ctx: commands.Context, canal: discord.TextChannel):
        await ticket_config.update_one({"guild_id": ctx.guild.id}, {"$set": {"log_channel": canal.id}}, upsert=True)
        await ctx.reply(f"✅ Logs de tickets serão enviados para {canal.mention}.", ephemeral=True)

    @ticket.command(name="setcategoria", description="「 Ticket 」Define a categoria onde os tickets serão criados", aliases=["categoria", "category"])
    @not_banned()
    @commands.has_permissions(administrator=True)
    @app_commands.describe(nome="Nome exato da categoria")
    async def ticket_setcategoria(self, ctx: commands.Context, *, nome: str):
        await ticket_config.update_one({"guild_id": ctx.guild.id}, {"$set": {"category_name": nome}}, upsert=True)
        await ctx.reply(f"✅ Tickets serão criados na categoria **{nome}**.", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
