"""
Ponte dashboard → bot (a "1 cog que lê o que a API fala").

A dashboard/API não consegue fazer certas coisas sozinha, porque dependem do bot
estar dentro do servidor (tirar um snapshot, recriar canais, enviar uma mensagem
de teste). Então ela grava um "job" na coleção `dashboard_jobs` e este cog:

  1. consulta jobs pendentes a cada poucos segundos (consulta barata, só `status`);
  2. reivindica o job de forma atômica (se houver 2 bots no servidor, só 1 executa);
  3. executa e grava `status` = done | erro + `mensagem`.

Tipos: backup_create · backup_restore · automsg_teste · cc_restart · cc_validar · raid_lockdown_on · raid_lockdown_off
"""
import sys
import time

import discord
from discord.ext import commands, tasks

from utils.db import dashboard_jobs, server_backups_col, MensagemRepository
from utils.vip_decorator import is_server_premium


def _prefix_mod():
    return sys.modules.get("cogs.prefix")


class DashboardJobs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.processando: set = set()
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()

    @tasks.loop(seconds=6)
    async def worker(self):
        async for job in dashboard_jobs.find({"status": "pending"}).limit(5):
            guild = self.bot.get_guild(job.get("guild_id", 0))
            if not guild:
                continue                      # o outro bot (ou nenhum) cuida disso
            claim = await dashboard_jobs.find_one_and_update(
                {"_id": job["_id"], "status": "pending"},
                {"$set": {"status": "running", "bot_id": self.bot.user.id, "inicio": int(time.time())}},
            )
            if not claim:
                continue
            try:
                msg = await self._executar(guild, job)
                await dashboard_jobs.update_one(
                    {"_id": job["_id"]}, {"$set": {"status": "done", "mensagem": msg, "fim": int(time.time())}})
            except Exception as e:
                print(f"[DashboardJobs] {job.get('tipo')} falhou: {e!r}", flush=True)
                await dashboard_jobs.update_one(
                    {"_id": job["_id"]},
                    {"$set": {"status": "erro", "mensagem": str(e)[:300], "fim": int(time.time())}})

    @worker.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    async def _executar(self, guild: discord.Guild, job: dict) -> str:
        tipo = job.get("tipo")
        if tipo == "backup_create":
            return await self._backup_criar(guild, job)
        if tipo == "backup_restore":
            return await self._backup_restaurar(guild, job)
        if tipo == "automsg_teste":
            return await self._automsg_teste(guild, job)
        if tipo in ("raid_lockdown_on", "raid_lockdown_off"):
            return await self._lockdown(guild, job, ligar=tipo.endswith("_on"))
        if tipo in ("cc_restart", "cc_validar"):
            eng = self.bot.get_cog("CrystalCodesEngine")
            if not eng:
                raise RuntimeError("Motor Crystal Codes não carregado neste bot.")
            if tipo == "cc_validar":
                return await eng.validar(guild)
            await eng._console(guild.id, "info", f"↻ {job.get('nome') or 'Reinício'} solicitado pelo painel.")
            return await eng.reiniciar(guild)
        if tipo == "ticket_reload":
            tk = self.bot.get_cog("Ticket") or self.bot.get_cog("TicketCog") or next(
                (c for c in self.bot.cogs.values() if hasattr(c, "recarregar_paineis")), None)
            if not tk:
                raise RuntimeError("Cog de tickets não carregado neste bot.")
            return await tk.recarregar_paineis(guild.id)
        if tipo == "flow_reload":
            fl = self.bot.get_cog("CrystalFlow")
            if not fl:
                raise RuntimeError("Motor Crystal Flow não carregado neste bot.")
            await fl._console(guild.id, "info", "↻ Recarregamento solicitado pelo painel.")
            return await fl.recarregar(guild.id)
        raise RuntimeError(f"Tipo de job desconhecido: {tipo}")

    # ───────────────────────────── antiraid ─────────────────────────────
    async def _lockdown(self, guild, job, ligar: bool) -> str:
        from cogs.iamod import _iniciar_lockdown, _encerrar_lockdown, _cfg_modulo
        from utils.db import ia_mod_config
        quem = job.get("nome") or "painel"
        if not ligar:
            await _encerrar_lockdown(guild, f"Lockdown encerrado pela dashboard ({quem})")
            return "Lockdown encerrado."
        cfg = _cfg_modulo(await ia_mod_config.find_one({"guild_id": guild.id}) or {}, "antiraid")
        await _iniciar_lockdown(guild, cfg["lockdown_min"], cfg["travar_convites"],
                                f"Lockdown manual pela dashboard ({quem})")
        return f"Lockdown iniciado por {cfg['lockdown_min']} min. Quem entrar agora será punido."

    # ───────────────────────── mensagens automáticas ─────────────────────────
    async def _automsg_teste(self, guild, job) -> str:
        from cogs.autoMessages import enviar_mensagem
        msg = await MensagemRepository.buscar(guild.id, job.get("nome", ""))
        if not msg:
            raise RuntimeError("Mensagem não encontrada.")
        ok, motivo = await enviar_mensagem(self.bot, msg)
        if not ok:
            raise RuntimeError(motivo)
        return "Mensagem de teste enviada."

    # ───────────────────────────── backups ─────────────────────────────
    async def _backup_criar(self, guild, job) -> str:
        p = _prefix_mod()
        if not p:
            raise RuntimeError("Módulo de servidor não carregado.")
        nome = (job.get("nome") or "").strip()[:50]
        if not nome:
            raise RuntimeError("Informe um nome válido para o backup.")
        existente = await server_backups_col.find_one({"guild_id": guild.id, "nome": nome})
        premium = await is_server_premium(guild.id)
        limite = p.MAX_BACKUPS_PREMIUM if premium else p.MAX_BACKUPS_FREE
        qtd = await server_backups_col.count_documents({"guild_id": guild.id, "automatico": {"$ne": True}})
        if not existente and qtd >= limite:
            raise RuntimeError(f"Limite de {limite} backup(s) atingido ({qtd}/{limite})."
                               + ("" if premium else " Ative o Premium de Servidor para subir o limite."))
        snap = p._snapshot_guild(guild)
        await server_backups_col.update_one(
            {"guild_id": guild.id, "nome": nome},
            {"$set": {"guild_id": guild.id, "nome": nome, "data": snap,
                      "criado_em": int(time.time()), "criado_por": int(job.get("user_id") or 0)}},
            upsert=True,
        )
        canais = len(snap["canais_sem_categoria"]) + sum(len(c["canais"]) for c in snap["categorias"])
        return f"Backup '{nome}' criado: {len(snap['categorias'])} categorias, {canais} canais, {len(snap['cargos'])} cargos."

    async def _backup_restaurar(self, guild, job) -> str:
        p = _prefix_mod()
        servidor = self.bot.get_cog("Servidor")
        if not p or not servidor:
            raise RuntimeError("Módulo de servidor não carregado.")
        nome = (job.get("nome") or "").strip()[:50]
        backup = await server_backups_col.find_one({"guild_id": guild.id, "nome": nome})
        if not backup:
            raise RuntimeError(f"Nenhum backup chamado '{nome}'.")
        if guild.id in servidor.guilds_processando:
            raise RuntimeError("Já existe uma criação ou restauração em andamento neste servidor.")

        servidor.guilds_processando.add(guild.id)
        try:
            nome_auto = f"auto_antes_restaurar_{int(time.time())}"
            try:
                await p._criar_backup_automatico(guild, int(job.get("user_id") or 0), nome_auto)
            except Exception as e:
                print(f"[DashboardJobs] backup automático falhou: {e!r}", flush=True)

            razao = f"Restauração de backup pela dashboard (usuário {job.get('user_id')})"
            canal_log = await guild.create_text_channel("📋restauracao-backup", reason=razao)
            log_msg = await canal_log.send(embed=discord.Embed(
                title="🗑️ Apagando canais e cargos atuais...",
                description="Restauração iniciada pela dashboard. Backup de segurança salvo.",
                color=discord.Color.orange()))
            apag_c, apag_r = await p._apagar_tudo(guild, canal_preservar_id=canal_log.id)
            log_msg = await p._log_progresso(guild, canal_log.id, log_msg, discord.Embed(
                title="🛠️ Restaurando backup...",
                description=f"Apagados: **{apag_c}** canais, **{apag_r}** cargos.\nRecriando `{backup['nome']}`...",
                color=discord.Color.blurple()))
            cats, chs, roles = await p._restaurar_snapshot(guild, backup["data"])
            final = discord.Embed(
                title="✅ Backup restaurado!",
                description=(f"**Apagados:** {apag_c} canais, {apag_r} cargos\n"
                             f"**Recriados:** {cats} categorias, {chs} canais, {roles} cargos\n\n"
                             "Este canal de log pode ser apagado manualmente."),
                color=discord.Color.green())
            await p._relatorio_final(guild, canal_log.id, log_msg, "📋restauracao-backup", final, reason=razao)
            await p._apagar_backup_automatico(guild.id, nome_auto)
            return f"Backup restaurado: {cats} categorias, {chs} canais, {roles} cargos."
        finally:
            servidor.guilds_processando.discard(guild.id)


async def setup(bot):
    await bot.add_cog(DashboardJobs(bot))
