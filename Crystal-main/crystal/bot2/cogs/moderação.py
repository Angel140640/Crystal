"""
Moderação — Crystal

Tudo debaixo de /mod agora (/mod ban, /mod mute, /mod logs ativar, etc).
Motivo é opcional em todo comando que pedia ele antes. Tempo (mute,
slowmode) aceita vários formatos: "10s", "10 segundos", "1m", "1 minuto",
"2 minutos", "1h", "1 hora", "2 horas", "1d", "1 dia", "2 dias" — e até
combinados tipo "1h30m", "1h 30min", "1 semana".

Sistema de logs reformado: cada servidor escolhe INDIVIDUALMENTE quais
tipos de log quer ativos (nada é logado por padrão até o usuário ativar).
"""
import asyncio
import re
import time
from datetime import timedelta

import discord
from discord.ext import commands
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.base_view import CrystalView
from utils.db import mod_config, warns, punicoes_log
from utils.transcript_image import gerar_imagem_mensagens

# ─────────────────────────────────────────────────────────────────────────────
# PARSER DE TEMPO — aceita "1h30m", "2 horas", "1 dia", "10s", "300" (bruto)...
# ─────────────────────────────────────────────────────────────────────────────
_UNIDADES_SEGUNDOS = {
    "s": 1, "seg": 1, "segundo": 1, "segundos": 1,
    "m": 60, "min": 60, "minuto": 60, "minutos": 60,
    "h": 3600, "hora": 3600, "horas": 3600,
    "d": 86400, "dia": 86400, "dias": 86400,
    "w": 604800, "sem": 604800, "semana": 604800, "semanas": 604800,
}
# ordem importa: unidades mais longas primeiro, senão "minutos" nunca bate
# (o regex pararia em "m" antes de chegar no resto da palavra)
_PADRAO_TEMPO = re.compile(
    r"(\d+)\s*(segundos?|seg|semanas?|sem|s|minutos?|min|m|horas?|h|dias?|d|w)(?![a-zA-Z])", re.IGNORECASE
)


def parse_tempo(texto: str) -> int | None:
    """Converte texto tipo '1h30m' / '2 horas' / '10s' / '300' em segundos totais.
    Retorna None se não conseguir entender nada."""
    texto = texto.strip().lower()
    if not texto:
        return None

    encontrados = _PADRAO_TEMPO.findall(texto)
    if encontrados:
        return sum(int(qtd) * _UNIDADES_SEGUNDOS[unidade] for qtd, unidade in encontrados)

    # sem nenhuma unidade escrita — se for só dígitos, assume segundos
    if texto.isdigit():
        return int(texto)

    return None


def formatar_duracao(segundos: int) -> str:
    """Formata segundos de volta pra algo legível tipo '1h 30m'."""
    dias, resto = divmod(segundos, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, segs = divmod(resto, 60)
    partes = []
    if dias: partes.append(f"{dias}d")
    if horas: partes.append(f"{horas}h")
    if minutos: partes.append(f"{minutos}m")
    if segs or not partes: partes.append(f"{segs}s")
    return " ".join(partes)


# ─────────────────────────────────────────────────────────────────────────────
# CATÁLOGO DE LOGS — cada servidor ativa só os que quiser
# ─────────────────────────────────────────────────────────────────────────────
LOG_TIPOS = {
    "moderacao":         {"nome": "🔨 Ações de Moderação", "descricao": "ban, kick, mute, warn, clear, lock..."},
    "mensagem_editada":  {"nome": "📝 Mensagem Editada", "descricao": "quando alguém edita uma mensagem"},
    "mensagem_excluida": {"nome": "🗑️ Mensagem Excluída", "descricao": "quando uma mensagem é apagada"},
    "avatar_alterado":   {"nome": "🖼️ Trocou de Foto de Perfil", "descricao": "avatar global do usuário mudou"},
    "username_alterado": {"nome": "🔤 Trocou de Nome de Usuário", "descricao": "username/nome global do Discord mudou"},
    "nickname_alterado": {"nome": "✏️ Trocou de Apelido no Servidor", "descricao": "apelido local do servidor mudou"},
    "cargo_alterado":    {"nome": "🎭 Cargos Alterados", "descricao": "um cargo foi adicionado ou removido de alguém"},
    "membro_entrou":     {"nome": "📥 Membro Entrou", "descricao": "alguém entrou no servidor"},
    "membro_saiu":       {"nome": "📤 Membro Saiu", "descricao": "alguém saiu do servidor"},
    "canal_criado":      {"nome": "➕ Canal Criado", "descricao": "um canal novo foi criado"},
    "canal_excluido":    {"nome": "➖ Canal Excluído", "descricao": "um canal foi apagado"},
}

_CHOICES_LOG_TIPOS = [
    app_commands.Choice(name=info["nome"], value=chave) for chave, info in LOG_TIPOS.items()
]


class ConfirmView(CrystalView):
    """Confirmação que SÓ quem executou o comando consegue clicar."""

    def __init__(self, autor_id: int):
        super().__init__(timeout=45)
        self.autor_id = autor_id
        self.value = None
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message(
                "❌ Só quem usou o comando pode confirmar ou cancelar.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self):
        if self.value is None and self.message is not None:
            try:
                await self.message.edit(content="⌛ Tempo esgotado — nada foi feito.", view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.green, emoji="✅")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = True
        self.stop()
        await interaction.response.edit_message(content="✅ Confirmado.", view=None)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.red, emoji="❌")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.value = False
        self.stop()
        await interaction.response.edit_message(content="❌ Cancelado.", view=None)


TIPOS_PUNICAO = {
    "ban": ("🔨", "Ban"), "unban": ("🔓", "Unban"), "kick": ("👢", "Kick"),
    "mute": ("🔇", "Mute"), "unmute": ("🔊", "Unmute"),
    "warn": ("⚠️", "Warn"), "unwarn": ("✅", "Unwarn"),
}
_CHOICES_TIPOS_PUNICAO = [
    app_commands.Choice(name=f"{emoji} {nome}", value=chave) for chave, (emoji, nome) in TIPOS_PUNICAO.items()
]


class PunicoesView(CrystalView):
    """Lista paginada do histórico de punições (só quem pediu navega)."""
    POR_PAGINA = 6

    def __init__(self, autor_id: int, alvo: discord.abc.User, registros: list[dict], filtro: str | None):
        super().__init__(timeout=120)
        self.autor_id, self.alvo, self.registros, self.filtro = autor_id, alvo, registros, filtro
        self.pagina = 0
        self.message = None
        self._ajustar()

    @property
    def total_paginas(self) -> int:
        return max(1, -(-len(self.registros) // self.POR_PAGINA))

    def _ajustar(self):
        self.anterior.disabled = self.pagina <= 0
        self.proxima.disabled = self.pagina >= self.total_paginas - 1

    def embed(self) -> discord.Embed:
        titulo = f"📜 Punições de {self.alvo.display_name}"
        if self.filtro:
            titulo += f" — {TIPOS_PUNICAO[self.filtro][1]}"
        e = discord.Embed(title=titulo, color=discord.Color.orange())
        e.set_thumbnail(url=self.alvo.display_avatar.url)
        ini = self.pagina * self.POR_PAGINA
        trecho = self.registros[ini:ini + self.POR_PAGINA]
        if not trecho:
            e.description = "Nenhuma punição encontrada. ✨"
            e.color = discord.Color.green()
        for r in trecho:
            emoji, nome = TIPOS_PUNICAO.get(r["tipo"], ("•", r["tipo"]))
            extra = f" · ⏱️ {formatar_duracao(r['duracao'])}" if r.get("duracao") else ""
            e.add_field(
                name=f"{emoji} {nome} · <t:{r['ts']}:d> <t:{r['ts']}:t>{extra}",
                value=f"**Motivo:** {str(r.get('motivo') or 'Não especificado')[:300]}\n**Moderador:** <@{r['moderador_id']}>",
                inline=False,
            )
        e.set_footer(text=f"Página {self.pagina + 1}/{self.total_paginas} • {len(self.registros)} registro(s)")
        return e

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message("❌ Só quem usou o comando pode navegar.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Anterior", emoji="◀️", style=discord.ButtonStyle.grey)
    async def anterior(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.pagina -= 1
        self._ajustar()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="Próxima", emoji="▶️", style=discord.ButtonStyle.grey)
    async def proxima(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.pagina += 1
        self._ajustar()
        await interaction.response.edit_message(embed=self.embed(), view=self)


class Moderação(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ─────────────────────────────────────────────────────────────────
    # HELPERS DE LOG
    # ─────────────────────────────────────────────────────────────────
    async def _canal_log_ativo(self, guild: discord.Guild, tipo: str):
        """Retorna o canal de log SE esse tipo estiver ativo pro servidor, senão None."""
        data = await mod_config.find_one({"guild_id": guild.id})
        if not data or "log_channel" not in data:
            return None
        if tipo not in data.get("logs_ativos", []):
            return None
        return guild.get_channel(data["log_channel"])

    async def send_log(self, guild: discord.Guild, tipo: str, embed: discord.Embed,
                        imagem: discord.File | None = None):
        """`imagem`, se vier preenchida (gerada com utils.transcript_image), é
        anexada e colocada como imagem do embed — visual de chat do Discord em
        vez de só o campo de texto. Se vier None (renderer indisponível ou
        chat-exporter não instalado), o log segue normal, só com texto."""
        canal = await self._canal_log_ativo(guild, tipo)
        if not canal:
            return
        try:
            if imagem is not None:
                embed.set_image(url=f"attachment://{imagem.filename}")
                await canal.send(embed=embed, file=imagem)
            else:
                await canal.send(embed=embed)
        except discord.HTTPException:
            pass

    # ─────────────────────────────────────────────────────────────────
    # LISTENERS — alimentam os logs "passivos" (não vêm de comando)
    # ─────────────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.author.bot or before.guild is None or before.content == after.content:
            return
        embed = discord.Embed(title="📝 Mensagem Editada", color=discord.Color.blue())
        embed.add_field(name="Autor", value=before.author.mention, inline=True)
        embed.add_field(name="Canal", value=before.channel.mention, inline=True)
        embed.add_field(name="Antes", value=(before.content or "*vazio*")[:1000], inline=False)
        embed.add_field(name="Depois", value=(after.content or "*vazio*")[:1000], inline=False)
        embed.timestamp = discord.utils.utcnow()
        # imagem com o visual da mensagem (versão atual, já editada) — se o
        # chat-exporter/renderizador não estiver disponível, vem None e o log
        # segue só com os campos de texto acima.
        imagem = await gerar_imagem_mensagens(after.channel, [after], before.guild, self.bot)
        await self.send_log(before.guild, "mensagem_editada", embed, imagem=imagem)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        embed = discord.Embed(title="🗑️ Mensagem Excluída", color=discord.Color.dark_red())
        embed.add_field(name="Autor", value=message.author.mention, inline=True)
        embed.add_field(name="Canal", value=message.channel.mention, inline=True)
        embed.add_field(name="Conteúdo", value=(message.content or "*vazio/anexo*")[:1000], inline=False)
        embed.timestamp = discord.utils.utcnow()
        imagem = await gerar_imagem_mensagens(message.channel, [message], message.guild, self.bot)
        await self.send_log(message.guild, "mensagem_excluida", embed, imagem=imagem)

    @commands.Cog.listener()
    async def on_user_update(self, before: discord.User, after: discord.User):
        # on_user_update é GLOBAL (não por servidor) — varre os servidores em comum
        mudou_avatar = before.avatar != after.avatar
        mudou_nome = before.name != after.name or before.global_name != after.global_name
        if not mudou_avatar and not mudou_nome:
            return

        for guild in self.bot.guilds:
            membro = guild.get_member(after.id)
            if membro is None:
                continue

            if mudou_avatar:
                embed = discord.Embed(title="🖼️ Foto de Perfil Alterada", color=discord.Color.purple())
                embed.add_field(name="Usuário", value=after.mention, inline=False)
                if before.avatar:
                    embed.set_thumbnail(url=before.avatar.url)
                if after.avatar:
                    embed.set_image(url=after.avatar.url)
                embed.timestamp = discord.utils.utcnow()
                await self.send_log(guild, "avatar_alterado", embed)

            if mudou_nome:
                embed = discord.Embed(title="🔤 Nome de Usuário Alterado", color=discord.Color.purple())
                embed.add_field(name="Antes", value=str(before), inline=True)
                embed.add_field(name="Depois", value=str(after), inline=True)
                embed.timestamp = discord.utils.utcnow()
                await self.send_log(guild, "username_alterado", embed)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.nick != after.nick:
            embed = discord.Embed(title="✏️ Apelido Alterado", color=discord.Color.teal())
            embed.add_field(name="Usuário", value=after.mention, inline=False)
            embed.add_field(name="Antes", value=before.nick or "*nenhum*", inline=True)
            embed.add_field(name="Depois", value=after.nick or "*nenhum*", inline=True)
            embed.timestamp = discord.utils.utcnow()
            await self.send_log(after.guild, "nickname_alterado", embed)

        if before.roles != after.roles:
            adicionados = [r for r in after.roles if r not in before.roles]
            removidos = [r for r in before.roles if r not in after.roles]
            if adicionados or removidos:
                embed = discord.Embed(title="🎭 Cargos Alterados", color=discord.Color.teal())
                embed.add_field(name="Usuário", value=after.mention, inline=False)
                if adicionados:
                    embed.add_field(name="➕ Adicionados", value=", ".join(r.mention for r in adicionados), inline=False)
                if removidos:
                    embed.add_field(name="➖ Removidos", value=", ".join(r.mention for r in removidos), inline=False)
                embed.timestamp = discord.utils.utcnow()
                await self.send_log(after.guild, "cargo_alterado", embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        embed = discord.Embed(title="📥 Membro Entrou", color=discord.Color.green())
        embed.add_field(name="Usuário", value=f"{member.mention} (`{member.id}`)", inline=False)
        embed.add_field(name="Conta criada em", value=discord.utils.format_dt(member.created_at, "R"), inline=False)
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(member.guild, "membro_entrou", embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        embed = discord.Embed(title="📤 Membro Saiu", color=discord.Color.orange())
        embed.add_field(name="Usuário", value=f"{member} (`{member.id}`)", inline=False)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(member.guild, "membro_saiu", embed)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        embed = discord.Embed(title="➕ Canal Criado", description=f"{channel.mention} (`{channel.name}`)", color=discord.Color.green())
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(channel.guild, "canal_criado", embed)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        embed = discord.Embed(title="➖ Canal Excluído", description=f"`{channel.name}`", color=discord.Color.dark_red())
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(channel.guild, "canal_excluido", embed)

    # ─────────────────────────────────────────────────────────────────
    # HELPERS: confirmação (só o autor), histórico e erros
    # ─────────────────────────────────────────────────────────────────
    async def _confirmar(self, ctx: commands.Context, texto: str):
        """Pergunta Confirmar/Cancelar. Só ctx.author consegue responder.
        Devolve (confirmado, mensagem)."""
        view = ConfirmView(ctx.author.id)
        msg = await ctx.reply(texto, view=view, ephemeral=True, mention_author=False)
        view.message = msg
        await view.wait()
        return bool(view.value), msg

    async def _registrar(self, ctx: commands.Context, user_id: int, tipo: str,
                         motivo: str | None, duracao: int | None = None):
        try:
            await punicoes_log.insert_one({
                "guild_id": ctx.guild.id, "user_id": user_id, "tipo": tipo,
                "motivo": motivo or "Não especificado", "moderador_id": ctx.author.id,
                "ts": int(time.time()), "duracao": duracao,
            })
        except Exception as e:
            print(f"[Moderação] não consegui registrar punição: {e!r}")

    async def _erro_permissao(self, ctx: commands.Context, e: discord.HTTPException):
        if isinstance(e, discord.Forbidden):
            txt = "❌ Não consegui: meu cargo precisa estar **acima** do cargo desse usuário e eu preciso da permissão necessária."
        else:
            txt = f"❌ O Discord recusou a ação ({e.status})."
        try:
            await ctx.channel.send(txt, delete_after=15)
        except discord.HTTPException:
            pass

    async def _perguntar_duracao(self, ctx: commands.Context) -> int | None:
        """Pergunta o tempo do mute no chat e espera a resposta de quem usou o comando."""
        aviso = await ctx.reply(
            "⏱️ **Por quanto tempo?** Responda aqui no chat. Exemplos: `30 segundos`, `10min`, "
            "`1h`, `1h 30min`, `2 dias`, `1 semana` (máx. 28 dias).\nDigite `cancelar` para desistir.",
            ephemeral=True, mention_author=False,
        )
        for _ in range(3):
            try:
                resp = await self.bot.wait_for(
                    "message", timeout=60,
                    check=lambda m: m.author.id == ctx.author.id and m.channel.id == ctx.channel.id,
                )
            except asyncio.TimeoutError:
                try:
                    await aviso.edit(content="⌛ Tempo esgotado — nada foi feito.")
                except discord.HTTPException:
                    pass
                return None
            texto = resp.content.strip()
            try:
                await resp.delete()
            except discord.HTTPException:
                pass
            if texto.lower() in ("cancelar", "cancel", "cancela"):
                await ctx.channel.send("❌ Cancelado.", delete_after=6)
                return None
            segundos = parse_tempo(texto)
            if segundos is None or segundos <= 0:
                await ctx.channel.send("❌ Não entendi esse tempo. Tente `10min`, `1h 30min` ou `1 semana`.", delete_after=8)
                continue
            if segundos > 2419200:
                await ctx.channel.send("❌ O tempo máximo de mute é de 28 dias.", delete_after=8)
                continue
            return segundos
        await ctx.channel.send("❌ Não consegui entender o tempo. Use o comando de novo.", delete_after=8)
        return None

    # ═════════════════════════════════════════════════════════════════
    # GRUPO: /mod
    # ═════════════════════════════════════════════════════════════════
    @commands.hybrid_group(name="mod", description="「 Moderação 」Comandos de moderação", invoke_without_command=True)
    @not_banned()
    async def mod(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🛡️ Comandos de Moderação",
            description=(
                "`/mod ban` `/mod unban` `/mod kick`\n"
                "`/mod mute` `/mod unmute` — o tempo do mute é perguntado no chat\n"
                "`/mod warn` `/mod unwarn` `/mod warnlista`\n"
                "`/mod clear` `/mod slowmode` `/mod lock` `/mod unlock`\n"
                "`/mod punishment list` — histórico de punições de um usuário\n"
                "✅ Toda ação pede confirmação, e só quem usou o comando pode confirmar.\n"
                "⚙️ Canal e tipos de log: **crystalbot.xyz/dashboard**"
            ),
            color=discord.Color.blurple(),
        )
        await ctx.reply(embed=embed, mention_author=False)

    # ─────────────────────────────────────────────────────────────────
    # /mod ban / unban / kick
    # ─────────────────────────────────────────────────────────────────
    @mod.command(name="ban", description="「 Moderação 」Banir membro", aliases=["hackban", "banir"])
    @not_banned()
    @commands.has_permissions(ban_members=True)
    @app_commands.describe(membro="Usuário a ser banido!", motivo="Por quê você está banindo ele? (opcional)")
    async def ban(self, ctx: commands.Context, membro: discord.Member, *, motivo: str = "Não especificado"):
        ok, msg = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja banir {membro.mention}?\n**Motivo:** {motivo}")
        if not ok:
            return
        try:
            await membro.ban(reason=motivo)
        except discord.HTTPException as e:
            return await self._erro_permissao(ctx, e)
        await self._registrar(ctx, membro.id, "ban", motivo)
        embed = discord.Embed(title="🔨 Usuário Banido", color=discord.Color.red())
        embed.add_field(name="Usuário", value=f"{membro.mention} (`{membro.id}`)", inline=False)
        embed.add_field(name="Motivo", value=motivo, inline=False)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", embed)
        try:
            await msg.edit(content="✅ Usuário banido com sucesso.", view=None)
        except discord.HTTPException:
            pass

    @mod.command(name="unban", description="「 Moderação 」Desbanir usuário", aliases=["desbanir"])
    @not_banned()
    @commands.has_permissions(ban_members=True)
    @app_commands.describe(user_id="ID do usuário a ser desbanido!", motivo="Motivo do desbanimento (opcional)")
    async def unban(self, ctx: commands.Context, user_id: int, *, motivo: str = "Não especificado"):
        try:
            user = await self.bot.fetch_user(user_id)
        except discord.NotFound:
            return await ctx.reply("❌ Não encontrei nenhum usuário com esse ID.", ephemeral=True)
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja desbanir **{user}** (`{user.id}`)?\n**Motivo:** {motivo}")
        if not ok:
            return
        try:
            await ctx.guild.unban(user, reason=motivo)
        except discord.NotFound:
            return await ctx.channel.send("❌ Esse usuário não está banido.", delete_after=10)
        except discord.HTTPException as e:
            return await self._erro_permissao(ctx, e)
        await self._registrar(ctx, user.id, "unban", motivo)
        embed = discord.Embed(
            title="🔓 Usuário Desbanido",
            description=f"**{user}** (`{user.id}`) foi desbanido.\n**Motivo:** {motivo}",
            color=discord.Color.green()
        )
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", embed)
        await ctx.reply(embed=embed)

    @mod.command(name="kick", description="「 Moderação 」Expulsar membro", aliases=["expulsar"])
    @not_banned()
    @commands.has_permissions(kick_members=True)
    @app_commands.describe(membro="Usuário a ser expulso", motivo="Por quê você está expulsando ele? (opcional)")
    async def kick(self, ctx: commands.Context, membro: discord.Member, *, motivo: str = "Não especificado"):
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja expulsar {membro.mention}?\n**Motivo:** {motivo}")
        if not ok:
            return
        try:
            await membro.kick(reason=motivo)
        except discord.HTTPException as e:
            return await self._erro_permissao(ctx, e)
        await self._registrar(ctx, membro.id, "kick", motivo)
        embed = discord.Embed(title="👢 Usuário Expulso", color=discord.Color.orange())
        embed.add_field(name="Usuário", value=f"{membro.mention} (`{membro.id}`)", inline=False)
        embed.add_field(name="Motivo", value=motivo, inline=False)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", embed)
        await ctx.reply(embed=embed)

    # ─────────────────────────────────────────────────────────────────
    # /mod mute / unmute
    # ─────────────────────────────────────────────────────────────────
    @mod.command(name="mute", description="「 Moderação 」Mutar membro (o tempo é perguntado no chat)", aliases=["mutar", "silenciar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(membro="Usuário a ser mutado", motivo="Motivo do mute (opcional)")
    async def mute(self, ctx: commands.Context, membro: discord.Member, *, motivo: str = "Não especificado"):
        segundos_totais = await self._perguntar_duracao(ctx)
        if segundos_totais is None:
            return
        duracao_formatada = formatar_duracao(segundos_totais)
        ok, _ = await self._confirmar(
            ctx, f"⚠️ Tem certeza que deseja mutar {membro.mention} por **{duracao_formatada}**?\n**Motivo:** {motivo}"
        )
        if not ok:
            return
        try:
            await membro.timeout(timedelta(seconds=segundos_totais), reason=motivo)
        except discord.HTTPException as e:
            return await self._erro_permissao(ctx, e)
        await self._registrar(ctx, membro.id, "mute", motivo, segundos_totais)
        embed = discord.Embed(title="🔇 Membro Silenciado", color=discord.Color.orange())
        embed.add_field(name="Usuário", value=membro.mention, inline=True)
        embed.add_field(name="Duração", value=f"**{duracao_formatada}**", inline=True)
        embed.add_field(name="Motivo", value=motivo, inline=False)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", embed)
        await ctx.reply(embed=embed)

    @mod.command(name="unmute", description="「 Moderação 」Desmutar membro", aliases=["dessilenciar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(membro="Usuário a ser desmutado", motivo="Motivo do desmute (opcional)")
    async def unmute(self, ctx: commands.Context, membro: discord.Member, *, motivo: str = "Não especificado"):
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja desmutar {membro.mention}?\n**Motivo:** {motivo}")
        if not ok:
            return
        try:
            await membro.timeout(None, reason=motivo)
        except discord.HTTPException as e:
            return await self._erro_permissao(ctx, e)
        await self._registrar(ctx, membro.id, "unmute", motivo)
        embed = discord.Embed(
            title="🔊 Membro Desmutado",
            description=f"{membro.mention} pode falar novamente.\n**Motivo:** {motivo}",
            color=discord.Color.green()
        )
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", embed)
        await ctx.reply(embed=embed)

    # ─────────────────────────────────────────────────────────────────
    # /mod warn / unwarn / warnlista
    # ─────────────────────────────────────────────────────────────────
    @mod.command(name="warn", description="「 Moderação 」Avisar membro", aliases=["avisar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(membro="Usuário a ser avisado!", motivo="Por quê você está avisando ele? (opcional)")
    async def warn(self, ctx: commands.Context, membro: discord.Member, *, motivo: str = "Não especificado"):
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja avisar {membro.mention}?\n**Motivo:** {motivo}")
        if not ok:
            return
        await warns.update_one(
            {"guild_id": ctx.guild.id, "user_id": membro.id},
            {"$push": {"warns": motivo}},
            upsert=True
        )
        await self._registrar(ctx, membro.id, "warn", motivo)
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})
        total_warns = len(data.get("warns", [])) if data else 1
        embed = discord.Embed(title="⚠️ Aviso Aplicado", color=discord.Color.yellow())
        embed.add_field(name="Usuário", value=membro.mention, inline=True)
        embed.add_field(name="Total de Warns", value=f"**{total_warns}**", inline=True)
        embed.add_field(name="Motivo", value=motivo, inline=False)
        embed.add_field(name="Moderador", value=ctx.author.mention, inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", embed)
        await ctx.reply(embed=embed)

    @mod.command(name="unwarn", description="「 Moderação 」Remover último warn", aliases=["desavisar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(membro="Usuário a ser desavisado!")
    async def unwarn(self, ctx: commands.Context, membro: discord.Member):
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})
        if not (data and data.get("warns")):
            return await ctx.reply(f"❌ {membro.mention} não possui warns.", ephemeral=True)
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja remover o último warn de {membro.mention}?")
        if not ok:
            return
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id}) or {}
        lista = data.get("warns") or []
        if not lista:
            return await ctx.channel.send(f"❌ {membro.mention} não possui mais warns.", delete_after=10)
        lista.pop()
        await warns.update_one({"_id": data["_id"]}, {"$set": {"warns": lista}})
        await self._registrar(ctx, membro.id, "unwarn", "Último warn removido")
        embed = discord.Embed(
            title="✅ Warn Removido",
            description=f"O último warn de {membro.mention} foi removido.\nWarns restantes: **{len(lista)}**",
            color=discord.Color.green()
        )
        await self.send_log(ctx.guild, "moderacao", embed)
        await ctx.reply(embed=embed)

    @mod.command(name="warnlista", description="「 Moderação 」Lista warns do usuário", aliases=["listwarn"])
    @not_banned()
    @app_commands.describe(membro="Mostrar a lista do usuário")
    async def warnlista(self, ctx: commands.Context, membro: discord.Member):
        data = await warns.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})
        embed = discord.Embed(title=f"📋 Warns de {membro.display_name}", color=discord.Color.yellow())
        embed.set_thumbnail(url=membro.display_avatar.url)
        if data and data.get("warns"):
            lista = "\n".join([f"`{i+1}.` {w}" for i, w in enumerate(data["warns"])])
            embed.description = lista
            embed.set_footer(text=f"Total: {len(data['warns'])} warn(s)")
        else:
            embed.description = f"{membro.mention} não possui warns."
            embed.color = discord.Color.green()
        await ctx.reply(embed=embed)

    # ─────────────────────────────────────────────────────────────────
    # /mod punishment list
    # ─────────────────────────────────────────────────────────────────
    @mod.group(name="punishment", description="「 Moderação 」Histórico de punições", aliases=["punicao", "punicoes"], invoke_without_command=True)
    @not_banned()
    async def punishment(self, ctx: commands.Context):
        await ctx.reply("Use `/mod punishment list <user> [type]`.", mention_author=False)

    @punishment.command(name="list", description="「 Moderação 」Mostra todas as punições de um usuário", aliases=["lista", "listar"])
    @not_banned()
    @commands.has_permissions(moderate_members=True)
    @app_commands.describe(user="Usuário (pode já ter saído ou estar banido)", type="Filtrar por tipo de punição (opcional)")
    @app_commands.choices(type=_CHOICES_TIPOS_PUNICAO)
    async def punishment_list(self, ctx: commands.Context, user: discord.User, type: str | None = None):
        filtro = type.lower() if type else None
        if filtro and filtro not in TIPOS_PUNICAO:
            return await ctx.reply(
                "❌ Tipo inválido. Use: " + ", ".join(f"`{k}`" for k in TIPOS_PUNICAO) + ".", ephemeral=True
            )
        consulta = {"guild_id": ctx.guild.id, "user_id": user.id}
        if filtro:
            consulta["tipo"] = filtro
        registros = await punicoes_log.find(consulta).sort("ts", -1).to_list(length=300)
        view = PunicoesView(ctx.author.id, user, registros, filtro)
        msg = await ctx.reply(embed=view.embed(), view=view if view.total_paginas > 1 else None, mention_author=False)
        view.message = msg

    # ─────────────────────────────────────────────────────────────────
    # /mod clear / slowmode / lock / unlock
    # ─────────────────────────────────────────────────────────────────
    @mod.command(name="clear", description="「 Moderação 」Apagar mensagens", aliases=["apagar"])
    @not_banned()
    @commands.has_permissions(manage_messages=True)
    @app_commands.describe(quantidade="Quantidade de mensagens que serão deletadas")
    async def clear(self, ctx: commands.Context, quantidade: int):
        if quantidade < 1 or quantidade > 100:
            return await ctx.reply("❌ Entre 1 e 100 mensagens.", ephemeral=True)
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja apagar **{quantidade}** mensagem(ns) deste canal?")
        if not ok:
            return
        deleted = await ctx.channel.purge(limit=quantidade)
        embed = discord.Embed(
            title="🧹 Mensagens Apagadas",
            description=f"**{len(deleted)}** mensagens foram removidas do canal.",
            color=discord.Color.blue()
        )
        log_embed = embed.copy()
        log_embed.add_field(name="Canal", value=ctx.channel.mention, inline=True)
        log_embed.add_field(name="Moderador", value=ctx.author.mention, inline=True)
        log_embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", log_embed)
        try:
            await ctx.channel.send(embed=embed, delete_after=5)
        except discord.HTTPException:
            pass

    @mod.command(name="slowmode", description="「 Moderação 」Define o modo lento do canal", aliases=["modolento"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    @app_commands.describe(tempo="Ex: 0 (desativa), 10s, 1 minuto, 5m...")
    async def slowmode(self, ctx: commands.Context, tempo: str):
        segundos = parse_tempo(tempo)
        if segundos is None:
            return await ctx.reply(
                "❌ Não entendi esse tempo. Use algo como `10s`, `1 minuto` ou `0` pra desativar.",
                ephemeral=True,
            )
        if segundos < 0 or segundos > 21600:
            return await ctx.reply("❌ O tempo deve ser entre 0 e 21600 segundos (6 horas).", ephemeral=True)
        alvo = "desativar o modo lento" if segundos == 0 else f"definir o modo lento para **{formatar_duracao(segundos)}**"
        ok, _ = await self._confirmar(ctx, f"⚠️ Tem certeza que deseja {alvo} neste canal?")
        if not ok:
            return
        await ctx.channel.edit(slowmode_delay=segundos)
        if segundos == 0:
            await ctx.reply("✅ Modo lento desativado.")
        else:
            await ctx.reply(f"✅ Modo lento definido para `{formatar_duracao(segundos)}`.")

    @mod.command(name="lock", description="「 Moderação 」Tranca o canal atual", aliases=["trancar"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    async def lock(self, ctx: commands.Context):
        overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
        if overwrite.send_messages is False:
            return await ctx.reply("❌ Este canal já está trancado.", ephemeral=True)
        ok, _ = await self._confirmar(ctx, "⚠️ Tem certeza que deseja **trancar** este canal?")
        if not ok:
            return
        overwrite.send_messages = False
        await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
        embed = discord.Embed(title="🔒 Canal Trancado", description="Este canal foi trancado por um moderador.", color=discord.Color.red())
        log_embed = embed.copy()
        log_embed.add_field(name="Canal", value=ctx.channel.mention, inline=True)
        log_embed.add_field(name="Moderador", value=ctx.author.mention, inline=True)
        log_embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", log_embed)
        await ctx.reply(embed=embed)

    @mod.command(name="unlock", description="「 Moderação 」Destranca o canal atual", aliases=["destrancar"])
    @not_banned()
    @commands.has_permissions(manage_channels=True)
    async def unlock(self, ctx: commands.Context):
        overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
        if overwrite.send_messages is True or overwrite.send_messages is None:
            return await ctx.reply("❌ Este canal já está destrancado.", ephemeral=True)
        ok, _ = await self._confirmar(ctx, "⚠️ Tem certeza que deseja **destrancar** este canal?")
        if not ok:
            return
        overwrite.send_messages = True
        await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
        embed = discord.Embed(title="🔓 Canal Destrancado", description="Este canal foi destrancado por um moderador.", color=discord.Color.green())
        log_embed = embed.copy()
        log_embed.add_field(name="Canal", value=ctx.channel.mention, inline=True)
        log_embed.add_field(name="Moderador", value=ctx.author.mention, inline=True)
        log_embed.timestamp = discord.utils.utcnow()
        await self.send_log(ctx.guild, "moderacao", log_embed)
        await ctx.reply(embed=embed)

    # ═════════════════════════════════════════════════════════════════
    # GRUPO: /mod logs
    # ═════════════════════════════════════════════════════════════════


async def setup(bot):
    await bot.add_cog(Moderação(bot))
