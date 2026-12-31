import discord
from discord.ext import commands
import random
import time
import io
import math
import asyncio
from utils.http import sessao_http
import aiohttp
from PIL import Image, ImageDraw, ImageFont
from typing import Literal
from utils.ban_decorator import not_banned
from utils.db import xp_users, xp_level_roles, xp_config
from utils.base_view import CrystalView
from discord import app_commands
from utils.cache import cached_find_one, invalidate

COR_XP = discord.Color.from_str("#f59e0b")

# ─────────────────────────────────────────────────────────────────────────────
# XP RANK — geração de imagem (idêntico ao /rubis rank, tema âmbar/dourado)
# ─────────────────────────────────────────────────────────────────────────────

_XPFONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
]

_XPFONT_REGULAR_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
]


def _xp_font(size: int, bold: bool = True):
    paths = _XPFONT_PATHS if bold else _XPFONT_REGULAR_PATHS
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


_XP_BG_TOP = (42, 26, 6)
_XP_BG_BOT = (55, 34, 8)
_XP_AMBER = (245, 158, 11)
_XP_GOLD = (255, 210, 130)
_XP_WHITE = (255, 255, 255)
_XP_DARK_TEXT = (40, 24, 4)

_XP_RANK_COLORS = [
    (255, 215, 0),
    (210, 210, 210),
    (205, 127, 50),
    (245, 158, 11),
    (220, 140, 20),
]

_XP_CARD_BG = [
    (35, 24, 5, 210),
    (22, 22, 22, 210),
    (28, 14, 4, 210),
    (48, 30, 6, 210),
    (44, 27, 5, 210),
]

_XP_W = 920
_XP_HEADER_H = 110
_XP_CARD_H = 82
_XP_CARD_GAP = 5
_XP_FOOTER_H = 44
_XP_PADDING = 28
_XP_AVATAR_R = 30


def _xp_gradient_bg(w: int, h: int) -> Image.Image:
    strip = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / h
        r = int(_XP_BG_TOP[0] + (_XP_BG_BOT[0] - _XP_BG_TOP[0]) * t)
        g = int(_XP_BG_TOP[1] + (_XP_BG_BOT[1] - _XP_BG_TOP[1]) * t)
        b = int(_XP_BG_TOP[2] + (_XP_BG_BOT[2] - _XP_BG_TOP[2]) * t)
        strip.putpixel((0, y), (r, g, b))
    return strip.resize((w, h), Image.NEAREST).convert("RGBA")


def _xp_paste_avatar(base: Image.Image, av, cx: int, cy: int, radius: int) -> None:
    d = radius * 2
    if av:
        av_sq = av.resize((d, d), Image.LANCZOS).convert("RGBA")
    else:
        av_sq = Image.new("RGBA", (d, d), (140, 100, 40, 255))
    mask = Image.new("L", (d, d), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d, d), fill=255)
    base.paste(av_sq, (cx - radius, cy - radius), mask)


def gerar_imagem_rank_xp(
    dados: list,
    titulo_tipo: str,
    subtitulo: str,
    page: int,
    total_pages: int,
) -> io.BytesIO:
    n_users = len(dados)
    total_h = _XP_HEADER_H + n_users * (_XP_CARD_H + _XP_CARD_GAP) + _XP_FOOTER_H + _XP_PADDING

    img = _xp_gradient_bg(_XP_W, total_h)
    draw = ImageDraw.Draw(img, "RGBA")

    for y in range(6):
        alpha = 220 - y * 30
        draw.line([(0, y), (_XP_W, y)], fill=_XP_AMBER + (alpha,))

    draw.ellipse((_XP_W - 180, -80, _XP_W + 20, 120), fill=(255, 180, 40, 18))
    draw.ellipse((-80, total_h - 160, 120, total_h + 40), fill=(220, 140, 20, 18))

    f_title = _xp_font(34)
    f_subtitle = _xp_font(17, bold=False)
    f_badge = _xp_font(13)

    draw.text((_XP_W // 2, 30), "RANKING DE XP", font=f_title, fill=_XP_AMBER, anchor="mm")

    badge_w, badge_h = 100, 26
    bx = _XP_W // 2 - badge_w // 2
    by = 55
    draw.rounded_rectangle([bx, by, bx + badge_w, by + badge_h], radius=13, fill=_XP_AMBER + (200,))
    draw.text((_XP_W // 2, by + badge_h // 2), titulo_tipo, font=f_badge, fill=_XP_WHITE, anchor="mm")

    draw.text((_XP_W // 2, 94), subtitulo, font=f_subtitle, fill=_XP_GOLD, anchor="mm")
    draw.line([(_XP_PADDING, _XP_HEADER_H - 8), (_XP_W - _XP_PADDING, _XP_HEADER_H - 8)], fill=_XP_AMBER + (80,), width=1)

    f_pos = _xp_font(24)
    f_name = _xp_font(20)
    f_xp = _xp_font(17, bold=False)
    f_xp2 = _xp_font(15)

    start_rank = (page - 1) * 5

    for i, user in enumerate(dados):
        rank = start_rank + i + 1
        ci = min(i, 4)
        rank_col = _XP_RANK_COLORS[ci]
        card_bg = _XP_CARD_BG[ci]

        y0 = _XP_HEADER_H + i * (_XP_CARD_H + _XP_CARD_GAP) + _XP_PADDING // 2
        y1 = y0 + _XP_CARD_H
        cx = _XP_PADDING
        cx2 = _XP_W - _XP_PADDING

        card_layer = Image.new("RGBA", (_XP_W, total_h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card_layer, "RGBA")
        cd.rounded_rectangle([cx, y0, cx2, y1], radius=14, fill=card_bg, outline=rank_col + (160,), width=2)
        img = Image.alpha_composite(img, card_layer)
        draw = ImageDraw.Draw(img, "RGBA")

        mid_y = y0 + _XP_CARD_H // 2

        badge_r = 22
        bx_c = _XP_PADDING + 10 + badge_r
        draw.ellipse([bx_c - badge_r, mid_y - badge_r, bx_c + badge_r, mid_y + badge_r],
                     fill=rank_col, outline=_XP_WHITE + (60,), width=1)
        pos_str = str(rank)
        draw.text((bx_c + 1, mid_y + 1), pos_str, font=f_pos, fill=(0, 0, 0, 120), anchor="mm")
        draw.text((bx_c, mid_y), pos_str, font=f_pos, fill=_XP_DARK_TEXT, anchor="mm")

        av_cx = bx_c + badge_r + 10 + _XP_AVATAR_R + 4
        _xp_paste_avatar(img, user.get("avatar"), av_cx, mid_y, _XP_AVATAR_R)
        draw = ImageDraw.Draw(img, "RGBA")
        draw.ellipse([av_cx - _XP_AVATAR_R, mid_y - _XP_AVATAR_R,
                      av_cx + _XP_AVATAR_R, mid_y + _XP_AVATAR_R],
                     outline=rank_col + (200,), width=2)

        text_x = av_cx + _XP_AVATAR_R + 16
        name = (user.get("display_name") or "Desconhecido")[:22]
        total_xp = user.get("total_xp", 0)
        level = user.get("level", 0)
        draw.text((text_x, mid_y - 13), name, font=f_name, fill=_XP_WHITE)
        draw.text((text_x, mid_y + 10), f"Nível {level} • {total_xp:,} XP", font=f_xp, fill=_XP_AMBER)

        max_xp = dados[0].get("total_xp", 1) if dados else 1
        pct = total_xp / max_xp if max_xp > 0 else 0
        bar_x0 = _XP_W - _XP_PADDING - 190
        bar_x1 = _XP_W - _XP_PADDING - 16
        bar_y0 = mid_y - 7
        bar_y1 = mid_y + 7
        fill_w = max(6, int((bar_x1 - bar_x0) * pct))
        draw.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=6, fill=(60, 40, 10, 180))
        draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + fill_w, bar_y1], radius=6, fill=rank_col + (200,))
        draw.text((bar_x1 + 6, mid_y), f"{round(pct * 100)}%", font=f_xp2, fill=_XP_GOLD, anchor="lm")

    f_footer = _xp_font(15, bold=False)
    footer_y = _XP_HEADER_H + n_users * (_XP_CARD_H + _XP_CARD_GAP) + _XP_PADDING // 2 + 16
    draw.line([(_XP_PADDING, footer_y - 6), (_XP_W - _XP_PADDING, footer_y - 6)], fill=_XP_AMBER + (60,), width=1)
    draw.text((_XP_W // 2, footer_y + 8), f"Crystal Bot  •  Página {page}/{total_pages}",
              font=f_footer, fill=_XP_GOLD, anchor="mm")

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


async def _xp_rank_enriquecer(bot: commands.Bot, docs: list) -> list:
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


class RankXPView(CrystalView):
    def __init__(self, cog: "XP", ctx: commands.Context, todos_docs: list,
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
        dados = await _xp_rank_enriquecer(self.cog.bot, self._page_docs())
        buf = await asyncio.get_event_loop().run_in_executor(
            None, gerar_imagem_rank_xp,
            dados, self.titulo_tipo, self.subtitulo, self.page, self.total_pages,
        )
        file = discord.File(buf, filename="rank_xp.png")
        embed = discord.Embed(color=COR_XP)
        embed.set_image(url="attachment://rank_xp.png")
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


class XP(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.cooldown = {}

    def calculate_level(self, total_xp: int):
        level = total_xp // 1000
        xp_remaining = total_xp % 1000
        return level, xp_remaining

    # =========================
    # EVENTO XP
    # =========================
    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return

        guild_id = message.guild.id
        cfg = await cached_find_one(xp_config, {"guild_id": guild_id}, ttl=20)

        if cfg and cfg.get("system_enabled") is False:
            return

        now = time.time()
        uid = message.author.id

        if uid not in self.cooldown or now - self.cooldown[uid] >= 60:
            user_data = await xp_users.find_one({"guild_id": guild_id, "user_id": uid})

            if not user_data:
                user_data = {"guild_id": guild_id, "user_id": uid, "total_xp": 0}
                await xp_users.insert_one(user_data)

            xp_gain = random.randint(15, 25)
            total_xp = user_data.get("total_xp", 0) + xp_gain

            old_level, _ = self.calculate_level(user_data.get("total_xp", 0))
            new_level, _ = self.calculate_level(total_xp)

            await xp_users.update_one(
                {"guild_id": guild_id, "user_id": uid},
                {"$set": {"total_xp": total_xp}}
            )

            if new_level > old_level:
                self.bot.dispatch("crystal_flow_levelup", message.guild, message.author, new_level)
                if not (cfg and cfg.get("levelup_enabled") is False):
                    target_channel = message.channel
                    if cfg and cfg.get("levelup_channel_id"):
                        ch = message.guild.get_channel(cfg["levelup_channel_id"])
                        if ch:
                            target_channel = ch

                    mode = (cfg or {}).get("mode", "text") if cfg else "text"

                    def _xp_apply(text):
                        return (
                            text
                            .replace("{user}", message.author.mention)
                            .replace("{user.name}", message.author.display_name)
                            .replace("{level}", str(new_level))
                            .replace("{guild}", message.guild.name)
                        )

                    send_text = None
                    send_embed = None

                    if mode in ("text", "both") and cfg and cfg.get("levelup_message"):
                        send_text = _xp_apply(cfg["levelup_message"])

                    if mode in ("embed", "both") and cfg and cfg.get("embed"):
                        ecfg = cfg["embed"]
                        color_str = (ecfg.get("color") or "#f59e0b").lstrip("#")
                        try:
                            color = int(color_str, 16)
                        except ValueError:
                            color = 0xf59e0b
                        e = discord.Embed(color=color)
                        if ecfg.get("title"):       e.title       = _xp_apply(ecfg["title"])
                        if ecfg.get("description"): e.description = _xp_apply(ecfg["description"])
                        if ecfg.get("footer"):      e.set_footer(text=_xp_apply(ecfg["footer"]))
                        thumb = ecfg.get("thumbnail", "")
                        if thumb == "user_avatar":
                            e.set_thumbnail(url=str(message.author.display_avatar.url))
                        elif thumb == "guild_icon" and message.guild.icon:
                            e.set_thumbnail(url=str(message.guild.icon.url))
                        if ecfg.get("image"):       e.set_image(url=ecfg["image"])
                        for field in (ecfg.get("fields") or []):
                            fname  = _xp_apply(field.get("name") or "\u200b")
                            fvalue = _xp_apply(field.get("value") or "\u200b")
                            e.add_field(name=fname, value=fvalue, inline=bool(field.get("inline", False)))
                        send_embed = e

                    if send_text or send_embed:
                        await target_channel.send(content=send_text, embed=send_embed)
                    else:
                        default_embed = discord.Embed(
                            title="🎉 Subiu de Nível!",
                            description=f"{message.author.mention} chegou ao **Nível {new_level}**! 🏆",
                            color=COR_XP,
                        )
                        default_embed.set_thumbnail(url=message.author.display_avatar.url)
                        await target_channel.send(embed=default_embed)

                role_data = await xp_level_roles.find_one({"guild_id": guild_id, "level": new_level})
                if role_data:
                    role = message.guild.get_role(role_data["role_id"])
                    if role:
                        await message.author.add_roles(role)

            self.cooldown[uid] = now

    # =========================
    # GRUPO: XP
    # =========================
    @commands.hybrid_group(
        name="xp",
        description="「 XP 」Comandos de experiência",
        aliases=["nivel", "exp"],
        invoke_without_command=True
    )
    @not_banned()
    async def xp_group(self, ctx: commands.Context):
        embed = discord.Embed(
            title="⭐ Comandos de XP",
            description=(
                "`/xp ver` — Ver seu nível e XP\n"
                "`/xp rank` — Ver o ranking do servidor\n"
                "`/xp cargo` — Definir cargo para nível (Admin)\n"
                "`/xp editar` — Editar XP de um usuário (Admin)\n"
            ),
            color=COR_XP
        )
        await ctx.reply(embed=embed, mention_author=False)

    @xp_group.command(name="ver", description="「 XP 」Ver seu nível e XP", aliases=["show", "status", "level"])
    @not_banned()
    @app_commands.describe(membro="Veja o xp de outro usuário!")
    async def xp_ver(self, ctx, membro: discord.Member = None):
        membro = membro or ctx.author

        user_data = await xp_users.find_one({"guild_id": ctx.guild.id, "user_id": membro.id})

        if not user_data:
            await xp_users.insert_one({"guild_id": ctx.guild.id, "user_id": membro.id, "total_xp": 0})
            total_xp = 0
        else:
            total_xp = user_data.get("total_xp", 0)

        level, xp = self.calculate_level(total_xp)
        xp_proximo = 1000 - xp
        barra_cheia = int((xp / 1000) * 10)
        barra = "█" * barra_cheia + "░" * (10 - barra_cheia)

        embed = discord.Embed(
            title=f"📊 XP de {membro.display_name}",
            color=COR_XP
        )
        embed.add_field(name="⭐ Nível", value=f"**{level}**", inline=True)
        embed.add_field(name="✨ XP Total", value=f"**{total_xp:,}**", inline=True)
        embed.add_field(name="📈 Progresso", value=f"`{barra}` {xp}/1000\n*Faltam {xp_proximo} XP para o próximo nível*", inline=False)
        embed.set_thumbnail(url=membro.display_avatar.url)
        await ctx.reply(embed=embed, mention_author=False)

    @xp_group.command(name="rank", description="「 XP 」Ver o ranking de XP do servidor", aliases=["leaderboard", "top", "ranking"])
    @not_banned()
    @commands.guild_only()
    async def xp_rank(self, ctx: commands.Context):
        await ctx.defer()

        cursor = xp_users.find({"guild_id": ctx.guild.id}).sort("total_xp", -1).limit(50)
        raw_docs = await cursor.to_list(length=50)

        # Só filtra por "ainda está no servidor" quando o cache de membros está completo.
        # Com o cache parcial (gateway compacto / sem chunk) o filtro apagava TODO o ranking.
        _cache = ctx.guild.members
        _total = ctx.guild.member_count or 0
        member_ids = {m.id for m in _cache} if _total and len(_cache) >= _total * 0.9 else None
        todos_docs = []
        for doc in raw_docs:
            if member_ids is not None and doc["user_id"] not in member_ids:
                continue
            total_xp = doc.get("total_xp", 0)
            level, _ = self.calculate_level(total_xp)
            todos_docs.append({**doc, "level": level})

        if not todos_docs:
            return await ctx.reply("❌ Ainda ninguém tem XP neste servidor.", mention_author=False)

        titulo_tipo = "SERVIDOR"
        subtitulo = ctx.guild.name

        total_pages = math.ceil(len(todos_docs) / 5)
        page = 1
        page_docs = todos_docs[:5]

        dados = await _xp_rank_enriquecer(self.bot, page_docs)

        buf = await asyncio.get_event_loop().run_in_executor(
            None, gerar_imagem_rank_xp,
            dados, titulo_tipo, subtitulo, page, total_pages,
        )

        file = discord.File(buf, filename="rank_xp.png")
        embed = discord.Embed(color=COR_XP)
        embed.set_image(url="attachment://rank_xp.png")

        view = RankXPView(self, ctx, todos_docs, page, total_pages, titulo_tipo, subtitulo)

        if total_pages <= 1:
            await ctx.send(embed=embed, file=file)
        else:
            await ctx.send(embed=embed, file=file, view=view)

    @xp_group.command(name="cargo", description="「 XP 」Define cargo para ser entregue ao atingir um nível", aliases=["role", "setrole", "nivel_cargo"])
    @commands.has_permissions(administrator=True)
    @not_banned()
    @app_commands.describe(nivel="Selecione o nível em que o cargo será entregue", cargo="Selecione o cargo que será entregue")
    async def xp_cargo(self, ctx, nivel: int, cargo: discord.Role):
        await xp_level_roles.update_one(
            {"guild_id": ctx.guild.id, "level": nivel},
            {"$set": {"role_id": cargo.id}},
            upsert=True
        )

        embed = discord.Embed(
            title="✅ Cargo de Nível Definido",
            description=f"O cargo {cargo.mention} será entregue ao atingir o **Nível {nivel}**.",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @xp_group.command(name="editar", description="「 XP 」Edita o XP de um usuário", aliases=["edit", "set", "alterar"])
    @commands.has_permissions(administrator=True)
    @not_banned()
    @app_commands.describe(membro="Usuário em que o XP será alterado!", acao="Selecione a ação", quantidade="Selecione a quantidade de XP")
    async def xp_editar(self, ctx, membro: discord.Member, acao: Literal["adicionar", "remover", "definir"], quantidade: int):
        filtro = {"guild_id": ctx.guild.id, "user_id": membro.id}

        user_data = await xp_users.find_one(filtro)
        if not user_data:
            user_data = {"guild_id": ctx.guild.id, "user_id": membro.id, "total_xp": 0}
            await xp_users.insert_one(user_data)

        total_xp = user_data.get("total_xp", 0)

        if acao == "definir":
            total_xp = max(0, quantidade)
        elif acao == "adicionar":
            total_xp = max(0, total_xp + quantidade)
        elif acao == "remover":
            total_xp = max(0, total_xp - quantidade)

        await xp_users.update_one(filtro, {"$set": {"total_xp": total_xp}})

        level, xp = self.calculate_level(total_xp)

        embed = discord.Embed(
            title="✅ XP Atualizado",
            description=f"{membro.mention} agora está no **Nível {level}** com {xp} XP ({total_xp:,} total).",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed, mention_author=False)

async def setup(bot):
    await bot.add_cog(XP(bot))
