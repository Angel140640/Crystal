import time
import discord
from discord.ext import commands
from utils.db import banned_users, banned_servers, economy, perfil, users, devs
from utils.vip_decorator import desativar_servidores_premium_de
import asyncio

OWNER_ID = 1415163300546875492


class AdminCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_check(self, ctx: commands.Context):
        # O OWNER_ID sempre tem acesso, mesmo que não esteja cadastrado como dev no banco
        # (evita que ele fique trancado fora dos comandos por engano).
        if ctx.author.id == OWNER_ID:
            return True
        dev = await devs.find_one({"user_id": ctx.author.id})
        return dev is not None

    # =========================
    # GRUPO: CMDADMIN (prefix only)
    # =========================

    @commands.group(
        name="cmdadmin",
        invoke_without_command=True
    )
    async def cmdadmin(self, ctx: commands.Context):
        await ctx.reply(
            "**Comandos disponíveis:**\n"
            "`*cmdadmin ban user <user_id>` — Banir usuário do bot\n"
            "`*cmdadmin ban server <server_id>` — Banir servidor de usar o bot\n"
            "`*cmdadmin ban list user` — Lista de usuários banidos\n"
            "`*cmdadmin ban list server` — Lista de servidores banidos\n"
            "`*cmdadmin unban user <user_id>` — Desbanir usuário do bot\n"
            "`*cmdadmin unban server <server_id>` — Desbanir servidor do bot\n"
            "`*cmdadmin devs add <user_id>` — Adicionar desenvolvedor\n"
            "`*cmdadmin devs remov <user_id>` — Remover desenvolvedor\n"
            "`*cmdadmin devs list` — Lista de desenvolvedores\n"
            "`*cmdadmin rubi <user_id> <modo> <qtd>` — Gerenciar Rubis\n"
            "`*cmdadmin titulo <user_id> <nome>` — Dar título\n"
            "`*cmdadmin addkey <user_id> <dias>` — Dar Premium\n"
            "`*cmdadmin removerkey <user_id>` — Remover Premium\n"
            "`*cmdadmin serverlist` — Lista de servidores\n",
            mention_author=False
        )

    # =========================
    # BAN (grupo)
    # =========================
    @cmdadmin.group(name="ban", invoke_without_command=True)
    async def cmdadmin_ban(self, ctx: commands.Context):
        await ctx.reply(
            "Uso: `*cmdadmin ban user <user_id>` ou `*cmdadmin ban server <server_id>`",
            mention_author=False
        )

    @cmdadmin_ban.command(name="user")
    async def cmdadmin_ban_user(self, ctx: commands.Context, user_id: int):
        await banned_users.update_one(
            {"user_id": user_id},
            {"$set": {"user_id": user_id}},
            upsert=True
        )
        await ctx.reply(f"🚫 Usuário `{user_id}` banido de usar o bot.", mention_author=False)

    @cmdadmin_ban.command(name="server")
    async def cmdadmin_ban_server(self, ctx: commands.Context, server_id: int):
        await banned_servers.update_one(
            {"server_id": server_id},
            {"$set": {"server_id": server_id}},
            upsert=True
        )
        await ctx.reply(f"🚫 Servidor `{server_id}` banido de usar o bot.", mention_author=False)

    # =========================
    # BAN LIST (subgrupo)
    # =========================
    @cmdadmin_ban.group(name="list", invoke_without_command=True)
    async def cmdadmin_ban_list(self, ctx: commands.Context):
        await ctx.reply(
            "Uso: `*cmdadmin ban list user` ou `*cmdadmin ban list server`",
            mention_author=False
        )

    @cmdadmin_ban_list.command(name="user")
    async def cmdadmin_ban_list_user(self, ctx: commands.Context):
        ids = [doc["user_id"] async for doc in banned_users.find({})]

        if not ids:
            return await ctx.reply("✅ Nenhum usuário banido no momento.", mention_author=False)

        embed = discord.Embed(
            title="🚫 Usuários banidos",
            description="\n".join(f"`{uid}`" for uid in ids),
            color=discord.Color.red()
        )
        embed.set_footer(text=f"Total: {len(ids)}")
        await ctx.reply(embed=embed, mention_author=False)

    @cmdadmin_ban_list.command(name="server")
    async def cmdadmin_ban_list_server(self, ctx: commands.Context):
        ids = [doc["server_id"] async for doc in banned_servers.find({})]

        if not ids:
            return await ctx.reply("✅ Nenhum servidor banido no momento.", mention_author=False)

        embed = discord.Embed(
            title="🚫 Servidores banidos",
            description="\n".join(f"`{sid}`" for sid in ids),
            color=discord.Color.red()
        )
        embed.set_footer(text=f"Total: {len(ids)}")
        await ctx.reply(embed=embed, mention_author=False)

    # =========================
    # UNBAN (grupo)
    # =========================
    @cmdadmin.group(name="unban", invoke_without_command=True)
    async def cmdadmin_unban(self, ctx: commands.Context):
        await ctx.reply(
            "Uso: `*cmdadmin unban user <user_id>` ou `*cmdadmin unban server <server_id>`",
            mention_author=False
        )

    @cmdadmin_unban.command(name="user")
    async def cmdadmin_unban_user(self, ctx: commands.Context, user_id: int):
        result = await banned_users.delete_one({"user_id": user_id})
        if result.deleted_count > 0:
            await ctx.reply(f"✅ Usuário `{user_id}` desbanido do bot.", mention_author=False)
        else:
            await ctx.reply("❌ Usuário não estava banido.", mention_author=False)

    @cmdadmin_unban.command(name="server")
    async def cmdadmin_unban_server(self, ctx: commands.Context, server_id: int):
        result = await banned_servers.delete_one({"server_id": server_id})
        if result.deleted_count > 0:
            await ctx.reply(f"✅ Servidor `{server_id}` desbanido do bot.", mention_author=False)
        else:
            await ctx.reply("❌ Servidor não estava banido.", mention_author=False)

    # =========================
    # DEVS (grupo)
    # =========================
    @cmdadmin.group(name="devs", invoke_without_command=True)
    async def cmdadmin_devs(self, ctx: commands.Context):
        await ctx.reply(
            "Uso: `*cmdadmin devs add <user_id>`, `*cmdadmin devs remov <user_id>` ou `*cmdadmin devs list`",
            mention_author=False
        )

    @cmdadmin_devs.command(name="add")
    async def cmdadmin_devs_add(self, ctx: commands.Context, user_id: int):
        await devs.update_one(
            {"user_id": user_id},
            {"$set": {"user_id": user_id}},
            upsert=True
        )
        await ctx.reply(f"✅ Usuário `{user_id}` adicionado como desenvolvedor.", mention_author=False)

    @cmdadmin_devs.command(name="remov")
    async def cmdadmin_devs_remov(self, ctx: commands.Context, user_id: int):
        result = await devs.delete_one({"user_id": user_id})
        if result.deleted_count > 0:
            await ctx.reply(f"✅ Usuário `{user_id}` removido da lista de desenvolvedores.", mention_author=False)
        else:
            await ctx.reply("❌ Usuário não estava na lista de desenvolvedores.", mention_author=False)

    @cmdadmin_devs.command(name="list")
    async def cmdadmin_devs_list(self, ctx: commands.Context):
        ids = [doc["user_id"] async for doc in devs.find({})]

        if not ids:
            return await ctx.reply("❌ Nenhum desenvolvedor cadastrado no banco.", mention_author=False)

        embed = discord.Embed(
            title="👨‍💻 Desenvolvedores",
            description="\n".join(f"<@{uid}>" for uid in ids),
            color=discord.Color.blurple()
        )
        embed.set_footer(text=f"Total: {len(ids)}")
        await ctx.reply(embed=embed, mention_author=False)

    # =========================
    # RUBI
    # =========================
    @cmdadmin.command(name="rubi")
    async def cmdadmin_rubi(self, ctx: commands.Context, user_id: int, modo: str, quantidade: int):
        modo = modo.lower()

        user = await economy.find_one({"user_id": user_id})
        if not user:
            user = {"user_id": user_id, "wallet": 0, "last_daily": 0, "last_work": 0}
            await economy.insert_one(user)

        if modo == "adicionar":
            await economy.update_one({"user_id": user_id}, {"$inc": {"wallet": quantidade}})
        elif modo == "remover":
            user = await economy.find_one({"user_id": user_id})
            nova = max(0, user["wallet"] - quantidade)
            await economy.update_one({"user_id": user_id}, {"$set": {"wallet": nova}})
        elif modo == "sobrepor":
            await economy.update_one({"user_id": user_id}, {"$set": {"wallet": quantidade}})
        else:
            return await ctx.reply("❌ Use: adicionar | remover | sobrepor", mention_author=False)

        atualizado = await economy.find_one({"user_id": user_id})
        await ctx.reply(
            f"💎 Rubis do usuário `{user_id}` atualizados.\n"
            f"Carteira atual: **{atualizado['wallet']}**",
            mention_author=False
        )

    # =========================
    # TITULO
    # =========================
    @cmdadmin.command(name="titulo")
    async def cmdadmin_titulo(self, ctx: commands.Context, user_id: int, *, nome_titulo: str):
        membro = ctx.guild.get_member(user_id)
        if not membro:
            return await ctx.reply("❌ Usuário não encontrado no servidor.")

        await perfil.update_one(
            {"guild_id": ctx.guild.id, "user_id": membro.id},
            {"$addToSet": {"titulos_desbloqueados": nome_titulo}},
            upsert=True
        )
        await ctx.reply(f"✅ Título **{nome_titulo}** desbloqueado para {membro.mention}.")

    # =========================
    # ADDKEY (Premium)
    # =========================
    @cmdadmin.command(name="addkey")
    async def cmdadmin_addkey(self, ctx: commands.Context, user_id: int, dias: int):
        agora = int(time.time())
        segundos = dias * 86400

        data = await users.find_one({"user_id": user_id})
        if data and data.get("premium_until", 0) > agora:
            premium_novo = data["premium_until"] + segundos
        else:
            premium_novo = agora + segundos

        await users.update_one(
            {"user_id": user_id},
            {"$set": {"premium_until": premium_novo}},
            upsert=True
        )
        await ctx.reply(f"💎 `{user_id}` recebeu **Premium por {dias} dias**!")

    # =========================
    # REMOVERKEY
    # =========================
    @cmdadmin.command(name="removerkey")
    async def cmdadmin_removerkey(self, ctx: commands.Context, user_id: int):
        await users.update_one({"user_id": user_id}, {"$set": {"premium_until": 0}})
        qtd = await desativar_servidores_premium_de(user_id)
        extra = f" ({qtd} servidor(es) tiveram o Premium de servidor desativado em cascata.)" if qtd else ""
        await ctx.reply(f"❌ Premium removido do usuário `{user_id}`.{extra}")

    # =========================
    # SERVERLIST
    # =========================
    @cmdadmin.command(name="serverlist")
    async def cmdadmin_serverlist(self, ctx: commands.Context):
        guilds = self.bot.guilds
        per_page = 10
        pages = [guilds[i:i+per_page] for i in range(0, len(guilds), per_page)]
        current_page = 0

        async def create_embed(page_index):
            embed = discord.Embed(
                title="📋 Lista de Servidores",
                description=f"-# {len(guilds)} no total",
                color=discord.Color.blurple()
            )
            desc = ""
            for guild in pages[page_index]:
                owner = guild.owner.name if guild.owner else "Desconhecido"
                invite_link = "Não disponível"
                if guild.text_channels:
                    try:
                        invite = await guild.text_channels[0].create_invite(max_age=300, max_uses=1)
                        invite_link = f"[Entrar]({invite})"
                    except:
                        pass
                desc += (
                    "----------------------------\n"
                    f"**{guild.name}**\n"
                    f"Membros: {guild.member_count}\n"
                    f"ID: {guild.id}\n"
                    f"Dono: {owner}\n"
                    f"🔗 **Link:** {invite_link}\n"
                )
            desc += "----------------------------"
            embed.description += "\n" + desc
            embed.set_footer(text=f"Página {page_index+1}/{len(pages)}")
            return embed

        msg = await ctx.send(embed=await create_embed(current_page))

        if len(pages) <= 1:
            return

        await msg.add_reaction("⬅️")
        await msg.add_reaction("➡️")

        def check(reaction, user):
            return (
                user == ctx.author
                and reaction.message.id == msg.id
                and str(reaction.emoji) in ["⬅️", "➡️"]
            )

        while True:
            try:
                reaction, user = await self.bot.wait_for("reaction_add", timeout=60, check=check)
                if str(reaction.emoji) == "➡️" and current_page < len(pages) - 1:
                    current_page += 1
                elif str(reaction.emoji) == "⬅️" and current_page > 0:
                    current_page -= 1
                await msg.edit(embed=await create_embed(current_page))
                await msg.remove_reaction(reaction, user)
            except asyncio.TimeoutError:
                try:
                    await msg.clear_reactions()
                except:
                    pass
                break

    @cmdadmin.command(name="sync")
    @commands.is_owner()
    async def sync(self, ctx, escopo: str = None):
        if escopo == "guild":
        # copia os comandos globais pra árvore local desse servidor e sincroniza só nele (instantâneo)
            self.bot.tree.copy_global_to(guild=ctx.guild)
            synced = await self.bot.tree.sync(guild=ctx.guild)
            await ctx.send(f"✅ {len(synced)} comando(s) sincronizado(s) só neste servidor (instantâneo).")
        elif escopo == "global":
            synced = await self.bot.tree.sync()
            await ctx.send(f"✅ {len(synced)} comando(s) sincronizado(s) globalmente (pode levar até 1h pra aparecer em todo lugar).")
        else:
            await ctx.send("Uso: `!sync guild` (testar rápido aqui) ou `!sync global` (liberar pra todo mundo).")               

async def setup(bot):
    await bot.add_cog(AdminCommands(bot))
