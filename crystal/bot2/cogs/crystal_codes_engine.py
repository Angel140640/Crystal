"""
Crystal Codes — cog de integração.

Isso é o que efetivamente faz os arquivos .cc gerados/editados no Dashboard
(seção 📁 Crystal Codes — Arquivos) rodarem dentro do bot. Documentação da
linguagem em si: /docs/crystal-codes no site de docs.

Como funciona por baixo dos panos:
  1. A cada ~45s (`refresh_loop`), pra cada servidor com a Crystal Codes
     ligada (`config_servidores.crystal_codes_enabled`), busca os arquivos
     .cc salvos (`crystal_codes_files`) e recompila (crystalcodes.compiler)
     só se algo mudou desde a última vez.
  2. Comandos personalizados (`comando "..." { }`) viram slash commands
     daquele servidor, registrados dinamicamente.
  3. Os listeners do discord.py abaixo (on_member_join, on_message, ...)
     despacham pro motor sempre que o evento correspondente tiver pelo
     menos uma Faceta escutando naquele servidor.
  4. `var global` são carregadas em memória (Environment) na primeira
     execução depois de um reload e persistidas no Mongo
     (`crystal_codes_globals`) sempre que uma execução muda alguma.

Limitação conhecida: o cog `custom_commands.py` (comandos personalizados
"clássicos", sem ser Crystal Codes) também registra slash commands por
servidor e usa `tree.clear_commands(guild=...)` — isso apaga TODOS os
comandos daquele servidor antes de re-adicionar só os dele. Como este cog
evita fazer isso (só remove/adiciona os comandos que ele mesmo registrou),
o pior cenário é uma janela de até ~60s de comandos "piscando" quando os
dois sistemas sincronizam quase ao mesmo tempo — não é destrutivo, mas o
ideal a médio prazo é unificar os dois registradores num só. Fica como
próximo passo.
"""
from __future__ import annotations

import asyncio
import hashlib
import time
import typing

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.db import (
    config_servidores, crystal_codes_files, crystal_codes_globals,
    mod_config, xp_users, economy,
)
from crystalcodes import compile_program, Interpreter, Environment, CrystalCodesRuntimeError
from crystalcodes.compiler import GuildProgram, meta_literal
from crystalcodes.runtime import MembroObj, CanalObj, CargoObj, ServidorObj, CtxObj, TicketObj

ENABLED_CACHE_TTL = 30  # segundos
_TYPE_MAP = {
    "texto": "str",
    "numero": "float",
    "membro": "discord.Member",
    "cargo": "discord.Role",
    "canal": "discord.abc.GuildChannel",
    "booleano": "bool",
}
_PERM_CHECKS = {
    "qualquer": lambda perms: True,
    "moderador": lambda perms: perms.administrator or perms.moderate_members or perms.kick_members,
    "administrador": lambda perms: perms.administrator,
}


def _is_persistable(value) -> bool:
    if value is None or isinstance(value, (str, float, int, bool)):
        return True
    if isinstance(value, list):
        return all(_is_persistable(v) for v in value)
    return False


class CrystalCodesEngine(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._programs: dict[int, GuildProgram] = {}
        self._global_envs: dict[int, Environment] = {}
        self._file_hash: dict[int, str] = {}
        self._enabled_cache: dict[int, tuple[bool, float]] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._registered_commands: dict[int, set[str]] = {}

    async def cog_load(self):
        self.refresh_loop.start()

    async def cog_unload(self):
        self.refresh_loop.cancel()

    # ── carregamento / cache por servidor ───────────────────────────────────

    async def _is_enabled(self, guild_id: int) -> bool:
        cached = self._enabled_cache.get(guild_id)
        if cached and (time.monotonic() - cached[1]) < ENABLED_CACHE_TTL:
            return cached[0]
        cfg = await config_servidores.find_one({"guild_id": guild_id}) or {}
        enabled = bool(cfg.get("crystal_codes_enabled", False))
        self._enabled_cache[guild_id] = (enabled, time.monotonic())
        return enabled

    def _get_lock(self, guild_id: int) -> asyncio.Lock:
        lock = self._locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[guild_id] = lock
        return lock

    async def _get_global_env(self, guild_id: int, program: GuildProgram) -> Environment:
        env = self._global_envs.get(guild_id)
        if env is not None:
            return env
        env = Environment(parent=None)
        for nome, default in program.default_globals.items():
            doc = await crystal_codes_globals.find_one({"guild_id": guild_id, "name": nome})
            env.define(nome, doc["value"] if doc else default)
        self._global_envs[guild_id] = env
        return env

    async def _persist_dirty_globals(self, guild_id: int, interp: Interpreter):
        for nome in interp.dirty_globals:
            valor = interp.global_env.vars.get(nome)
            if not _is_persistable(valor):
                continue
            await crystal_codes_globals.update_one(
                {"guild_id": guild_id, "name": nome},
                {"$set": {"value": valor}},
                upsert=True,
            )

    async def _send_mod_log(self, guild: discord.Guild, titulo: str, texto: str):
        cfg = await mod_config.find_one({"guild_id": guild.id})
        canal_id = cfg.get("log_channel") if cfg else None
        canal = guild.get_channel(canal_id) if canal_id else None
        if not canal:
            return
        embed = discord.Embed(title=titulo, description=texto[:4000], color=discord.Color.purple())
        try:
            await canal.send(embed=embed)
        except discord.HTTPException:
            pass

    async def _flush_logs(self, guild: discord.Guild, interp: Interpreter):
        if not interp._pending_logs:
            return
        texto = "\n".join(f"• {linha}" for linha in interp._pending_logs[:15])
        titulo = f"💠 Crystal Codes — {interp.faceta_nome}" if interp.faceta_nome else "💠 Crystal Codes"
        await self._send_mod_log(guild, titulo, texto)

    # ── loop de recarregamento ───────────────────────────────────────────

    @tasks.loop(seconds=45)
    async def refresh_loop(self):
        for guild in list(self.bot.guilds):
            try:
                await self._refresh_guild(guild)
            except Exception as e:
                print(f"⚠️ Crystal Codes: erro ao atualizar {guild.id}: {e}")

    @refresh_loop.before_loop
    async def _before_refresh(self):
        await self.bot.wait_until_ready()

    async def _refresh_guild(self, guild: discord.Guild):
        enabled = await self._is_enabled(guild.id)

        if not enabled:
            if self._registered_commands.get(guild.id):
                await self._sync_commands(guild, GuildProgram())
            self._programs.pop(guild.id, None)
            self._file_hash.pop(guild.id, None)
            self._global_envs.pop(guild.id, None)
            return

        docs = await crystal_codes_files.find({"guild_id": guild.id}).to_list(length=100)
        files = {d["name"]: d.get("content", "") for d in docs}
        h = hashlib.sha256(repr(sorted(files.items())).encode("utf-8")).hexdigest()
        if self._file_hash.get(guild.id) == h and guild.id in self._programs:
            return

        self._file_hash[guild.id] = h
        program = compile_program(files)
        self._programs[guild.id] = program
        self._global_envs.pop(guild.id, None)

        await self._sync_commands(guild, program)

        if program.erros:
            texto = "\n".join(f"❌ **{fname}** — {msg}" for fname, msg in program.erros)
            await self._send_mod_log(guild, "🧩 Crystal Codes — erro ao carregar arquivo(s)", texto)

    # ── comandos personalizados (comando "..." { }) ─────────────────────────

    def _build_run_fn(self, faceta, comando_decl):
        async def run(interaction: discord.Interaction, valores: dict):
            perms = interaction.user.guild_permissions
            permissao = meta_literal(comando_decl.meta.get("permissao"), "qualquer")
            checker = _PERM_CHECKS.get(permissao, _PERM_CHECKS["qualquer"])
            if not checker(perms):
                await interaction.response.send_message(
                    "❌ Você não tem permissão para usar este comando.", ephemeral=True,
                )
                return

            guild = interaction.guild
            program = self._programs.get(guild.id)
            if program is None:
                await interaction.response.send_message("❌ Crystal Codes indisponível agora.", ephemeral=True)
                return
            global_env = await self._get_global_env(guild.id, program)

            ctx_obj = CtxObj(
                MembroObj(interaction.user),
                CanalObj(interaction.channel),
                ServidorObj(guild),
            )
            valores_ordenados = []
            for p in comando_decl.parametros:
                v = valores.get(p.nome)
                if isinstance(v, discord.Member):
                    v = MembroObj(v)
                elif isinstance(v, discord.Role):
                    v = CargoObj(v)
                elif isinstance(v, (discord.TextChannel, discord.VoiceChannel, discord.Thread)):
                    v = CanalObj(v)
                valores_ordenados.append(v)

            interp = Interpreter(
                bot=self.bot, guild=guild, global_env=global_env,
                lapidacoes=program.lapidacoes, xp_users=xp_users, economy=economy,
                mod_config=mod_config, faceta_nome=faceta.nome,
            )
            try:
                await interp.run_comando(comando_decl, ctx_obj, valores_ordenados, interaction)
            except CrystalCodesRuntimeError as e:
                msg = f"❌ Erro no script (linha {e.line}): {e.message}"
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
            except Exception as e:
                print(f"⚠️ Crystal Codes: erro inesperado no comando /{comando_decl.nome}: {e}")

            async with self._get_lock(guild.id):
                await self._persist_dirty_globals(guild.id, interp)
            await self._flush_logs(guild, interp)

        return run

    def _build_callback(self, faceta, comando_decl):
        run_fn = self._build_run_fn(faceta, comando_decl)

        param_specs = []
        for p in comando_decl.parametros:
            tipo_raw = meta_literal(p.meta.get("tipo"), "texto")
            py_tipo = _TYPE_MAP.get(tipo_raw, "str")
            obrigatorio = meta_literal(p.meta.get("obrigatorio"))
            obrigatorio = True if obrigatorio is None else bool(obrigatorio)
            param_specs.append((p.nome, py_tipo, obrigatorio))

        arg_defs = ["interaction: discord.Interaction"]
        for nome, py_tipo, obrigatorio in param_specs:
            if obrigatorio:
                arg_defs.append(f"{nome}: {py_tipo}")
            else:
                arg_defs.append(f"{nome}: typing.Optional[{py_tipo}] = None")

        kwargs_dict_src = ", ".join(f"{n!r}: {n}" for n, _, _ in param_specs)
        fn_src = (
            f"async def _cc_cmd({', '.join(arg_defs)}):\n"
            f"    await __run_fn(interaction, {{{kwargs_dict_src}}})\n"
        )
        namespace = {"discord": discord, "typing": typing, "__run_fn": run_fn}
        exec(fn_src, namespace)  # nosec — só gera a assinatura tipada, sem input externo
        fn = namespace["_cc_cmd"]

        descs = {}
        for p in comando_decl.parametros:
            d = meta_literal(p.meta.get("descricao"))
            if d:
                descs[p.nome] = d[:100]
        if descs:
            fn = app_commands.describe(**descs)(fn)
        return fn

    async def _sync_commands(self, guild: discord.Guild, program: GuildProgram):
        for nome in self._registered_commands.get(guild.id, set()):
            self.bot.tree.remove_command(nome, guild=guild)

        novos = set()
        vistos = set()
        for faceta, comando_decl in program.comandos:
            nome = comando_decl.nome.strip().lower().replace(" ", "-")[:32]
            if not nome or nome in vistos:
                continue
            vistos.add(nome)
            try:
                cb = self._build_callback(faceta, comando_decl)
                descricao = (meta_literal(comando_decl.meta.get("descricao")) or f"Comando {nome}")[:100]
                cmd = app_commands.Command(name=nome, description=descricao, callback=cb)
                self.bot.tree.add_command(cmd, guild=guild)
                novos.add(nome)
            except Exception as e:
                print(f"⚠️ Crystal Codes: falha ao registrar /{nome} em {guild.id}: {e}")

        self._registered_commands[guild.id] = novos
        try:
            await self.bot.tree.sync(guild=guild)
        except Exception as e:
            print(f"⚠️ Crystal Codes: falha ao sincronizar comandos em {guild.id}: {e}")

    # ── despacho genérico de eventos ────────────────────────────────────────

    async def _dispatch(self, guild: discord.Guild | None, evento: str, valores: list):
        if guild is None:
            return
        if not await self._is_enabled(guild.id):
            return
        program = self._programs.get(guild.id)
        if program is None:
            return
        handlers = program.events_index.get(evento)
        if not handlers:
            return

        global_env = await self._get_global_env(guild.id, program)
        for faceta, quando_decl in handlers:
            interp = Interpreter(
                bot=self.bot, guild=guild, global_env=global_env,
                lapidacoes=program.lapidacoes, xp_users=xp_users, economy=economy,
                mod_config=mod_config, faceta_nome=faceta.nome,
            )
            try:
                await interp.run_quando(quando_decl, valores)
            except CrystalCodesRuntimeError as e:
                interp._pending_logs.append(
                    f"❌ Erro na Faceta \"{faceta.nome}\" (evento `{evento}`, linha {e.line}): {e.message}"
                )
            except Exception as e:
                interp._pending_logs.append(f"❌ Erro inesperado na Faceta \"{faceta.nome}\": {e}")

            async with self._get_lock(guild.id):
                await self._persist_dirty_globals(guild.id, interp)
            await self._flush_logs(guild, interp)

    # ── listeners do discord.py — cobrem o subconjunto de eventos com
    #    integração pronta nesta versão do motor. Os demais eventos
    #    documentados (tickets, xp_ganho, sorteios, boosts, threads...)
    #    ainda dependem de um gancho equivalente dentro dos cogs que já
    #    cuidam desses sistemas — ver /docs/crystal-codes/eventos. ──────────

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self._dispatch(member.guild, "membro_entrou", [MembroObj(member)])

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self._dispatch(member.guild, "membro_saiu", [MembroObj(member)])

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        await self._dispatch(guild, "membro_banido", [MembroObj(user), ""])

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        await self._dispatch(guild, "membro_desbanido", [MembroObj(user)])

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        await self._dispatch(message.guild, "mensagem_enviada", [
            {"texto": message.content, "autor": MembroObj(message.author), "canal": CanalObj(message.channel)},
        ])

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if not message.guild or (message.author and message.author.bot):
            return
        await self._dispatch(message.guild, "mensagem_apagada", [
            {"texto": message.content, "autor": MembroObj(message.author) if message.author else None},
        ])

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        if guild is None or payload.member is None or payload.member.bot:
            return
        await self._dispatch(guild, "reacao_adicionada", [
            {"emoji": str(payload.emoji)}, MembroObj(payload.member),
        ])

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self._dispatch(getattr(channel, "guild", None), "canal_criado", [CanalObj(channel)])

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self._dispatch(getattr(channel, "guild", None), "canal_apagado", [CanalObj(channel)])

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        await self._dispatch(role.guild, "cargo_criado", [CargoObj(role)])

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        await self._dispatch(role.guild, "cargo_apagado", [CargoObj(role)])

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        antes, depois = set(before.roles), set(after.roles)
        for role in depois - antes:
            await self._dispatch(after.guild, "cargo_adicionado", [MembroObj(after), CargoObj(role)])
        for role in antes - depois:
            await self._dispatch(after.guild, "cargo_removido", [MembroObj(after), CargoObj(role)])

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        if before.channel is None and after.channel is not None:
            await self._dispatch(member.guild, "voz_entrou", [MembroObj(member), CanalObj(after.channel)])
        elif before.channel is not None and after.channel is None:
            await self._dispatch(member.guild, "voz_saiu", [MembroObj(member), CanalObj(before.channel)])
        elif before.channel is not None and after.channel is not None and before.channel.id != after.channel.id:
            await self._dispatch(member.guild, "voz_mudou", [
                MembroObj(member), CanalObj(before.channel), CanalObj(after.channel),
            ])


async def setup(bot: commands.Bot):
    await bot.add_cog(CrystalCodesEngine(bot))
