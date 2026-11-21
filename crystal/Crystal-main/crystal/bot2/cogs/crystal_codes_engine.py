"""
Crystal Codes — cog de integração.

Isso é o que efetivamente faz os arquivos .cc gerados/editados no Dashboard
(seção 📁 Crystal Codes — Arquivos) rodarem dentro do bot. Documentação da
linguagem em si: /docs/crystal-codes no site de docs.

Como funciona por baixo dos panos:
  1. A cada ~45s (`refresh_loop`), pra cada servidor com a Crystal Codes
     ligada (`config_servidores.crystal_codes_enabled`), busca os arquivos
     .cc salvos (`crystal_codes_files`) e recompila (crystalcodes.compiler)
     só se algo mudou desde a última vez. Só entram no programa os módulos
     que declararem `autorizacao: TOKEN` — os demais ficam de fora e viram
     um erro reportado no canal de logs (ver crystalcodes/compiler.py).
  2. Comandos personalizados (`comando "..." { }`) são comandos de PREFIXO
     daquele servidor (o mesmo prefixo configurado em cogs/prefix.py, ex.:
     `*ping`) — não são mais slash commands. São resolvidos via `on_message`
     contra um índice nome->comando construído a cada refresh, sem precisar
     registrar nada no `bot.tree`.
  3. Os listeners do discord.py abaixo (on_member_join, on_message, ...)
     despacham pro motor sempre que o evento correspondente tiver pelo
     menos um Módulo escutando naquele servidor.
  4. `var global` são carregadas em memória (Environment) na primeira
     execução depois de um reload e persistidas no Mongo
     (`crystal_codes_globals`) sempre que uma execução muda alguma.

Limitação conhecida: o cog `custom_commands.py` (comandos personalizados
"clássicos", sem ser Crystal Codes) também roda comandos de prefixo via
`on_message`, com seu próprio índice nome->comando por servidor. Se alguém
cadastrar o mesmo nome nos dois sistemas ao mesmo tempo, os dois listeners
disparam (cada `on_message` de cada cog roda independente) e a pessoa recebe
duas respostas. Não é destrutivo, mas o ideal a médio prazo é unificar os
dois num só índice/dispatcher. Fica como próximo passo — por enquanto, evite
usar o mesmo nome de comando nos dois sistemas no mesmo servidor.
"""
from __future__ import annotations

import asyncio
import hashlib
import shlex
import time

from utils.cache import cached_find_one
import discord
from discord.ext import commands, tasks

from utils.db import (
    config_servidores, crystal_codes_files, crystal_codes_globals, crystal_codes_console,
    mod_config, xp_users, economy, tickets_db, prefixes,
)
from utils.ban_decorator import _is_user_banned, _is_server_banned
from crystalcodes import compile_program, Interpreter, Environment, CrystalCodesRuntimeError
from crystalcodes.compiler import GuildProgram, meta_literal
from crystalcodes.runtime import (
    MembroObj, CanalObj, CargoObj, ServidorObj, CtxObj, MensagemObj, TicketObj,
)

ENABLED_CACHE_TTL = 30  # segundos
DEFAULT_PREFIX = "*"    # precisa bater com DEFAULT_PREFIX em app.py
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
        # guild_id -> {nome_do_comando: (ast.Modulo, ast.ComandoDecl)}
        self._comando_index: dict[int, dict[str, tuple]] = {}
        self._console_n: dict[int, int] = {}
        self._dispatch_visto: dict[tuple, float] = {}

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

    async def _get_prefix(self, guild_id: int) -> str:
        doc = await cached_find_one(prefixes, {"guild_id": guild_id}, ttl=30)
        return (doc or {}).get("prefix", DEFAULT_PREFIX)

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

    # ── console (aparece na aba "Console" do painel Crystal Codes) ──────────

    async def _console(self, guild_id: int, nivel: str, texto: str, modulo: str = ""):
        """Grava uma linha no console do painel. nivel: info | ok | aviso | erro | log."""
        try:
            await crystal_codes_console.insert_one({
                "guild_id": guild_id, "ts": int(time.time()), "nivel": nivel,
                "modulo": modulo[:60], "texto": str(texto)[:500],
            })
            n = self._console_n.get(guild_id, 0) + 1
            self._console_n[guild_id] = n
            if n % 40 == 0:   # mantém só as últimas 300 linhas por servidor
                ultimas = await crystal_codes_console.find({"guild_id": guild_id}, {"_id": 1}) \
                    .sort("ts", -1).skip(300).limit(1).to_list(length=1)
                if ultimas:
                    await crystal_codes_console.delete_many({"guild_id": guild_id, "_id": {"$lte": ultimas[0]["_id"]}})
        except Exception as e:
            print(f"[Crystal Codes] console falhou: {e!r}")

    async def reiniciar(self, guild: discord.Guild) -> str:
        """Limpa caches do servidor e recompila na hora (botão Reiniciar/Iniciar/Parar do painel)."""
        self._enabled_cache.pop(guild.id, None)
        self._file_hash.pop(guild.id, None)
        self._global_envs.pop(guild.id, None)
        await self._refresh_guild(guild)
        programa = self._programs.get(guild.id)
        if not await self._is_enabled(guild.id):
            return "Crystal Codes parada neste servidor."
        if programa is None:
            return "Nada para carregar."
        return (f"Programa carregado: {len(programa.modulos)} módulo(s), {len(programa.comandos)} comando(s), "
                f"{sum(len(v) for v in programa.events_index.values())} evento(s), {len(programa.erros)} erro(s).")

    async def validar(self, guild: discord.Guild) -> str:
        """Compila os arquivos sem aplicar e escreve o resultado no console."""
        docs = await crystal_codes_files.find({"guild_id": guild.id}).to_list(length=100)
        programa = compile_program({d["name"]: d.get("content", "") for d in docs})
        for fname, msg in programa.erros:
            await self._console(guild.id, "erro", f"{fname}: {msg}")
        if programa.erros:
            return f"{len(programa.erros)} erro(s) encontrado(s) — veja o Console."
        await self._console(guild.id, "ok", f"Validação ok: {len(docs)} arquivo(s), {len(programa.modulos)} módulo(s), {len(programa.comandos)} comando(s).")
        return f"Tudo certo: {len(docs)} arquivo(s), {len(programa.modulos)} módulo(s), {len(programa.comandos)} comando(s)."

    async def _send_mod_log(self, guild: discord.Guild, titulo: str, texto: str):
        _nivel = "erro" if ("❌" in texto or "erro" in titulo.lower()) else "log"
        for _l in [x.lstrip("• ").strip() for x in texto.split("\n") if x.strip()][:15]:
            await self._console(guild.id, _nivel, _l, titulo.replace("💠 Crystal Codes — ", "").replace("💠 Crystal Codes", ""))
        cfg = await mod_config.find_one({"guild_id": guild.id})
        canal_id = cfg.get("log_channel") if cfg else None
        canal = guild.get_channel(canal_id) if canal_id else None
        if not canal:
            # Sem canal de logs configurado o erro de script simplesmente sumia.
            # Pelo menos deixa no console do bot pra dar pra depurar.
            print(f"[Crystal Codes] {guild.name} ({guild.id}) — {titulo}: {texto}")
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
        titulo = f"💠 Crystal Codes — {interp.modulo_nome}" if interp.modulo_nome else "💠 Crystal Codes"
        await self._send_mod_log(guild, titulo, texto)

    # ── agendar(em:, executar:) — roda uma lapidação depois de um tempo,
    #    mesmo após o evento/comando que chamou agendar() já ter terminado ──

    def _fazer_agendar_callback(self, guild: discord.Guild):
        """Fábrica de callback passado pro Interpreter — mantém a persistência
        no Mongo e o flush de logs centralizados aqui no cog (o motor em
        crystalcodes/ não toca em Mongo além das collections de xp/economia
        que já recebe prontas)."""
        def _callback(segundos: float, nome_lapidar: str, valores: list, line: int, modulo_nome: str):
            self.bot.loop.create_task(
                self._executar_agendado(guild.id, segundos, nome_lapidar, valores, line, modulo_nome)
            )
        return _callback

    async def _executar_agendado(self, guild_id: int, segundos: float, nome_lapidar: str,
                                  valores: list, line: int, modulo_nome: str):
        await asyncio.sleep(segundos)

        guild = self.bot.get_guild(guild_id)
        program = self._programs.get(guild_id)
        if guild is None or program is None:
            return  # bot saiu do servidor / Crystal Codes foi desativada nesse meio tempo
        if nome_lapidar not in program.lapidacoes:
            return  # a lapidação foi removida/renomeada nesse meio tempo

        global_env = await self._get_global_env(guild_id, program)
        interp = Interpreter(
            bot=self.bot, guild=guild, global_env=global_env,
            lapidacoes=program.lapidacoes, xp_users=xp_users, economy=economy,
            mod_config=mod_config, tickets_db=tickets_db, modulo_nome=modulo_nome,
            agendar_callback=self._fazer_agendar_callback(guild),
        )
        try:
            await interp.call_lapidar(nome_lapidar, valores, line)
        except CrystalCodesRuntimeError as e:
            interp._pending_logs.append(f"❌ Erro na lapidação agendada \"{nome_lapidar}\": {e.message}")
        except Exception as e:
            interp._pending_logs.append(f"❌ Erro inesperado na lapidação agendada \"{nome_lapidar}\": {e}")

        async with self._get_lock(guild_id):
            await self._persist_dirty_globals(guild_id, interp)
        await self._flush_logs(guild, interp)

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
            if self._programs.pop(guild.id, None) is not None:
                await self._console(guild.id, "aviso", "■ Crystal Codes parada neste servidor.")
            self._file_hash.pop(guild.id, None)
            self._global_envs.pop(guild.id, None)
            self._comando_index.pop(guild.id, None)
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

        self._reindex_comandos(guild.id, program)
        await self._console(
            guild.id, "ok" if not program.erros else "aviso",
            f"▶ Programa carregado: {len(program.modulos)} módulo(s), {len(program.comandos)} comando(s), "
            f"{sum(len(v) for v in program.events_index.values())} evento(s)"
            + (f", {len(program.erros)} arquivo(s) com erro" if program.erros else "."))

        if program.erros:
            texto = "\n".join(f"❌ **{fname}** — {msg}" for fname, msg in program.erros)
            await self._send_mod_log(guild, "🧩 Crystal Codes — erro ao carregar arquivo(s)", texto)

    def _reindex_comandos(self, guild_id: int, program: GuildProgram):
        """Reconstrói o índice nome -> (modulo, comando) usado pelo `on_message`
        pra resolver comandos de prefixo, sem precisar registrar nada no bot."""
        indice: dict[str, tuple] = {}
        for modulo, comando_decl in program.comandos:
            nome = comando_decl.nome.strip().lower().replace(" ", "-")
            if not nome or nome in indice:
                continue
            indice[nome] = (modulo, comando_decl)
        self._comando_index[guild_id] = indice

    # ── comandos personalizados (comando "..." { }) — via PREFIXO ───────────

    async def _converter_parametro(self, ctx: commands.Context, tipo_raw: str, cru: str):
        if tipo_raw == "numero":
            try:
                return float(cru.replace(",", "."))
            except ValueError:
                return None
        if tipo_raw == "booleano":
            return cru.strip().lower() in ("sim", "s", "true", "1", "verdadeiro")
        if tipo_raw == "membro":
            try:
                membro = await commands.MemberConverter().convert(ctx, cru)
            except commands.BadArgument:
                return None
            return MembroObj(membro)
        if tipo_raw == "cargo":
            try:
                cargo = await commands.RoleConverter().convert(ctx, cru)
            except commands.BadArgument:
                return None
            return CargoObj(cargo)
        if tipo_raw == "canal":
            try:
                canal = await commands.TextChannelConverter().convert(ctx, cru)
            except commands.BadArgument:
                return None
            return CanalObj(canal)
        return cru  # texto

    async def _resolver_parametros(self, ctx: commands.Context, comando_decl, args_texto: str):
        try:
            partes = shlex.split(args_texto) if args_texto.strip() else []
        except ValueError:
            # aspas desbalanceadas etc — cai pro split ingênuo em vez de quebrar
            partes = args_texto.split()

        valores = []
        for i, p in enumerate(comando_decl.parametros):
            tipo_raw = meta_literal(p.meta.get("tipo"), "texto")
            obrigatorio = meta_literal(p.meta.get("obrigatorio"))
            obrigatorio = True if obrigatorio is None else bool(obrigatorio)

            cru = partes[i] if i < len(partes) else None
            if (cru is not None and tipo_raw == "texto"
                    and i == len(comando_decl.parametros) - 1 and len(partes) > i + 1):
                # último parâmetro de texto: leva o resto da linha (ex.: o
                # `motivo` de "*avisar @fulano spam no chat" é "spam no chat",
                # não só "spam").
                cru = " ".join(partes[i:])
            if cru is None:
                if obrigatorio:
                    prefixo = await self._get_prefix(ctx.guild.id)
                    uso = " ".join(f"<{pp.nome}>" for pp in comando_decl.parametros)
                    return None, f"❌ Uso: `{prefixo}{comando_decl.nome} {uso}`".rstrip()
                valores.append(None)
                continue

            valor = await self._converter_parametro(ctx, tipo_raw, cru)
            if valor is None and obrigatorio:
                return None, f"❌ Valor inválido para **{p.nome}**: `{cru}`"
            valores.append(valor)
        return valores, None

    async def _executar_comando_prefixo(self, message: discord.Message, modulo, comando_decl, args_texto: str):
        guild = message.guild

        perms = message.author.guild_permissions
        permissao = meta_literal(comando_decl.meta.get("permissao"), "qualquer")
        checker = _PERM_CHECKS.get(permissao, _PERM_CHECKS["qualquer"])
        if not checker(perms):
            await message.reply("❌ Você não tem permissão para usar este comando.", mention_author=False)
            return

        program = self._programs.get(guild.id)
        if program is None:
            await message.reply("❌ Crystal Codes indisponível agora.", mention_author=False)
            return

        ctx = await self.bot.get_context(message)
        valores_ordenados, erro = await self._resolver_parametros(ctx, comando_decl, args_texto)
        if erro:
            await message.reply(erro, mention_author=False)
            return

        global_env = await self._get_global_env(guild.id, program)
        ctx_obj = CtxObj(
            MembroObj(message.author),
            CanalObj(message.channel),
            ServidorObj(guild),
        )

        async def responder(texto: str):
            await message.reply(texto, mention_author=False)

        interp = Interpreter(
            bot=self.bot, guild=guild, global_env=global_env,
            lapidacoes=program.lapidacoes, xp_users=xp_users, economy=economy,
            mod_config=mod_config, tickets_db=tickets_db, modulo_nome=modulo.nome,
            agendar_callback=self._fazer_agendar_callback(guild),
        )
        try:
            await interp.run_comando(comando_decl, ctx_obj, valores_ordenados, responder)
        except CrystalCodesRuntimeError as e:
            msg = f"❌ Erro no script (linha {e.line}): {e.message}"
            await message.reply(msg, mention_author=False)
        except Exception as e:
            print(f"⚠️ Crystal Codes: erro inesperado no comando {comando_decl.nome}: {e}")

        async with self._get_lock(guild.id):
            await self._persist_dirty_globals(guild.id, interp)
        await self._flush_logs(guild, interp)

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
        for modulo, quando_decl in handlers:
            _k = (guild.id, evento, modulo.nome)
            _agora = time.monotonic()
            if _agora - self._dispatch_visto.get(_k, 0) > 10:
                self._dispatch_visto[_k] = _agora
                await self._console(guild.id, "info", f"⚡ evento `{evento}` → módulo \"{modulo.nome}\"", modulo.nome)
            interp = Interpreter(
                bot=self.bot, guild=guild, global_env=global_env,
                lapidacoes=program.lapidacoes, xp_users=xp_users, economy=economy,
                mod_config=mod_config, tickets_db=tickets_db, modulo_nome=modulo.nome,
                agendar_callback=self._fazer_agendar_callback(guild),
            )
            try:
                await interp.run_quando(quando_decl, valores)
            except CrystalCodesRuntimeError as e:
                interp._pending_logs.append(
                    f"❌ Erro no Módulo \"{modulo.nome}\" (evento `{evento}`, linha {e.line}): {e.message}"
                )
            except Exception as e:
                interp._pending_logs.append(f"❌ Erro inesperado no Módulo \"{modulo.nome}\": {e}")

            async with self._get_lock(guild.id):
                await self._persist_dirty_globals(guild.id, interp)
            await self._flush_logs(guild, interp)

    # ── listeners do discord.py — cobrem o subconjunto de eventos com
    #    integração pronta nesta versão do motor. Tickets já têm gancho
    #    (ver bloco "tickets" abaixo). Os demais eventos documentados
    #    (xp_ganho, sorteios, boosts, threads...) ainda dependem de um gancho
    #    equivalente dentro dos cogs que cuidam desses sistemas — ver
    #    /docs/crystal-codes/eventos. ──────────

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self._dispatch(member.guild, "membro_entrou", [MembroObj(member)])

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self._dispatch(member.guild, "membro_saiu", [MembroObj(member)])

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        motivo = ""
        try:
            entrada = await guild.fetch_ban(user)
            motivo = entrada.reason or ""
        except discord.HTTPException:
            pass  # sem permissão de ver banimentos / já foi revertido
        await self._dispatch(guild, "membro_banido", [MembroObj(user), motivo])

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        await self._dispatch(guild, "membro_desbanido", [MembroObj(user)])

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        await self._dispatch(message.guild, "mensagem_enviada", [MensagemObj(message)])

        # ── comandos de prefixo (comando "..." { } dentro de um `modulo`) ──
        if not await self._is_enabled(message.guild.id):
            return
        indice = self._comando_index.get(message.guild.id)
        if not indice:
            return

        prefixo = await self._get_prefix(message.guild.id)
        if not message.content.startswith(prefixo):
            return
        resto = message.content[len(prefixo):].strip()
        if not resto:
            return
        partes = resto.split(maxsplit=1)
        nome_cmd = partes[0].lower()
        args_texto = partes[1] if len(partes) > 1 else ""

        alvo = indice.get(nome_cmd)
        if alvo is None:
            return

        # não deixa a Crystal Codes sequestrar um comando nativo do bot
        # (ex.: alguém criando um comando "ban" pela dashboard).
        ctx = await self.bot.get_context(message)
        if ctx.valid:
            return

        # usuário/servidor banido não executa comandos dinâmicos (mesma regra do @not_banned)
        if await _is_user_banned(message.author.id) or await _is_server_banned(message.guild.id):
            return

        modulo, comando_decl = alvo
        await self._executar_comando_prefixo(message, modulo, comando_decl, args_texto)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if not message.guild or (message.author and message.author.bot):
            return
        await self._dispatch(message.guild, "mensagem_apagada", [MensagemObj(message)])

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        if guild is None or payload.member is None or payload.member.bot:
            return
        reacao = {"emoji": str(payload.emoji), "mensagem_id": str(payload.message_id)}
        canal = guild.get_channel_or_thread(payload.channel_id)
        if canal is not None:
            reacao["canal"] = CanalObj(canal)
        await self._dispatch(guild, "reacao_adicionada", [reacao, MembroObj(payload.member)])

    # ── tickets ─────────────────────────────────────────────────────────────
    # cogs/ticket.py faz `bot.dispatch("crystal_ticket_aberto", guild, doc, usuario)`
    # (e _reivindicado / _fechado) — aqui a gente traduz o documento do Mongo
    # num `ticket` da linguagem e dispara o `quando ticket_*` dos Módulos.

    async def _resolver_membro(self, guild: discord.Guild, user_id):
        if not user_id:
            return None
        membro = guild.get_member(user_id)
        if membro is not None:
            return membro
        try:
            return await guild.fetch_member(user_id)
        except discord.HTTPException:
            return None

    async def _dispatch_ticket(self, guild: discord.Guild | None, evento: str, doc: dict, usuario):
        if guild is None or not doc:
            return
        if not await self._is_enabled(guild.id):
            return
        program = self._programs.get(guild.id)
        if program is None or evento not in program.events_index:
            return  # nenhum Módulo escuta esse evento — nem gasta fetch

        autor = await self._resolver_membro(guild, doc.get("user_id"))
        if evento == "ticket_reivindicado":
            ticket = TicketObj(doc, guild, autor=autor, staff=usuario)
            valores = [ticket, MembroObj(usuario)] if usuario else [ticket, None]
        elif evento == "ticket_fechado":
            ticket = TicketObj(doc, guild, autor=autor)
            valores = [ticket, MembroObj(usuario)] if usuario else [ticket, None]
        else:  # ticket_aberto
            ticket = TicketObj(doc, guild, autor=autor)
            valores = [ticket]
        await self._dispatch(guild, evento, valores)

    @commands.Cog.listener()
    async def on_crystal_ticket_aberto(self, guild, doc, usuario=None):
        await self._dispatch_ticket(guild, "ticket_aberto", doc, usuario)

    @commands.Cog.listener()
    async def on_crystal_ticket_reivindicado(self, guild, doc, usuario=None):
        await self._dispatch_ticket(guild, "ticket_reivindicado", doc, usuario)

    @commands.Cog.listener()
    async def on_crystal_ticket_fechado(self, guild, doc, usuario=None):
        await self._dispatch_ticket(guild, "ticket_fechado", doc, usuario)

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
