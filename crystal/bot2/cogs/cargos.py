import discord
from discord.ext import commands
from discord import app_commands
from utils.db import config_servidores, reaction_roles
from utils.ban_decorator import not_banned

class RolesCog(commands.Cog, name="Gerenciamento de Cargos"):
    def __init__(self, bot):
        self.bot = bot

    # ==========================================
    #                  EVENTOS
    # ==========================================

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        dados_servidor = await config_servidores.find_one({"guild_id": member.guild.id})
        if not dados_servidor:
            return

        role_id = dados_servidor.get("auto_role_id")
        if role_id:
            cargo_inicial = member.guild.get_role(int(role_id))
            if cargo_inicial:
                try:
                    await member.add_roles(cargo_inicial)
                except discord.Forbidden:
                    print(f"Erro: Sem permissão de hierarquia para dar cargo a {member.name}")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if payload.user_id == self.bot.user.id:
            return

        dados_reacao = await reaction_roles.find_one({"message_id": payload.message_id})

        if dados_reacao:
            emoji_str = str(payload.emoji)
            if emoji_str in dados_reacao.get("emojis", {}):
                guild = self.bot.get_guild(payload.guild_id)
                if not guild: return
                member = guild.get_member(payload.user_id) or await guild.fetch_member(payload.user_id)
                role_id = dados_reacao["emojis"][emoji_str]
                role = guild.get_role(int(role_id))

                if role and member:
                    try:
                        await member.add_roles(role)
                        await member.send(f"Você recebeu o cargo **{role.name}** em {guild.name}!", delete_after=10)
                    except (discord.Forbidden, discord.HTTPException):
                        pass

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        dados_reacao = await reaction_roles.find_one({"message_id": payload.message_id})

        if dados_reacao:
            emoji_str = str(payload.emoji)
            if emoji_str in dados_reacao.get("emojis", {}):
                guild = self.bot.get_guild(payload.guild_id)
                if not guild: return
                member = guild.get_member(payload.user_id) or await guild.fetch_member(payload.user_id)
                role_id = dados_reacao["emojis"][emoji_str]
                role = guild.get_role(int(role_id))

                if role and member:
                    try:
                        await member.remove_roles(role)
                        await member.send(f"O cargo **{role.name}** foi removido de você em {guild.name}.", delete_after=10)
                    except (discord.Forbidden, discord.HTTPException):
                        pass

    # ==========================================
    # GRUPO: AUTOROLE
    # ==========================================

    @commands.hybrid_group(
        name="autorole",
        description="「 Cargos 」Configura o cargo automático para novos membros",
        aliases=["auto_role", "cargo_auto"],
        invoke_without_command=True
    )
    @commands.has_permissions(administrator=True)
    @not_banned()
    async def autorole(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🤖 AutoRole",
            description="`/autorole configurar <cargo>` — Define o cargo automático\n`/autorole configurar` (sem cargo) — Desativa o auto-role",
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @autorole.command(name="configurar", description="「 Cargos 」Configura o cargo que novos membros ganharão ao entrar.", aliases=["set", "config", "setup"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(cargo="O cargo automático (deixe em branco para desativar)")
    @not_banned()
    async def autorole_configurar(self, ctx, cargo: discord.Role = None):
        if cargo is None:
            await config_servidores.update_one({"guild_id": ctx.guild.id}, {"$set": {"auto_role_id": None}}, upsert=True)
            embed = discord.Embed(description="✅ Auto-role desativado.", color=discord.Color.orange())
            return await ctx.reply(embed=embed)

        await config_servidores.update_one({"guild_id": ctx.guild.id}, {"$set": {"auto_role_id": cargo.id}}, upsert=True)
        embed = discord.Embed(
            title="✅ Auto-Role Configurado",
            description=f"O cargo {cargo.mention} será entregue a todos que entrarem no servidor.",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed)

    # ==========================================
    # GRUPO: REACTIONROLE
    # ==========================================

    @commands.hybrid_group(
        name="reactionrole",
        description="「 Cargos 」Comandos de cargo por reação",
        aliases=["rr", "reaction_role"],
        invoke_without_command=True
    )
    @commands.has_permissions(administrator=True)
    @not_banned()
    async def reactionrole(self, ctx: commands.Context):
        embed = discord.Embed(
            title="💬 Reaction Role",
            description=(
                "`/reactionrole configurar <msg_id> <emoji> <cargo>` — Vincula emoji ao cargo\n"
                "`/reactionrole remover <msg_id> <emoji>` — Remove a configuração\n"
            ),
            color=discord.Color.blurple()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @reactionrole.command(name="configurar", description="「 Cargos 」Vincula um cargo e um emoji a uma mensagem específica.", aliases=["set", "add"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(message_id="O ID da mensagem", emoji="O emoji que dará o cargo", cargo="O cargo que será entregue")
    @not_banned()
    async def reactionrole_configurar(self, ctx, message_id: str, emoji: str, cargo: discord.Role):
        try:
            msg_id = int(message_id.strip())
        except ValueError:
            return await ctx.reply("❌ ID de mensagem inválido.", ephemeral=True)

        await reaction_roles.update_one(
            {"message_id": msg_id},
            {"$set": {f"emojis.{emoji}": str(cargo.id)}},
            upsert=True
        )

        try:
            msg = await ctx.channel.fetch_message(msg_id)
            await msg.add_reaction(emoji)
        except Exception:
            pass

        embed = discord.Embed(
            title="✅ Reaction Role Configurado",
            description=f"Emoji: {emoji} → Cargo: {cargo.mention}\nMensagem: `{msg_id}`",
            color=discord.Color.green()
        )
        await ctx.reply(embed=embed)

    @reactionrole.command(name="remover", description="「 Cargos 」Remove a configuração de cargo por reação.", aliases=["remove", "delete"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(message_id="O ID da mensagem", emoji="O emoji configurado para ser removido")
    @not_banned()
    async def reactionrole_remover(self, ctx, message_id: str, emoji: str):
        try:
            msg_id = int(message_id.strip())
        except ValueError:
            return await ctx.reply("❌ ID de mensagem inválido.", ephemeral=True)

        res = await reaction_roles.update_one(
            {"message_id": msg_id},
            {"$unset": {f"emojis.{emoji}": ""}}
        )

        if res.modified_count > 0:
            await ctx.reply(f"✅ Configuração do emoji {emoji} removida da mensagem `{msg_id}`.")
        else:
            await ctx.reply("❌ Não encontrei nenhuma configuração com essa mensagem e esse emoji.", ephemeral=True)

    # ==========================================
    # GRUPO: CARGO
    # ==========================================

    @commands.hybrid_group(
        name="cargo",
        description="「 Cargos 」Comandos de gerenciamento de cargos",
        aliases=["role", "cargos"],
        invoke_without_command=True
    )
    @commands.has_permissions(manage_roles=True)
    @not_banned()
    async def cargo(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🎭 Comandos de Cargo",
            description=(
                "`/cargo adicionar <membro> <cargo>` — Adiciona cargo a um membro\n"
                "`/cargo remover <membro> <cargo>` — Remove cargo de um membro\n"
                "`/cargo addall <cargo>` — Adiciona cargo a todos\n"
                "`/cargo removeall <cargo>` — Remove cargo de todos\n"
                "`/cargo criar <nome> [cor]` — Cria um novo cargo\n"
                "`/cargo excluir <cargo>` — Exclui um cargo\n"
                "`/cargo lista` — Lista todos os cargos\n"
            ),
            color=discord.Color.blue()
        )
        await ctx.reply(embed=embed, mention_author=False)

    @cargo.command(name="adicionar", description="「 Cargos 」Adiciona um cargo a um usuário específico.", aliases=["add", "give", "dar"])
    @commands.has_permissions(manage_roles=True)
    @app_commands.describe(membro="O membro que receberá o cargo", role="O cargo a ser adicionado")
    @not_banned()
    async def cargo_adicionar(self, ctx, membro: discord.Member, role: discord.Role):
        if role in membro.roles:
            return await ctx.reply(f"❌ {membro.mention} já possui o cargo {role.name}.", ephemeral=True)

        try:
            await membro.add_roles(role)
            embed = discord.Embed(description=f"✅ O cargo {role.mention} foi adicionado a {membro.mention}.", color=discord.Color.green())
            await ctx.reply(embed=embed)
        except discord.Forbidden:
            await ctx.reply("❌ Eu não tenho permissão para gerenciar esse cargo (Hierarquia).", ephemeral=True)

    @cargo.command(name="remover", description="「 Cargos 」Remove um cargo de um usuário específico.", aliases=["remove", "take", "tirar"])
    @commands.has_permissions(manage_roles=True)
    @app_commands.describe(membro="O membro que perderá o cargo", role="O cargo a ser removido")
    @not_banned()
    async def cargo_remover(self, ctx, membro: discord.Member, role: discord.Role):
        if role not in membro.roles:
            return await ctx.reply(f"❌ {membro.mention} não possui o cargo {role.name}.", ephemeral=True)

        try:
            await membro.remove_roles(role)
            embed = discord.Embed(description=f"✅ O cargo {role.mention} foi removido de {membro.mention}.", color=discord.Color.orange())
            await ctx.reply(embed=embed)
        except discord.Forbidden:
            await ctx.reply("❌ Eu não tenho permissão para remover esse cargo.", ephemeral=True)

    @cargo.command(name="addall", description="「 Cargos 」Adiciona um cargo a TODOS os membros do servidor.", aliases=["all"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(role="O cargo que todos os membros vão receber")
    @not_banned()
    async def cargo_addall(self, ctx, role: discord.Role):
        await ctx.defer()
        mensagem_espera = await ctx.send(f"⏳ Adicionando o cargo {role.name} para todos os membros... Aguarde.")

        sucesso, falha = 0, 0
        async for member in ctx.guild.fetch_members(limit=None):
            if member.bot:
                continue
            if role not in member.roles:
                try:
                    await member.add_roles(role)
                    sucesso += 1
                except (discord.Forbidden, discord.HTTPException):
                    falha += 1

        try:
            await mensagem_espera.delete()
        except discord.HTTPException:
            pass

        embed = discord.Embed(
            title="📢 Operação Concluída!",
            description=f"✅ Adicionado para: **{sucesso}** membros.\n❌ Falhas: **{falha}** membros.",
            color=discord.Color.green()
        )
        await ctx.send(embed=embed)

    @cargo.command(name="removeall", description="「 Cargos 」Remove um cargo de TODOS os membros do servidor.", aliases=["rmall", "removertodos"])
    @commands.has_permissions(administrator=True)
    @app_commands.describe(role="O cargo que será retirado de todo mundo")
    @not_banned()
    async def cargo_removeall(self, ctx, role: discord.Role):
        await ctx.defer()
        mensagem_espera = await ctx.send(f"⏳ Removendo o cargo {role.name} de todos os membros... Aguarde.")

        sucesso, falha = 0, 0
        async for member in ctx.guild.fetch_members(limit=None):
            if member.bot:
                continue
            if role in member.roles:
                try:
                    await member.remove_roles(role)
                    sucesso += 1
                except (discord.Forbidden, discord.HTTPException):
                    falha += 1

        try:
            await mensagem_espera.delete()
        except discord.HTTPException:
            pass

        embed = discord.Embed(
            title="📢 Operação Concluída!",
            description=f"✅ Removido de: **{sucesso}** membros.\n❌ Falhas: **{falha}** membros.",
            color=discord.Color.orange()
        )
        await ctx.send(embed=embed)

    @cargo.command(name="criar", description="「 Cargos 」Cria um novo cargo no servidor.", aliases=["create", "new", "novo"])
    @commands.has_permissions(manage_roles=True)
    @app_commands.describe(nome="Nome do novo cargo", cor="Cor em formato Hexadecimal (Ex: #FF0000)")
    @not_banned()
    async def cargo_criar(self, ctx, nome: str, cor: str = None):
        kwargs = {"name": nome}
        if cor:
            try:
                kwargs["color"] = discord.Color.from_str(cor)
            except ValueError:
                return await ctx.reply("❌ Formato de cor inválido! Use Hexadecimal (ex: `#FF0000`).", ephemeral=True)

        try:
            novo_cargo = await ctx.guild.create_role(**kwargs)
            embed = discord.Embed(description=f"✅ Cargo {novo_cargo.mention} criado com sucesso!", color=discord.Color.green())
            await ctx.reply(embed=embed)
        except discord.Forbidden:
            await ctx.reply("❌ Eu não tenho permissão para criar cargos neste servidor.", ephemeral=True)

    @cargo.command(name="excluir", description="「 Cargos 」Exclui um cargo existente do servidor.", aliases=["delete", "deletar", "apagar"])
    @commands.has_permissions(manage_roles=True)
    @app_commands.describe(role="O cargo que será excluído permanentemente")
    @not_banned()
    async def cargo_excluir(self, ctx, role: discord.Role):
        try:
            nome_cargo = role.name
            await role.delete()
            embed = discord.Embed(description=f"✅ O cargo **{nome_cargo}** foi excluído.", color=discord.Color.red())
            await ctx.reply(embed=embed)
        except discord.Forbidden:
            await ctx.reply("❌ Eu não tenho permissão para excluir esse cargo (Hierarquia).", ephemeral=True)

    @cargo.command(name="lista", description="「 Cargos 」Mostra a lista de todos os cargos do servidor.", aliases=["list"])
    @commands.has_permissions(manage_roles=True)
    @not_banned()
    async def cargo_lista(self, ctx):
        roles = sorted(ctx.guild.roles, key=lambda r: r.position, reverse=True)

        lista_texto = ""
        for r in roles:
            if r.is_default():
                continue
            lista_texto += f"• {r.mention} — `{len(r.members)} membros`\n"

        if len(lista_texto) > 4000:
            lista_texto = lista_texto[:3900] + "\n...e outros cargos."

        embed = discord.Embed(
            title="🎭 Lista de Cargos do Servidor",
            description=lista_texto if lista_texto else "Nenhum cargo personalizado criado.",
            color=discord.Color.blue()
        )
        await ctx.reply(embed=embed)


async def setup(bot):
    await bot.add_cog(RolesCog(bot))
