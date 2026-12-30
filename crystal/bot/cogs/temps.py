"""
temps.py - Cargos temporários + Salas privadas + Calls temporárias (TempVoice)  (MongoDB)

Requer: discord.py >= 2.3, motor  |  Intent "members" ligada (Server Members Intent)
Permissões do bot: Gerenciar Cargos, Gerenciar Canais, Ver Canais, Enviar Mensagens, Conectar
Carregar: await bot.load_extension("cogs.temps")

Collections usadas (utils/db.py):
  temp_roles    cargos temporários ativos
  salas         uma sala privada por documento
  salas_config  config por servidor (_id = guild_id, ativo = bool)
  tempvoice_config  config do TempVoice (_id = guild_id: ativo, trigger_id, nome, limite)
  tempvoice         uma call temporária por documento (channel_id, owner_id, allowed[], blocked[])
Intents: voice_states (já vem no Intents.default()).
"""
import re
import time
from datetime import datetime, timezone
from typing import Optional, Union

import discord
from discord import app_commands
from discord.ext import commands, tasks
from pymongo.errors import DuplicateKeyError
from utils.ban_decorator import not_banned

COR = discord.Color(0xE11D2E)


# ─────────────────────────── acesso ao MongoDB ───────────────────────────

def get_col(nome: str):
    """Pega a collection em utils/db.py.
    Aceita tanto `nome = db["nome"]` declarado lá quanto um objeto database (db / database / get_db())."""
    import utils.db as m

    col = getattr(m, nome, None)
    if col is not None and hasattr(col, "find_one"):
        return col
    for attr in ("db", "database", "mongo_db", "DB"):
        obj = getattr(m, attr, None)
        if obj is None:
            continue
        if hasattr(obj, "get_collection"):
            return obj[nome]
        col = getattr(obj, nome, None)
        if col is not None and hasattr(col, "find_one"):
            return col
    for fn in ("get_db", "get_database"):
        f = getattr(m, fn, None)
        if callable(f):
            d = f()
            if hasattr(d, "get_collection"):
                return d[nome]
    raise RuntimeError(f"utils/db.py: não achei a collection '{nome}' nem um objeto database (db).")


# ─────────────────────────── parser de tempo ───────────────────────────

UNIDADES: dict = {}


def _reg(valor, *nomes):
    for n in nomes:
        UNIDADES[n] = valor


_reg(1, "s", "seg", "segs", "segundo", "segundos", "sec", "secs", "second", "seconds")
_reg(60, "m", "min", "mins", "minuto", "minutos", "minute", "minutes")
_reg(3600, "h", "hr", "hrs", "hora", "horas", "hour", "hours")
_reg(86400, "d", "dia", "dias", "day", "days")
_reg(604800, "w", "sem", "semana", "semanas", "week", "weeks")
_reg(2592000, "mes", "mês", "meses", "mo", "month", "months")  # 30 dias
_reg(31536000, "a", "ano", "anos", "y", "yr", "year", "years")  # 365 dias

_PARTE = r"(\d+(?:[.,]\d+)?)\s*([^\W\d_]+)"
TEMPO_MIN = 10
TEMPO_MAX = 5 * 31536000


def parse_duration(texto: str) -> Optional[int]:
    """'30m', '2h', '1d12h', '1 hora e 30 minutos', '1.5h', '1:30:00', '90' (=90 min)."""
    s = texto.lower().strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d+):(\d{1,2})(?::(\d{1,2}))?", s)
    if m:
        a, b, c = m.groups()
        return int(a) * 60 + int(b) if c is None else int(a) * 3600 + int(b) * 60 + int(c)
    if re.fullmatch(r"\d+", s):
        return int(s) * 60
    s = re.sub(r"\b(e|and)\b|[,+]", " ", s)
    partes = re.findall(_PARTE, s)
    resto = re.sub(_PARTE, "", s).strip()
    if not partes or resto:
        return None
    total = 0.0
    for n, u in partes:
        if u not in UNIDADES:
            return None
        total += float(n.replace(",", ".")) * UNIDADES[u]
    return int(total)


def fmt_duracao(seg: int) -> str:
    partes = []
    for nome, v in (("d", 86400), ("h", 3600), ("min", 60), ("s", 1)):
        q, seg = divmod(seg, v)
        if q:
            partes.append(f"{q}{nome}")
    return " ".join(partes) or "0s"


# ─────────────────────────── helpers de sala ───────────────────────────

PERM_MEMBRO = dict(
    view_channel=True, send_messages=True, read_message_history=True, connect=True,
    speak=True, attach_files=True, embed_links=True, add_reactions=True,
    use_voice_activation=True, stream=True, use_application_commands=True,
)
PERM_STAFF = {**PERM_MEMBRO, "manage_messages": True, "mute_members": True, "move_members": True}


def slug_canal(nome: str) -> str:
    s = re.sub(r"[^\w\- ]", "", nome.lower()).strip()
    s = re.sub(r"[\s_]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return (s or "sala")[:100]


def limpar_nome(nome: str) -> str:
    return re.sub(r"\s+", " ", nome).strip()


async def erro(interaction: discord.Interaction, texto: str):
    msg = f"❌ {texto}"
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


def linhas_membros(room: dict) -> list:
    linhas = [f"🛡 <@{u}> — moderador" for u in room["mods"]]
    linhas += [f"<@{u}>" for u in room["members"]]
    linhas += [f"🏷 <@&{r}> — cargo" for r in room["roles"]]
    return linhas


def cabecalho_membros(room: dict) -> str:
    total = len(room["mods"]) + len(room["members"]) + len(room["roles"])
    return f"👑 **Dono:** <@{room['owner_id']}>\n**Total (fora o dono):** {total}"


def embed_moderadores(room: dict) -> discord.Embed:
    linhas = [f"👑 <@{room['owner_id']}> — **Dono**"]
    linhas += [f"🛡 <@{u}>" for u in room["mods"]]
    if not room["mods"]:
        linhas.append("\n_Nenhum moderador adicionado._")
    return discord.Embed(title="🛡 Moderadores da sala", description="\n".join(linhas), color=COR)


def embed_painel(guild: discord.Guild, room: dict) -> discord.Embed:
    cat = guild.get_channel(room["category_id"])
    txt = guild.get_channel(room["text_id"])
    voz = guild.get_channel(room["voice_id"])
    e = discord.Embed(title="⚙️ Configurações da sala", color=COR)
    e.add_field(name="Categoria", value=cat.name if cat else "—", inline=False)
    e.add_field(name="Canal de texto", value=txt.mention if txt else "—")
    e.add_field(name="Call", value=voz.mention if voz else "—")
    e.add_field(name="Dono", value=f"<@{room['owner_id']}>")
    e.add_field(name="Moderadores", value=str(len(room["mods"])))
    e.add_field(name="Membros", value=str(len(room["members"]) + len(room["roles"])))
    return e


# ─────────────────────────── views ───────────────────────────

class Paginador(discord.ui.View):
    def __init__(self, autor_id, titulo, linhas, cabecalho="", vazio="_Ninguém por aqui._", por_pagina=10):
        super().__init__(timeout=180)
        self.autor_id = autor_id
        self.titulo = titulo
        self.linhas = linhas
        self.cabecalho = cabecalho
        self.vazio = vazio
        self.por_pagina = por_pagina
        self.pagina = 0
        self.total_paginas = max(1, -(-len(linhas) // por_pagina))
        if self.total_paginas == 1:
            self.clear_items()
        else:
            self._atualizar()

    def _atualizar(self):
        self.anterior.disabled = self.pagina == 0
        self.proximo.disabled = self.pagina >= self.total_paginas - 1

    def embed(self) -> discord.Embed:
        ini = self.pagina * self.por_pagina
        trecho = self.linhas[ini:ini + self.por_pagina]
        corpo = "\n".join(trecho) if trecho else self.vazio
        desc = (self.cabecalho + "\n\n" if self.cabecalho else "") + corpo
        e = discord.Embed(title=self.titulo, description=desc, color=COR)
        if self.total_paginas > 1:
            e.set_footer(text=f"Página {self.pagina + 1}/{self.total_paginas}")
        return e

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Esses botões não são seus.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def anterior(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.pagina = max(0, self.pagina - 1)
        self._atualizar()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def proximo(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.pagina = min(self.total_paginas - 1, self.pagina + 1)
        self._atualizar()
        await interaction.response.edit_message(embed=self.embed(), view=self)


async def enviar_paginado(interaction: discord.Interaction, view: Paginador, ephemeral: bool):
    kwargs = {"embed": view.embed(), "ephemeral": ephemeral}
    if view.total_paginas > 1:
        kwargs["view"] = view
    await interaction.response.send_message(**kwargs)


class Confirmar(discord.ui.View):
    def __init__(self, autor_id: int):
        super().__init__(timeout=60)
        self.autor_id = autor_id
        self.resultado = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Esse botão não é seu.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Excluir", style=discord.ButtonStyle.danger)
    async def sim(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.resultado = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def nao(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        self.stop()


class EditarNomes(discord.ui.Modal):
    def __init__(self, room: dict, guild: discord.Guild):
        super().__init__(title="Editar nomes da sala")
        self.room = room
        self.guild = guild
        cat = guild.get_channel(room["category_id"])
        txt = guild.get_channel(room["text_id"])
        voz = guild.get_channel(room["voice_id"])
        self.in_cat = discord.ui.TextInput(label="Nome da categoria", default=cat.name if cat else "", max_length=100)
        self.in_txt = discord.ui.TextInput(label="Nome do canal de texto", default=txt.name if txt else "", max_length=100)
        self.in_voz = discord.ui.TextInput(label="Nome da call", default=voz.name if voz else "", max_length=100)
        for i in (self.in_cat, self.in_txt, self.in_voz):
            self.add_item(i)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        alvos = [
            (self.guild.get_channel(self.room["category_id"]), limpar_nome(self.in_cat.value)),
            (self.guild.get_channel(self.room["text_id"]), slug_canal(self.in_txt.value)),
            (self.guild.get_channel(self.room["voice_id"]), limpar_nome(self.in_voz.value)),
        ]
        falhas = []
        for canal, novo in alvos:
            if canal is None or not novo or canal.name == novo:
                continue
            try:
                await canal.edit(name=novo, reason=f"Sala configurada por {interaction.user}")
            except discord.HTTPException as e:
                falhas.append(f"{canal.name}: {e.text or e}")
        await interaction.edit_original_response(embed=embed_painel(self.guild, self.room))
        if falhas:
            await interaction.followup.send(
                "⚠️ Alguns nomes não puderam ser alterados (o Discord limita renomeações a 2 a cada 10 min por canal):\n"
                + "\n".join(f"• {f}" for f in falhas), ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await erro(interaction, "Não consegui salvar os nomes.")


class PainelSala(discord.ui.View):
    def __init__(self, cog: "Temps", room: dict):
        super().__init__(timeout=300)
        self.cog = cog
        self.room = room

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # relê a sala do banco a cada clique, assim o painel nunca mostra lista velha
        atual = await self.cog.col_salas.find_one({"_id": self.room["_id"]})
        if atual is None:
            await interaction.response.send_message("❌ Essa sala não existe mais.", ephemeral=True)
            return False
        self.room = atual
        if self.cog._nivel(atual, interaction.user) < 2:
            await interaction.response.send_message("❌ Apenas o dono e os moderadores da sala.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Editar nomes", emoji="✏️", style=discord.ButtonStyle.primary)
    async def editar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EditarNomes(self.room, interaction.guild))

    @discord.ui.button(label="Membros", emoji="👥", style=discord.ButtonStyle.secondary)
    async def membros(self, interaction: discord.Interaction, button: discord.ui.Button):
        v = Paginador(interaction.user.id, "👥 Membros da sala", linhas_membros(self.room),
                      cabecalho=cabecalho_membros(self.room), vazio="_Nenhum membro além do dono._")
        await enviar_paginado(interaction, v, ephemeral=True)

    @discord.ui.button(label="Moderadores", emoji="🛡", style=discord.ButtonStyle.secondary)
    async def moderadores(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(embed=embed_moderadores(self.room), ephemeral=True)


# ─────────────────────────── tempvoice (calls temporárias) ───────────────────────────

TV_NOME_PADRAO = "Call de {user}"
TV_LIMITE_PADRAO = 1
TV_OWNER = dict(view_channel=True, connect=True, speak=True, stream=True, use_voice_activation=True)
TV_ALLOW = dict(view_channel=True, connect=True, speak=True)
TV_IDADE_MIN = 45  # segundos antes de a limpeza apagar uma call vazia recém-criada


def nome_da_call(template: Optional[str], user: discord.abc.User) -> str:
    quem = limpar_nome(user.display_name)
    nome = re.sub(r"\{user\}", lambda _m: quem, template or TV_NOME_PADRAO, flags=re.I)
    return limpar_nome(nome)[:100] or "Call"


def txt_limite(n) -> str:
    return "Sem limite" if not n else f"{n} pessoa" + ("" if n == 1 else "s")


def embed_tv_config(guild: discord.Guild, cfg: Optional[dict]) -> discord.Embed:
    cfg = cfg or {}
    gatilho = guild.get_channel(cfg.get("trigger_id") or 0)
    e = discord.Embed(title="⚙️ TempVoice", color=COR)
    e.add_field(name="Status", value="🟢 Ativado" if cfg.get("ativo") else "🔴 Desativado")
    e.add_field(name="Canal gatilho", value=gatilho.mention if gatilho else "_não definido_")
    e.add_field(name="Nome da call", value=f"`{cfg.get('nome') or TV_NOME_PADRAO}`", inline=False)
    e.add_field(name="Limite padrão", value=txt_limite(cfg.get("limite", TV_LIMITE_PADRAO)))
    e.set_footer(text="Use {user} no nome para o username de quem criou a call")
    return e


def embed_call(doc: dict, canal: Optional[discord.VoiceChannel]) -> discord.Embed:
    e = discord.Embed(title="🎙 Opções da call", color=COR)
    e.add_field(name="Call", value=canal.mention if canal else "—")
    e.add_field(name="Dono", value=f"<@{doc['owner_id']}>")
    e.add_field(name="Limite", value=txt_limite(canal.user_limit if canal else 0))
    if doc.get("status"):
        e.add_field(name="Status", value=doc["status"], inline=False)
    e.add_field(name="Permitidos", value=str(len(doc.get("allowed", []))))
    e.add_field(name="Bloqueados", value=str(len(doc.get("blocked", []))))
    return e


class PainelTempVoice(discord.ui.View):
    """Painel do /tempvoice configurar."""

    def __init__(self, cog: "Temps", autor_id: int, guild: discord.Guild):
        super().__init__(timeout=300)
        self.cog = cog
        self.autor_id = autor_id
        self.guild = guild
        self.cfg: dict = {}

    async def carregar(self):
        self.cfg = await self.cog.col_tv_cfg.find_one({"_id": self.guild.id}) or {}
        ativo = bool(self.cfg.get("ativo"))
        self.alternar.label = "Desativar" if ativo else "Ativar"
        self.alternar.style = discord.ButtonStyle.danger if ativo else discord.ButtonStyle.success

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id or not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("❌ Esse painel não é seu.", ephemeral=True)
            return False
        return True

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.voice],
                       placeholder="Canal que cria a call quando alguém entra", row=0)
    async def escolher(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        escolhido = select.values[0]
        await self.cog.col_tv_cfg.update_one(
            {"_id": self.guild.id}, {"$set": {"trigger_id": escolhido.id}}, upsert=True)
        await self.carregar()
        await interaction.response.edit_message(embed=embed_tv_config(self.guild, self.cfg), view=self)
        real = self.guild.get_channel(escolhido.id)
        if real is not None:
            p = (real.category or real).permissions_for(self.guild.me)
            falta = [n for n, ok in (("Gerenciar Canais", p.manage_channels), ("Mover Membros", p.move_members),
                                     ("Gerenciar Cargos", p.manage_roles)) if not ok]
            if falta:
                await interaction.followup.send(
                    f"⚠️ Eu preciso de **{', '.join(falta)}** nessa categoria para criar as calls.", ephemeral=True)

    @discord.ui.button(label="Nome da call", emoji="✏️", style=discord.ButtonStyle.primary, row=1)
    async def nome(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalConfigTV(self, "nome"))

    @discord.ui.button(label="Limite padrão", emoji="👥", style=discord.ButtonStyle.primary, row=1)
    async def limite(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalConfigTV(self, "limite"))

    @discord.ui.button(label="Ativar", style=discord.ButtonStyle.success, row=1)
    async def alternar(self, interaction: discord.Interaction, button: discord.ui.Button):
        novo = not self.cfg.get("ativo")
        await self.cog.col_tv_cfg.update_one({"_id": self.guild.id}, {"$set": {"ativo": novo}}, upsert=True)
        await self.carregar()
        await interaction.response.edit_message(embed=embed_tv_config(self.guild, self.cfg), view=self)


class ModalConfigTV(discord.ui.Modal):
    def __init__(self, painel: PainelTempVoice, campo: str):
        super().__init__(title="Nome da call" if campo == "nome" else "Limite padrão")
        self.painel = painel
        self.campo = campo
        if campo == "nome":
            self.inp = discord.ui.TextInput(label="Nome ({user} = username)", max_length=100,
                                            default=painel.cfg.get("nome") or TV_NOME_PADRAO)
        else:
            self.inp = discord.ui.TextInput(label="Limite (0 = sem limite, máx. 99)", max_length=2,
                                            default=str(painel.cfg.get("limite", TV_LIMITE_PADRAO)))
        self.add_item(self.inp)

    async def on_submit(self, interaction: discord.Interaction):
        p = self.painel
        if self.campo == "nome":
            valor = limpar_nome(self.inp.value)
            if not valor:
                return await erro(interaction, "O nome não pode ficar vazio.")
        else:
            try:
                valor = int(self.inp.value.strip())
            except ValueError:
                valor = -1
            if not 0 <= valor <= 99:
                return await erro(interaction, "O limite precisa ser um número de 0 a 99.")
        await interaction.response.defer()
        await p.cog.col_tv_cfg.update_one({"_id": p.guild.id}, {"$set": {self.campo: valor}}, upsert=True)
        await p.carregar()
        await interaction.edit_original_response(embed=embed_tv_config(p.guild, p.cfg), view=p)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await erro(interaction, "Não consegui salvar.")


class EscolherUsuarios(discord.ui.View):
    """Seletor de usuários usado pelas opções adicionar/remover/transferir."""

    def __init__(self, autor_id: int, acao, placeholder: str, maximo: int = 1):
        super().__init__(timeout=120)
        self.autor_id = autor_id
        self.acao = acao
        self.sel = discord.ui.UserSelect(placeholder=placeholder, min_values=1, max_values=maximo)
        self.sel.callback = self._cb
        self.add_item(self.sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("Esse seletor não é seu.", ephemeral=True)
            return False
        return True

    async def _cb(self, interaction: discord.Interaction):
        await self.acao(interaction, list(self.sel.values))


async def definir_status_call(bot: commands.Bot, canal: discord.VoiceChannel, status: Optional[str], motivo: str):
    """Status da call (o texto que aparece embaixo do nome). O discord.py não expõe isso no canal,
    então chamamos o endpoint direto; funciona em versões novas e antigas."""
    http = bot.http
    if hasattr(http, "edit_voice_channel_status"):
        await http.edit_voice_channel_status(status, channel_id=canal.id, reason=motivo)
    else:
        rota = discord.http.Route("PUT", "/channels/{channel_id}/voice-status", channel_id=canal.id)
        await http.request(rota, json={"status": status}, reason=motivo)


class ModalEditarCall(discord.ui.Modal):
    def __init__(self, cog: "Temps", canal: discord.VoiceChannel, doc: dict):
        super().__init__(title="Editar call")
        self.cog = cog
        self.canal_id = canal.id
        self.status_atual = doc.get("status") or ""
        self.nome = discord.ui.TextInput(label="Nome da call", default=canal.name, max_length=100)
        self.status = discord.ui.TextInput(label="Status da call (deixe vazio para limpar)", required=False,
                                           max_length=500, style=discord.TextStyle.paragraph,
                                           default=self.status_atual)
        self.add_item(self.nome)
        self.add_item(self.status)

    async def on_submit(self, interaction: discord.Interaction):
        doc, canal = await self.cog._tv_contexto(interaction, self.canal_id)
        if doc is None:
            return
        await interaction.response.defer(ephemeral=True)
        falhas = []
        nome = limpar_nome(self.nome.value)[:100]
        if nome and nome != canal.name:
            try:
                await canal.edit(name=nome, reason=f"Call editada por {interaction.user}")
            except discord.HTTPException as e:
                falhas.append(f"Nome: {e.text or e} (o Discord limita a 2 renomeações a cada 10 min)")
        novo_status = self.status.value.strip()
        if novo_status != (doc.get("status") or ""):
            try:
                await definir_status_call(self.cog.bot, canal, novo_status or None,
                                          f"Status editado por {interaction.user}")
                await self.cog.col_tv.update_one({"channel_id": self.canal_id},
                                                 {"$set": {"status": novo_status or None}})
            except discord.HTTPException as e:
                falhas.append(f"Status: {e.text or e} (o bot precisa da permissão **Definir Status do Canal de Voz**)")
        if falhas:
            await interaction.followup.send("⚠️ " + "\n".join(falhas), ephemeral=True)
        else:
            await interaction.followup.send("✅ Call atualizada.", ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await erro(interaction, "Não consegui editar a call.")


class ModalLimiteCall(discord.ui.Modal):
    def __init__(self, cog: "Temps", canal: discord.VoiceChannel):
        super().__init__(title="Limite de pessoas")
        self.cog = cog
        self.canal_id = canal.id
        self.inp = discord.ui.TextInput(label="Limite (0 = sem limite, máx. 99)", max_length=2,
                                        default=str(canal.user_limit))
        self.add_item(self.inp)

    async def on_submit(self, interaction: discord.Interaction):
        doc, canal = await self.cog._tv_contexto(interaction, self.canal_id)
        if doc is None:
            return
        try:
            n = int(self.inp.value.strip())
        except ValueError:
            n = -1
        if not 0 <= n <= 99:
            return await erro(interaction, "O limite precisa ser um número de 0 a 99.")
        await interaction.response.defer(ephemeral=True)
        try:
            await canal.edit(user_limit=n, reason=f"Limite definido por {interaction.user}")
        except discord.HTTPException as e:
            return await interaction.followup.send(f"❌ Não consegui mudar o limite: {e.text or e}", ephemeral=True)
        await interaction.followup.send(f"✅ Limite da call: **{txt_limite(n)}**.", ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        await erro(interaction, "Não consegui definir o limite.")


class PainelCall(discord.ui.View):
    """Painel do /tempvoice opções (as permissões são checadas a cada clique)."""

    def __init__(self, cog: "Temps", channel_id: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.channel_id = channel_id

    def _seletor(self, interaction, acao, placeholder, maximo):
        return EscolherUsuarios(interaction.user.id, acao, placeholder, maximo)

    @discord.ui.button(label="Adicionar membro", emoji="➕", style=discord.ButtonStyle.success, row=0)
    async def adicionar(self, interaction: discord.Interaction, button: discord.ui.Button):
        doc, _ = await self.cog._tv_contexto(interaction, self.channel_id)
        if doc is None:
            return
        v = self._seletor(interaction, lambda i, u: self.cog.tv_adicionar(i, self.channel_id, u),
                          "Quem pode entrar na call?", 10)
        await interaction.response.send_message("Escolha quem vai poder entrar:", view=v, ephemeral=True)

    @discord.ui.button(label="Remover membro", emoji="➖", style=discord.ButtonStyle.danger, row=0)
    async def remover(self, interaction: discord.Interaction, button: discord.ui.Button):
        doc, _ = await self.cog._tv_contexto(interaction, self.channel_id)
        if doc is None:
            return
        v = self._seletor(interaction, lambda i, u: self.cog.tv_remover(i, self.channel_id, u),
                          "Quem não pode mais entrar?", 10)
        await interaction.response.send_message("Escolha quem será barrado:", view=v, ephemeral=True)

    @discord.ui.button(label="Transferir", emoji="🔁", style=discord.ButtonStyle.primary, row=0)
    async def transferir(self, interaction: discord.Interaction, button: discord.ui.Button):
        doc, _ = await self.cog._tv_contexto(interaction, self.channel_id)
        if doc is None:
            return
        v = self._seletor(interaction, lambda i, u: self.cog.tv_transferir(i, self.channel_id, u),
                          "Novo dono da call", 1)
        await interaction.response.send_message("Escolha o novo dono:", view=v, ephemeral=True)

    @discord.ui.button(label="Reivindicar posse", emoji="👑", style=discord.ButtonStyle.secondary, row=1)
    async def reivindicar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.tv_reivindicar(interaction, self.channel_id)

    @discord.ui.button(label="Editar call", emoji="✏️", style=discord.ButtonStyle.secondary, row=1)
    async def editar(self, interaction: discord.Interaction, button: discord.ui.Button):
        doc, canal = await self.cog._tv_contexto(interaction, self.channel_id)
        if doc is None:
            return
        await interaction.response.send_modal(ModalEditarCall(self.cog, canal, doc))

    @discord.ui.button(label="Definir limite", emoji="👥", style=discord.ButtonStyle.secondary, row=1)
    async def limite(self, interaction: discord.Interaction, button: discord.ui.Button):
        doc, canal = await self.cog._tv_contexto(interaction, self.channel_id)
        if doc is None:
            return
        await interaction.response.send_modal(ModalLimiteCall(self.cog, canal))


# ─────────────────────────── cog ───────────────────────────

class Temps(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.col_roles = get_col("temp_roles")
        self.col_salas = get_col("salas")
        self.col_cfg = get_col("salas_config")
        self.col_tv_cfg = get_col("tempvoice_config")
        self.col_tv = get_col("tempvoice")

    async def cog_load(self):
        try:
            await self.col_tv.create_index("channel_id", unique=True)
            await self.col_tv.create_index([("guild_id", 1), ("owner_id", 1)], unique=True)
        except Exception as e:
            print(f"[temps] não consegui criar os índices do tempvoice: {e!r}")
        self.limpar_calls.start()
        try:
            await self.col_roles.create_index([("guild_id", 1), ("user_id", 1), ("role_id", 1)], unique=True)
            await self.col_roles.create_index("expires_at")
            await self.col_salas.create_index([("guild_id", 1), ("owner_id", 1)], unique=True)
            await self.col_salas.create_index("category_id")
            await self.col_salas.create_index("text_id")
            await self.col_salas.create_index("voice_id")
        except Exception as e:
            print(f"[temps] não consegui criar os índices: {e!r}")
        self.expirar.start()

    async def cog_unload(self):
        self.expirar.cancel()
        self.limpar_calls.cancel()

    # ───────────── cargos temporários ─────────────

    temprole = app_commands.Group(
        name="temprole", description="Cargos temporários", guild_only=True,
        default_permissions=discord.Permissions(manage_roles=True),
    )

    async def _finalizar_item(self, item: dict, motivo: str) -> bool:
        """Tira o cargo e apaga o registro. Retorna True se o registro foi encerrado."""
        guild = self.bot.get_guild(item["guild_id"])
        if guild is None:
            return False  # servidor de outro cluster: não é com a gente
        role = guild.get_role(item["role_id"])
        if role is not None:
            member = guild.get_member(item["user_id"])
            if member is None:
                try:
                    member = await guild.fetch_member(item["user_id"])
                except discord.NotFound:
                    member = None
            if member is not None and role in member.roles:
                try:
                    await member.remove_roles(role, reason=motivo)
                except discord.Forbidden:
                    print(f"[temps] sem permissão para remover {role} de {member}")
                except discord.HTTPException:
                    return False  # tenta de novo no próximo ciclo
        await self.col_roles.delete_one({"_id": item["_id"]})
        return True

    @tasks.loop(seconds=5)
    async def expirar(self):
        # só pega servidores deste processo (crystal e arcane dividem o mesmo banco)
        gids = [g.id for g in self.bot.guilds]
        if not gids:
            return
        try:
            itens = await self.col_roles.find(
                {"guild_id": {"$in": gids}, "expires_at": {"$lte": time.time()}}
            ).to_list(200)
        except Exception as e:
            print(f"[temps] erro ao consultar cargos expirados: {e!r}")
            return
        for item in itens:
            try:
                await self._finalizar_item(item, "Cargo temporário expirou")
            except Exception as e:  # nunca deixa o loop morrer
                print(f"[temps] erro ao expirar cargo: {e!r}")

    @expirar.before_loop
    async def _antes_expirar(self):
        await self.bot.wait_until_ready()

    @temprole.command(name="dar", description="Dá um cargo temporário a um usuário")
    @app_commands.describe(usuario="Quem vai receber o cargo", cargo="Cargo a ser dado",
                           tempo="Ex: 30m, 2h, 1d12h, 1 hora e 30 minutos, 1:30:00")
    @app_commands.rename(usuario="usuário")
    @not_banned()
    async def temprole_dar(self, interaction: discord.Interaction, usuario: discord.Member,
                           cargo: discord.Role, tempo: str):
        guild = interaction.guild
        if not interaction.user.guild_permissions.manage_roles:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Cargos**.")
        segundos = parse_duration(tempo)
        if segundos is None:
            return await erro(interaction, "Tempo inválido. Exemplos: `30m`, `2h`, `1d12h`, `1 hora e 30 minutos`, `1:30:00`.")
        if segundos < TEMPO_MIN:
            return await erro(interaction, f"O tempo mínimo é {TEMPO_MIN}s.")
        if segundos > TEMPO_MAX:
            return await erro(interaction, "O tempo máximo é 5 anos.")
        if cargo.is_default() or cargo.managed:
            return await erro(interaction, "Esse cargo não pode ser atribuído manualmente.")
        if cargo >= guild.me.top_role:
            return await erro(interaction, "Esse cargo está acima (ou igual) ao meu maior cargo.")
        if interaction.user.id != guild.owner_id and cargo >= interaction.user.top_role:
            return await erro(interaction, "Você não pode dar um cargo acima (ou igual) ao seu maior cargo.")

        filtro = {"guild_id": guild.id, "user_id": usuario.id, "role_id": cargo.id}
        existente = await self.col_roles.find_one(filtro)
        if cargo in usuario.roles and not existente:
            return await erro(interaction, f"{usuario.mention} já tem esse cargo de forma permanente.")

        await interaction.response.defer()
        try:
            if cargo not in usuario.roles:
                await usuario.add_roles(cargo, reason=f"Cargo temporário por {interaction.user} ({fmt_duracao(segundos)})")
        except discord.HTTPException as e:
            return await erro(interaction, f"Não consegui dar o cargo: {e.text or e}")

        expira = time.time() + segundos
        await self.col_roles.update_one(filtro, {"$set": {"expires_at": expira}}, upsert=True)

        dt = datetime.fromtimestamp(expira, tz=timezone.utc)
        e = discord.Embed(
            title="⏳ Cargo temporário",
            description=(f"{usuario.mention} recebeu {cargo.mention} por **{fmt_duracao(segundos)}**.\n"
                         f"Expira {discord.utils.format_dt(dt, 'R')} ({discord.utils.format_dt(dt, 'f')})"),
            color=COR,
        )
        await interaction.followup.send(embed=e)

    @temprole.command(name="remover", description="Remove os cargos temporários de um usuário antes do tempo")
    @app_commands.describe(usuario="Usuário que perde o(s) cargo(s) temporário(s)")
    @app_commands.rename(usuario="usuário")
    @not_banned()
    async def temprole_remover(self, interaction: discord.Interaction, usuario: discord.Member):
        if not interaction.user.guild_permissions.manage_roles:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Cargos**.")
        itens = await self.col_roles.find(
            {"guild_id": interaction.guild_id, "user_id": usuario.id}).to_list(500)
        if not itens:
            return await erro(interaction, f"{usuario.mention} não tem nenhum cargo temporário.")
        await interaction.response.defer()
        removidos = []
        for item in itens:
            if await self._finalizar_item(item, f"Removido antes do tempo por {interaction.user}"):
                removidos.append(f"<@&{item['role_id']}>")
        e = discord.Embed(
            title="🗑 Cargo temporário removido",
            description=f"{usuario.mention} perdeu: {', '.join(removidos) or '—'}",
            color=COR,
        )
        await interaction.followup.send(embed=e)

    # ───────────── salas ─────────────

    sala = app_commands.Group(name="sala", description="Salas privadas personalizadas", guild_only=True)
    membro = app_commands.Group(name="membro", description="Gerencia os membros da sala", parent=sala)
    moderador = app_commands.Group(name="moderador", description="Gerencia os moderadores da sala", parent=sala)

    async def _ativo(self, gid: int) -> bool:
        doc = await self.col_cfg.find_one({"_id": gid})
        return bool(doc and doc.get("ativo"))

    async def _sala_do_dono(self, gid: int, uid: int):
        return await self.col_salas.find_one({"guild_id": gid, "owner_id": uid})

    async def _sala_do_canal(self, canal):
        if canal is None:
            return None
        ids = [canal.id]
        for extra in (getattr(canal, "parent_id", None), getattr(canal, "category_id", None)):
            if extra:
                ids.append(extra)
        return await self.col_salas.find_one({"$or": [
            {"category_id": {"$in": ids}}, {"text_id": {"$in": ids}}, {"voice_id": {"$in": ids}},
        ]})

    def _nivel(self, room: dict, user: discord.Member) -> int:
        """3 = dono, 2 = moderador, 1 = membro, 0 = nenhum."""
        if user.id == room["owner_id"]:
            return 3
        if user.id in room["mods"]:
            return 2
        if user.id in room["members"] or any(r.id in room["roles"] for r in getattr(user, "roles", [])):
            return 1
        return 0

    async def _resolver(self, interaction: discord.Interaction, minimo: int, admin_ok: bool = False):
        """Acha a sala em que o comando vale. Retorna (room, mensagem_de_erro)."""
        user = interaction.user
        cands = []
        da_sala = await self._sala_do_canal(interaction.channel)
        if da_sala:
            cands.append(da_sala)
        propria = await self._sala_do_dono(interaction.guild_id, user.id)
        if propria and not (da_sala and propria["_id"] == da_sala["_id"]):
            cands.append(propria)
        if not cands:
            return None, "Você não tem uma sala. Crie uma com `/sala criar`."
        for r in cands:
            if self._nivel(r, user) >= minimo:
                return r, None
        if admin_ok and da_sala and user.guild_permissions.manage_guild:
            return da_sala, None
        if minimo >= 3:
            return None, "Apenas o **dono** da sala pode fazer isso."
        if minimo == 2:
            return None, "Apenas o **dono** e os **moderadores** da sala podem fazer isso."
        return None, "Você não faz parte dessa sala."

    def _canais(self, guild, room):
        ids = (room["category_id"], room["text_id"], room["voice_id"])
        return [c for c in (guild.get_channel(i) for i in ids) if c]

    async def _definir_perm(self, guild, room, alvo, perms: Optional[dict], motivo: str) -> Optional[str]:
        ow = discord.PermissionOverwrite(**perms) if perms else None
        try:
            for c in self._canais(guild, room):
                await c.set_permissions(alvo, overwrite=ow, reason=motivo)
        except discord.Forbidden:
            return "Não tenho permissão para alterar as permissões da sala."
        except discord.HTTPException as e:
            return f"Falha ao alterar permissões: {e.text or e}"
        return None

    async def _apagar_sala(self, guild: discord.Guild, room: dict, motivo: str):
        # apaga do banco primeiro: os eventos de canal excluído que virão depois não acham mais a sala
        await self.col_salas.delete_one({"_id": room["_id"]})
        for cid in (room["voice_id"], room["text_id"], room["category_id"]):
            c = guild.get_channel(cid)
            if c:
                try:
                    await c.delete(reason=motivo)
                except discord.HTTPException:
                    pass

    # ----- ativar / desativar -----

    @sala.command(name="ativar", description="Ativa as salas privadas neste servidor")
    @not_banned()
    async def sala_ativar(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Servidor**.")
        await self.col_cfg.update_one({"_id": interaction.guild_id}, {"$set": {"ativo": True}}, upsert=True)
        await interaction.response.send_message("✅ Salas **ativadas**. Os membros já podem usar `/sala criar`.")

    @sala.command(name="desativar", description="Desativa as salas privadas neste servidor")
    @not_banned()
    async def sala_desativar(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Servidor**.")
        await self.col_cfg.update_one({"_id": interaction.guild_id}, {"$set": {"ativo": False}}, upsert=True)
        await interaction.response.send_message(
            "🔒 Salas **desativadas**. Ninguém consegue criar novas; as salas existentes continuam funcionando.")

    # ----- criar / excluir / configurar -----

    @sala.command(name="criar", description="Cria sua sala privada personalizada")
    @not_banned()
    async def sala_criar(self, interaction: discord.Interaction):
        guild = interaction.guild
        user = interaction.user
        if not await self._ativo(guild.id):
            return await erro(interaction, "As salas estão desativadas neste servidor. Um admin pode ativar com `/sala ativar`.")
        existente = await self._sala_do_dono(guild.id, user.id)
        if existente:
            ch = guild.get_channel(existente["text_id"])
            return await erro(interaction, f"Você já tem uma sala{': ' + ch.mention if ch else ''}.")

        await interaction.response.defer(ephemeral=True)
        nome = limpar_nome(user.display_name)
        ow = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False, connect=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, connect=True,
                                                  manage_channels=True, manage_roles=True, manage_messages=True),
            user: discord.PermissionOverwrite(**PERM_STAFF),
        }
        criados = []
        motivo = f"Sala de {user}"

        async def desfazer():
            for c in reversed(criados):
                try:
                    await c.delete()
                except discord.HTTPException:
                    pass

        try:
            cat = await guild.create_category(f"🛋 Sala de {nome}"[:100], overwrites=ow, reason=motivo)
            criados.append(cat)
            txt = await guild.create_text_channel(slug_canal(f"Sala de {nome}"), category=cat, overwrites=ow, reason=motivo)
            criados.append(txt)
            voz = await guild.create_voice_channel(f"Sala de {nome}"[:100], category=cat, overwrites=ow, reason=motivo)
            criados.append(voz)
        except discord.HTTPException as e:
            await desfazer()
            msg = "Não tenho permissão de **Gerenciar Canais/Cargos**." if isinstance(e, discord.Forbidden) \
                else f"Falha ao criar a sala: {e.text or e}"
            return await interaction.followup.send(f"❌ {msg}", ephemeral=True)

        try:
            await self.col_salas.insert_one({
                "guild_id": guild.id, "owner_id": user.id,
                "category_id": cat.id, "text_id": txt.id, "voice_id": voz.id,
                "mods": [], "members": [], "roles": [],
            })
        except DuplicateKeyError:  # clicou duas vezes ao mesmo tempo
            await desfazer()
            return await interaction.followup.send("❌ Você já tem uma sala.", ephemeral=True)
        except Exception as e:
            await desfazer()
            print(f"[temps] erro ao salvar sala: {e!r}")
            return await interaction.followup.send("❌ Não consegui salvar a sala no banco. Tente de novo.", ephemeral=True)

        try:
            await txt.send(embed=discord.Embed(
                title=f"🛋 Sala de {nome}",
                description=(f"Bem-vindo, {user.mention}! Essa sala é só sua.\n\n"
                             "• `/sala configurar` — renomear e ver listas\n"
                             "• `/sala membro adicionar` — chamar pessoas ou cargos\n"
                             "• `/sala moderador adicionar` — escolher moderadores"),
                color=COR))
        except discord.HTTPException:
            pass
        await interaction.followup.send(f"✅ Sala criada: {txt.mention} • {voz.mention}", ephemeral=True)

    @sala.command(name="excluir", description="Exclui a sala")
    @not_banned()
    async def sala_excluir(self, interaction: discord.Interaction):
        room, msg = await self._resolver(interaction, 3, admin_ok=True)
        if room is None:
            return await erro(interaction, msg)
        v = Confirmar(interaction.user.id)
        await interaction.response.send_message(
            "⚠️ Tem certeza? A categoria, o canal de texto e a call serão **apagados** e isso não dá para desfazer.",
            view=v, ephemeral=True)
        await v.wait()
        if not v.resultado:
            return await interaction.edit_original_response(content="Cancelado.", view=None)
        await interaction.edit_original_response(content="🗑 Excluindo a sala...", view=None)
        await self._apagar_sala(interaction.guild, room, f"Sala excluída por {interaction.user}")

    @sala.command(name="configurar", description="Abre o painel de configuração da sala")
    @not_banned()
    async def sala_configurar(self, interaction: discord.Interaction):
        room, msg = await self._resolver(interaction, 2)
        if room is None:
            return await erro(interaction, msg)
        await interaction.response.send_message(
            embed=embed_painel(interaction.guild, room), view=PainelSala(self, room), ephemeral=True)

    # ----- membros -----

    @membro.command(name="adicionar", description="Adiciona um membro ou cargo à sala")
    @app_commands.describe(alvo="@membro ou @cargo")
    @not_banned()
    async def membro_adicionar(self, interaction: discord.Interaction, alvo: Union[discord.Member, discord.Role]):
        room, msg = await self._resolver(interaction, 2)
        if room is None:
            return await erro(interaction, msg)
        guild = interaction.guild
        eh_cargo = isinstance(alvo, discord.Role)
        if eh_cargo:
            if alvo.is_default():
                return await erro(interaction, "Não dá para adicionar @everyone.")
            if alvo.id in room["roles"]:
                return await erro(interaction, f"{alvo.mention} já está na sala.")
        else:
            if alvo.id == room["owner_id"]:
                return await erro(interaction, "Essa pessoa já é a dona da sala.")
            if alvo.id in room["mods"] or alvo.id in room["members"]:
                return await erro(interaction, f"{alvo.mention} já está na sala.")
        await interaction.response.defer()
        err = await self._definir_perm(guild, room, alvo, PERM_MEMBRO, f"Adicionado por {interaction.user}")
        if err:
            return await erro(interaction, err)
        await self.col_salas.update_one(
            {"_id": room["_id"]}, {"$addToSet": {"roles" if eh_cargo else "members": alvo.id}})
        await interaction.followup.send(f"✅ {alvo.mention} agora tem acesso à sala.")

    @membro.command(name="remover", description="Remove um membro ou cargo da sala")
    @app_commands.describe(alvo="@membro ou @cargo")
    @not_banned()
    async def membro_remover(self, interaction: discord.Interaction, alvo: Union[discord.Member, discord.Role]):
        room, msg = await self._resolver(interaction, 2)
        if room is None:
            return await erro(interaction, msg)
        guild = interaction.guild
        eh_cargo = isinstance(alvo, discord.Role)
        if not eh_cargo:
            if alvo.id == room["owner_id"]:
                return await erro(interaction, "Não dá para remover o dono da sala.")
            if alvo.id in room["mods"]:
                return await erro(interaction, "Essa pessoa é moderadora. O dono precisa usar `/sala moderador remover` antes.")
        campo = "roles" if eh_cargo else "members"
        if alvo.id not in room[campo]:
            return await erro(interaction, f"{alvo.mention} não está na lista de membros da sala.")
        await interaction.response.defer()
        err = await self._definir_perm(guild, room, alvo, None, f"Removido por {interaction.user}")
        if err:
            return await erro(interaction, err)
        await self.col_salas.update_one({"_id": room["_id"]}, {"$pull": {campo: alvo.id}})
        if not eh_cargo and alvo.voice and alvo.voice.channel and alvo.voice.channel.id == room["voice_id"]:
            try:
                await alvo.move_to(None)
            except discord.HTTPException:
                pass
        await interaction.followup.send(f"✅ {alvo.mention} foi removido da sala.")

    @membro.command(name="listar", description="Lista os membros da sala")
    @not_banned()
    async def membro_listar(self, interaction: discord.Interaction):
        room, msg = await self._resolver(interaction, 1)
        if room is None:
            return await erro(interaction, msg)
        v = Paginador(interaction.user.id, "👥 Membros da sala", linhas_membros(room),
                      cabecalho=cabecalho_membros(room), vazio="_Nenhum membro além do dono._")
        await enviar_paginado(interaction, v, ephemeral=False)

    # ----- moderadores -----

    @moderador.command(name="adicionar", description="Adiciona um moderador à sala")
    @app_commands.describe(alvo="@menção do novo moderador")
    @app_commands.rename(alvo="menção")
    @not_banned()
    async def moderador_adicionar(self, interaction: discord.Interaction, alvo: discord.Member):
        room, msg = await self._resolver(interaction, 3)
        if room is None:
            return await erro(interaction, msg)
        if alvo.id == room["owner_id"]:
            return await erro(interaction, "O dono já tem todos os poderes.")
        if alvo.bot:
            return await erro(interaction, "Bots não podem ser moderadores.")
        if alvo.id in room["mods"]:
            return await erro(interaction, f"{alvo.mention} já é moderador.")
        await interaction.response.defer()
        err = await self._definir_perm(interaction.guild, room, alvo, PERM_STAFF, f"Moderador por {interaction.user}")
        if err:
            return await erro(interaction, err)
        await self.col_salas.update_one(
            {"_id": room["_id"]}, {"$addToSet": {"mods": alvo.id}, "$pull": {"members": alvo.id}})
        await interaction.followup.send(f"🛡 {alvo.mention} agora é moderador da sala.")

    @moderador.command(name="remover", description="Remove um moderador da sala")
    @app_commands.describe(alvo="@menção do moderador")
    @app_commands.rename(alvo="menção")
    @not_banned()
    async def moderador_remover(self, interaction: discord.Interaction, alvo: discord.Member):
        room, msg = await self._resolver(interaction, 3)
        if room is None:
            return await erro(interaction, msg)
        if alvo.id not in room["mods"]:
            return await erro(interaction, f"{alvo.mention} não é moderador.")
        await interaction.response.defer()
        err = await self._definir_perm(interaction.guild, room, alvo, PERM_MEMBRO, f"Rebaixado por {interaction.user}")
        if err:
            return await erro(interaction, err)
        await self.col_salas.update_one(
            {"_id": room["_id"]}, {"$pull": {"mods": alvo.id}, "$addToSet": {"members": alvo.id}})
        await interaction.followup.send(
            f"✅ {alvo.mention} não é mais moderador (continua como membro; use `/sala membro remover` para tirar o acesso).")

    @moderador.command(name="lista", description="Lista os moderadores da sala (dono no topo)")
    @not_banned()
    async def moderador_lista(self, interaction: discord.Interaction):
        room, msg = await self._resolver(interaction, 1)
        if room is None:
            return await erro(interaction, msg)
        await interaction.response.send_message(embed=embed_moderadores(room))

    # ----- limpeza automática -----

    # ───────────── tempvoice (calls temporárias) ─────────────

    tempvoice = app_commands.Group(name="tempvoice", description="Calls de voz temporárias", guild_only=True)

    async def _tv_contexto(self, interaction: discord.Interaction, channel_id: int, so_dono: bool = True):
        """Confere se a call ainda existe e (opcional) se quem clicou é o dono."""
        doc = await self.col_tv.find_one({"channel_id": channel_id})
        canal = interaction.guild.get_channel(channel_id) if interaction.guild else None
        if doc is None or canal is None:
            await erro(interaction, "Essa call não existe mais.")
            return None, None
        if so_dono and doc["owner_id"] != interaction.user.id:
            await erro(interaction, "Apenas o **dono** da call pode fazer isso. "
                                    "Se o dono saiu, entre na call e use **Reivindicar posse**.")
            return None, None
        return doc, canal

    async def _call_do_usuario(self, interaction: discord.Interaction):
        voz = getattr(interaction.user, "voice", None)
        if voz and voz.channel:
            doc = await self.col_tv.find_one({"channel_id": voz.channel.id})
            if doc:
                return doc
        return await self.col_tv.find_one({"guild_id": interaction.guild_id, "owner_id": interaction.user.id})

    async def _apagar_call(self, guild: discord.Guild, doc: dict, motivo: str):
        # apaga do banco primeiro: o evento de saída que vem depois não acha mais a call
        await self.col_tv.delete_one({"_id": doc["_id"]})
        canal = guild.get_channel(doc["channel_id"])
        if canal:
            try:
                await canal.delete(reason=motivo)
            except discord.HTTPException:
                pass

    async def _criar_call(self, guild: discord.Guild, membro: discord.Member, cfg: dict):
        """Cria a call do membro. Retorna (canal, ja_existia, mensagem_de_erro)."""
        existente = await self.col_tv.find_one({"guild_id": guild.id, "owner_id": membro.id})
        if existente:
            canal = guild.get_channel(existente["channel_id"])
            if canal:
                return canal, True, None
            await self.col_tv.delete_one({"_id": existente["_id"]})

        gatilho = guild.get_channel(cfg.get("trigger_id") or 0)
        categoria = gatilho.category if gatilho else None
        ow = dict(categoria.overwrites) if categoria else {}  # herda quem pode ver a categoria
        ow[guild.me] = discord.PermissionOverwrite(
            view_channel=True, connect=True, speak=True, manage_channels=True, manage_roles=True, move_members=True)
        ow[membro] = discord.PermissionOverwrite(**TV_OWNER)
        try:
            canal = await guild.create_voice_channel(
                nome_da_call(cfg.get("nome"), membro), category=categoria, overwrites=ow,
                user_limit=cfg.get("limite", TV_LIMITE_PADRAO), reason=f"Call temporária de {membro}")
        except discord.Forbidden:
            return None, False, "Não tenho permissão de **Gerenciar Canais/Cargos** para criar a call."
        except discord.HTTPException as e:
            return None, False, f"Falha ao criar a call: {e.text or e}"
        try:
            await self.col_tv.insert_one({
                "guild_id": guild.id, "channel_id": canal.id, "owner_id": membro.id,
                "allowed": [], "blocked": [], "created_at": time.time(),
            })
        except DuplicateKeyError:  # duas criações ao mesmo tempo
            try:
                await canal.delete()
            except discord.HTTPException:
                pass
            outro = await self.col_tv.find_one({"guild_id": guild.id, "owner_id": membro.id})
            existente_canal = guild.get_channel(outro["channel_id"]) if outro else None
            if existente_canal:
                return existente_canal, True, None
            return None, False, "Não consegui registrar a call. Tente de novo."
        return canal, False, None

    # ----- comandos -----

    @tempvoice.command(name="configurar", description="Abre o painel de configuração do TempVoice")
    @not_banned()
    async def tv_configurar(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Servidor**.")
        view = PainelTempVoice(self, interaction.user.id, interaction.guild)
        await view.carregar()
        await interaction.response.send_message(embed=embed_tv_config(interaction.guild, view.cfg),
                                                view=view, ephemeral=True)

    @tempvoice.command(name="ativar", description="Ativa o TempVoice neste servidor")
    @not_banned()
    async def tv_ativar(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Servidor**.")
        await self.col_tv_cfg.update_one({"_id": interaction.guild_id}, {"$set": {"ativo": True}}, upsert=True)
        cfg = await self.col_tv_cfg.find_one({"_id": interaction.guild_id})
        aviso = "" if cfg.get("trigger_id") else "\n⚠️ Ainda falta escolher o canal gatilho em `/tempvoice configurar`."
        await interaction.response.send_message("✅ TempVoice **ativado**." + aviso)

    @tempvoice.command(name="desativar", description="Desativa o TempVoice neste servidor")
    @not_banned()
    async def tv_desativar(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.manage_guild:
            return await erro(interaction, "Você precisa da permissão **Gerenciar Servidor**.")
        await self.col_tv_cfg.update_one({"_id": interaction.guild_id}, {"$set": {"ativo": False}}, upsert=True)
        await interaction.response.send_message(
            "🔒 TempVoice **desativado**. Ninguém cria novas calls; as que já existem somem quando esvaziarem.")

    @tempvoice.command(name="criar", description="Cria uma call temporária manualmente")
    @not_banned()
    async def tv_criar(self, interaction: discord.Interaction):
        cfg = await self.col_tv_cfg.find_one({"_id": interaction.guild_id}) or {}
        if not cfg.get("ativo"):
            return await erro(interaction, "O TempVoice está desativado neste servidor. Um admin pode ativar com `/tempvoice ativar`.")
        await interaction.response.defer(ephemeral=True)
        canal, existia, err = await self._criar_call(interaction.guild, interaction.user, cfg)
        if err:
            return await interaction.followup.send(f"❌ {err}", ephemeral=True)
        movido = False
        voz = interaction.user.voice
        if voz and voz.channel and voz.channel.id != canal.id:
            try:
                await interaction.user.move_to(canal)
                movido = True
            except discord.HTTPException:
                pass
        if existia:
            msg = f"Você já tem uma call: {canal.mention}"
        else:
            msg = f"✅ Call criada: {canal.mention}"
        if not movido and not (voz and voz.channel and voz.channel.id == canal.id):
            msg += "\nEntre nela em até 45 segundos, senão ela é apagada por estar vazia."
        await interaction.followup.send(msg, ephemeral=True)

    @tempvoice.command(name="excluir", description="Exclui sua call temporária")
    @not_banned()
    async def tv_excluir(self, interaction: discord.Interaction):
        doc = await self._call_do_usuario(interaction)
        if doc is None:
            return await erro(interaction, "Você não está em uma call temporária nem tem uma.")
        if doc["owner_id"] != interaction.user.id:
            return await erro(interaction, "Apenas o **dono** da call pode excluí-la.")
        v = Confirmar(interaction.user.id)
        await interaction.response.send_message(
            "⚠️ Tem certeza? A call será apagada e quem estiver nela será desconectado.", view=v, ephemeral=True)
        await v.wait()
        if not v.resultado:
            return await interaction.edit_original_response(content="Cancelado.", view=None)
        await interaction.edit_original_response(content="🗑 Call excluída.", view=None)
        atual = await self.col_tv.find_one({"_id": doc["_id"]})
        if atual:
            await self._apagar_call(interaction.guild, atual, f"Call excluída por {interaction.user}")

    @tempvoice.command(name="opções", description="Abre o painel de opções da call")
    @not_banned()
    async def tv_opcoes(self, interaction: discord.Interaction):
        doc = await self._call_do_usuario(interaction)
        if doc is None:
            return await erro(interaction, "Você não está em uma call temporária nem tem uma.")
        canal = interaction.guild.get_channel(doc["channel_id"])
        await interaction.response.send_message(
            embed=embed_call(doc, canal), view=PainelCall(self, doc["channel_id"]), ephemeral=True)

    # ----- ações do painel -----

    async def tv_adicionar(self, interaction: discord.Interaction, channel_id: int, usuarios: list):
        doc, canal = await self._tv_contexto(interaction, channel_id)
        if doc is None:
            return
        alvos = [u for u in usuarios if not u.bot and u.id != doc["owner_id"]]
        if not alvos:
            return await erro(interaction, "Escolha alguém que não seja o dono nem um bot.")
        await interaction.response.defer()
        feitos = []
        for m in alvos:
            try:
                await canal.set_permissions(m, overwrite=discord.PermissionOverwrite(**TV_ALLOW),
                                            reason=f"Permitido por {interaction.user}")
                feitos.append(m)
            except discord.HTTPException:
                continue
        if not feitos:
            return await interaction.edit_original_response(
                content="❌ Não consegui alterar as permissões da call.", view=None)
        ids = [m.id for m in feitos]
        await self.col_tv.update_one({"channel_id": channel_id}, {
            "$addToSet": {"allowed": {"$each": ids}}, "$pull": {"blocked": {"$in": ids}}})
        doc = await self.col_tv.find_one({"channel_id": channel_id})
        nota = ""
        precisa = 1 + len(doc["allowed"])
        if canal.user_limit and canal.user_limit < precisa:
            try:
                await canal.edit(user_limit=min(precisa, 99), reason="Ajuste de limite para os membros permitidos")
                nota = f"\nO limite subiu para **{min(precisa, 99)}** para caberem os membros permitidos."
            except discord.HTTPException:
                nota = "\n⚠️ O limite da call está baixo demais e eu não consegui aumentar. Use **Definir limite**."
        await interaction.edit_original_response(
            content=f"✅ {', '.join(m.mention for m in feitos)} agora pode(m) entrar na call.{nota}", view=None)

    async def tv_remover(self, interaction: discord.Interaction, channel_id: int, usuarios: list):
        doc, canal = await self._tv_contexto(interaction, channel_id)
        if doc is None:
            return
        alvos = [u for u in usuarios if not u.bot and u.id != doc["owner_id"]]
        if not alvos:
            return await erro(interaction, "Escolha alguém que não seja o dono nem um bot.")
        await interaction.response.defer()
        feitos = []
        for m in alvos:
            try:
                await canal.set_permissions(m, overwrite=discord.PermissionOverwrite(connect=False),
                                            reason=f"Barrado por {interaction.user}")
                feitos.append(m)
            except discord.HTTPException:
                continue
            membro = interaction.guild.get_member(m.id)
            if membro is not None and membro in canal.members:
                try:
                    await membro.move_to(None, reason=f"Removido da call por {interaction.user}")
                except discord.HTTPException:
                    pass
        if not feitos:
            return await interaction.edit_original_response(
                content="❌ Não consegui alterar as permissões da call.", view=None)
        ids = [m.id for m in feitos]
        await self.col_tv.update_one({"channel_id": channel_id}, {
            "$addToSet": {"blocked": {"$each": ids}}, "$pull": {"allowed": {"$in": ids}}})
        await interaction.edit_original_response(
            content=f"✅ {', '.join(m.mention for m in feitos)} não pode(m) mais entrar na call.", view=None)

    async def _tv_passar_posse(self, guild: discord.Guild, doc: dict, canal, novo: discord.Member) -> Optional[str]:
        """Troca o dono. Retorna uma mensagem de erro, ou None se deu certo."""
        if await self.col_tv.find_one({"guild_id": guild.id, "owner_id": novo.id}):
            return f"{novo.mention} já é dono de outra call."
        antigo_id = doc["owner_id"]
        try:
            await self.col_tv.update_one({"channel_id": canal.id}, {
                "$set": {"owner_id": novo.id}, "$pull": {"allowed": novo.id, "blocked": novo.id}})
        except DuplicateKeyError:
            return f"{novo.mention} já é dono de outra call."
        await self.col_tv.update_one({"channel_id": canal.id}, {"$addToSet": {"allowed": antigo_id}})
        try:
            await canal.set_permissions(novo, overwrite=discord.PermissionOverwrite(**TV_OWNER),
                                        reason="Nova posse da call")
            await canal.set_permissions(discord.Object(id=antigo_id),
                                        overwrite=discord.PermissionOverwrite(**TV_ALLOW),
                                        reason="Antigo dono da call")
        except discord.HTTPException:
            return "A posse mudou, mas não consegui ajustar todas as permissões do canal."
        return None

    async def tv_transferir(self, interaction: discord.Interaction, channel_id: int, usuarios: list):
        doc, canal = await self._tv_contexto(interaction, channel_id)
        if doc is None:
            return
        alvo = usuarios[0]
        if alvo.bot:
            return await erro(interaction, "Bots não podem ser donos de call.")
        if alvo.id == doc["owner_id"]:
            return await erro(interaction, "Essa pessoa já é a dona da call.")
        membro = interaction.guild.get_member(alvo.id)
        if membro is None:
            return await erro(interaction, "Essa pessoa não está no servidor.")
        await interaction.response.defer()
        err = await self._tv_passar_posse(interaction.guild, doc, canal, membro)
        if err and not err.startswith("A posse mudou"):
            return await interaction.edit_original_response(content=f"❌ {err}", view=None)
        await interaction.edit_original_response(
            content=f"👑 {membro.mention} é o novo dono da call." + (f"\n⚠️ {err}" if err else ""), view=None)

    async def tv_reivindicar(self, interaction: discord.Interaction, channel_id: int):
        doc, canal = await self._tv_contexto(interaction, channel_id, so_dono=False)
        if doc is None:
            return
        user = interaction.user
        if doc["owner_id"] == user.id:
            return await erro(interaction, "Você já é o dono dessa call.")
        voz = getattr(user, "voice", None)
        if not (voz and voz.channel and voz.channel.id == channel_id):
            return await erro(interaction, "Você precisa estar dentro da call para reivindicar a posse.")
        if any(m.id == doc["owner_id"] for m in canal.members):
            return await erro(interaction, "O dono ainda está na call. Peça para ele transferir a posse.")
        await interaction.response.defer(ephemeral=True)
        err = await self._tv_passar_posse(interaction.guild, doc, canal, user)
        if err and not err.startswith("A posse mudou"):
            return await interaction.followup.send(f"❌ {err}", ephemeral=True)
        await interaction.followup.send("👑 Agora você é o dono da call." + (f"\n⚠️ {err}" if err else ""),
                                        ephemeral=True)

    # ----- gatilho de voz e limpeza -----

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState):
        if member.bot or before.channel == after.channel:
            return
        try:
            # primeiro a saída (apaga call vazia), depois a entrada (cria a nova)
            if before.channel is not None:
                doc = await self.col_tv.find_one({"channel_id": before.channel.id})
                if doc and not before.channel.members:
                    await self._apagar_call(member.guild, doc, "Call temporária vazia")
            if after.channel is not None:
                cfg = await self.col_tv_cfg.find_one({"_id": member.guild.id})
                if cfg and cfg.get("ativo") and cfg.get("trigger_id") == after.channel.id:
                    canal, _, err = await self._criar_call(member.guild, member, cfg)
                    if err:
                        print(f"[temps] tempvoice: {err}")
                    elif canal is not None:
                        try:
                            await member.move_to(canal, reason="Call temporária")
                        except discord.HTTPException:
                            novo = await self.col_tv.find_one({"channel_id": canal.id})
                            if novo and not canal.members:
                                await self._apagar_call(member.guild, novo, "Dono saiu antes de entrar na call")
        except Exception as e:
            print(f"[temps] erro no tempvoice: {e!r}")

    @tasks.loop(seconds=30)
    async def limpar_calls(self):
        """Apaga calls vazias que escaparam (bot reiniciou, criada por /tempvoice criar e ninguém entrou...)."""
        gids = [g.id for g in self.bot.guilds]
        if not gids:
            return
        try:
            docs = await self.col_tv.find({"guild_id": {"$in": gids}}).to_list(1000)
        except Exception as e:
            print(f"[temps] erro ao consultar calls: {e!r}")
            return
        for doc in docs:
            try:
                guild = self.bot.get_guild(doc["guild_id"])
                canal = guild.get_channel(doc["channel_id"]) if guild else None
                if canal is None:
                    await self.col_tv.delete_one({"_id": doc["_id"]})
                elif not canal.members and time.time() - doc.get("created_at", 0) > TV_IDADE_MIN:
                    await self._apagar_call(guild, doc, "Call temporária vazia")
            except Exception as e:
                print(f"[temps] erro ao limpar call: {e!r}")

    @limpar_calls.before_loop
    async def _antes_limpar_calls(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        try:
            await self.col_tv.delete_one({"channel_id": channel.id})
            await self.col_tv_cfg.update_one(
                {"_id": channel.guild.id, "trigger_id": channel.id}, {"$unset": {"trigger_id": ""}})
        except Exception as e:
            print(f"[temps] erro na limpeza do tempvoice: {e!r}")
        try:
            room = await self.col_salas.find_one({"guild_id": channel.guild.id, "$or": [
                {"category_id": channel.id}, {"text_id": channel.id}, {"voice_id": channel.id}]})
            if room:
                await self._apagar_sala(channel.guild, room, "Um canal da sala foi excluído")
        except Exception as e:
            print(f"[temps] erro na limpeza de sala: {e!r}")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        try:
            room = await self.col_salas.find_one({"guild_id": member.guild.id, "owner_id": member.id})
            if room:
                await self._apagar_sala(member.guild, room, "O dono saiu do servidor")
            else:
                await self.col_salas.update_many(
                    {"guild_id": member.guild.id, "$or": [{"mods": member.id}, {"members": member.id}]},
                    {"$pull": {"mods": member.id, "members": member.id}})
        except Exception as e:
            print(f"[temps] erro ao limpar membro que saiu: {e!r}")

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        try:
            await self.col_salas.update_many(
                {"guild_id": role.guild.id, "roles": role.id}, {"$pull": {"roles": role.id}})
            await self.col_roles.delete_many({"guild_id": role.guild.id, "role_id": role.id})
        except Exception as e:
            print(f"[temps] erro ao limpar cargo apagado: {e!r}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Temps(bot))
