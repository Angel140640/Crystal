import os
import json
import hmac
import hashlib
import time
import asyncio
import instancia
import discord
from discord.ext import commands, tasks
from discord import app_commands
from aiohttp import web
from datetime import datetime, timezone
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from utils.ban_decorator import not_banned

from utils.db import db, users, economy

VOTE_COOLDOWN_SECONDS = 12 * 60 * 60
VOTES_PER_VIP = 14                       # a cada 14 votos -> VIP
VOTE_VIP_DAYS = 7
VOTE_VIP_SECONDS = VOTE_VIP_DAYS * 24 * 60 * 60
VOTE_REWARD_RUBIS = 7_500                # demais votos -> rubis
TOPGG_AUTH = (os.getenv("TOPGG_AUTH") or "").strip() or None


def verify_request(raw: bytes, headers) -> bool:
    """Aceita webhooks v1 (assinatura HMAC no x-topgg-signature) e v0 (Authorization)."""
    if not TOPGG_AUTH:
        return False

    sig_header = headers.get("x-topgg-signature")
    if sig_header:
        try:
            parts = dict(p.strip().split("=", 1) for p in sig_header.split(","))
            t, v1 = parts["t"], parts["v1"]
        except (ValueError, KeyError):
            return False
        expected = hmac.new(
            TOPGG_AUTH.encode(), f"{t}.".encode() + raw, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected.encode(), v1.encode())

    auth = headers.get("Authorization")
    return bool(auth) and hmac.compare_digest(auth.encode(), TOPGG_AUTH.encode())


def fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def vote_url(bot_id: int) -> str:
    return f"https://top.gg/bot/{bot_id}/vote"


def page_url(bot_id: int) -> str:
    return f"https://top.gg/bot/{bot_id}"


def progress_bar(n: int) -> str:
    n = max(0, min(n, VOTES_PER_VIP))
    return "▰" * n + "▱" * (VOTES_PER_VIP - n)


# ──────────────────────────────────────────────────────────────
#  Botões da DM (persistentes: sobrevivem a reinício do bot)
# ──────────────────────────────────────────────────────────────

class RemindButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"topgg:remind:(?P<uid>\d+):(?P<opt>sim|nao)",
):
    def __init__(self, uid: int, opt: str):
        sim = opt == "sim"
        super().__init__(
            discord.ui.Button(
                label="Sim, me lembre! ⏰" if sim else "Agora não",
                style=discord.ButtonStyle.success if sim else discord.ButtonStyle.secondary,
                custom_id=f"topgg:remind:{uid}:{opt}",
            )
        )
        self.uid = uid
        self.opt = opt

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["uid"]), match["opt"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.uid

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("TopGGRewards")
        if cog is None:
            return await interaction.response.send_message("❌ Indisponível no momento, tente mais tarde.", ephemeral=True)

        quer = self.opt == "sim"
        await cog.set_reminder(self.uid, quer)
        texto = (
            "⏰ Fechado! Eu te aviso aqui na DM quando você puder votar de novo."
            if quer
            else "👍 Tranquilo, não vou te lembrar dessa vez."
        )
        base = interaction.message.content if interaction.message else ""
        await interaction.response.edit_message(content=f"{base}\n\n{texto}", view=None)


def remind_view(user_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(RemindButton(user_id, "sim"))
    view.add_item(RemindButton(user_id, "nao"))
    return view


def link_button_view(url: str, label: str = "Votar agora") -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label=label, url=url, emoji="<:Web:1528458154373943316>"))
    return view


# ──────────────────────────────────────────────────────────────
#  Views dos comandos
# ──────────────────────────────────────────────────────────────

class VotarView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, user: discord.abc.User, doc: dict | None):
        super().__init__(timeout=None)
        doc = doc or {}

        container = discord.ui.Container(accent_color=discord.Color.from_str("#a78bfa"))

        thumbnail = discord.ui.Thumbnail(media=user.display_avatar.url)
        section = discord.ui.Section(accessory=thumbnail)
        section.add_item(discord.ui.TextDisplay("# <:Caixa:1528458030482722976> Vote na Crystal"))
        container.add_item(section)

        cycle = doc.get("cycle_votes", 0)
        total = doc.get("total_votes", 0)

        descricao = (
            "<:Star:1528458104696475768> Vote na Crystal e ganhe **recompensas** por isso!\n"
            f"<:Starcard:1528458152893350049> Cada voto vale **{fmt(VOTE_REWARD_RUBIS)} Rubis**.\n"
            f"<:Caixa:1528458030482722976> A cada **{VOTES_PER_VIP} votos** você ganha "
            f"**{VOTE_VIP_DAYS} dias de VIP** no lugar dos rubis!\n"
            "<:Star:1528458104696475768> Você pode votar a cada **12 horas**.\n\n"
            f"**Seu progresso para o VIP:** {progress_bar(cycle)} `{cycle}/{VOTES_PER_VIP}`"
        )
        container.add_item(discord.ui.TextDisplay(descricao))
        if total:
            container.add_item(discord.ui.TextDisplay(f"-# Total de votos seus: {total}"))

        last_vote = doc.get("last_vote_at") or doc.get("first_vote_at", 0)
        restante = VOTE_COOLDOWN_SECONDS - (int(time.time()) - last_vote)
        if last_vote and restante > 0:
            container.add_item(discord.ui.Separator())
            container.add_item(
                discord.ui.TextDisplay(
                    f"-# <:Star:1528458104696475768> Você poderá fazer um novo voto em "
                    f"{restante // 3600}h {(restante % 3600) // 60}min"
                )
            )

        action_row = discord.ui.ActionRow()
        action_row.add_item(
            discord.ui.Button(
                label="Vote em mim",
                url=vote_url(bot.user.id),
                emoji="<:Web:1528458154373943316>",
            )
        )
        container.add_item(action_row)

        self.add_item(container)


class LinkView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot):
        super().__init__(timeout=None)
        container = discord.ui.Container(accent_color=discord.Color.from_str("#a78bfa"))
        container.add_item(discord.ui.TextDisplay("# <:Web:1528458154373943316> Crystal no Top.gg"))
        container.add_item(
            discord.ui.TextDisplay(
                "<:Star:1528458104696475768> Veja a página da Crystal no Top.gg, "
                "leia avaliações e acompanhe o bot por lá!"
            )
        )
        row = discord.ui.ActionRow()
        row.add_item(
            discord.ui.Button(
                label="Abrir página no Top.gg",
                url=page_url(bot.user.id),
                emoji="<:Web:1528458154373943316>",
            )
        )
        container.add_item(row)
        self.add_item(container)


class RankingView(discord.ui.LayoutView):
    def __init__(self, top: list[dict], my_rank: int | None, my_total: int):
        super().__init__(timeout=None)
        container = discord.ui.Container(accent_color=discord.Color.from_str("#a78bfa"))
        container.add_item(discord.ui.TextDisplay("# 🏆 Ranking de votos da Crystal"))

        medalhas = {1: "🥇", 2: "🥈", 3: "🥉"}
        if top:
            linhas = [
                f"{medalhas.get(i, f'`#{i}`')} <@{d['user_id']}> — **{d['total_votes']}** voto(s)"
                for i, d in enumerate(top, start=1)
            ]
            container.add_item(discord.ui.TextDisplay("\n".join(linhas)))
        else:
            container.add_item(discord.ui.TextDisplay("Ninguém votou ainda. Seja o primeiro! 💜"))

        container.add_item(discord.ui.Separator())
        if my_rank:
            container.add_item(discord.ui.TextDisplay(f"-# Sua posição: #{my_rank} com {my_total} voto(s)"))
        else:
            container.add_item(discord.ui.TextDisplay("-# Você ainda não votou. Use `/topgg votar`!"))
        self.add_item(container)


# ──────────────────────────────────────────────────────────────
#  Cog
# ──────────────────────────────────────────────────────────────

class TopGGRewards(commands.Cog):
    """「 Top.gg 」Recompensas automáticas para quem vota na Crystal no Top.gg."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.votes = db["topgg_votes"]
        self.vote_ids = db["topgg_vote_ids"]  # evita contar o mesmo voto duas vezes
        self.vote_log = db["topgg_vote_log"]  # histórico de quem votou (painel admin)
        self.webhook_port = instancia.CFG["porta_topgg"]
        self._runner: web.AppRunner | None = None
        self._webhook_task: asyncio.Task | None = None

    async def cog_load(self):
        if not TOPGG_AUTH:
            print("⚠️ TOPGG_AUTH não definido no .env — webhook do Top.gg vai recusar tudo por segurança.")
        self.bot.add_dynamic_items(RemindButton)
        try:
            # ids de voto expiram sozinhos depois de 7 dias
            await self.vote_ids.create_index("created_at", expireAfterSeconds=7 * 24 * 3600)
            await self.vote_log.create_index([("ts", -1)])
            await self.vote_log.create_index("user_id")
        except Exception as e:
            print(f"⚠️ Não consegui criar o índice de topgg_vote_ids: {e}")
        self._webhook_task = asyncio.create_task(self.start_webhook())
        self.reminder_loop.start()

    async def cog_unload(self):
        self.reminder_loop.cancel()
        self.bot.remove_dynamic_items(RemindButton)
        if self._webhook_task:
            self._webhook_task.cancel()
        if self._runner:
            await self._runner.cleanup()

    # ── webhook ─────────────────────────────────────────────

    async def start_webhook(self):
        try:
            app = web.Application()
            app.router.add_post("/topgg", self.handle_vote)

            self._runner = web.AppRunner(app)
            await self._runner.setup()

            site = web.TCPSite(self._runner, "0.0.0.0", self.webhook_port)
            await site.start()

            print(f"✅ Webhook do Top.gg ativo na porta {self.webhook_port}.")
        except Exception as e:
            print(f"❌ Erro ao iniciar webhook do Top.gg: {e}")

    def build_vote_dm(self, vip: bool, cycle: int, test: bool = False) -> str:
        texto = "🧪 **[TESTE do Top.gg]**\n\n" if test else ""
        texto += (
            "🎉 **Obrigado por votar na Crystal ★!**\n"
            "Cada voto seu ajuda a Crystal a crescer cada vez mais 💜\n\n"
        )
        if vip:
            texto += (
                f"👑 Esse foi o seu **{VOTES_PER_VIP}º voto**: você ganhou **{VOTE_VIP_DAYS} dias de VIP**! "
                "Seu contador de votos recomeçou do zero.\n\n"
            )
        else:
            falta = VOTES_PER_VIP - cycle
            texto += (
                f"💎 Você recebeu **{fmt(VOTE_REWARD_RUBIS)} Rubis**!\n"
                f"📊 Progresso para o VIP: **{cycle}/{VOTES_PER_VIP}** (faltam {falta} voto(s))\n\n"
            )
        texto += "⏰ Quer ser **lembrado de votar novamente** quando passarem as 12 horas?"
        return texto

    async def handle_vote(self, request: web.Request):
        raw_body = await request.read()
        if not verify_request(raw_body, request.headers):
            return web.Response(status=401, text="Não autorizado.")

        try:
            data = json.loads(raw_body)
        except Exception:
            return web.Response(status=400, text="Corpo inválido.")
        if not isinstance(data, dict):
            return web.Response(status=400, text="Corpo inválido.")

        tipo = data.get("type")
        payload = data.get("data")
        if isinstance(payload, dict):
            # webhook v1: {"type": "vote.create" | "webhook.test", "data": {"user": {"platform_id": ...}}}
            if tipo not in ("vote.create", "webhook.test"):
                return web.Response(text="OK")  # evento que não usamos
            raw_user = (payload.get("user") or {}).get("platform_id")
            is_test = tipo == "webhook.test"
            vote_key = str(payload["id"]) if payload.get("id") else None
        else:
            # webhook legado (v0): {"user": "<id>", "type": "upvote" | "test"}
            raw_user = data.get("user")
            is_test = tipo == "test"
            vote_key = None

        if not raw_user:
            return web.Response(status=400, text="Usuário ausente.")

        try:
            user_id = int(raw_user)
        except (TypeError, ValueError):
            return web.Response(status=400, text="ID de usuário inválido.")

        # "Send Test" do painel do Top.gg: só manda a DM de exemplo, sem dar recompensa
        if is_test:
            doc = await self.votes.find_one({"user_id": user_id}) or {}
            if doc.get("notify", True):
                await self.send_dm(
                    user_id,
                    self.build_vote_dm(vip=False, cycle=3, test=True),
                    view=remind_view(user_id),
                )
            return web.Response(text="OK")

        now = int(time.time())

        # O mesmo voto pode chegar mais de uma vez (2 webhooks, 2 processos, retentativas).
        # O id do voto é gravado como _id único: quem chegar depois é ignorado.
        if not vote_key:
            vote_key = f"v0:{user_id}:{now // 120}"  # webhook antigo não manda id
        try:
            await self.vote_ids.insert_one({"_id": vote_key, "created_at": datetime.now(timezone.utc)})
        except DuplicateKeyError:
            return web.Response(text="OK")

        doc = await self.votes.find_one_and_update(
            {"user_id": user_id},
            {
                "$inc": {"total_votes": 1, "cycle_votes": 1},
                "$set": {"last_vote_at": now},
                "$setOnInsert": {"first_vote_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        cycle = doc["cycle_votes"]

        if cycle >= VOTES_PER_VIP:
            # voto de VIP: 7 dias de VIP (no lugar dos rubis) e o contador zera
            atual = await users.find_one({"user_id": user_id})
            premium_atual = atual.get("premium_until", 0) if atual else 0
            base = max(premium_atual, now)
            await users.update_one(
                {"user_id": user_id},
                {"$set": {"premium_until": base + VOTE_VIP_SECONDS}},
                upsert=True,
            )
            await self.votes.update_one({"user_id": user_id}, {"$set": {"cycle_votes": 0}})
            vip = True
        else:
            await economy.update_one(
                {"user_id": user_id},
                {"$inc": {"wallet": VOTE_REWARD_RUBIS}},
                upsert=True,
            )
            vip = False

        # histórico do voto (aparece em admin.crystalbot.xyz → Votos); nunca derruba o webhook
        try:
            await self.vote_log.insert_one({
                "user_id": user_id,
                "ts": now,
                "bot_id": self.bot.user.id if self.bot.user else None,
                "bot_name": str(self.bot.user) if self.bot.user else None,
                "vote_key": vote_key,
                "total_votes": doc.get("total_votes", 0),
                "cycle": VOTES_PER_VIP if vip else cycle,
                "reward": "vip" if vip else "rubis",
                "rubis": 0 if vip else VOTE_REWARD_RUBIS,
                "vip_dias": VOTE_VIP_DAYS if vip else 0,
                "weekend": bool((payload or {}).get("is_weekend")) if isinstance(payload, dict) else False,
            })
        except Exception as e:
            print(f"⚠️ Não consegui gravar o histórico do voto: {e}")

        if doc.get("notify", True):
            await self.send_dm(
                user_id,
                self.build_vote_dm(vip=vip, cycle=cycle),
                view=remind_view(user_id),
            )
        return web.Response(text="OK")

    async def send_dm(self, user_id: int, message: str, view: discord.ui.View | None = None):
        try:
            user = await self.bot.fetch_user(user_id)
            await user.send(message, view=view) if view else await user.send(message)
        except discord.HTTPException:
            pass

    # ── lembretes ───────────────────────────────────────────

    async def set_reminder(self, user_id: int, enabled: bool):
        if not enabled:
            await self.votes.update_one({"user_id": user_id}, {"$set": {"remind": False}})
            return
        doc = await self.votes.find_one({"user_id": user_id}) or {}
        base = doc.get("last_vote_at") or int(time.time())
        await self.votes.update_one(
            {"user_id": user_id},
            {"$set": {
                "remind": True,
                "remind_at": base + VOTE_COOLDOWN_SECONDS,
                "remind_bot": self.bot.user.id,
            }},
            upsert=True,
        )

    @tasks.loop(seconds=60)
    async def reminder_loop(self):
        now = int(time.time())
        query = {"remind": True, "remind_at": {"$lte": now}, "remind_bot": self.bot.user.id}
        due = await self.votes.find(query).limit(50).to_list(length=50)
        for doc in due:
            await self.votes.update_one({"user_id": doc["user_id"]}, {"$set": {"remind": False}})
            await self.send_dm(
                doc["user_id"],
                "⏰ **Já pode votar na Crystal de novo!** Cada voto ajuda a Crystal a crescer 💜",
                view=link_button_view(vote_url(self.bot.user.id)),
            )

    @reminder_loop.before_loop
    async def _before_reminder_loop(self):
        await self.bot.wait_until_ready()

    # ── comandos ────────────────────────────────────────────

    async def _send_votar(self, ctx: commands.Context):
        doc = await self.votes.find_one({"user_id": ctx.author.id})
        await ctx.reply(view=VotarView(self.bot, ctx.author, doc), mention_author=False)

    @commands.hybrid_group(
        name="topgg",
        description="「 Top.gg 」Vote na Crystal e receba recompensas!",
        invoke_without_command=True,
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def topgg(self, ctx: commands.Context):
        await self._send_votar(ctx)

    @topgg.command(name="votar", description="「 Top.gg 」Redireciona para o link de voto", aliases=["vote", "upvote"])
    @not_banned()
    async def topgg_votar(self, ctx: commands.Context):
        await self._send_votar(ctx)

    @topgg.command(name="ranking", description="「 Top.gg 」Maiores votadores da Crystal", aliases=["rank", "top"])
    @not_banned()
    async def topgg_ranking(self, ctx: commands.Context):
        top = await self.votes.find({"total_votes": {"$gt": 0}}).sort("total_votes", -1).limit(10).to_list(length=10)

        meu = await self.votes.find_one({"user_id": ctx.author.id})
        meu_total = (meu or {}).get("total_votes", 0)
        meu_rank = None
        if meu_total > 0:
            meu_rank = await self.votes.count_documents({"total_votes": {"$gt": meu_total}}) + 1

        await ctx.reply(
            view=RankingView(top, meu_rank, meu_total),
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @topgg.command(name="link", description="「 Top.gg 」Redireciona para a página da Crystal no Top.gg")
    @not_banned()
    async def topgg_link(self, ctx: commands.Context):
        await ctx.reply(view=LinkView(self.bot), mention_author=False)

    @topgg.command(
        name="notificações",
        description="「 Top.gg 」Ativa/desativa as notificações de voto na sua DM",
        aliases=["notificacoes", "notifs"],
    )
    @not_banned()
    async def topgg_notificacoes(self, ctx: commands.Context):
        doc = await self.votes.find_one({"user_id": ctx.author.id})
        novo = not (doc.get("notify", True) if doc else True)
        await self.votes.update_one({"user_id": ctx.author.id}, {"$set": {"notify": novo}}, upsert=True)

        if novo:
            msg = "🔔 Notificações de voto **ativadas**! Vou te avisar na DM sempre que seu voto for contabilizado."
        else:
            msg = ("🔕 Notificações de voto **desativadas**. Você continua recebendo as recompensas, "
                   "só não vou te mandar DM.")
        await ctx.reply(msg, mention_author=False, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(TopGGRewards(bot))
