"""
cogs/eventos-bot.py — lado do JOGADOR do sistema de eventos (eventos temporários).

Comandos (híbridos: `/evento ...` e `*evento ...`):
  /evento entrar             entra no evento atual
  /evento info               tudo sobre o evento (coletados no total, o seu servidor, datas, chances...)
  /evento carteira           carteira do evento (separada do `*rubis atm`) + botão [Sacar]
  /evento sacar <quantidade> saca rubis da carteira do evento pra carteira normal (1k, 2.5m, 50%, tudo...)
  /evento sair               sai do evento atual (a carteira é mantida)

Como as reações "caem":
  • Quem entrou no evento tem uma chance (configurada no painel) de, a cada mensagem enviada,
    o bot reagir NA MENSAGEM com um emoji do evento sorteado pelo PESO de cada um.
  • Qualquer participante pode clicar na reação pra coletar — o PRIMEIRO clique vale (atômico no Mongo).
    O emoji vai pra carteira do evento e o valor dele em rubis é somado ao saldo da carteira.
  • Se ninguém coletar, a reação some sozinha depois do tempo configurado.
  • No máximo 1 reação "caindo" por canal ao mesmo tempo + cooldown por usuário.

Qual evento vale onde: evento do SERVIDOR ativo (se houver) > evento GLOBAL ativo. Em DM, só o global.
Banidos do bot (`*cmdadmin ban`) não entram nem coletam.
A configuração (painel) fica em `*cmdadmin evento configurar` (cogs/admin_commands.py).
"""
import random
import time
import traceback
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils import evento as ev
from utils.ban_decorator import not_banned, _is_user_banned, _is_server_banned
from utils.base_view import CrystalView

COR = discord.Color.from_str("#a78bfa")
COR_OFF = discord.Color.from_str("#4b4b55")


# ─────────────────────────────────────────────────────────────────────────────
# helpers
# ─────────────────────────────────────────────────────────────────────────────

def _emoji_do_drop(d: dict):
    if d.get("emoji_tipo") == "custom":
        return discord.PartialEmoji(name=d["nome"], id=int(d["emoji_id"]), animated=bool(d.get("emoji_animado")))
    return d["emoji_unicode"]


def _txt_quantia_exemplos() -> str:
    return "Exemplos: `500`, `1k`, `2.5k`, `1m` (ou `1kk`), `50%`, `tudo`."


async def executar_saque(user_id: int, texto: str):
    """Lógica única do saque (botão, /evento sacar). Retorna (ok, mensagem)."""
    saldo = int((await ev.obter_carteira(user_id)).get("rubis", 0))
    if saldo <= 0:
        return False, "❌ Sua carteira do evento está vazia."
    qtd = ev.parse_quantia(texto, saldo=saldo)
    if qtd is None:
        return False, f"❌ Quantidade inválida. {_txt_quantia_exemplos()}"
    if qtd > saldo:
        return False, f"❌ Você só tem **{ev.fmt(saldo)}** 💎 na carteira do evento."
    try:
        ok, restante = await ev.sacar(user_id, qtd)
    except Exception:
        traceback.print_exc()
        return False, "❌ Deu erro ao sacar — nada foi descontado. Tente de novo."
    if not ok:
        return False, f"❌ Saldo insuficiente — sua carteira do evento tem **{ev.fmt(restante)}** 💎 agora."
    return True, (f"✅ Você sacou **{ev.fmt(qtd)}** 💎 pra sua carteira (`*rubis atm`).\n"
                  f"Restam **{ev.fmt(restante)}** 💎 na carteira do evento.")


def embed_carteira(user: discord.abc.User, cart: dict) -> discord.Embed:
    emojis = sorted((cart.get("emojis") or {}).values(), key=lambda x: -x.get("qtd", 0))
    if emojis:
        linhas = [f"{e.get('display', '❔')} × **{ev.fmt(e.get('qtd', 0))}**" for e in emojis]
        corpo = "  ·  ".join(linhas)
        if len(corpo) > 1000:
            corpo = corpo[:1000].rsplit("  ·  ", 1)[0] + " …"
    else:
        corpo = "*Nenhum emoji coletado ainda.*"

    e = discord.Embed(title=f"🎉 Carteira do evento de {user.display_name}", color=COR)
    e.add_field(name="💎 Rubis na carteira do evento", value=f"**{ev.fmt(cart.get('rubis', 0))}**", inline=True)
    e.add_field(name="🎁 Emojis coletados (total)", value=f"**{ev.fmt(cart.get('total_coletado', 0))}**", inline=True)
    e.add_field(name="🏧 Já sacou", value=f"{ev.fmt(cart.get('total_sacado', 0))} 💎", inline=True)
    e.add_field(name="Seus emojis", value=corpo, inline=False)
    e.set_thumbnail(url=user.display_avatar.url)
    e.set_footer(text="A carteira é mantida entre os eventos • use o botão Sacar pra levar os rubis pra sua carteira normal")
    return e


class SacarModal(discord.ui.Modal, title="Sacar rubis do evento"):
    quantidade = discord.ui.TextInput(
        label="Quantidade", placeholder="1k · 2.5m · 50% · tudo", max_length=20)

    def __init__(self, view: "CarteiraView"):
        super().__init__(timeout=300)
        self.view = view

    async def on_submit(self, interaction: discord.Interaction):
        ok, msg = await executar_saque(interaction.user.id, self.quantidade.value)
        if not ok:
            return await interaction.response.send_message(msg, ephemeral=True)
        cart = await ev.obter_carteira(interaction.user.id)
        await interaction.response.edit_message(embed=embed_carteira(interaction.user, cart), view=self.view)
        await interaction.followup.send(msg, ephemeral=True)


class CarteiraView(CrystalView):
    def __init__(self, dono: discord.abc.User):
        super().__init__(timeout=180)
        self.dono = dono

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.dono.id:
            await interaction.response.send_message("❌ Essa carteira não é sua.", ephemeral=True)
            return False
        return await super().interaction_check(interaction)

    @discord.ui.button(label="Sacar", emoji="💎", style=discord.ButtonStyle.success)
    async def sacar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SacarModal(self))


# ─────────────────────────────────────────────────────────────────────────────
# Cog
# ─────────────────────────────────────────────────────────────────────────────

class EventoCog(commands.Cog, name="Evento"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cd: dict = {}          # user_id -> timestamp em que ele pode "dropar" de novo
        self._drops: dict = {}       # message_id -> doc do drop (só os dos servidores deste processo)
        self._canais: set = set()    # canais com um drop em andamento
        self._avisou_emoji: set = set()

    async def cog_load(self):
        await ev.garantir_indices()
        self.loop_drops.start()

    async def cog_unload(self):
        self.loop_drops.cancel()

    # ── contexto ─────────────────────────────────────────────────────────────

    @staticmethod
    def _gid(ctx: commands.Context) -> Optional[int]:
        return ctx.guild.id if ctx.guild else None

    # =========================================================================
    # COMANDOS
    # =========================================================================

    @commands.hybrid_group(
        name="evento",
        description="「 Evento 」Participe do evento atual e colete reações valiosas",
        invoke_without_command=True,
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def evento(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🎉 Comandos do Evento",
            description=(
                "`/evento entrar` — Entrar no evento atual\n"
                "`/evento info` — Informações do evento\n"
                "`/evento carteira` — Sua carteira do evento (com botão **Sacar**)\n"
                "`/evento sacar <quantidade>` — Sacar rubis da carteira do evento\n"
                "`/evento sair` — Sair do evento (a carteira é mantida)"
            ),
            color=COR,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @evento.command(name="entrar", description="「 Evento 」Entrar no evento atual")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def evento_entrar(self, ctx: commands.Context):
        cfg = await ev.evento_efetivo(self._gid(ctx))
        if not cfg:
            return await ctx.reply("❌ Não há nenhum evento ativo agora.", mention_author=False)

        aviso_off = ""
        if ctx.guild and not await ev.eventos_habilitados(ctx.guild.id):
            aviso_off = "\n-# ⚠️ Os eventos estão **desativados neste servidor** (aba Servidor em crystalbot.xyz/dashboard) — as reações só vão cair em servidores com eventos ligados."

        novo = await ev.entrar_no_evento(cfg, ctx.author.id)
        if not novo:
            return await ctx.reply(f"✅ Você já está participando do evento **{cfg['nome']}**!" + aviso_off, mention_author=False)

        embed = discord.Embed(
            title=f"🎉 Você entrou no evento {cfg['nome']}!",
            description=(
                (cfg.get("descricao") or "") + "\n\n"
                "**Como funciona:** converse normalmente — às vezes o bot vai **reagir numa mensagem** com um emoji "
                "do evento. **Clique na reação primeiro** pra coletá-la! Cada emoji vale rubis, que vão pra sua "
                "carteira do evento (`/evento carteira`) e você saca quando quiser."
                + aviso_off
            ).strip(),
            color=COR,
        )
        await ctx.reply(embed=embed, mention_author=False)

    @evento.command(name="sair", description="「 Evento 」Sair do evento atual (a carteira é mantida)")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def evento_sair(self, ctx: commands.Context):
        cfg = await ev.evento_efetivo(self._gid(ctx))
        if not cfg:
            return await ctx.reply("❌ Não há nenhum evento ativo agora.", mention_author=False)
        saiu = await ev.sair_do_evento(cfg, ctx.author.id)
        if not saiu:
            return await ctx.reply("❌ Você não está participando do evento.", mention_author=False)
        await ctx.reply(
            f"👋 Você saiu do evento **{cfg['nome']}**. Sua carteira foi mantida — "
            "use `/evento carteira` pra sacar. Dá pra voltar com `/evento entrar`.",
            mention_author=False)

    @evento.command(name="carteira", description="「 Evento 」Ver sua carteira do evento")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def evento_carteira(self, ctx: commands.Context):
        cart = await ev.obter_carteira(ctx.author.id)
        view = CarteiraView(ctx.author)
        view.message = await ctx.reply(embed=embed_carteira(ctx.author, cart), view=view, mention_author=False)

    @evento.command(name="sacar", description="「 Evento 」Sacar rubis da carteira do evento")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(quantidade="Quanto sacar: 1k, 2.5m, 50%, tudo...")
    async def evento_sacar(self, ctx: commands.Context, quantidade: str):
        ok, msg = await executar_saque(ctx.author.id, quantidade)
        await ctx.reply(msg, mention_author=False)

    @evento.command(name="info", description="「 Evento 」Informações do evento atual")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def evento_info(self, ctx: commands.Context):
        gid = self._gid(ctx)
        cfg = await ev.evento_efetivo(gid)
        ativo = cfg is not None
        if not cfg:
            cfg = await ev.ultimo_evento(gid)
        if not cfg:
            return await ctx.reply("❌ Não há nenhum evento ativo no momento (e nenhum evento aconteceu ainda).", mention_author=False)

        stats = cfg.get("stats") or {}
        reacoes = cfg.get("reacoes") or []
        e = discord.Embed(
            title=f"🎉 {cfg.get('nome') or 'Evento'}",
            description=cfg.get("descricao") or None,
            color=COR if ativo else COR_OFF,
        )

        if ativo:
            e.add_field(name="📌 Status", value=f"🟢 **Ativo**\nIniciou <t:{int(cfg['iniciado_em'])}:f> (<t:{int(cfg['iniciado_em'])}:R>)", inline=True)
        else:
            fim = int(cfg.get("encerrado_em") or 0)
            e.add_field(name="📌 Status", value=f"🔴 **Encerrado** <t:{fim}:R>\nIniciou <t:{int(cfg['iniciado_em'])}:f>", inline=True)

        tipo = "🌍 Global" if cfg.get("tipo") == "global" else f"🏠 Só neste servidor (`{cfg.get('guild_id')}`)"
        e.add_field(name="🧭 Tipo", value=tipo, inline=True)
        e.add_field(name="👥 Participantes", value=f"**{ev.fmt(await ev.contar_participantes(cfg))}**", inline=True)

        e.add_field(
            name="🎁 Emojis coletados (total)",
            value=f"**{ev.fmt(stats.get('total', 0))}** · {ev.fmt(stats.get('rubis', 0))} 💎 distribuídos",
            inline=True)
        if ctx.guild:
            e.add_field(
                name=f"🏠 {ctx.guild.name} coletou",
                value=f"**{ev.fmt((stats.get('guilds') or {}).get(str(ctx.guild.id), 0))}**",
                inline=True)
        if cfg.get("tipo") == "global":
            ranking = sorted((stats.get("guilds") or {}).items(), key=lambda kv: -kv[1])[:3]
            if ranking:
                medalhas = ["🥇", "🥈", "🥉"]
                linhas = []
                for i, (g_id, qtd) in enumerate(ranking):
                    g = self.bot.get_guild(int(g_id))
                    linhas.append(f"{medalhas[i]} {g.name if g else 'Servidor ' + g_id} — **{ev.fmt(qtd)}**")
                e.add_field(name="🏆 Servidores que mais coletaram", value="\n".join(linhas), inline=False)

        if reacoes:
            chances = ev.pct_chance(reacoes)
            por_emoji = stats.get("emojis") or {}
            e.add_field(
                name="🎲 Reações",
                value="\n".join(
                    f"{r['display']} · **{c:.1f}%** de chance · {ev.fmt(r['preco'])} 💎 · coletados: {ev.fmt(por_emoji.get(r['chave'], 0))}"
                    for r, c in zip(reacoes, chances)
                )[:1024],
                inline=False)

        if ativo:
            part = await ev.evento_participantes.find_one(
                {"scope": cfg["_id"], "run_id": cfg["run_id"], "user_id": ctx.author.id})
            if part:
                e.add_field(name="🙋 Você", value=f"Participando · coletou **{ev.fmt(part.get('coletados', 0))}** nesta rodada", inline=False)
            else:
                e.add_field(name="🙋 Você", value="Ainda não entrou — use `/evento entrar`!", inline=False)
            glob = await ev.config_cache("global")
            if ctx.guild and not await ev.eventos_habilitados(ctx.guild.id):
                e.set_footer(text="⚠️ Eventos desativados neste servidor — as reações não caem aqui (um admin pode ligar em crystalbot.xyz/dashboard).")
            elif cfg.get("tipo") != "global" and glob and glob.get("ativo"):
                e.set_footer(text="ℹ️ Há um evento global ativo, mas neste servidor o evento do servidor tem prioridade.")

        await ctx.reply(embed=e, mention_author=False)

    # =========================================================================
    # DROPS — o bot reage numa mensagem; o 1º participante que clicar coleta
    # =========================================================================

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        try:
            await self._tentar_drop(message)
        except Exception:
            print("⚠️ Evento: erro ao tentar dropar:")
            traceback.print_exc()

    async def _tentar_drop(self, message: discord.Message):
        guild = message.guild
        cfg = await ev.evento_efetivo(guild.id)          # em cache (10s): barato
        if not cfg:
            return
        reacoes = cfg.get("reacoes") or []
        if not reacoes:
            return
        if not await ev.eventos_habilitados(guild.id):    # `/servidor eventos desativar`
            return

        agora = time.time()
        uid = message.author.id
        canal_id = message.channel.id
        if self._cd.get(uid, 0) > agora or canal_id in self._canais:
            return
        if random.random() * 100 >= float(cfg.get("drop_chance", ev.DROP_PADRAO["chance"])):
            return

        me = guild.me
        if me is None:
            return
        perms = message.channel.permissions_for(me)
        if not (perms.add_reactions and perms.read_message_history):
            return

        # reserva o canal ANTES dos awaits (senão duas mensagens simultâneas dropariam as duas)
        self._canais.add(canal_id)
        soltar_canal = True
        try:
            if not await ev.eh_participante(cfg["_id"], cfg["run_id"], uid):
                return
            if await _is_user_banned(uid) or await _is_server_banned(guild.id):
                return

            r = random.choices(reacoes, weights=[x["peso"] for x in reacoes], k=1)[0]
            duracao = int(cfg.get("drop_duracao", ev.DROP_PADRAO["duracao"]))
            doc = {
                "_id": message.id, "message_id": message.id, "channel_id": canal_id, "guild_id": guild.id,
                "scope": cfg["_id"], "run_id": cfg["run_id"],
                "emoji_key": r["chave"], "display": r["display"], "nome": r["nome"], "preco": int(r["preco"]),
                "emoji_tipo": r["tipo"], "emoji_id": r.get("id"), "emoji_animado": r.get("animado", False),
                "emoji_unicode": r.get("unicode"),
                "claimed_by": None, "expira_em": agora + duracao,
                "criado_dt": datetime.now(timezone.utc),
            }
            await ev.evento_drops.insert_one(doc)
            self._drops[message.id] = doc

            try:
                await message.add_reaction(ev.emoji_da_reacao(r))
            except discord.HTTPException as e:
                self._drops.pop(message.id, None)
                await ev.evento_drops.delete_one({"_id": message.id})
                if r["chave"] not in self._avisou_emoji:
                    self._avisou_emoji.add(r["chave"])
                    print(f"⚠️ Evento: não consegui reagir com {r['display']} em #{message.channel}: {e}")
                return

            self._cd[uid] = agora + int(cfg.get("drop_cooldown", ev.DROP_PADRAO["cooldown"]))
            soltar_canal = False          # o canal fica reservado até o drop ser coletado/expirar
        finally:
            if soltar_canal:
                self._canais.discard(canal_id)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        drop = self._drops.get(payload.message_id)        # só olha o banco se for um drop conhecido
        if drop is None or payload.user_id == self.bot.user.id:
            return
        if payload.member is not None and payload.member.bot:
            return
        if ev.chave_de_emoji(payload.emoji) != drop["emoji_key"]:
            return
        try:
            await self._coletar(payload, drop)
        except Exception:
            print("⚠️ Evento: erro ao coletar reação:")
            traceback.print_exc()

    async def _coletar(self, payload: discord.RawReactionActionEvent, drop: dict):
        mid, uid = drop["_id"], payload.user_id
        agora = time.time()

        if drop["expira_em"] <= agora:
            return                                          # o loop limpa

        cfg = await ev.config_cache(drop["scope"])
        if not cfg or not cfg.get("ativo") or cfg.get("run_id") != drop["run_id"]:
            return                                          # o evento acabou/foi reiniciado: a reação só expira

        # só participante (e não banido) pode coletar — checa ANTES de disputar, pra um não-participante não "queimar" o drop
        if not await ev.eh_participante(drop["scope"], drop["run_id"], uid):
            return
        if await _is_user_banned(uid):
            return

        # disputa atômica: só o 1º chega aqui com claimed_by = None
        pego = await ev.evento_drops.find_one_and_update(
            {"_id": mid, "claimed_by": None, "expira_em": {"$gt": agora}},
            {"$set": {"claimed_by": uid, "claimed_at": agora}},
        )
        if pego is None:
            return
        self._drops.pop(mid, None)
        self._canais.discard(drop["channel_id"])

        try:
            await ev.creditar_coleta(uid, drop, drop["scope"], drop["run_id"], drop["guild_id"])
        except Exception:
            # não creditou → devolve o drop pra outro tentar
            await ev.evento_drops.update_one({"_id": mid}, {"$set": {"claimed_by": None}})
            self._drops[mid] = drop
            self._canais.add(drop["channel_id"])
            raise

        canal = self.bot.get_channel(drop["channel_id"])
        if canal is None:
            return
        pm = canal.get_partial_message(mid)
        emoji = _emoji_do_drop(drop)
        try:
            await pm.clear_reaction(emoji)                    # precisa de Gerenciar Mensagens
        except discord.HTTPException:
            for quem in (self.bot.user, discord.Object(id=uid)):
                try:
                    await pm.remove_reaction(emoji, quem)
                except discord.HTTPException:
                    pass
        nome = payload.member.display_name if payload.member else f"<@{uid}>"
        try:
            await canal.send(
                f"{drop['display']} **{nome}** coletou a reação e ganhou "
                f"**+{ev.fmt(drop['preco'])}** 💎 na carteira do evento!",
                reference=pm.to_reference(fail_if_not_exists=False),
                allowed_mentions=discord.AllowedMentions.none(),
                delete_after=8,
            )
        except discord.HTTPException:
            pass

    # ── expiração dos drops ──────────────────────────────────────────────────

    async def _expirar(self, d: dict):
        self._drops.pop(d["_id"], None)
        self._canais.discard(d["channel_id"])
        await ev.evento_drops.delete_one({"_id": d["_id"], "claimed_by": None})
        canal = self.bot.get_channel(d["channel_id"])
        if canal is None:
            return
        try:
            await canal.get_partial_message(d["_id"]).remove_reaction(_emoji_do_drop(d), self.bot.user)
        except discord.HTTPException:
            pass

    @tasks.loop(seconds=10)
    async def loop_drops(self):
        try:
            agora = time.time()
            for d in [x for x in self._drops.values() if x["expira_em"] <= agora]:
                await self._expirar(d)
            if len(self._cd) > 2000:
                self._cd = {k: v for k, v in self._cd.items() if v > agora}
        except Exception:
            print("⚠️ Evento: erro no loop de expiração:")
            traceback.print_exc()

    @loop_drops.before_loop
    async def _antes_do_loop(self):
        await self.bot.wait_until_ready()
        # recupera drops que estavam abertos antes do bot reiniciar (só os dos servidores deste processo)
        try:
            agora = time.time()
            async for d in ev.evento_drops.find({"claimed_by": None}):
                if not self.bot.get_guild(d["guild_id"]):
                    continue
                if d["expira_em"] > agora:
                    self._drops[d["_id"]] = d
                    self._canais.add(d["channel_id"])
                else:
                    await self._expirar(d)
        except Exception:
            print("⚠️ Evento: erro ao recuperar drops abertos:")
            traceback.print_exc()


async def setup(bot: commands.Bot):
    await bot.add_cog(EventoCog(bot))
