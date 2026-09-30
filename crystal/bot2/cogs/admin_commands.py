import io
import time
import asyncio
import textwrap
import traceback
from contextlib import redirect_stdout

import discord
from discord.ext import commands
from utils.db import (
    banned_users, banned_servers, economy, perfil, users, devs,
    known_users, logs, config_servidores, snippets, ticket_config,
    custom_commands, cassino_stats, tickets_db, afk_users, prefixes, sapinhos,
    crystal_codes_files, crystal_codes_globals,
    mod_config, warns, xp_users, xp_level_roles, ia_mod_config,
    ia_mod_warns, ia_mod_traps, welcome_db, leave_db, xp_config,
    counting_collection, mensagens_auto, parcerias_col,
    logs_parcerias_col, server_backups_col, embeds_col, containers_col,
    get_ship_rate, casamentos, cartinhas, cards_col, db,
)
from utils.vip_decorator import desativar_servidores_premium_de

OWNER_ID = 1415163300546875492

# ── status.crystalbot.xyz ────────────────────────────────────────────────
# Mesmas collections que o serviço `status` lê (crystal/status/app.py).
status_services = db["status_services"]   # estado atual de cada serviço
status_events = db["status_events"]       # incidentes 🟡/🔴 (changelog)

# id = nome do serviço no sv (é o que se digita nos comandos)
STATUS_SERVICOS = {
    "crystal-bot":  "Crystal Cluster #crystal",
    "crystal-bot2": "Crystal Cluster #arcane",
    "crystal-site": "Site",
    "crystal-api":  "Api",
    "crystal-docs": "Documentação",
}
# Atalhos aceitos além do nome exato do sv
STATUS_ALIASES = {
    "crystal": "crystal-bot",
    "arcane": "crystal-bot2",
    "site": "crystal-site",
    "api": "crystal-api",
    "docs": "crystal-docs",
    "documentacao": "crystal-docs",
    "documentação": "crystal-docs",
}
STATUS_EMOJI = {"ok": "🟢", "warn": "🟡", "down": "🔴", "maint": "🔵"}
STATUS_TEXTO = {
    "ok": "funcionando normalmente",
    "warn": "com falha(s) detectada(s)",
    "down": "fora do ar",
    "maint": "em atualização",
}


def _resolver_servico(texto: str):
    """'crystal-bot2' / 'arcane' / 'API' → id do serviço (ou None)."""
    t = (texto or "").strip().lower()
    if t in STATUS_SERVICOS:
        return t
    return STATUS_ALIASES.get(t)


def _fmt_duracao(seg: float) -> str:
    seg = int(seg)
    if seg < 60:
        return "menos de 1 min"
    m = seg // 60
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h} h" + (f" {m} min" if m else "")
    d, h = divmod(h, 24)
    return f"{d} d" + (f" {h} h" if h else "")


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
            "`*cmdadmin delete user <user_id>` — Apaga TODOS os dados do usuário\n"
            "`*cmdadmin delete server <server_id>` — Apaga TODOS os dados do servidor\n"
            "`*cmdadmin eval <código>` — Executa código Python\n"
            "`*cmdadmin rubi <user_id> <modo> <qtd>` — Gerenciar Rubis\n"
            "`*cmdadmin titulo <user_id> <nome>` — Dar título\n"
            "`*cmdadmin addkey <user_id> <dias>` — Dar Premium\n"
            "`*cmdadmin removerkey <user_id>` — Remover Premium\n"
            "`*cmdadmin serverlist` — Lista de servidores\n"
            "`*cmdadmin update` — Status dos serviços (status.crystalbot.xyz)\n",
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
    # DELETE (grupo) — apaga TODOS os dados de um usuário/servidor do banco
    # =========================
    @cmdadmin.group(name="delete", invoke_without_command=True)
    async def cmdadmin_delete(self, ctx: commands.Context):
        await ctx.reply(
            "Uso: `*cmdadmin delete user <user_id>` ou `*cmdadmin delete server <server_id>`\n"
            "⚠️ Isso apaga os dados **permanentemente**, sem volta.",
            mention_author=False
        )

    async def _confirmar(self, ctx: commands.Context, aviso: str) -> bool:
        await ctx.reply(
            f"{aviso}\nDigite `CONFIRMAR` em até 20 segundos pra prosseguir.",
            mention_author=False
        )

        def check(m):
            return m.author.id == ctx.author.id and m.channel.id == ctx.channel.id

        try:
            msg = await self.bot.wait_for("message", timeout=20, check=check)
        except asyncio.TimeoutError:
            await ctx.reply("⌛ Tempo esgotado, operação cancelada.", mention_author=False)
            return False

        if msg.content.strip().upper() != "CONFIRMAR":
            await ctx.reply("❌ Operação cancelada.", mention_author=False)
            return False
        return True

    @cmdadmin_delete.command(name="user")
    async def cmdadmin_delete_user(self, ctx: commands.Context, user_id: int):
        confirmado = await self._confirmar(
            ctx,
            f"⚠️ Isso vai apagar **todos os dados** do usuário `{user_id}` do banco "
            "(economia, perfil, premium, devs, AFK, cassino, casamento, tickets, etc)."
        )
        if not confirmado:
            return

        total = 0
        detalhes = []

        async def apagar(nome, colecao, filtro):
            nonlocal total
            try:
                resultado = await colecao.delete_many(filtro)
                if resultado.deleted_count:
                    detalhes.append(f"{nome}: {resultado.deleted_count}")
                    total += resultado.deleted_count
            except Exception as e:
                detalhes.append(f"{nome}: erro ({e})")

        # Coleções com chave simples `user_id` — confirmado no código de cada cog.
        for nome, colecao in {
            "economy": economy,
            "users": users,
            "perfil": perfil,
            "banned_users": banned_users,
            "devs": devs,
            "known_users": known_users,
            "sapinhos": sapinhos,           # cogs/sapinho.py
            "afk_users": afk_users,          # cogs/eventos.py
            "cassino_stats": cassino_stats,  # cogs/cassino.py
        }.items():
            await apagar(nome, colecao, {"user_id": user_id})

        # Coleções guild_id + user_id juntos — filtra só pelo user_id.
        for nome, colecao in {
            "warns": warns,                  # cogs/moderação.py
            "xp_users": xp_users,             # cogs/xp.py
            "ia_mod_warns": ia_mod_warns,     # cogs/iamod.py
            "tickets_db": tickets_db,         # cogs/ticket.py
        }.items():
            await apagar(nome, colecao, {"user_id": user_id})

        # Coleções com nomes de campo diferentes de `user_id` — confirmado lendo
        # o código de cada cog na hora.
        await apagar("cartinhas", cartinhas,      # cogs/marry.py
            {"$or": [{"remetente_id": user_id}, {"destinatario_id": user_id}]})
        await apagar("casamentos", casamentos,    # cogs/marry.py
            {"$or": [{"user1_id": user_id}, {"user2_id": user_id}, {"proposta_para": user_id}]})
        await apagar("cards_col", cards_col,      # cogs/bingo.py
            {"player_id": user_id})
        await apagar("ship_rates", get_ship_rate,  # cogs/roleplay.py — ship_id = "id1_id2"
            {"ship_id": {"$regex": f"(^|_){user_id}(_|$)"}})

        resumo = "\n".join(detalhes) if detalhes else "Nenhum dado encontrado."
        await ctx.reply(
            f"🗑️ Dados do usuário `{user_id}` apagados ({total} documento(s) no total).\n```\n{resumo}\n```",
            mention_author=False
        )

    @cmdadmin_delete.command(name="server")
    async def cmdadmin_delete_server(self, ctx: commands.Context, server_id: int):
        confirmado = await self._confirmar(
            ctx,
            f"⚠️ Isso vai apagar **todos os dados** do servidor `{server_id}` do banco "
            "(configurações, tickets, snippets, prefixo, comandos custom, XP, etc)."
        )
        if not confirmado:
            return

        total = 0
        detalhes = []

        async def apagar(nome, colecao, filtro):
            nonlocal total
            try:
                resultado = await colecao.delete_many(filtro)
                if resultado.deleted_count:
                    detalhes.append(f"{nome}: {resultado.deleted_count}")
                    total += resultado.deleted_count
            except Exception as e:
                detalhes.append(f"{nome}: erro ({e})")

        # Todas confirmadas no código de cada cog — chave `guild_id`.
        for nome, colecao in {
            "config_servidores": config_servidores,       # cogs/eventos.py
            "snippets": snippets,
            "ticket_config": ticket_config,                # cogs/ticket.py
            "custom_commands": custom_commands,             # cogs/custom_commands.py
            "prefixes": prefixes,
            "crystal_codes_files": crystal_codes_files,
            "crystal_codes_globals": crystal_codes_globals, # cogs/crystal_codes_engine.py
            "mensagens_auto": mensagens_auto,               # utils/db.py (MensagemRepository)
            "mod_config": mod_config,                        # cogs/moderação.py
            "xp_level_roles": xp_level_roles,                # cogs/xp.py
            "xp_config": xp_config,                          # cogs/xp.py
            "ia_mod_config": ia_mod_config,                  # cogs/iamod.py
            "ia_mod_traps": ia_mod_traps,                    # cogs/iamod.py
            "welcome_db": welcome_db,                        # cogs/entradas.py
            "leave_db": leave_db,                            # cogs/entradas.py
            "counting_collection": counting_collection,      # desenvolvimento/contagem.py
            "parcerias_col": parcerias_col,                  # cogs/parcerias.py
            "logs_parcerias_col": logs_parcerias_col,        # cogs/parcerias.py
            "server_backups_col": server_backups_col,        # cogs/prefix.py
            "embeds_col": embeds_col,                        # cogs/create.py
            "containers_col": containers_col,                # cogs/create.py
        }.items():
            await apagar(nome, colecao, {"guild_id": server_id})

        # guild_id + user_id juntos — filtra pelo guild_id.
        for nome, colecao in {
            "warns": warns,
            "xp_users": xp_users,
            "ia_mod_warns": ia_mod_warns,
            "tickets_db": tickets_db,
            "perfil": perfil,
        }.items():
            await apagar(nome, colecao, {"guild_id": server_id})

        await apagar("banned_servers", banned_servers, {"server_id": server_id})

        resumo = "\n".join(detalhes) if detalhes else "Nenhum dado encontrado."
        await ctx.reply(
            f"🗑️ Dados do servidor `{server_id}` apagados ({total} documento(s) no total).\n```\n{resumo}\n```\n"
            "-# `reaction_roles` e `games_col`/`cards_col` não têm `guild_id` salvo (são por "
            "mensagem/canal), então não entram aqui — teriam que ser limpos manualmente se precisar.",
            mention_author=False
        )

    # =========================
    # EVAL — executa código Python (só devs, protegido pelo cog_check)
    # =========================
    @cmdadmin.command(name="eval")
    async def cmdadmin_eval(self, ctx: commands.Context, *, codigo: str):
        codigo = codigo.strip()
        if codigo.startswith("```") and codigo.endswith("```"):
            linhas = codigo.split("\n")
            codigo = "\n".join(linhas[1:-1]) if len(linhas) > 1 else codigo.strip("`")
        codigo = codigo.strip("` \n")

        env = {
            "bot": self.bot,
            "ctx": ctx,
            "discord": discord,
            "commands": commands,
            "asyncio": asyncio,
        }
        env.update(globals())

        stdout = io.StringIO()
        to_compile = f"async def __eval_fn():\n{textwrap.indent(codigo, '    ')}"

        try:
            exec(to_compile, env)
        except Exception as e:
            return await ctx.reply(f"```py\n{e.__class__.__name__}: {e}\n```", mention_author=False)

        func = env["__eval_fn"]
        try:
            with redirect_stdout(stdout):
                resultado = await func()
        except Exception:
            valor = stdout.getvalue()
            saida = f"{valor}{traceback.format_exc()}"[:1990]
            return await ctx.reply(f"```py\n{saida}\n```", mention_author=False)

        valor = stdout.getvalue()
        saida = valor if resultado is None else f"{valor}{resultado}"
        if not saida:
            saida = "✅ Executado sem retorno."
        if len(saida) > 1990:
            saida = saida[:1990] + "\n... (cortado)"
        await ctx.reply(f"```py\n{saida}\n```", mention_author=False)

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

    # =========================
    # UPDATE (status.crystalbot.xyz)
    # =========================
    async def _status_definir(self, ctx: commands.Context, sid: str, status: str, motivo: str | None):
        """Troca o estado manual de um serviço e mantém o histórico de incidentes."""
        agora = time.time()
        atual = await status_services.find_one({"_id": sid}) or {}
        anterior = atual.get("status", "ok")

        # Qualquer troca manual encerra os incidentes que estavam abertos…
        await status_events.update_many(
            {"service": sid, "ended_at": None},
            {"$set": {"ended_at": agora}},
        )
        # …e 🟡/🔴 abrem um incidente novo.
        if status in ("warn", "down"):
            await status_events.insert_one({
                "service": sid, "status": status,
                "kind": "crash" if status == "warn" else "kill",
                "reason": motivo, "started_at": agora, "ended_at": None,
                "by": ctx.author.id,
            })

        await status_services.update_one(
            {"_id": sid},
            {
                "$set": {
                    "status": status, "reason": motivo, "source": "manual",
                    "since": agora, "by": ctx.author.id,
                },
                "$unset": {"prev": "", "prev_reason": "", "prev_since": ""},
            },
            upsert=True,
        )
        return anterior

    async def _status_resolver_ou_avisar(self, ctx: commands.Context, servico: str):
        sid = _resolver_servico(servico)
        if not sid:
            lista = "\n".join(f"• `{k}` — {v}" for k, v in STATUS_SERVICOS.items())
            await ctx.reply(f"❌ Serviço `{servico}` não existe. Os disponíveis são:\n{lista}", mention_author=False)
        return sid

    @cmdadmin.group(name="update", invoke_without_command=True)
    async def cmdadmin_update(self, ctx: commands.Context):
        servicos = ", ".join(f"`{k}`" for k in STATUS_SERVICOS)
        await ctx.reply(
            "**Status dos serviços** — https://status.crystalbot.xyz\n"
            "`*cmdadmin update att <serviço>` — 🔵 Em atualização (a queda não vira 🔴)\n"
            "`*cmdadmin update crash <serviço> <descrição>` — 🟡 Falha detectada\n"
            "`*cmdadmin update kill <serviço> <descrição>` — 🔴 Fora do ar\n"
            "`*cmdadmin update solved <serviço>` — 🟢 Voltou ao normal\n"
            "`*cmdadmin update changelog [serviço]` — Últimos incidentes (🟡 e 🔴)\n\n"
            f"Serviços: {servicos}",
            mention_author=False
        )

    @cmdadmin_update.command(name="att")
    async def cmdadmin_update_att(self, ctx: commands.Context, servico: str):
        sid = await self._status_resolver_ou_avisar(ctx, servico)
        if not sid:
            return
        anterior = await self._status_definir(ctx, sid, "maint", None)
        await ctx.reply(
            f"{STATUS_EMOJI['maint']} **{STATUS_SERVICOS[sid]}** (`{sid}`) agora está **{STATUS_TEXTO['maint']}**.\n"
            f"-# Quedas nesse serviço não viram 🔴 até você usar `*cmdadmin update solved {sid}`.",
            mention_author=False
        )

    @cmdadmin_update.command(name="crash")
    async def cmdadmin_update_crash(self, ctx: commands.Context, servico: str, *, descricao: str):
        sid = await self._status_resolver_ou_avisar(ctx, servico)
        if not sid:
            return
        descricao = descricao.strip()[:500]
        await self._status_definir(ctx, sid, "warn", descricao)
        await ctx.reply(
            f"{STATUS_EMOJI['warn']} **{STATUS_SERVICOS[sid]}** (`{sid}`) agora está **{STATUS_TEXTO['warn']}**.\n"
            f"> {descricao}",
            mention_author=False
        )

    @cmdadmin_update.command(name="kill")
    async def cmdadmin_update_kill(self, ctx: commands.Context, servico: str, *, descricao: str):
        sid = await self._status_resolver_ou_avisar(ctx, servico)
        if not sid:
            return
        descricao = descricao.strip()[:500]
        await self._status_definir(ctx, sid, "down", descricao)
        await ctx.reply(
            f"{STATUS_EMOJI['down']} **{STATUS_SERVICOS[sid]}** (`{sid}`) agora está **{STATUS_TEXTO['down']}**.\n"
            f"> {descricao}",
            mention_author=False
        )

    @cmdadmin_update.command(name="solved")
    async def cmdadmin_update_solved(self, ctx: commands.Context, servico: str):
        sid = await self._status_resolver_ou_avisar(ctx, servico)
        if not sid:
            return
        atual = await status_services.find_one({"_id": sid}) or {}
        if atual.get("status", "ok") == "ok":
            return await ctx.reply(
                f"{STATUS_EMOJI['ok']} **{STATUS_SERVICOS[sid]}** já está **{STATUS_TEXTO['ok']}**.",
                mention_author=False
            )
        await self._status_definir(ctx, sid, "ok", None)
        await ctx.reply(
            f"{STATUS_EMOJI['ok']} **{STATUS_SERVICOS[sid]}** (`{sid}`) voltou a ficar **{STATUS_TEXTO['ok']}**.",
            mention_author=False
        )

    @cmdadmin_update.command(name="changelog")
    async def cmdadmin_update_changelog(self, ctx: commands.Context, servico: str = None):
        filtro = {}
        if servico:
            sid = await self._status_resolver_ou_avisar(ctx, servico)
            if not sid:
                return
            filtro["service"] = sid

        eventos = [e async for e in status_events.find(filtro).sort("started_at", -1).limit(10)]
        if not eventos:
            return await ctx.reply("✅ Nenhum incidente registrado até agora.", mention_author=False)

        linhas = []
        for e in eventos:
            nome = STATUS_SERVICOS.get(e["service"], e["service"])
            inicio = int(e["started_at"])
            if e.get("ended_at"):
                fim = f"resolvido em {_fmt_duracao(e['ended_at'] - e['started_at'])}"
            else:
                fim = "**ainda em aberto**"
            motivo = (e.get("reason") or "Sem descrição.")[:200]
            origem = "detecção automática" if e.get("kind") == "auto-down" else f"<@{e['by']}>" if e.get("by") else "—"
            linhas.append(
                f"{STATUS_EMOJI.get(e['status'], '⚪')} **{nome}** — <t:{inicio}:f> (<t:{inicio}:R>)\n"
                f"-# {fim} · {origem}\n"
                f"> {motivo}"
            )

        embed = discord.Embed(
            title="📜 Últimos incidentes",
            description="\n\n".join(linhas)[:4000],
            color=discord.Color.orange()
        )
        embed.set_footer(text=f"{len(eventos)} mais recentes · 🟡 falha · 🔴 fora do ar")
        await ctx.reply(embed=embed, mention_author=False)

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
