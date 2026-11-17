"""
Crystal Flow — motor que executa os projetos visuais (blocos estilo Scratch) feitos no painel.

Como funciona:
  1. A cada ~30s (`refresh_loop`) e quando o painel pede (job `flow_reload`), carrega os
     projetos ativos de `crystal_flow_projects` e indexa os "chapéus" (blocos de evento).
  2. Os listeners do discord.py abaixo transformam cada acontecimento num dicionário
     de evento e disparam todos os chapéus daquele tipo.
  3. `tick` (a cada 15s) dispara os chapéus de tempo (a cada N min / todo dia às / toda semana).
  4. Cada execução é um `Runtime` (crystalflow/engine.py) com limites de passos/tempo/ações.
     Variáveis do servidor são persistidas em `crystal_flow_vars`; erros e logs vão pro
     console do painel (`crystal_flow_console`).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from utils.db import (
    crystal_flow_projects, crystal_flow_vars, crystal_flow_console, prefixes,
)
from crystalflow import engine
from crystalflow import actions  # noqa: F401  (registra os blocos de Discord/web/IA)
from crystalflow.engine import (
    Runtime, VarStore, FlowError, hat_confere, mapa_variaveis, blocos_topo, num, txt,
)
from crystalflow.actions import montar_fmt

BRT = timezone(timedelta(hours=-3))
MAX_PROJETOS = 10
MAX_SIMULTANEAS = 8          # execuções ao mesmo tempo por servidor
MAX_POR_JANELA = 40          # execuções por janela de 10s por servidor
PROFUNDIDADE_SINAL = 4
UNIDADES = {"s": 1, "m": 60, "h": 3600}


def _membro_ev(m) -> dict:
    if m is None:
        return {}
    return {"member": m.id, "member_mention": m.mention, "member_name": getattr(m, "display_name", m.name),
            "member_tag": str(m), "member_avatar": str(m.display_avatar.url)}


def _canal_ev(c) -> dict:
    return {"channel": c.id, "channel_name": getattr(c, "name", "")} if c else {}


def _cargo_ev(r) -> dict:
    return {"role": r.id, "role_name": r.name}


class CrystalFlow(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.projetos: dict[int, list[dict]] = {}      # guild_id -> [projeto compilado]
        self.lojas: dict[int, VarStore] = {}           # guild_id -> variáveis globais
        self.shared: dict[int, dict] = {}              # guild_id -> estado compartilhado (cooldowns...)
        self.ativas: dict[int, int] = {}               # guild_id -> execuções em andamento
        self.janela: dict[int, list] = {}              # guild_id -> [inicio, qtd]
        self.travas: dict[int, asyncio.Lock] = {}
        self.ultimo: dict[str, float | str] = {}       # chave de timer -> última execução
        self.console_n: dict[int, int] = {}
        self.avisou: dict[int, float] = {}
        self.tarefas: set = set()
        self.prefix_cache: dict[int, tuple[float, str]] = {}

    async def cog_load(self):
        self.refresh_loop.start()
        self.tick.start()

    async def cog_unload(self):
        self.refresh_loop.cancel()
        self.tick.cancel()
        for t in list(self.tarefas):
            t.cancel()

    # ── console ─────────────────────────────────────────────────────────
    async def _console(self, gid: int, nivel: str, texto: str, fluxo: str = ""):
        try:
            await crystal_flow_console.insert_one({
                "guild_id": gid, "ts": int(time.time()), "nivel": nivel,
                "fluxo": fluxo[:60], "texto": str(texto)[:500]})
            n = self.console_n.get(gid, 0) + 1
            self.console_n[gid] = n
            if n % 40 == 0:
                ult = await crystal_flow_console.find({"guild_id": gid}, {"_id": 1}) \
                    .sort("ts", -1).skip(300).limit(1).to_list(length=1)
                if ult:
                    await crystal_flow_console.delete_many({"guild_id": gid, "_id": {"$lte": ult[0]["_id"]}})
        except Exception as e:
            print(f"[Crystal Flow] console falhou: {e!r}", flush=True)

    # ── carregamento ────────────────────────────────────────────────────
    def _compilar(self, doc: dict) -> dict | None:
        ws = doc.get("workspace") or {}
        topo = blocos_topo(ws)
        hats, procs = {}, {}
        for b in topo:
            t = b.get("type", "")
            if t == "proc_def":
                nome = txt((b.get("fields") or {}).get("NAME")).strip()
                if nome:
                    procs[nome] = b
            elif t.startswith("evt_") or t == "flow_start":
                hats.setdefault(t, []).append(b)
        h = hashlib.md5(json.dumps(ws, sort_keys=True, default=str).encode()).hexdigest()
        return {"nome": doc.get("name") or "fluxo", "hats": hats, "procs": procs,
                "varmap": mapa_variaveis(ws), "hash": h}

    async def recarregar(self, guild_id: int | None = None) -> str:
        filtro = {"enabled": True}
        if guild_id:
            filtro["guild_id"] = guild_id
        ids = {g.id for g in self.bot.guilds}
        docs = await crystal_flow_projects.find(filtro).to_list(length=2000)
        novos: dict[int, list] = {}
        for d in docs:
            gid = d.get("guild_id")
            if gid not in ids:
                continue
            if len(novos.setdefault(gid, [])) >= MAX_PROJETOS:
                continue
            try:
                c = self._compilar(d)
            except Exception as e:
                await self._console(gid, "erro", f"Projeto '{d.get('name')}' inválido: {e}", d.get("name") or "")
                continue
            novos[gid].append(c)
        alvo = [guild_id] if guild_id else list(set(self.projetos) | set(novos))
        for gid in alvo:
            antigo = self.projetos.get(gid, [])
            novo = novos.get(gid, [])
            if not novo:
                self.projetos.pop(gid, None)
                if antigo:
                    self.lojas.pop(gid, None)
                continue
            self.projetos[gid] = novo
            if [p["hash"] for p in antigo] != [p["hash"] for p in novo]:
                for p in novo:
                    if p["hash"] not in {x["hash"] for x in antigo}:
                        n = sum(len(v) for v in p["hats"].values())
                        await self._console(gid, "ok", f"✅ Fluxo '{p['nome']}' carregado ({n} evento(s)).", p["nome"])
                        # dispara "quando o bot iniciar/fluxo ligar"
                        for hat in p["hats"].get("flow_start", []):
                            g = self.bot.get_guild(gid)
                            if g:
                                self._lancar(g, p, hat, {})
        return f"{sum(len(v) for v in self.projetos.values())} fluxo(s) ativo(s)"

    @tasks.loop(seconds=30)
    async def refresh_loop(self):
        try:
            await self.recarregar()
        except Exception as e:
            print(f"[Crystal Flow] refresh falhou: {e!r}", flush=True)

    @refresh_loop.before_loop
    async def _antes_refresh(self):
        await self.bot.wait_until_ready()

    async def _loja(self, gid: int) -> VarStore:
        if gid not in self.lojas:
            docs = await crystal_flow_vars.find({"guild_id": gid}).to_list(length=500)
            self.lojas[gid] = VarStore(docs)
        return self.lojas[gid]

    async def _salvar_vars(self, gid: int, loja: VarStore):
        alt = loja.alteradas()
        if not alt:
            return
        async with self.travas.setdefault(gid, asyncio.Lock()):
            for nome, valor in alt.items():
                await crystal_flow_vars.update_one({"guild_id": gid, "name": nome},
                                                   {"$set": {"value": valor}}, upsert=True)
            loja.marcar_salvas()

    # ── execução ────────────────────────────────────────────────────────
    def _permitido(self, gid: int) -> bool:
        if self.ativas.get(gid, 0) >= MAX_SIMULTANEAS:
            return False
        agora = time.monotonic()
        j = self.janela.setdefault(gid, [agora, 0])
        if agora - j[0] > 10:
            j[0], j[1] = agora, 0
        j[1] += 1
        if j[1] > MAX_POR_JANELA:
            if agora - self.avisou.get(gid, 0) > 30:
                self.avisou[gid] = agora
                t = asyncio.create_task(self._console(gid, "aviso", "⚠️ Muitos eventos de uma vez — alguns foram ignorados (limite por segurança)."))
                self.tarefas.add(t); t.add_done_callback(self.tarefas.discard)
            return False
        return True

    def _lancar(self, guild, proj, hat, evento, *, interaction=None, resp=None, profundidade=0):
        if not self._permitido(guild.id):
            return None
        t = asyncio.create_task(self._rodar(guild, proj, hat, evento, interaction, resp, profundidade))
        self.tarefas.add(t)
        t.add_done_callback(self.tarefas.discard)
        return t

    async def _rodar(self, guild, proj, hat, evento, interaction, resp, profundidade):
        gid = guild.id
        self.ativas[gid] = self.ativas.get(gid, 0) + 1
        loja = await self._loja(gid)
        rt = Runtime(loja, evento, proj["varmap"], proj["procs"], self.shared.setdefault(gid, {}))
        rt.flow_nome = proj["nome"]
        rt.ctx = {"bot": self.bot, "guild": guild, "interaction": interaction,
                  "resp": resp if resp is not None else {}, "flush_filho": self._flush_filho(gid, proj["nome"])}
        rt.fmt_hook = montar_fmt(rt)

        async def sinal(nome, dados):
            await self.sinal(guild, nome, dados, profundidade + 1)
        rt.on_signal = sinal
        try:
            if not await hat_confere(rt, hat):
                return
            await rt.rodar_hat(hat)
        except engine.FlowLimit as e:
            await self._console(gid, "aviso", f"⛔ {e}", proj["nome"])
        except FlowError as e:
            await self._console(gid, "erro", f"❌ {e}", proj["nome"])
        except discord.HTTPException as e:
            await self._console(gid, "erro", f"❌ Erro do Discord: {e}", proj["nome"])
        except Exception as e:
            await self._console(gid, "erro", f"❌ Erro inesperado: {type(e).__name__}: {e}", proj["nome"])
        finally:
            self.ativas[gid] = max(0, self.ativas.get(gid, 1) - 1)
            try:
                await self._flush_rt(gid, proj["nome"], rt)
            except Exception as e:
                print(f"[Crystal Flow] flush falhou: {e!r}", flush=True)

    async def _flush_rt(self, gid, nome, rt: Runtime):
        for nivel, texto in rt.logs:
            await self._console(gid, nivel if nivel in ("log", "info", "ok", "aviso", "erro") else "log", texto, nome)
        rt.logs.clear()
        await self._salvar_vars(gid, rt.store)

    def _flush_filho(self, gid, nome):
        async def f(filho: Runtime):
            await self._flush_rt(gid, nome, filho)
        return f

    async def _disparar(self, guild, tipo: str, evento: dict, *, interaction=None, resp=None, profundidade=0):
        if guild is None:
            return []
        projs = self.projetos.get(guild.id)
        if not projs:
            return []
        out = []
        for p in projs:
            for hat in p["hats"].get(tipo, []):
                t = self._lancar(guild, p, hat, dict(evento), interaction=interaction, resp=resp,
                                 profundidade=profundidade)
                if t:
                    out.append(t)
        return out

    async def sinal(self, guild, nome: str, dados, profundidade: int):
        if profundidade > PROFUNDIDADE_SINAL:
            await self._console(guild.id, "aviso", f"⛔ Sinal '{nome}' ignorado: sinais disparando sinais demais.")
            return
        await self._disparar(guild, "evt_signal", {"signal": nome, "data": dados}, profundidade=profundidade)

    # ── timers ──────────────────────────────────────────────────────────
    @tasks.loop(seconds=15)
    async def tick(self):
        agora = datetime.now(BRT)
        minuto = agora.strftime("%Y-%m-%d %H:%M")
        for gid, projs in list(self.projetos.items()):
            guild = self.bot.get_guild(gid)
            if not guild:
                continue
            for p in projs:
                for tipo in ("evt_every", "evt_daily", "evt_weekly"):
                    for hat in p["hats"].get(tipo, []):
                        try:
                            await self._tick_hat(guild, p, hat, tipo, agora, minuto)
                        except Exception as e:
                            print(f"[Crystal Flow] tick falhou: {e!r}", flush=True)

    @tick.before_loop
    async def _antes_tick(self):
        await self.bot.wait_until_ready()

    async def _tick_hat(self, guild, p, hat, tipo, agora, minuto):
        chave = f"{guild.id}:{p['hash'][:8]}:{hat.get('id')}"
        rt = Runtime(VarStore(), {}, p["varmap"], {}, {})
        a = await rt.argumentos(hat)
        if tipo == "evt_every":
            intervalo = max(30.0, num(a["N"], 5) * UNIDADES.get(txt(a["UNIT"]), 60))
            ult = self.ultimo.setdefault(chave, time.monotonic())
            if time.monotonic() - ult >= intervalo:
                self.ultimo[chave] = time.monotonic()
                self._lancar(guild, p, hat, {"hora": agora.strftime("%H:%M")})
            return
        m = re.fullmatch(r"\s*(\d{1,2})[:h](\d{2})\s*", txt(a["TIME"]))
        if not m or (int(m.group(1)), int(m.group(2))) != (agora.hour, agora.minute):
            return
        if tipo == "evt_weekly" and int(num(a["DAY"], 0)) != agora.weekday():
            return
        if self.ultimo.get(chave) == minuto:
            return
        self.ultimo[chave] = minuto
        self._lancar(guild, p, hat, {"hora": agora.strftime("%H:%M")})

    # ── listeners ───────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self._disparar(member.guild, "evt_member_join", _membro_ev(member))

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self._disparar(member.guild, "evt_member_leave", _membro_ev(member))

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        ev = {"member": user.id, "member_mention": user.mention, "member_name": user.name, "member_tag": str(user)}
        await self._disparar(guild, "evt_member_ban", ev)

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        ev = {"member": user.id, "member_mention": user.mention, "member_name": user.name, "member_tag": str(user)}
        await self._disparar(guild, "evt_member_unban", ev)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        g = after.guild
        if g.id not in self.projetos:
            return
        base = _membro_ev(after)
        if before.nick != after.nick:
            await self._disparar(g, "evt_member_nick", {**base, "old_value": before.nick or before.name,
                                                         "new_value": after.nick or after.name})
        if before.timed_out_until != after.timed_out_until:
            if after.timed_out_until and after.timed_out_until > datetime.now(timezone.utc):
                await self._disparar(g, "evt_member_timeout", base)
            elif before.timed_out_until:
                await self._disparar(g, "evt_member_untimeout", base)
        if not before.premium_since and after.premium_since:
            await self._disparar(g, "evt_member_boost", base)
        antes, depois = set(before.roles), set(after.roles)
        for r in depois - antes:
            await self._disparar(g, "evt_role_given", {**base, **_cargo_ev(r)})
        for r in antes - depois:
            await self._disparar(g, "evt_role_removed", {**base, **_cargo_ev(r)})

    async def _prefixo(self, gid: int) -> str:
        c = self.prefix_cache.get(gid)
        if c and time.monotonic() - c[0] < 60:
            return c[1]
        d = await prefixes.find_one({"guild_id": gid})
        p = (d or {}).get("prefix") or "*"
        self.prefix_cache[gid] = (time.monotonic(), p)
        return p

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        g = message.guild
        projs = self.projetos.get(g.id)
        if not projs:
            return
        ev = {**_membro_ev(message.author), **_canal_ev(message.channel), "message_id": message.id,
              "text": message.content or "", "message_link": message.jump_url}
        await self._disparar(g, "evt_message", ev)
        await self._disparar(g, "evt_message_in", ev)
        if self.bot.user and self.bot.user in message.mentions:
            await self._disparar(g, "evt_mention_bot", ev)
        if message.attachments:
            await self._disparar(g, "evt_message_attach", {**ev, "attachment": message.attachments[0].url})
        if any("evt_command" in p["hats"] for p in projs):
            prefixo = await self._prefixo(g.id)
            if message.content.startswith(prefixo) and message.content[len(prefixo):].strip():
                partes = message.content[len(prefixo):].strip().split(maxsplit=1)
                ctx = await self.bot.get_context(message)
                if not ctx.valid:   # não sequestra comandos nativos do bot
                    await self._disparar(g, "evt_command", {**ev, "command": partes[0].lower(),
                                                            "args": partes[1] if len(partes) > 1 else ""})

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if after.author.bot or not after.guild or before.content == after.content:
            return
        ev = {**_membro_ev(after.author), **_canal_ev(after.channel), "message_id": after.id,
              "text": after.content, "old_text": before.content, "message_link": after.jump_url}
        await self._disparar(after.guild, "evt_message_edit", ev)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        g = self.bot.get_guild(payload.guild_id or 0)
        if not g or g.id not in self.projetos:
            return
        m = payload.cached_message
        ev = {"channel": payload.channel_id, "message_id": payload.message_id}
        if m:
            if m.author.bot:
                return
            ev.update(_membro_ev(m.author))
            ev["text"] = m.content
        await self._disparar(g, "evt_message_delete", ev)

    async def _reacao(self, payload, tipo):
        g = self.bot.get_guild(payload.guild_id or 0)
        if not g or g.id not in self.projetos:
            return
        m = getattr(payload, "member", None) or g.get_member(payload.user_id)
        if not m or m.bot:
            return
        ev = {**_membro_ev(m), "channel": payload.channel_id, "message_id": payload.message_id,
              "emoji": str(payload.emoji), "emoji_name": payload.emoji.name or "",
              "message_link": f"https://discord.com/channels/{g.id}/{payload.channel_id}/{payload.message_id}"}
        await self._disparar(g, tipo, ev)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        await self._reacao(payload, "evt_reaction_add")

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        await self._reacao(payload, "evt_reaction_remove")

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot or member.guild.id not in self.projetos:
            return
        base = _membro_ev(member)
        if before.channel is None and after.channel is not None:
            await self._disparar(member.guild, "evt_voice_join", {**base, **_canal_ev(after.channel)})
        elif before.channel is not None and after.channel is None:
            await self._disparar(member.guild, "evt_voice_leave", {**base, **_canal_ev(before.channel)})
        elif before.channel and after.channel and before.channel.id != after.channel.id:
            await self._disparar(member.guild, "evt_voice_move",
                                 {**base, **_canal_ev(after.channel), "old_value": before.channel.id,
                                  "new_value": after.channel.id})

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self._disparar(getattr(channel, "guild", None), "evt_channel_create", _canal_ev(channel))

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self._disparar(getattr(channel, "guild", None), "evt_channel_delete", _canal_ev(channel))

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self._disparar(role.guild, "evt_role_create", _cargo_ev(role))

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self._disparar(role.guild, "evt_role_delete", _cargo_ev(role))

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        ev = _canal_ev(thread)
        if thread.owner_id:
            ev["member"] = thread.owner_id
        await self._disparar(thread.guild, "evt_thread_create", ev)

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        ev = {"invite": invite.url, **_canal_ev(invite.channel)}
        if invite.inviter:
            ev.update(_membro_ev(invite.inviter))
        await self._disparar(invite.guild, "evt_invite_create", ev)

    # tickets (o cog de tickets dispara esses eventos customizados)
    async def _ticket(self, guild, tipo, doc, usuario):
        if guild is None or not doc or guild.id not in self.projetos:
            return
        autor = guild.get_member(doc.get("user_id") or 0)
        ev = {**_membro_ev(usuario or autor), "ticket_number": doc.get("number") or doc.get("ticket_number") or "",
              "channel": doc.get("channel_id") or ""}
        await self._disparar(guild, tipo, ev)

    @commands.Cog.listener()
    async def on_crystal_ticket_aberto(self, guild, doc, usuario=None):
        await self._ticket(guild, "evt_ticket_open", doc, usuario)

    @commands.Cog.listener()
    async def on_crystal_ticket_reivindicado(self, guild, doc, usuario=None):
        await self._ticket(guild, "evt_ticket_claim", doc, usuario)

    @commands.Cog.listener()
    async def on_crystal_ticket_fechado(self, guild, doc, usuario=None):
        await self._ticket(guild, "evt_ticket_close", doc, usuario)

    @commands.Cog.listener()
    async def on_crystal_flow_levelup(self, guild, member, nivel: int):
        await self._disparar(guild, "evt_level_up", {**_membro_ev(member), "level": nivel})

    # ── botões, menus e formulários (custom_id "cf:<id>") ──────────────
    @commands.Cog.listener()
    async def on_interaction(self, it: discord.Interaction):
        cid = (it.data or {}).get("custom_id", "") if it.data else ""
        if not it.guild or not isinstance(cid, str) or not cid.startswith("cf:"):
            return
        if it.type == discord.InteractionType.modal_submit:
            tipo = "evt_modal"
        elif it.type == discord.InteractionType.component:
            tipo = "evt_select" if (it.data or {}).get("component_type") in (3, 5, 6, 7, 8) else "evt_button"
        else:
            return
        if it.guild.id not in self.projetos:
            await self._ack_vazio(it)
            return
        ev = {**_membro_ev(it.user), **_canal_ev(it.channel), "custom_id": cid[3:],
              "message_id": it.message.id if it.message else ""}
        if tipo == "evt_select":
            vals = (it.data or {}).get("values") or []
            ev["select_value"] = vals[0] if vals else ""
        if tipo == "evt_modal":
            campos = []
            for row in (it.data or {}).get("components", []):
                for c in row.get("components", []):
                    campos.append(c.get("value", ""))
            ev["inputs"] = campos
            ev["data"] = campos[0] if campos else ""
        resp: dict = {"done": False}
        tarefas = await self._disparar(it.guild, tipo, ev, interaction=it, resp=resp)
        if not tarefas:
            await self._ack_vazio(it)
            return
        # o Discord só dá 3s: se o fluxo demorar, confirma em silêncio e deixa ele terminar
        _, pend = await asyncio.wait(tarefas, timeout=2.4)
        if not resp.get("done"):
            resp["done"] = True
            try:
                await it.response.defer()
            except discord.HTTPException:
                pass
        # se ainda há tarefas, elas seguem; quando todas terminarem e nada foi respondido, já está confirmado

    async def _ack_vazio(self, it):
        try:
            if not it.response.is_done():
                await it.response.send_message("Esse botão não está ligado a nenhum fluxo ativo.", ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(CrystalFlow(bot))
