import os
import time
import asyncio
import discord
from discord.ext import commands
from discord import app_commands
import aiohttp
from aiohttp import web
from utils.ban_decorator import not_banned

from utils.db import db, users

VOTE_COOLDOWN_SECONDS = 12 * 60 * 60
VOTE_VIP_DAYS_SECONDS = 3 * 24 * 60 * 60
VOTE_REWARD_RUBIS = 50_000
TOPGG_AUTH = os.getenv("TOPGG_AUTH")


class VotarView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, user: discord.abc.User, already_voted: dict | None):
        super().__init__(timeout=None)

        container = discord.ui.Container(accent_color=discord.Color.from_str("#a78bfa"))

        thumbnail = discord.ui.Thumbnail(media=user.display_avatar.url)
        section = discord.ui.Section(accessory=thumbnail)
        section.add_item(discord.ui.TextDisplay("# <:Caixa:1528458030482722976> Vote na Crystal"))
        container.add_item(section)


        descricao = (
            "<:Star:1528458104696475768> Que tal votar na crystal e ganhar ** Recompensas ** por isso?!\n"
            "<:Starcard:1528458152893350049> Sim, votando em mim você pode ganhar ** recompensas ** listadas abaixoo\n "
            "<:Caixa:1528458030482722976> O primeiro voto e sempre ** especial **,\n como ** Recompensa ** iremos disponibilizar ** Vip 3 days ** para sua conta \n"
            f"<:Star:1528458104696475768> Você ganha {VOTE_REWARD_RUBIS:,} Rubis por cada voto! \n"
            "<:Star:1528458104696475768> Você pode votar a cada **12 horas** consecutivas!"
        ).replace(",", ".")
        container.add_item(discord.ui.TextDisplay(descricao))

        if already_voted:
            last_vote = already_voted.get("last_vote_at") or already_voted.get("first_vote_at", 0)
            restante = VOTE_COOLDOWN_SECONDS - (int(time.time()) - last_vote)
            if restante > 0:
                container.add_item(discord.ui.Separator())
                container.add_item(
                    discord.ui.TextDisplay(
                        f"-# <:Star:1528458104696475768> Você poderá fazer um novo voto em {restante // 3600}h {(restante % 3600) // 60}min"
                    )
                )

        action_row = discord.ui.ActionRow()
        action_row.add_item(
            discord.ui.Button(
                label="Vote em mim",
                url="https://top.gg/bot/1467485433289248952/vote",
                emoji="<:Web:1528458154373943316>",
            )
        )
        container.add_item(action_row)

        self.add_item(container)


class TopGGRewards(commands.Cog):
    """「 Top.gg 」Recompensas automáticas para quem vota na Crystal no Top.gg."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.votes = db["topgg_votes"]
        self.webhook_port = 5001
        self._runner: web.AppRunner | None = None
        self._webhook_task: asyncio.Task | None = None

    async def cog_load(self):
        if not TOPGG_AUTH:
            print("⚠️ TOPGG_AUTH não definido no .env — webhook do Top.gg vai recusar tudo por segurança.")
        self._webhook_task = asyncio.create_task(self.start_webhook())

    async def cog_unload(self):
        if self._webhook_task:
            self._webhook_task.cancel()
        if self._runner:
            await self._runner.cleanup()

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

    async def handle_vote(self, request: web.Request):
        auth_header = request.headers.get("Authorization")
        if not TOPGG_AUTH or auth_header != TOPGG_AUTH:
            return web.Response(status=401, text="Não autorizado.")

        try:
            data = await request.json()
        except Exception:
            return web.Response(status=400, text="Corpo inválido.")

        raw_user = data.get("user")
        if not raw_user:
            return web.Response(status=400, text="Usuário ausente.")

        try:
            user_id = int(raw_user)
        except (TypeError, ValueError):
            return web.Response(status=400, text="ID de usuário inválido.")

        already_voted = await self.votes.find_one({"user_id": user_id})

        if not already_voted:
            await self.votes.insert_one({"user_id": user_id, "first_vote_at": int(time.time())})

            atual = await users.find_one({"user_id": user_id})
            premium_atual = atual.get("premium_until", 0) if atual else 0
            base = max(premium_atual, int(time.time()))

            await users.update_one(
                {"user_id": user_id},
                {"$set": {"premium_until": base + VOTE_VIP_DAYS_SECONDS}},
                upsert=True,
            )

            message = "🎉Obrigado por votar na Crystal,  seu desempenho e surpreendente, alem disso você ganhou ** 3 days ** do ** vip ** um presentinho para voce 💜"
        else:
            await self.votes.update_one(
                {"user_id": user_id},
                {"$set": {"last_vote_at": int(time.time())}},
            )
            from utils.db import economy
            await economy.update_one(
                {"user_id": user_id},
                {"$inc": {"wallet": VOTE_REWARD_RUBIS}},
                upsert=True,
            )

            message = f"💎 Obrigado por votar novamente! Você recebeu **{VOTE_REWARD_RUBIS:,} Rubis**!".replace(",", ".")

        await self.send_dm(user_id, message)
        return web.Response(text="OK")

    async def send_dm(self, user_id: int, message: str):
        try:
            user = await self.bot.fetch_user(user_id)
            await user.send(message)
        except discord.HTTPException:
            pass

    @commands.hybrid_command(name="votar", description="「 Top.gg 」Vote na Crystal e receba recompensas!", aliases=["vote", "upvote"])
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def votar(self, ctx: commands.Context):
        already_voted = await self.votes.find_one({"user_id": ctx.author.id})
        view = VotarView(self.bot, ctx.author, already_voted)
        await ctx.reply(view=view, mention_author=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(TopGGRewards(bot))
