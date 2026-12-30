"""
Cog: VIP
Grupo: /vip <subcomando>
Substitui o antigo `/crystal vip`. Separa Premium PESSOAL (/vip status) de
Premium de SERVIDOR (/vip servidor ...).
"""
import time

import discord
from discord.ext import commands, tasks
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.vip_decorator import (
    is_premium,
    is_server_premium,
    count_servidores_premium_ativos,
    MAX_SERVIDORES_PREMIUM_POR_USUARIO,
)
from utils.db import users, config_servidores

COR_PRINCIPAL = discord.Color.gold()


def _fmt_restante(segundos: int) -> str:
    dias = segundos // 86400
    horas = (segundos % 86400) // 3600
    return f"{dias} dias e {horas}h"


class Vip(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.checar_premium_servidores.start()

    def cog_unload(self):
        self.checar_premium_servidores.cancel()

    # ─────────────────────────────────────────────────────────────
    # Loop: desativa premium de servidor cujo ativador não é mais premium.
    # Isso garante "premium do servidor enquanto o plano do usuário
    # estiver ativo" mesmo sem ninguém rodar um comando pra disparar a
    # checagem "ao vivo" feita em is_server_premium().
    # ─────────────────────────────────────────────────────────────
    @tasks.loop(minutes=30)
    async def checar_premium_servidores(self):
        agora = int(time.time())
        async for cfg in config_servidores.find({"premium_ativo": True}):
            ativado_por = cfg.get("premium_ativado_por")
            if not ativado_por:
                continue
            user = await users.find_one({"user_id": ativado_por})
            ainda_ativo = bool(user and user.get("premium_until", 0) > agora)
            if not ainda_ativo:
                await config_servidores.update_one(
                    {"guild_id": cfg["guild_id"]},
                    {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
                )

    @checar_premium_servidores.before_loop
    async def before_checar(self):
        await self.bot.wait_until_ready()

    # =========================
    # GRUPO: VIP
    # =========================
    @commands.hybrid_group(
        name="vip",
        description="「 Premium 」Gerencie seu Premium pessoal e de servidor",
        aliases=["premium"],
        invoke_without_command=True
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def vip(self, ctx: commands.Context):
        embed = discord.Embed(
            title="💎 Comandos VIP",
            description=(
                "`/vip status` — Veja o status do seu Premium pessoal\n"
                "`/vip servidor ativar` — Ativa o Premium neste servidor\n"
                "`/vip servidor remover` — Remove o Premium deste servidor\n"
                "`/vip servidor status` — Veja o status do Premium deste servidor\n"
            ),
            color=COR_PRINCIPAL
        )
        await ctx.reply(embed=embed, mention_author=False)

    @vip.command(name="status", description="「 Premium 」Veja o status do seu plano VIP pessoal", aliases=["ver", "meu"])
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def vip_status(self, ctx: commands.Context):
        data = await users.find_one({"user_id": ctx.author.id})

        if not data or data.get("premium_until", 0) < int(time.time()):
            return await ctx.reply("❌ Você não possui um plano **Premium** ativo.")

        restante = data["premium_until"] - int(time.time())
        qtd_servidores = await count_servidores_premium_ativos(ctx.author.id)

        embed = discord.Embed(
            title="💎 Status VIP",
            description=f"Seu **Premium** é válido por mais **{_fmt_restante(restante)}**.",
            color=COR_PRINCIPAL
        )
        embed.add_field(
            name="🖥️ Servidores com Premium ativo",
            value=f"`{qtd_servidores}/{MAX_SERVIDORES_PREMIUM_POR_USUARIO}`",
            inline=False,
        )
        await ctx.reply(embed=embed, mention_author=False)

    # =========================
    # GRUPO: VIP SERVIDOR
    # =========================
    @vip.group(
        name="servidor",
        description="「 Premium 」Ative o Premium neste servidor usando seu plano",
        aliases=["server", "guild"],
        invoke_without_command=True,
    )
    @not_banned()
    @commands.guild_only()
    async def vip_servidor(self, ctx: commands.Context):
        ativo = await is_server_premium(ctx.guild.id)
        status = "🟢 **Ativo**" if ativo else "🔴 **Inativo**"
        embed = discord.Embed(
            title="🖥️ Premium de Servidor",
            description=(
                f"Status neste servidor: {status}\n\n"
                "`/vip servidor ativar` — Ativa o Premium aqui (usa seu plano pessoal)\n"
                "`/vip servidor remover` — Desativa o Premium deste servidor\n"
                "`/vip servidor status` — Veja detalhes"
            ),
            color=COR_PRINCIPAL,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @vip_servidor.command(name="ativar", description="「 Premium 」Ativa o Premium neste servidor enquanto seu plano estiver ativo", aliases=["ativate", "on"])
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def vip_servidor_ativar(self, ctx: commands.Context):
        if not await is_premium(ctx.author.id):
            return await ctx.reply(
                "❌ Você precisa ter um plano **Premium pessoal** ativo para ativar o Premium de servidor.\n"
                "Veja `/vip status` ou adquira o Premium no nosso site.",
                ephemeral=True, mention_author=False,
            )

        cfg = await config_servidores.find_one({"guild_id": ctx.guild.id})
        if cfg and cfg.get("premium_ativo"):
            if cfg.get("premium_ativado_por") == ctx.author.id:
                return await ctx.reply("✅ Este servidor **já** está com o Premium ativado por você.", ephemeral=True, mention_author=False)
            return await ctx.reply("❌ Este servidor já tem o Premium ativado por outro usuário.", ephemeral=True, mention_author=False)

        qtd_atual = await count_servidores_premium_ativos(ctx.author.id)
        if qtd_atual >= MAX_SERVIDORES_PREMIUM_POR_USUARIO:
            return await ctx.reply(
                f"❌ Você já atingiu o limite de **{MAX_SERVIDORES_PREMIUM_POR_USUARIO} servidores** com Premium ativo.\n"
                "Remova o Premium de outro servidor com `/vip servidor remover` antes de ativar aqui.",
                ephemeral=True, mention_author=False,
            )

        await config_servidores.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {
                "premium_ativo": True,
                "premium_ativado_por": ctx.author.id,
                "premium_ativado_em": int(time.time()),
            }},
            upsert=True,
        )
        embed = discord.Embed(
            title="✅ Premium de Servidor Ativado!",
            description=(
                f"Este servidor agora tem o Premium ativo, cortesia de {ctx.author.mention}.\n"
                "Ele fica ativo enquanto o seu Premium pessoal estiver válido."
            ),
            color=discord.Color.green(),
        )
        await ctx.reply(embed=embed, mention_author=False)

    @vip_servidor.command(name="remover", description="「 Premium 」Remove o Premium deste servidor", aliases=["desativar", "off"])
    @not_banned()
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def vip_servidor_remover(self, ctx: commands.Context):
        cfg = await config_servidores.find_one({"guild_id": ctx.guild.id})
        if not cfg or not cfg.get("premium_ativo"):
            return await ctx.reply("❌ Este servidor não tem Premium ativo.", ephemeral=True, mention_author=False)

        if cfg.get("premium_ativado_por") != ctx.author.id and not ctx.author.guild_permissions.administrator:
            return await ctx.reply(
                "❌ Só quem ativou o Premium neste servidor (ou um administrador) pode removê-lo.",
                ephemeral=True, mention_author=False,
            )

        await config_servidores.update_one(
            {"guild_id": ctx.guild.id},
            {"$set": {"premium_ativo": False}, "$unset": {"premium_ativado_por": "", "premium_ativado_em": ""}},
        )
        await ctx.reply("✅ Premium de servidor removido.", mention_author=False)

    @vip_servidor.command(name="status", description="「 Premium 」Veja detalhes do Premium deste servidor")
    @not_banned()
    @commands.guild_only()
    async def vip_servidor_status(self, ctx: commands.Context):
        cfg = await config_servidores.find_one({"guild_id": ctx.guild.id})
        if not cfg or not cfg.get("premium_ativo"):
            return await ctx.reply("🔴 Este servidor **não** tem Premium ativo.", mention_author=False)

        ativo = await is_server_premium(ctx.guild.id)
        if not ativo:
            return await ctx.reply("🔴 Este servidor **não** tem Premium ativo (o plano de quem ativou expirou).", mention_author=False)

        ativador = ctx.guild.get_member(cfg.get("premium_ativado_por")) or f"`{cfg.get('premium_ativado_por')}`"
        embed = discord.Embed(
            title="🖥️ Premium de Servidor — Ativo",
            description=f"Ativado por: {ativador if isinstance(ativador, str) else ativador.mention}",
            color=COR_PRINCIPAL,
        )
        if cfg.get("premium_ativado_em"):
            embed.add_field(name="📅 Ativado em", value=f"<t:{cfg['premium_ativado_em']}:F>", inline=False)
        await ctx.reply(embed=embed, mention_author=False)


async def setup(bot):
    await bot.add_cog(Vip(bot))
