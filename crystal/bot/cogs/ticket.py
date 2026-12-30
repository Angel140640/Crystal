import discord
from discord.ext import commands
from discord import app_commands
from utils.db import tickets_db, ticket_config
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
import asyncio
import time
import io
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

            async def _cb(interaction: discord.Interaction, _cat=btn_data.get("categoria"), _label=btn_data["label"], _pos=pos):
                await _abrir_fluxo(interaction, _label, _cat, guild_id, panel_id, "buttons", _pos)

            btn.callback = _cb
            view.add_item(btn)
        return view


class _TicketPanelSelect(discord.ui.Select):
    def __init__(self, options: list[dict], guild_id: int, panel_id: str = "legacy"):
        self.guild_id = guild_id
        self.panel_id = panel_id
        usados: set = set()

        self._mapa: dict[str, int] = {}

        def _valor_unico(rotulo: str) -> str:
            v, i = rotulo[:100], 2
            while v in usados:
                sufixo = f" ({i})"
                v, i = rotulo[:100 - len(sufixo)] + sufixo, i + 1
            usados.add(v)
            self._mapa[v] = len(usados) - 1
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
        await _abrir_fluxo(interaction, self.values[0], None, self.guild_id, self.panel_id, "select", self._mapa.get(self.values[0], -1))


async def _staff_ids(guild_id: int) -> list[int]:
    cfg = await ticket_config.find_one({"guild_id": guild_id}) or {}
    return [int(r) for r in (cfg.get("staff_roles") or [])]


async def _eh_staff_ticket(member: discord.Member) -> bool:
    """Só quem tem um dos cargos de staff configurados na dashboard.
    Se nenhum cargo foi configurado, cai para quem tem Administrador."""
    ids = await _staff_ids(member.guild.id)
    if not ids:
        return member.guild_permissions.administrator
    return bool({r.id for r in member.roles} & set(ids))


async def _conteudo_boas_vindas(guild: discord.Guild, author: discord.Member) -> tuple[str, discord.AllowedMentions]:
    """Menção do autor + cargos de staff na mensagem inicial do ticket."""
    cargos = [r for r in (guild.get_role(i) for i in await _staff_ids(guild.id)) if r]
    texto = author.mention + (" " + " ".join(r.mention for r in cargos) if cargos else "")
    return texto, discord.AllowedMentions(users=[author], roles=cargos)


# ══════════════════════════════════════════════════════════════════
# MODAL DE PERGUNTAS (Components V2) — configurado por painel na dashboard
# ══════════════════════════════════════════════════════════════════
TIPOS_PERGUNTA = ("short", "paragraph", "select", "file")
MAX_PERGUNTAS = 5
MAX_ANEXOS_BYTES = 20 * 1024 * 1024


def normalizar_perguntas(brutas, com_intro: bool = False) -> list[dict]:
    """Valida/limita as perguntas vindas do banco (ou da API). Nunca levanta."""
    limite = MAX_PERGUNTAS - (1 if com_intro else 0)
    out: list[dict] = []
    for q in (brutas if isinstance(brutas, list) else []):
        if not isinstance(q, dict) or q.get("type") not in TIPOS_PERGUNTA:
            continue
        rot = str(q.get("label") or "").strip()[:45]
        if not rot:
            continue
        item = {
            "id": str(q.get("id") or f"q{len(out)}")[:40], "type": q["type"], "label": rot,
            "description": str(q.get("description") or "").strip()[:100],
            "required": bool(q.get("required", True)),
            "placeholder": str(q.get("placeholder") or "").strip()[:100],
        }
        if q["type"] in ("short", "paragraph"):
            mx = q.get("max_length")
            item["max_length"] = max(1, min(int(mx), 4000)) if isinstance(mx, (int, float)) else (100 if q["type"] == "short" else 1000)
            if q["type"] == "short":
                item["max_length"] = min(item["max_length"], 400)
        elif q["type"] == "select":
            ops = []
            for o in (q.get("options") or [])[:25]:
                lab = str((o.get("label") if isinstance(o, dict) else o) or "").strip()[:100]
                if lab:
                    ops.append({"label": lab, "value": str((o.get("value") if isinstance(o, dict) else None) or lab)[:100]})
            if not ops:
                continue
            item["options"] = ops
        elif q["type"] == "file":
            mx = q.get("max_files")
            item["max_files"] = max(1, min(int(mx), 5)) if isinstance(mx, (int, float)) else 1
        out.append(item)
        if len(out) >= limite:
            break
    return out


async def _config_modal(guild_id: int, panel_id: str, tipo: str = "buttons", idx: int = -1) -> dict:
    """{titulo, intro, perguntas} do BOTÃO/OPÇÃO clicado (cada item tem o seu formulário)."""
    cfg = await ticket_config.find_one({"guild_id": guild_id}) or {}
    panel = None
    for e in cfg.get("paineis", []) or []:
        if str(e.get("id", "legacy")) == str(panel_id):
            panel = e.get("panel") or {}
            break
    if panel is None and panel_id == "legacy":
        panel = cfg.get("panel") or cfg
    panel = panel or {}
    itens = panel.get("select_options" if tipo == "select" else "buttons") or []
    item = itens[idx] if 0 <= idx < len(itens) and isinstance(itens[idx], dict) else {}
    intro = str(item.get("modal_intro") or "").strip()[:1500]
    return {
        "titulo": str(item.get("modal_title") or "Abrir ticket").strip()[:45] or "Abrir ticket",
        "intro": intro,
        "perguntas": normalizar_perguntas(item.get("modal_questions"), com_intro=bool(intro)),
    }


class TicketQuestionsModal(discord.ui.Modal):
    """Modal montado em tempo de execução a partir das perguntas do painel."""

    def __init__(self, conf: dict, motivo: str, categoria: str | None):
        super().__init__(title=conf["titulo"], timeout=900)
        self.motivo, self.categoria = motivo, categoria
        self.perguntas = conf["perguntas"]
        self._widgets: list = []
        if conf["intro"]:
            self.add_item(discord.ui.TextDisplay(conf["intro"]))
        for q in self.perguntas:
            if q["type"] in ("short", "paragraph"):
                w = discord.ui.TextInput(
                    style=discord.TextStyle.short if q["type"] == "short" else discord.TextStyle.paragraph,
                    placeholder=q["placeholder"] or None, required=q["required"], max_length=q["max_length"])
            elif q["type"] == "select":
                w = discord.ui.Select(
                    placeholder=q["placeholder"] or "Selecione...", required=q["required"],
                    min_values=1 if q["required"] else 0, max_values=1,
                    options=[discord.SelectOption(label=o["label"], value=o["value"]) for o in q["options"]])
            else:
                w = discord.ui.FileUpload(required=q["required"], min_values=1 if q["required"] else 0,
                                          max_values=q["max_files"])
            self._widgets.append(w)
            self.add_item(discord.ui.Label(text=q["label"], description=q["description"] or None, component=w))

    async def on_submit(self, interaction: discord.Interaction):
        respostas = []
        for q, w in zip(self.perguntas, self._widgets):
            r = {"pergunta": q["label"], "tipo": q["type"]}
            if q["type"] in ("short", "paragraph"):
                r["resposta"] = (w.value or "").strip()
            elif q["type"] == "select":
                escolhido = (w.values or [None])[0]
                r["resposta"] = next((o["label"] for o in q["options"] if o["value"] == escolhido), "") if escolhido else ""
            else:
                anexos = list(w.values or [])
                r["arquivos"] = [{"nome": a.filename, "tamanho": a.size} for a in anexos]
                r["_anexos"] = anexos
            respostas.append(r)
        await _open_ticket(interaction, motivo=self.motivo, categoria_override=self.categoria, respostas=respostas)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            if interaction.response.is_done():
                await interaction.followup.send("❌ Não consegui abrir o ticket agora. Tente de novo.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Não consegui abrir o ticket agora. Tente de novo.", ephemeral=True)
        except Exception:
            pass


async def _abrir_fluxo(interaction: discord.Interaction, motivo: str, categoria: str | None,
                       guild_id: int, panel_id: str, tipo: str = "buttons", idx: int = -1):
    """Clique no painel: se houver perguntas configuradas abre o modal; senão abre o ticket direto."""
    try:
        conf = await _config_modal(guild_id, panel_id, tipo, idx)
    except Exception:
        traceback.print_exc()
        conf = {"perguntas": []}
    if conf.get("perguntas"):
        try:
            modal = TicketQuestionsModal(conf, motivo, categoria)
            return await interaction.response.send_modal(modal)
        except Exception:
            traceback.print_exc()          # sem isso o clique ficava mudo
            try:
                if not interaction.response.is_done():
                    return await interaction.response.send_message(
                        "❌ Não consegui abrir o formulário. Avise a equipe do servidor.", ephemeral=True)
            except Exception:
                pass
            return
    await _open_ticket(interaction, motivo=motivo, categoria_override=categoria)


def _embed_das_respostas(respostas: list | None):
    if not respostas:
        return None
    emb = discord.Embed(title="📝 Respostas do formulário", color=discord.Color.blurple())
    for r in respostas[:25]:
        if r.get("tipo") == "file":
            nomes = [a["nome"] for a in r.get("arquivos", [])]
            valor = "\n".join(f"📎 {n}" for n in nomes) if nomes else "—"
        else:
            valor = r.get("resposta") or "—"
        emb.add_field(name=str(r.get("pergunta", "?"))[:256], value=str(valor)[:1024], inline=False)
    return emb


async def _reenviar_anexos(canal: discord.TextChannel, respostas: list | None):
    """Os links de anexo de modal expiram: copia os arquivos para o canal do ticket."""
    anexos = [a for r in (respostas or []) for a in r.get("_anexos", [])]
    if not anexos:
        return
    arquivos, total, ignorados = [], 0, []
    for a in anexos[:10]:
        if total + (a.size or 0) > MAX_ANEXOS_BYTES:
            ignorados.append(a.filename)
            continue
        try:
            arquivos.append(await a.to_file())
            total += a.size or 0
        except Exception:
            ignorados.append(a.filename)
    try:
        if arquivos:
            await canal.send("📎 **Anexos enviados no formulário:**", files=arquivos)
        if ignorados:
            await canal.send("⚠️ Não consegui copiar (grande demais ou indisponível): " + ", ".join(ignorados[:10]))
    except Exception:
        traceback.print_exc()


async def _open_ticket(interaction: discord.Interaction, motivo: str = "Sem motivo", categoria_override: str | None = None,
                       respostas: list | None = None):
    # Defer IMEDIATAMENTE: criar categoria/canal + gravar no banco pode passar
    # dos 3 segundos que o Discord dá pra responder uma interação, o que fazia
    # aparecer "não respondeu a tempo" pro usuário. Com o defer, o Discord já
    # considera a interação respondida e esperamos o followup com calma.
    if not interaction.response.is_done():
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
    respostas = respostas or []
    if respostas:
        ticket_doc["respostas"] = [{k: v for k, v in r.items() if k != "_anexos"} for r in respostas]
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
    _embed_respostas = _embed_das_respostas(respostas)
    _txt, _am = await _conteudo_boas_vindas(guild, author)
    await canal.send(content=_txt, embeds=[embed] + ([_embed_respostas] if _embed_respostas else []),
                     view=CloseTicketView(), allowed_mentions=_am)
    await _reenviar_anexos(canal, respostas)
    await interaction.followup.send(f"✅ Ticket criado: {canal.mention}", ephemeral=True)
    # Crystal Codes: evento `ticket_aberto` (depois da mensagem de boas-vindas,
    # pra mensagem do script cair depois dela no canal do ticket)
    _avisar_crystal_codes(interaction.client, "ticket_aberto", guild, ticket_doc, author)


# ══════════════════════════════════════════════════════════════════
# PANEL BUILDER VIEW
# ══════════════════════════════════════════════════════════════════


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
        if not await _eh_staff_ticket(interaction.user):
            return await interaction.response.send_message("❌ Apenas a equipe (cargos staff do ticket) pode fechar.", ephemeral=True)
        await interaction.response.send_message("⚠️ Tem certeza que deseja fechar este ticket?", view=ConfirmCloseView(), ephemeral=True)

    @discord.ui.button(label="👤 Claim", style=discord.ButtonStyle.blurple, custom_id="crystal_ticket_claim", row=0)
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = await tickets_db.find_one({"channel_id": interaction.channel_id})
        if not ticket:
            return await interaction.response.send_message("❌ Ticket não encontrado.", ephemeral=True)
        if not await _eh_staff_ticket(interaction.user):
            return await interaction.response.send_message("❌ Apenas a equipe (cargos staff do ticket) pode dar claim.", ephemeral=True)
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
        if not await _eh_staff_ticket(interaction.user):
            return await interaction.response.send_message("❌ Apenas a equipe pode fechar.", ephemeral=True)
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
                "removido do banco. Nesse caso é preciso mandar um painel novo mesmo (pela dashboard: crystalbot.xyz/dashboard).",
                ephemeral=True,
            )

        if (panel or {}).get("modo") == "container":
            return await interaction.followup.send(
                "ℹ️ Esse painel usa **container (Components V2)** e já está com os botões/menu corretos. "
                "Para alterá-lo, edite pela dashboard.", ephemeral=True)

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

    async def recarregar_paineis(self, guild_id: int) -> str:
        """Registra de novo as views dos painéis de UM servidor (painel criado/editado pela dashboard
        ou pelo Agente Admin depois que o bot já ligou — sem isso, o botão responde 'interação expirou')."""
        cfg = await ticket_config.find_one({"guild_id": guild_id}) or {}
        n = 0
        for entrada in cfg.get("paineis", []):
            panel = entrada.get("panel")
            if panel:
                self.bot.add_view(_build_panel_view(panel, guild_id, entrada.get("id", "legacy"), entrada.get("idv", 1)))
                n += 1
        return f"{n} painel(éis) de ticket reconectado(s)."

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
                "\n⚙️ Painéis, staff, logs e categoria: configure em **crystalbot.xyz/dashboard**\n"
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
        _txt, _am = await _conteudo_boas_vindas(guild, author)
        await canal.send(content=_txt, embed=embed, view=CloseTicketView(), allowed_mentions=_am)
        await ctx.reply(f"✅ Ticket criado: {canal.mention}", ephemeral=True)
        _avisar_crystal_codes(self.bot, "ticket_aberto", guild, ticket_doc, author)

    @ticket.command(name="fechar", description="「 Ticket 」Fecha o ticket atual", aliases=["close", "finalizar"])
    @not_banned()
    async def ticket_fechar(self, ctx: commands.Context):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        if not await _eh_staff_ticket(ctx.author):
            return await ctx.reply("❌ Apenas a equipe (cargos staff do ticket) pode fechar.", ephemeral=True)
        await ctx.reply("⚠️ Tem certeza que deseja fechar este ticket?", view=ConfirmCloseView(), ephemeral=True)

    @ticket.command(name="claim", description="「 Ticket 」Assume a responsabilidade pelo ticket atual", aliases=["assumir"])
    @not_banned()
    async def ticket_claim(self, ctx: commands.Context):
        ticket = await tickets_db.find_one({"channel_id": ctx.channel.id, "status": "aberto"})
        if not ticket:
            return await ctx.reply("❌ Este canal não é um ticket aberto.", ephemeral=True)
        if not await _eh_staff_ticket(ctx.author):
            return await ctx.reply("❌ Apenas a equipe (cargos staff do ticket) pode dar claim.", ephemeral=True)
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


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
