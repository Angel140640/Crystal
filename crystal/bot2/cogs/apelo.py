"""
Cog: Apelo ⚖️

`/crystal apelo` — pedido de revisão de uma punição, tudo em Components V2:

  1. O usuário vê um painel com o MOTIVO da punição, a DATA e a duração.
  2. Clica em "✍️ Escrever apelo" → modal (Components V2) com a explicação de por que foi
     injusta + seletor de arquivos para as PROVAS.
  3. O pedido cai no canal da equipe com botões Aceitar / Negar.
  4. O usuário recebe a resposta por DM. Aceitar remove a punição.

Tipos de punição que podem ser apeladas:
  • usuario      → ban do usuário no bot (coleção banned_users)
  • servidor_bot → ban do servidor atual no bot (banned_servers) — só dono/admin do servidor
  • discord      → ban no servidor da Crystal no Discord (precisa de APELO_GUILD_ID)

Variáveis de ambiente (.env do bot):
  APELO_CANAL_ID  = id do canal da equipe que recebe os apelos (sem ele, vai por DM para o dono)
  APELO_GUILD_ID  = id do servidor da Crystal (opcional; habilita apelo do ban do servidor)
  APELO_COOLDOWN_DIAS = dias de espera após um apelo negado (padrão 7)

Este comando NÃO usa @not_banned: quem está banido precisa conseguir apelar.
"""
import asyncio
import os
import secrets
import time
import traceback

import discord
from discord.ext import commands

from utils.db import db, devs
from utils.ban_decorator import get_user_ban, get_server_ban

apelos = db["apelos"]
OWNER_ID = 1415163300546875492
MIN_TEXTO = 20
MAX_TEXTO = 1500
MAX_ARQUIVOS = 5
MAX_BYTES_ARQUIVO = 8 * 1024 * 1024
MAX_BYTES_TOTAL = 20 * 1024 * 1024

TIPOS = {
    "usuario": "Banimento de usuário na Crystal",
    "servidor_bot": "Banimento do seu servidor na Crystal",
    "discord": "Banimento do servidor da Crystal",
}


def _int_env(nome: str):
    try:
        return int(os.getenv(nome, "").strip())
    except ValueError:
        return None


def _cooldown_s() -> int:
    try:
        return max(0, int(os.getenv("APELO_COOLDOWN_DIAS", "7"))) * 86400
    except ValueError:
        return 7 * 86400


def _corta(txt, n: int) -> str:
    txt = str(txt or "").strip()
    return txt if len(txt) <= n else txt[: n - 1] + "…"


async def _eh_staff(user_id: int) -> bool:
    if user_id == OWNER_ID:
        return True
    try:
        return await devs.find_one({"user_id": user_id}) is not None
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════
# Levantamento das punições do usuário
# ══════════════════════════════════════════════════════════════════
async def levantar_punicoes(bot: commands.Bot, user, guild, membro_admin: bool) -> list[dict]:
    out: list[dict] = []
    ban = await get_user_ban(user.id)
    if ban:
        out.append({"tipo": "usuario", "ref_id": user.id, "motivo": ban.get("motivo"), "data": ban.get("banido_em"),
                    "por": ban.get("banido_por"), "expira_em": ban.get("expira_em")})
    if guild is not None and membro_admin:
        sb = await get_server_ban(guild.id)
        if sb:
            out.append({"tipo": "servidor_bot", "ref_id": guild.id, "motivo": sb.get("motivo"), "data": sb.get("banido_em"),
                        "por": sb.get("banido_por"), "expira_em": sb.get("expira_em"),
                        "nome_ref": guild.name})
    gid = _int_env("APELO_GUILD_ID")
    if gid:
        g = bot.get_guild(gid)
        if g is not None:
            try:
                entrada = await g.fetch_ban(discord.Object(id=user.id))
                data = por = None
                try:
                    async for e in g.audit_logs(limit=100, action=discord.AuditLogAction.ban):
                        if getattr(e.target, "id", None) == user.id:
                            data, por = e.created_at.timestamp(), getattr(e.user, "id", None)
                            break
                except Exception:
                    pass
                out.append({"tipo": "discord", "ref_id": gid, "motivo": getattr(entrada, "reason", None), "data": data,
                            "por": por, "expira_em": None, "nome_ref": g.name})
            except discord.NotFound:
                pass
            except Exception:
                traceback.print_exc()
    return out


async def _estado_apelo(user_id: int, p: dict) -> tuple[str, dict | None]:
    """('livre'|'pendente'|'cooldown', doc)."""
    base = {"user_id": user_id, "tipo": p["tipo"], "ref_id": p["ref_id"]}
    pend = await apelos.find_one({**base, "status": "pendente"})
    if pend:
        return "pendente", pend
    neg = await apelos.find_one({**base, "pode_apelar_em": {"$gt": time.time()}})
    if neg:
        return "cooldown", neg
    return "livre", None


# ══════════════════════════════════════════════════════════════════
# Painel do usuário (LayoutView)
# ══════════════════════════════════════════════════════════════════
async def montar_painel(cog: "Apelo", user, punicoes: list[dict], idx: int = 0) -> discord.ui.LayoutView:
    p = punicoes[idx]
    estado, doc = await _estado_apelo(user.id, p)
    view = discord.ui.LayoutView(timeout=600)
    c = discord.ui.Container(accent_color=discord.Color.orange())
    c.add_item(discord.ui.TextDisplay("# ⚖️ Pedido de apelo"))
    titulo = TIPOS[p["tipo"]] + (f" — **{_corta(p.get('nome_ref'), 60)}**" if p.get("nome_ref") else "")
    c.add_item(discord.ui.TextDisplay(f"**Punição:** {titulo}"))
    c.add_item(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
    c.add_item(discord.ui.TextDisplay(f"### 📌 Motivo da punição\n{_corta(p.get('motivo'), 600) or '*Não informado.*'}"))
    if p.get("data"):
        data_txt = f"<t:{int(p['data'])}:F> (<t:{int(p['data'])}:R>)"
    else:
        data_txt = "*Data não registrada.*"
    dur = f"expira <t:{int(p['expira_em'])}:R>" if p.get("expira_em") else "permanente"
    c.add_item(discord.ui.TextDisplay(f"### 📅 Data\n{data_txt}\n**Duração:** {dur}"))
    c.add_item(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
    if estado == "pendente":
        c.add_item(discord.ui.TextDisplay(f"⏳ Você já tem um apelo **pendente** (`#{doc['apelo_id']}`). Aguarde a resposta da equipe — ela chega por DM."))
    elif estado == "cooldown":
        c.add_item(discord.ui.TextDisplay(f"🕒 Seu último apelo (`#{doc['apelo_id']}`) foi negado. Você poderá apelar de novo <t:{int(doc['pode_apelar_em'])}:R>."))
    else:
        c.add_item(discord.ui.TextDisplay(
            "### 🧾 Como funciona\nClique em **Escrever apelo**, explique por que a punição foi **injusta** e anexe as "
            "**provas** (prints, vídeos, links). A equipe analisa e você recebe a resposta por DM.\n"
            "-# Informações falsas ou provas adulteradas resultam em negação."))
    view.add_item(c)

    linha = discord.ui.ActionRow()
    if len(punicoes) > 1:
        sel = discord.ui.Select(placeholder="Escolha a punição", options=[
            discord.SelectOption(label=TIPOS[q["tipo"]][:100], value=str(i), default=(i == idx)) for i, q in enumerate(punicoes)])

        async def _troca(interaction: discord.Interaction):
            if interaction.user.id != user.id:
                return await interaction.response.send_message("Esse painel não é seu.", ephemeral=True)
            novo = await montar_painel(cog, user, punicoes, int(sel.values[0]))
            await interaction.response.edit_message(view=novo)
        sel.callback = _troca
        view.add_item(discord.ui.ActionRow(sel))
    btn = discord.ui.Button(label="Escrever apelo", emoji="✍️", style=discord.ButtonStyle.primary, disabled=(estado != "livre"))

    async def _abrir(interaction: discord.Interaction):
        if interaction.user.id != user.id:
            return await interaction.response.send_message("Esse painel não é seu.", ephemeral=True)
        st, _ = await _estado_apelo(user.id, p)
        if st != "livre":
            return await interaction.response.send_message("Você não pode enviar um apelo agora para essa punição.", ephemeral=True)
        await interaction.response.send_modal(ApeloModal(cog, user, p))
    btn.callback = _abrir
    linha.add_item(btn)
    view.add_item(linha)
    return view


class ApeloModal(discord.ui.Modal):
    def __init__(self, cog: "Apelo", user, punicao: dict):
        super().__init__(title="Pedido de apelo", timeout=1200)
        self.cog, self.user, self.p = cog, user, punicao
        self.add_item(discord.ui.TextDisplay("Seja claro e honesto. Anexe prints/vídeos que mostrem que a punição foi injusta."))
        self.texto = discord.ui.TextInput(style=discord.TextStyle.paragraph, required=True, min_length=MIN_TEXTO,
                                          max_length=MAX_TEXTO, placeholder="Explique o que aconteceu e por que a punição foi injusta...")
        self.provas = discord.ui.FileUpload(required=False, min_values=0, max_values=MAX_ARQUIVOS)
        self.links = discord.ui.TextInput(style=discord.TextStyle.paragraph, required=False, max_length=400,
                                          placeholder="Links de vídeos/mensagens (opcional)")
        self.add_item(discord.ui.Label(text="Por que a punição foi injusta?", component=self.texto))
        self.add_item(discord.ui.Label(text="Provas (arquivos)", description=f"Até {MAX_ARQUIVOS} arquivos", component=self.provas))
        self.add_item(discord.ui.Label(text="Links de provas", component=self.links))

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        texto = (self.texto.value or "").strip()
        if len(texto) < MIN_TEXTO:
            return await interaction.followup.send(f"❌ Explique melhor (mínimo {MIN_TEXTO} caracteres).", ephemeral=True)
        st, doc = await _estado_apelo(self.user.id, self.p)
        if st != "livre":
            return await interaction.followup.send("❌ Você não pode enviar outro apelo para essa punição agora.", ephemeral=True)
        res = await self.cog.registrar_apelo(interaction.client, self.user, self.p, texto,
                                             (self.links.value or "").strip(), list(self.provas.values or []))
        await interaction.followup.send(res, ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            if interaction.response.is_done():
                await interaction.followup.send("❌ Não consegui enviar o apelo agora. Tente de novo.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Não consegui enviar o apelo agora. Tente de novo.", ephemeral=True)
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════
# Mensagem da equipe (LayoutView persistente)
# ══════════════════════════════════════════════════════════════════
def _cor_status(status: str):
    return {"pendente": discord.Color.orange(), "aceito": discord.Color.green(), "negado": discord.Color.red()}.get(status, discord.Color.blurple())


def montar_staff(doc: dict | None, com_botoes: bool = True) -> discord.ui.LayoutView:
    """doc=None → só os botões (para registrar a view persistente na inicialização)."""
    view = discord.ui.LayoutView(timeout=None)
    if doc is not None:
        status = doc.get("status", "pendente")
        c = discord.ui.Container(accent_color=_cor_status(status))
        c.add_item(discord.ui.TextDisplay(f"# ⚖️ Apelo `#{doc['apelo_id']}`"))
        c.add_item(discord.ui.TextDisplay(
            f"**Usuário:** <@{doc['user_id']}> (`{doc['user_id']}`)\n**Tipo:** {TIPOS.get(doc['tipo'], doc['tipo'])}"
            + (f" — `{doc['ref_id']}`" if doc["tipo"] != "usuario" else "")))
        c.add_item(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        pun = doc.get("punicao", {})
        data = f"<t:{int(pun['data'])}:F>" if pun.get("data") else "não registrada"
        por = f"<@{pun['por']}>" if pun.get("por") else "—"
        c.add_item(discord.ui.TextDisplay(
            f"### 📌 Punição\n**Motivo:** {_corta(pun.get('motivo'), 400) or '*não informado*'}\n**Data:** {data} · **Aplicada por:** {por}"))
        c.add_item(discord.ui.TextDisplay(f"### 🗣️ Argumento do usuário\n{_corta(doc.get('texto'), MAX_TEXTO)}"))
        extra = []
        if doc.get("links"):
            extra.append(f"**Links:** {_corta(doc['links'], 400)}")
        n = len(doc.get("provas", []))
        extra.append(f"**Provas:** {n} arquivo(s) anexado(s) na resposta abaixo ⬇️" if n else "**Provas:** nenhum arquivo")
        c.add_item(discord.ui.TextDisplay("\n".join(extra)))
        if status != "pendente":
            quem = f"<@{doc.get('decidido_por')}>"
            rot = "✅ Aceito" if status == "aceito" else "❌ Negado"
            linha = f"### {rot} por {quem}"
            if doc.get("resposta"):
                linha += f"\n**Resposta:** {_corta(doc['resposta'], 500)}"
            c.add_item(discord.ui.TextDisplay(linha))
        view.add_item(c)
    if com_botoes and (doc is None or doc.get("status") == "pendente"):
        ac = discord.ui.Button(label="Aceitar", emoji="✅", style=discord.ButtonStyle.success, custom_id="apelo_aceitar")
        ng = discord.ui.Button(label="Negar", emoji="❌", style=discord.ButtonStyle.danger, custom_id="apelo_negar")
        ac.callback = _cb_aceitar
        ng.callback = _cb_negar
        view.add_item(discord.ui.ActionRow(ac, ng))
    return view


async def _doc_da_mensagem(interaction: discord.Interaction):
    if not await _eh_staff(interaction.user.id):
        await interaction.response.send_message("🚫 Só a equipe pode decidir apelos.", ephemeral=True)
        return None
    doc = await apelos.find_one({"message_id": interaction.message.id})
    if not doc:
        await interaction.response.send_message("❌ Não encontrei esse apelo no banco.", ephemeral=True)
        return None
    if doc.get("status") != "pendente":
        await interaction.response.send_message("Esse apelo já foi decidido.", ephemeral=True)
        return None
    return doc


async def _cb_aceitar(interaction: discord.Interaction):
    doc = await _doc_da_mensagem(interaction)
    if doc is None:
        return
    await interaction.response.defer()
    erro = await _remover_punicao(interaction.client, doc)
    if erro:
        return await interaction.followup.send(f"⚠️ Não consegui remover a punição: {erro}", ephemeral=True)
    await _finalizar(interaction, doc, "aceito", None)


async def _cb_negar(interaction: discord.Interaction):
    doc = await _doc_da_mensagem(interaction)
    if doc is None:
        return
    await interaction.response.send_modal(NegarModal(doc["apelo_id"], interaction.message))


class NegarModal(discord.ui.Modal):
    def __init__(self, apelo_id: str, mensagem):
        super().__init__(title="Negar apelo", timeout=600)
        self.apelo_id, self.mensagem = apelo_id, mensagem
        self.motivo = discord.ui.TextInput(style=discord.TextStyle.paragraph, required=False, max_length=500,
                                           placeholder="Motivo da negação (o usuário vai ler)")
        self.add_item(discord.ui.Label(text="Motivo da negação", component=self.motivo))

    async def on_submit(self, interaction: discord.Interaction):
        doc = await apelos.find_one({"apelo_id": self.apelo_id})
        if not doc or doc.get("status") != "pendente":
            return await interaction.response.send_message("Esse apelo já foi decidido.", ephemeral=True)
        await interaction.response.defer()
        await _finalizar(interaction, doc, "negado", (self.motivo.value or "").strip() or None, mensagem=self.mensagem)


async def _remover_punicao(bot, doc: dict) -> str | None:
    from utils.db import banned_users, banned_servers
    try:
        if doc["tipo"] == "usuario":
            await banned_users.delete_one({"user_id": doc["user_id"]})
        elif doc["tipo"] == "servidor_bot":
            await banned_servers.delete_one({"server_id": doc["ref_id"]})
        elif doc["tipo"] == "discord":
            g = bot.get_guild(doc["ref_id"])
            if g is None:
                return "servidor da Crystal não encontrado"
            await g.unban(discord.Object(id=doc["user_id"]), reason=f"Apelo #{doc['apelo_id']} aceito")
    except discord.NotFound:
        pass                                    # já tinha sido desbanido
    except Exception as e:                      # noqa: BLE001
        traceback.print_exc()
        return str(e)[:150]
    return None


async def _finalizar(interaction: discord.Interaction, doc: dict, status: str, resposta: str | None, mensagem=None):
    agora = time.time()
    upd = {"status": status, "decidido_por": interaction.user.id, "decidido_em": agora, "resposta": resposta}
    if status == "negado":
        upd["pode_apelar_em"] = agora + _cooldown_s()
    await apelos.update_one({"apelo_id": doc["apelo_id"]}, {"$set": upd})
    doc = {**doc, **upd}
    msg = mensagem or interaction.message
    try:
        await msg.edit(view=montar_staff(doc))
    except Exception:
        traceback.print_exc()
    # DM ao usuário
    try:
        user = interaction.client.get_user(doc["user_id"]) or await interaction.client.fetch_user(doc["user_id"])
        if status == "aceito":
            txt = f"✅ Seu apelo `#{doc['apelo_id']}` foi **aceito**! A punição ({TIPOS.get(doc['tipo'])}) foi removida."
        else:
            dias = max(1, int(_cooldown_s() // 86400))
            txt = (f"❌ Seu apelo `#{doc['apelo_id']}` foi **negado**."
                   + (f"\n**Resposta da equipe:** {resposta}" if resposta else "")
                   + f"\nVocê poderá apelar de novo em {dias} dia(s).")
        await user.send(txt)
    except Exception:
        pass                                    # DMs fechadas


# ══════════════════════════════════════════════════════════════════
# Cog
# ══════════════════════════════════════════════════════════════════
class Apelo(commands.Cog, name="Apelo"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._registrada = False

    async def cog_load(self):
        # view persistente: os botões das mensagens antigas da equipe continuam funcionando após reiniciar
        try:
            self.bot.add_view(montar_staff(None))
            self._registrada = True
        except Exception:
            traceback.print_exc()

    async def iniciar(self, ctx: commands.Context):
        ix = ctx.interaction
        if ix is None:
            return await ctx.reply("⚖️ Use o comando de barra **/crystal apelo** (ele abre um formulário).", mention_author=False)
        await ix.response.defer(ephemeral=True)
        user = ix.user
        membro_admin = bool(ix.guild and isinstance(user, discord.Member)
                            and (user.guild_permissions.administrator or ix.guild.owner_id == user.id))
        punicoes = await levantar_punicoes(self.bot, user, ix.guild, membro_admin)
        if not punicoes:
            return await ix.followup.send(
                "✅ Não encontrei nenhuma punição ativa em seu nome que possa ser apelada.\n"
                "-# Banimento de servidor na Crystal: rode o comando num servidor onde você é admin/dono.", ephemeral=True)
        await ix.followup.send(view=await montar_painel(self, user, punicoes), ephemeral=True)

    async def registrar_apelo(self, bot, user, punicao: dict, texto: str, links: str, anexos: list) -> str:
        # 1) copia as provas agora (links de modal expiram)
        arquivos, meta, total, ignorados = [], [], 0, []
        for a in anexos[:MAX_ARQUIVOS]:
            if (a.size or 0) > MAX_BYTES_ARQUIVO or total + (a.size or 0) > MAX_BYTES_TOTAL:
                ignorados.append(a.filename)
                continue
            try:
                arquivos.append(await a.to_file())
                total += a.size or 0
                meta.append({"nome": a.filename, "tamanho": a.size})
            except Exception:
                ignorados.append(a.filename)
        apelo_id = secrets.token_hex(3).upper()
        while await apelos.find_one({"apelo_id": apelo_id}):
            apelo_id = secrets.token_hex(3).upper()
        doc = {
            "apelo_id": apelo_id, "user_id": user.id, "tipo": punicao["tipo"], "ref_id": punicao["ref_id"],
            "punicao": {k: punicao.get(k) for k in ("motivo", "data", "por", "expira_em")},
            "texto": texto[:MAX_TEXTO], "links": links[:400], "provas": meta,
            "status": "pendente", "criado_em": time.time(), "message_id": None, "canal_id": None,
        }
        # 2) destino: canal da equipe (ou DM do dono)
        destino = None
        cid = _int_env("APELO_CANAL_ID")
        if cid:
            destino = bot.get_channel(cid)
            if destino is None:
                try:
                    destino = await bot.fetch_channel(cid)
                except Exception:
                    destino = None
        if destino is None:
            try:
                destino = await (bot.get_user(OWNER_ID) or await bot.fetch_user(OWNER_ID)).create_dm()
            except Exception:
                destino = None
        if destino is None:
            return "❌ Os apelos estão indisponíveis no momento (a equipe ainda não configurou o canal). Tente mais tarde."
        try:
            msg = await destino.send(view=montar_staff(doc), allowed_mentions=discord.AllowedMentions.none())
            if arquivos:
                await destino.send(f"📎 Provas do apelo `#{apelo_id}`:", files=arquivos, reference=msg,
                                   allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            traceback.print_exc()
            return "❌ Não consegui entregar seu apelo à equipe agora. Tente de novo em alguns minutos."
        doc["message_id"], doc["canal_id"] = msg.id, getattr(destino, "id", None)
        await apelos.insert_one(doc)
        aviso = f"\n⚠️ Não anexei: {', '.join(ignorados)} (grande demais ou indisponível)." if ignorados else ""
        return f"✅ Apelo `#{apelo_id}` enviado! A equipe vai analisar e você receberá a resposta por DM (deixe suas DMs abertas).{aviso}"


async def setup(bot: commands.Bot):
    await bot.add_cog(Apelo(bot))
