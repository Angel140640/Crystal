from utils.valor import Valor, ValorT, parse_valor, SUFIXOS, SUFIXOS_RE
import discord
from discord.ext import commands, tasks
from discord import app_commands
import random
import time
import io
import math
import asyncio
from utils.http import sessao_http
import aiohttp
from PIL import Image, ImageDraw, ImageFont
from utils.db import economy
from utils.ban_decorator import not_banned
from utils.multiplicador import get_multiplicador
from utils.vip_decorator import premium_only, is_premium
from utils.base_view import CrystalView
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta
import typing

COR_PRINCIPAL = discord.Color.from_str("#a78bfa")

# ─────────────────────────────────────────────────────────────────────────────
# RUBIS RANK — geração de imagem (fundido de cogs/rubisrank.py)
# ─────────────────────────────────────────────────────────────────────────────

_FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
]

_FONT_REGULAR_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
]


def _rank_font(size: int, bold: bool = True):
    paths = _FONT_PATHS if bold else _FONT_REGULAR_PATHS
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


_BG_TOP = (18, 6, 42)
_BG_BOT = (30, 8, 55)
_PINK = (255, 107, 157)
_LAVENDER = (200, 160, 255)
_WHITE = (255, 255, 255)
_DARK_TEXT = (20, 10, 40)

_RANK_COLORS = [
    (255, 215, 0),
    (210, 210, 210),
    (205, 127, 50),
    (160, 100, 220),
    (140, 80, 200),
]

_CARD_BG = [
    (35, 24, 5, 210),
    (22, 22, 22, 210),
    (28, 14, 4, 210),
    (22, 8, 48, 210),
    (20, 6, 44, 210),
]

_RANK_W = 920
_RANK_HEADER_H = 110
_RANK_CARD_H = 82
_RANK_CARD_GAP = 5
_RANK_FOOTER_H = 44
_RANK_PADDING = 28
_RANK_AVATAR_R = 30


def _rank_gradient_bg(w: int, h: int) -> Image.Image:
    strip = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / h
        r = int(_BG_TOP[0] + (_BG_BOT[0] - _BG_TOP[0]) * t)
        g = int(_BG_TOP[1] + (_BG_BOT[1] - _BG_TOP[1]) * t)
        b = int(_BG_TOP[2] + (_BG_BOT[2] - _BG_TOP[2]) * t)
        strip.putpixel((0, y), (r, g, b))
    return strip.resize((w, h), Image.NEAREST).convert("RGBA")


def _rank_paste_avatar(base: Image.Image, av, cx: int, cy: int, radius: int) -> None:
    d = radius * 2
    if av:
        av_sq = av.resize((d, d), Image.LANCZOS).convert("RGBA")
    else:
        av_sq = Image.new("RGBA", (d, d), (90, 50, 140, 255))
    mask = Image.new("L", (d, d), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d, d), fill=255)
    base.paste(av_sq, (cx - radius, cy - radius), mask)


def gerar_imagem_rank(
    dados: list,
    titulo_tipo: str,
    subtitulo: str,
    page: int,
    total_pages: int,
) -> io.BytesIO:
    n_users = len(dados)
    total_h = _RANK_HEADER_H + n_users * (_RANK_CARD_H + _RANK_CARD_GAP) + _RANK_FOOTER_H + _RANK_PADDING

    img = _rank_gradient_bg(_RANK_W, total_h)
    draw = ImageDraw.Draw(img, "RGBA")

    for y in range(6):
        alpha = 220 - y * 30
        draw.line([(0, y), (_RANK_W, y)], fill=_PINK + (alpha,))

    draw.ellipse((_RANK_W - 180, -80, _RANK_W + 20, 120), fill=(255, 80, 140, 18))
    draw.ellipse((-80, total_h - 160, 120, total_h + 40), fill=(140, 60, 220, 18))

    f_title = _rank_font(34)
    f_subtitle = _rank_font(17, bold=False)
    f_badge = _rank_font(13)

    draw.text((_RANK_W // 2, 30), "RANKING DE RUBIS", font=f_title, fill=_PINK, anchor="mm")

    badge_w, badge_h = 100, 26
    bx = _RANK_W // 2 - badge_w // 2
    by = 55
    draw.rounded_rectangle([bx, by, bx + badge_w, by + badge_h], radius=13, fill=_PINK + (200,))
    draw.text((_RANK_W // 2, by + badge_h // 2), titulo_tipo, font=f_badge, fill=_WHITE, anchor="mm")

    draw.text((_RANK_W // 2, 94), subtitulo, font=f_subtitle, fill=_LAVENDER, anchor="mm")
    draw.line([(_RANK_PADDING, _RANK_HEADER_H - 8), (_RANK_W - _RANK_PADDING, _RANK_HEADER_H - 8)], fill=_PINK + (80,), width=1)

    f_pos = _rank_font(24)
    f_name = _rank_font(20)
    f_rubis = _rank_font(17, bold=False)
    f_rubis2 = _rank_font(15)

    start_rank = (page - 1) * 5

    for i, user in enumerate(dados):
        rank = start_rank + i + 1
        ci = min(i, 4)
        rank_col = _RANK_COLORS[ci]
        card_bg = _CARD_BG[ci]

        y0 = _RANK_HEADER_H + i * (_RANK_CARD_H + _RANK_CARD_GAP) + _RANK_PADDING // 2
        y1 = y0 + _RANK_CARD_H
        cx = _RANK_PADDING
        cx2 = _RANK_W - _RANK_PADDING

        card_layer = Image.new("RGBA", (_RANK_W, total_h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card_layer, "RGBA")
        cd.rounded_rectangle([cx, y0, cx2, y1], radius=14, fill=card_bg, outline=rank_col + (160,), width=2)
        img = Image.alpha_composite(img, card_layer)
        draw = ImageDraw.Draw(img, "RGBA")

        mid_y = y0 + _RANK_CARD_H // 2

        badge_r = 22
        bx_c = _RANK_PADDING + 10 + badge_r
        draw.ellipse([bx_c - badge_r, mid_y - badge_r, bx_c + badge_r, mid_y + badge_r],
                     fill=rank_col, outline=_WHITE + (60,), width=1)
        pos_str = str(rank)
        draw.text((bx_c + 1, mid_y + 1), pos_str, font=f_pos, fill=(0, 0, 0, 120), anchor="mm")
        draw.text((bx_c, mid_y), pos_str, font=f_pos, fill=_DARK_TEXT, anchor="mm")

        av_cx = bx_c + badge_r + 10 + _RANK_AVATAR_R + 4
        _rank_paste_avatar(img, user.get("avatar"), av_cx, mid_y, _RANK_AVATAR_R)
        draw = ImageDraw.Draw(img, "RGBA")
        draw.ellipse([av_cx - _RANK_AVATAR_R, mid_y - _RANK_AVATAR_R,
                      av_cx + _RANK_AVATAR_R, mid_y + _RANK_AVATAR_R],
                     outline=rank_col + (200,), width=2)

        text_x = av_cx + _RANK_AVATAR_R + 16
        name = (user.get("display_name") or "Desconhecido")[:22]
        wallet = user.get("wallet", 0)
        draw.text((text_x, mid_y - 13), name, font=f_name, fill=_WHITE)
        draw.text((text_x, mid_y + 10), f"{wallet:,} Rubis", font=f_rubis, fill=_PINK)

        max_wallet = dados[0].get("wallet", 1) if dados else 1
        pct = wallet / max_wallet if max_wallet > 0 else 0
        bar_x0 = _RANK_W - _RANK_PADDING - 190
        bar_x1 = _RANK_W - _RANK_PADDING - 16
        bar_y0 = mid_y - 7
        bar_y1 = mid_y + 7
        fill_w = max(6, int((bar_x1 - bar_x0) * pct))
        draw.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=6, fill=(50, 20, 70, 180))
        draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + fill_w, bar_y1], radius=6, fill=rank_col + (200,))
        draw.text((bar_x1 + 6, mid_y), f"{round(pct * 100)}%", font=f_rubis2, fill=_LAVENDER, anchor="lm")

    f_footer = _rank_font(15, bold=False)
    footer_y = _RANK_HEADER_H + n_users * (_RANK_CARD_H + _RANK_CARD_GAP) + _RANK_PADDING // 2 + 16
    draw.line([(_RANK_PADDING, footer_y - 6), (_RANK_W - _RANK_PADDING, footer_y - 6)], fill=_PINK + (60,), width=1)
    draw.text((_RANK_W // 2, footer_y + 8), f"Crystal Bot  •  Página {page}/{total_pages}",
              font=f_footer, fill=_LAVENDER, anchor="mm")

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


async def _rank_enriquecer(bot: commands.Bot, docs: list) -> list:
    async def _um(doc: dict) -> dict:
        uid = doc["user_id"]
        user = bot.get_user(uid)
        if user is None:
            try:
                user = await bot.fetch_user(uid)
            except Exception:
                user = None

        name = user.display_name if user else f"ID {uid}"
        avatar = None

        if user:
            try:
                url = user.display_avatar.replace(size=64).url
                async with sessao_http() as s:
                    async with s.get(url, timeout=aiohttp.ClientTimeout(total=5)) as r:
                        if r.status == 200:
                            avatar = Image.open(io.BytesIO(await r.read())).convert("RGBA")
            except Exception:
                pass

        return {**doc, "display_name": name, "avatar": avatar}

    return list(await asyncio.gather(*[_um(d) for d in docs]))


class RankRubisView(CrystalView):
    def __init__(self, cog: "Economia", ctx: commands.Context, todos_docs: list,
                 page: int, total_pages: int, titulo_tipo: str, subtitulo: str):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.todos_docs = todos_docs
        self.page = page
        self.total_pages = total_pages
        self.titulo_tipo = titulo_tipo
        self.subtitulo = subtitulo
        self._atualizar_botoes()

    def _atualizar_botoes(self) -> None:
        self.btn_ant.disabled = self.page <= 1
        self.btn_prx.disabled = self.page >= self.total_pages

    def _page_docs(self) -> list:
        s = (self.page - 1) * 5
        return self.todos_docs[s: s + 5]

    async def _render_e_editar(self, interaction: discord.Interaction) -> None:
        self._atualizar_botoes()
        dados = await _rank_enriquecer(self.cog.bot, self._page_docs())
        buf = await asyncio.get_event_loop().run_in_executor(
            None, gerar_imagem_rank,
            dados, self.titulo_tipo, self.subtitulo, self.page, self.total_pages,
        )
        file = discord.File(buf, filename="rank.png")
        embed = discord.Embed(color=discord.Color.from_str("#FF6B9D"))
        embed.set_image(url="attachment://rank.png")
        await interaction.response.edit_message(embed=embed, view=self, attachments=[file])

    @discord.ui.button(label="◀ Anterior", style=discord.ButtonStyle.secondary)
    async def btn_ant(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("❌", ephemeral=True)
        self.page -= 1
        await self._render_e_editar(interaction)

    @discord.ui.button(label="Próximo ▶", style=discord.ButtonStyle.secondary)
    async def btn_prx(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("❌", ephemeral=True)
        self.page += 1
        await self._render_e_editar(interaction)


async def transferir_rubis(origem_id: int, destino_id: int, valor: int):
    """
    Transferência de rubis SEM duplicar nem deixar saldo negativo.

      1. DEBITA a origem com filtro `wallet >= valor` — é uma única operação atômica no
         Mongo (checa e desconta ao mesmo tempo). Dois pagamentos simultâneos (duplo clique,
         dois comandos ao mesmo tempo, crystal+arcane…) não conseguem gastar o mesmo saldo 2×.
      2. CREDITA o destino (upsert, `$inc`).
      3. Se o crédito falhar, devolve o valor pra origem.

    Debitar ANTES de creditar garante que, na pior das hipóteses (processo morrendo bem no meio),
    sobra rubi a menos — nunca rubi a mais criado do nada.

    Retorna (ok, motivo): motivo ∈ {"saldo", "erro", None}.
    """
    debitado = await economy.find_one_and_update(
        {"user_id": origem_id, "wallet": {"$gte": valor}},
        {"$inc": {"wallet": -valor}},
    )
    if debitado is None:
        return False, "saldo"

    try:
        await economy.update_one(
            {"user_id": destino_id},
            {
                "$inc": {"wallet": valor},
                # mesmos campos que get_user cria pra um usuário novo
                "$setOnInsert": {"last_daily": 0, "last_work": 0, "last_weekly": 0},
            },
            upsert=True,
        )
    except Exception:
        for tentativa in range(3):          # estorno: tenta algumas vezes antes de desistir
            try:
                await economy.update_one({"user_id": origem_id}, {"$inc": {"wallet": valor}})
                break
            except Exception:
                await asyncio.sleep(0.5 * (tentativa + 1))
        else:
            print(f"🚨 transferir_rubis: crédito E estorno falharam ({origem_id} → {destino_id}, {valor})")
        return False, "erro"

    return True, None


class ConfirmarPagamento(CrystalView):

    def __init__(self, author, target, valor):
        super().__init__(timeout=60)
        self.author = author
        self.target = target
        self.valor = valor
        self.status = {
            author.id: "⏳",
            target.id: "⏳"
        }
        # vira True (de forma síncrona, antes de qualquer await) no instante em que o pagamento
        # começa a ser processado → cliques repetidos/simultâneos nunca disparam a transferência 2×
        self._processado = False

    def gerar_embed(self):
        embed = discord.Embed(
            title="💸 Confirmação de Pagamento",
            description=(
                f"{self.author.mention} quer enviar **{self.valor:,} 💎 Rubis** para {self.target.mention}\n\n"
                f"{self.author.mention} → {self.status[self.author.id]}\n"
                f"{self.target.mention} → {self.status[self.target.id]}\n\n"
                "✅ Aceitou  |  ⏳ Aguardando  |  ❌ Recusou\n\n"
                "⏳ Expira em **60 segundos**"
            ),
            color=discord.Color.yellow()
        )
        return embed

    async def on_timeout(self):
        if self.is_finished():
            return
        embed = discord.Embed(
            title="⏰ Tempo esgotado",
            description="A transação foi cancelada por falta de confirmação.",
            color=discord.Color.red()
        )
        try:
            await self.message.edit(embed=embed, view=None)
        except:
            pass

    @discord.ui.button(label="Aceitar", style=discord.ButtonStyle.green, emoji="✅")
    async def aceitar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in self.status:
            return await interaction.response.send_message("❌ Você não faz parte desta transação.", ephemeral=True)

        if self._processado:
            return await interaction.response.send_message("⏳ Essa transação já foi concluída ou está sendo processada.", ephemeral=True)

        self.status[interaction.user.id] = "✅"

        if not all(s == "✅" for s in self.status.values()):
            return await interaction.response.edit_message(embed=self.gerar_embed(), view=self)

        # os dois aceitaram → só UM clique chega aqui (flag marcada antes de qualquer await)
        self._processado = True
        self.stop()
        await interaction.response.edit_message(
            embed=discord.Embed(title="⏳ Processando pagamento...", color=discord.Color.yellow()),
            view=None,
        )

        try:
            ok, motivo = await transferir_rubis(self.author.id, self.target.id, self.valor)
        except Exception:
            ok, motivo = False, "erro"

        if ok:
            embed = discord.Embed(
                title="✅ Pagamento Realizado",
                description=f"{self.author.mention} enviou **{self.valor:,} 💎 Rubis** para {self.target.mention}",
                color=discord.Color.green()
            )
        elif motivo == "saldo":
            embed = discord.Embed(
                title="❌ Saldo insuficiente",
                description=f"{self.author.mention} não tem **{self.valor:,} 💎 Rubis** disponíveis. Nada foi transferido.",
                color=discord.Color.red()
            )
        else:
            embed = discord.Embed(
                title="❌ Erro no pagamento",
                description="Não consegui concluir a transferência. Nenhum rubi foi perdido — tente de novo.",
                color=discord.Color.red()
            )
        await interaction.edit_original_response(embed=embed, view=None)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.red, emoji="❌")
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in self.status:
            return await interaction.response.send_message("❌ Você não faz parte desta transação.", ephemeral=True)

        if self._processado:
            return await interaction.response.send_message("⏳ Essa transação já foi concluída ou está sendo processada.", ephemeral=True)
        self._processado = True   # nenhum "Aceitar" pendente consegue mais pagar depois de cancelar

        self.status[interaction.user.id] = "❌"
        embed = discord.Embed(
            title="❌ Pagamento Cancelado",
            description=(
                f"{self.author.mention} → {self.status[self.author.id]}\n"
                f"{self.target.mention} → {self.status[self.target.id]}"
            ),
            color=discord.Color.red()
        )
        await interaction.response.edit_message(embed=embed, view=None)
        self.stop()


class Economia(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.daily_reminder.start()

    def cog_unload(self):
        self.daily_reminder.cancel()

    @tasks.loop(minutes=1)
    async def daily_reminder(self):
        now = datetime.now(ZoneInfo("America/Sao_Paulo"))
        if now.hour == 0 and now.minute == 1:
            meia_noite = now.replace(hour=0, minute=0, second=0, microsecond=0)
            ontem_meia_noite = meia_noite - timedelta(days=1)

            cursor = economy.find({
                "daily_notifications": {"$ne": False},
                "last_daily": {
                    "$gte": int(ontem_meia_noite.timestamp()),
                    "$lt": int(meia_noite.timestamp())
                }
            })

            hoje = now.strftime("%Y-%m-%d")
            async for user_data in cursor:
                user_id = user_data["user_id"]
                # Reivindica o lembrete de hoje de forma atômica: se o outro bot (ou uma
                # reinicialização no mesmo minuto) já mandou, pula — evita DM duplicada.
                claim = await economy.update_one(
                    {"user_id": user_id, "daily_reminder_dia": {"$ne": hoje}},
                    {"$set": {"daily_reminder_dia": hoje}},
                )
                if claim.modified_count == 0:
                    continue
                try:
                    user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                    if user:
                        embed = discord.Embed(
                            title="🎁 Hora do seu Daily!",
                            description=f"Olá {user.mention}! Um novo dia começou e sua recompensa já está disponível.\n\n🔥 **Seu Streak atual:** `{user_data.get('streak', 0)} dias`",
                            color=COR_PRINCIPAL
                        )
                        view = discord.ui.View()
                        view.add_item(discord.ui.Button(label="Resgatar no Website", url="https://site.crystalbot.xyz/daily", emoji="💎"))
                        await user.send(embed=embed, view=view)
                        await asyncio.sleep(1)
                except:
                    continue

    async def get_user(self, user_id: int):
        user = await economy.find_one({"user_id": user_id})
        if not user:
            user = {
                "user_id": user_id,
                "wallet": 0,
                "last_daily": 0,
                "last_work": 0,
                "last_weekly": 0
            }
            await economy.insert_one(user)
        return user

    # =========================
    # GRUPO: DAILY
    # =========================
    @commands.hybrid_group(
        name="daily",
        description="「 Economia 」Comandos de recompensa diária",
        aliases=["dk", "diario", "dl"],
        invoke_without_command=True
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def daily(self, ctx: commands.Context):
        embed = discord.Embed(
            title="📅 Comandos de Daily",
            description=(
                f"`/daily resgatar` — Resgatar sua recompensa diária\n"
                f"`/daily notificacoes` — Ativar/Desativar notificações na DM\n"
                f"`/daily weekly` — Resgatar recompensa semanal (Premium)\n\n"
                f"*Use `/daily resgatar` para começar!*"
            ),
            color=COR_PRINCIPAL
        )
        await ctx.reply(embed=embed, mention_author=False)

    @daily.command(name="resgatar", description="「 Economia 」Resgatar recompensa diária", aliases=["claim", "coletar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def daily_resgatar(self, ctx: commands.Context):
        embed = discord.Embed(
            title="💎 Resgate seu Daily",
            description=(
                "Para resgatar sua recompensa diária, clique no botão abaixo e complete a verificação no nosso website!\n\n"
                "🎁 **Recompensas maiores**\n"
                "🔥 **Sistema de Streak**\n"
                "🛡️ **Segurança Anti-Bot**"
            ),
            color=COR_PRINCIPAL
        )
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Ir para o Website", url="https://site.crystalbot.xyz/daily", emoji="🌐"))
        await ctx.reply(embed=embed, view=view, mention_author=False)

    @daily.command(name="notificacoes", description="「 Economia 」Ativar/Desativar notificações de daily na DM", aliases=["notif", "avisos"])
    @not_banned()
    async def daily_notificacoes(self, ctx: commands.Context):
        user = await self.get_user(ctx.author.id)
        current = user.get("daily_notifications", True)
        new_status = not current

        await economy.update_one(
            {"user_id": ctx.author.id},
            {"$set": {"daily_notifications": new_status}}
        )

        status_text = "ativadas" if new_status else "desativadas"
        embed = discord.Embed(description=f"✅ Suas notificações de daily na DM foram **{status_text}**!", color=COR_PRINCIPAL)
        await ctx.reply(embed=embed, ephemeral=True)

    @daily.command(name="weekly", description="「 Economia 」Resgatar recompensa semanal", aliases=["semanal", "wk", "sm"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @premium_only()
    async def daily_weekly(self, ctx: commands.Context):
        user = await self.get_user(ctx.author.id)
        now = int(time.time())

        if now - user.get("last_weekly", 0) < 604800:
            restante = 604800 - (now - user.get("last_weekly", 0))
            dias, r = divmod(restante, 86400)
            horas, r = divmod(r, 3600)
            minutos, _ = divmod(r, 60)
            embed = discord.Embed(
                title="⏳ Weekly já resgatado",
                description=f"Volte em **{dias}d {horas}h {minutos}m**.",
                color=discord.Color.orange()
            )
            return await ctx.reply(embed=embed, mention_author=False)

        reward = random.randint(5000, 20000)
        multiplicador = await get_multiplicador(ctx.author.id)
        if multiplicador > 1:
            reward = int(reward * multiplicador)

        await economy.update_one(
            {"user_id": ctx.author.id},
            {"$inc": {"wallet": reward}, "$set": {"last_weekly": now}}
        )

        bonus_texto = f" *(x{multiplicador} Premium aplicado)*" if multiplicador > 1 else ""
        embed = discord.Embed(
            title="📅 Weekly Resgatado!",
            description=f"Você recebeu **{reward:,} 💎 Rubis** na sua carteira!{bonus_texto}",
            color=discord.Color.green()
        )
        embed.set_footer(text="💎 Benefício exclusivo Premium")
        await ctx.reply(embed=embed, mention_author=False)

    # =========================
    # GRUPO: RUBIS
    # =========================
    @commands.hybrid_group(
        name="rubis",
        description="「 Economia 」Comandos de Rubis",
        aliases=["rubi", "rb", "gems"],
        invoke_without_command=True
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def rubis(self, ctx: commands.Context):
        embed = discord.Embed(
            title="💎 Comandos de Rubis",
            description=(
                f"`/rubis atm` — Ver seu saldo\n"
                f"`/rubis pagar` — Transferir Rubis para outro usuário\n"
                f"`/rubis trabalhar` — Minerar Rubis (cooldown: 24h)\n"
                f"`/rubis rank` — Ver o rank Local/Global dos top 50 mais ricos!\n\n"
                f"*Use `/rubis atm` para ver sua carteira!*"
            ),
            color=COR_PRINCIPAL
        )
        await ctx.reply(embed=embed, mention_author=False)

    @rubis.command(name="atm", description="「 Economia 」Ver seu saldo de Rubis", aliases=["saldo", "bal", "carteira", "wallet"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Selecione o membro para ver a carteira dele!")
    async def rubis_atm(self, ctx: commands.Context, membro: discord.User = None):
        membro = membro or ctx.author
        user = await self.get_user(membro.id)
        wallet = user.get("wallet", 0)

        embed = discord.Embed(
            title=f"💰 Carteira de {membro.display_name}",
            color=COR_PRINCIPAL
        )
        embed.add_field(name="👜 Carteira", value=f"**{wallet:,}** 💎", inline=True)
        embed.set_thumbnail(url=membro.display_avatar.url)
        await ctx.reply(embed=embed, mention_author=False)

    @rubis.command(name="pagar", description="「 Economia 」Pagar outro usuário", aliases=["pay", "transferir", "enviar"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(membro="Selecione o membro que deseja transferir seus Rubis!", valor="Escolha a quantidade que deseja pagar!")
    async def rubis_pagar(self, ctx, membro: discord.User, valor: Valor):
        if membro.bot:
            return await ctx.reply("❌ Você não pode pagar bots.", mention_author=False)

        if membro == ctx.author:
            return await ctx.reply("❌ Você não pode pagar a si mesmo.", mention_author=False)

        if valor <= 0:
            return await ctx.reply("❌ Valor inválido.", mention_author=False)

        # Só uma checagem rápida pra já avisar; o débito de verdade é atômico (transferir_rubis)
        # e confere o saldo de novo na hora de pagar.
        user = await economy.find_one({"user_id": ctx.author.id}, {"wallet": 1})
        if not user or user.get("wallet", 0) < valor:
            return await ctx.reply("❌ Saldo insuficiente.", mention_author=False)

        view = ConfirmarPagamento(ctx.author, membro, valor)
        msg = await ctx.reply(embed=view.gerar_embed(), view=view, mention_author=False)
        view.message = msg

    @rubis.command(name="trabalhar", description="「 Economia 」Trabalhe minerando rubis", aliases=["work", "trampo", "wrk", "trabalho"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def rubis_trabalhar(self, ctx: commands.Context):
        user = await self.get_user(ctx.author.id)
        agora = int(time.time())
        cooldown = 86400

        tempo_passado = agora - user.get("last_work", 0)

        if tempo_passado < cooldown:
            falta = cooldown - tempo_passado
            horas, resto = divmod(falta, 3600)
            minutos, _ = divmod(resto, 60)
            embed = discord.Embed(
                title="😴 Você está exausto!",
                description=f"Volte em **{horas}h {minutos}m** para minerar novamente.",
                color=discord.Color.orange()
            )
            return await ctx.reply(embed=embed, ephemeral=True, mention_author=False)

        recompensa = random.randint(2000, 10000)
        bonus_texto = ""

        if await is_premium(ctx.author.id):
            recompensa = int(recompensa * 1.5)
            bonus_texto = "\n✨ *Bônus de 50% aplicado (Premium)!*"

        await economy.update_one(
            {"user_id": ctx.author.id},
            {"$inc": {"wallet": recompensa}, "$set": {"last_work": agora}},
            upsert=True
        )

        embed = discord.Embed(
            title="⛏️ Mineração Concluída!",
            description=f"Você minerou com força e encontrou **{recompensa:,} 💎 Rubis**!{bonus_texto}",
            color=COR_PRINCIPAL
        )
        embed.set_footer(text=f"Solicitado por {ctx.author.display_name}")
        await ctx.reply(embed=embed, mention_author=False)

    @rubis.command(
        name="rank",
        description="「 Economia 」Ranking de Rubis do servidor ou global 💎",
        aliases=["top", "ranking"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(tipo="Local (servidor) ou Global (todos os usuários)")
    @app_commands.choices(tipo=[
        app_commands.Choice(name="🏠 Local — Servidor atual", value="local"),
        app_commands.Choice(name="🌍 Global — Todos os usuários", value="global"),
    ])
    async def rubis_rank(self, ctx: commands.Context, tipo: str = "local") -> None:
        await ctx.defer()

        tipo = tipo.lower()

        if tipo == "local":
            if ctx.guild is None:
                return await ctx.reply(
                    "❌ Este comando só funciona em servidores.", mention_author=False
                )
            member_ids = [m.id for m in ctx.guild.members if not m.bot]
            cursor = (
                economy
                .find({"user_id": {"$in": member_ids}})
                .sort("wallet", -1)
                .limit(50)
            )
            titulo_tipo = "LOCAL"
            subtitulo = ctx.guild.name
        else:
            cursor = economy.find({}).sort("wallet", -1).limit(50)
            titulo_tipo = "GLOBAL"
            subtitulo = "Todos os usuários"

        todos_docs = await cursor.to_list(length=50)

        if not todos_docs:
            return await ctx.reply(
                "❌ Nenhum usuário encontrado com Rubis.", mention_author=False
            )

        total_pages = math.ceil(len(todos_docs) / 5)
        page = 1
        page_docs = todos_docs[:5]

        dados = await _rank_enriquecer(self.bot, page_docs)

        buf = await asyncio.get_event_loop().run_in_executor(
            None, gerar_imagem_rank,
            dados, titulo_tipo, subtitulo, page, total_pages,
        )

        file = discord.File(buf, filename="rank.png")
        embed = discord.Embed(color=discord.Color.from_str("#FF6B9D"))
        embed.set_image(url="attachment://rank.png")

        view = RankRubisView(self, ctx, todos_docs, page, total_pages, titulo_tipo, subtitulo)

        if total_pages <= 1:
            await ctx.send(embed=embed, file=file)
        else:
            await ctx.send(embed=embed, file=file, view=view)

    async def cog_command_error(self, ctx, error):
        if isinstance(error, commands.CommandOnCooldown):
            segundos = int(error.retry_after)
            horas, resto = divmod(segundos, 3600)
            minutos, segundos_finais = divmod(resto, 60)
            tempo_str = ""
            if horas > 0:
                tempo_str += f"{horas}h "
            if minutos > 0:
                tempo_str += f"{minutos}m "
            tempo_str += f"{segundos_finais}s"

            embed = discord.Embed(
                title="⏳ Cooldown Ativo",
                description=f"Aguarde mais **{tempo_str}** para usar este comando.",
                color=discord.Color.orange()
            )
            await ctx.reply(embed=embed, ephemeral=True, mention_author=False)
        else:
            raise error


async def setup(bot):
    await bot.add_cog(Economia(bot))
