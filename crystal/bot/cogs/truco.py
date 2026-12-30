"""
Cog: Truco 🃏

`/jogar truco paulista [oponente] [dificuldade]`
`/jogar truco mineiro  [oponente] [dificuldade]`
(os comandos ficam no grupo /jogar da cog Diversão e chamam esta cog). Sem oponente → joga contra a Crystal.

• Partida 1x1 até 12 pontos, melhor de 3 rodadas por mão.
• As cartas são secretas: o botão "🃏 Minha mão" mostra suas cartas só pra você (mensagem efêmera),
  e é por lá que você joga.
• Truco / Seis / Nove / Doze, aceitar, aumentar e correr; mão de onze (paulista) / mão de dez
  (mineiro) e mão de ferro. As regras ficam em utils/truco_engine.py.
• Partidas só em memória; 10 min sem jogar encerra a partida.
"""
import asyncio

import discord
from discord.ext import commands

from utils.base_view import CrystalView
from utils import truco_engine as eng

TEMPO_INATIVO = 600
MAX_PARTIDAS = 60
NIVEIS = {"facil": "Fácil", "medio": "Médio", "dificil": "Difícil"}
TITULO = {"paulista": "Truco Paulista", "mineiro": "Truco Mineiro"}


class Partida:
    def __init__(self, cog, modalidade: str, jogador0: discord.abc.User, jogador1, nivel: str):
        self.cog = cog
        self.g = eng.Truco(modalidade)
        self.jog = [jogador0, jogador1]                 # jogador1 None = Crystal
        self.nivel = nivel
        self.message: discord.Message | None = None
        self.lock = asyncio.Lock()
        self.fim: str | None = None
        self.view: "TrucoView | None" = None

    @property
    def bot_seat(self):
        return 1 if self.jog[1] is None else None

    def seat_de(self, user_id: int):
        for i, j in enumerate(self.jog):
            if j is not None and j.id == user_id:
                return i
        return None

    def nome(self, seat: int) -> str:
        j = self.jog[seat]
        return j.display_name if j else f"Crystal ({NIVEIS.get(self.nivel, 'Médio')})"

    def mencao(self, seat: int) -> str:
        j = self.jog[seat]
        return j.mention if j else f"🤖 **Crystal** ({NIVEIS.get(self.nivel, 'Médio')})"

    # ── renderização ────────────────────────────────────────────────────
    def _carta_txt(self, c) -> str:
        if c is None:
            return "—"
        if self.g.ferro and self.g.fase not in ("fim_mao", "fim"):
            return "🂠"
        return f"`{c}`"

    def embed(self) -> discord.Embed:
        g = self.g
        cor = discord.Color.red() if g.fase == "resposta" else discord.Color.green() if g.fase != "fim" else discord.Color.gold()
        e = discord.Embed(title=f"🃏 {TITULO[g.modalidade]}", color=cor)
        e.add_field(name="📊 Placar (até 12)",
                    value=f"{self.mencao(0)}: **{g.pontos[0]}**\n{self.mencao(1)}: **{g.pontos[1]}**", inline=True)
        if g.modalidade == "paulista":
            info = f"Vira: `{g.vira}` → manilha **{g.manilha}**" if g.vira else "—"
        else:
            info = "Manilhas fixas: `4♣` `7♥` `A♠` `7♦`"
        valor = f"Vale **{g.valor}**" + (" · ⚔️ mão de ferro" if g.ferro else "")
        e.add_field(name="🎴 Mão", value=f"{info}\n{valor}", inline=True)
        linhas = []
        for i, r in enumerate(g.rodadas, 1):
            a, b = self._carta_txt(r.cartas[0]), self._carta_txt(r.cartas[1])
            res = "" if r.vencedor is None else " · 🤝 empate" if r.vencedor == -1 else f" · ✅ {self.nome(r.vencedor)}"
            linhas.append(f"**{i}ª** {a} × {b}{res}")
        e.add_field(name="🪑 Mesa", value="\n".join(linhas), inline=False)
        if g.log:
            e.add_field(name="📜 Últimos lances", value="\n".join(g.log[-4:])[:1000], inline=False)
        if self.fim:
            e.description = self.fim
        elif g.fase == "jogar":
            e.description = f"👉 Vez de {self.mencao(g.vez)}"
        elif g.fase == "resposta":
            resp = 1 - g.pedido["de"]
            e.description = f"🔥 {self.mencao(g.pedido['de'])} pediu **{eng.NOMES_VALOR[g.pedido['valor']]}**! {self.mencao(resp)}, o que você faz?"
        elif g.fase == "decisao_mao":
            e.description = f"🃏 {self.mencao(g.decide_mao)} tem a mão especial: veja suas cartas e escolha **jogar** (vale 3) ou **correr**."
        elif g.fase == "fim_mao":
            e.description = "Mão encerrada! Clique em **Próxima mão** para continuar."
        e.set_footer(text="Suas cartas aparecem só pra você em 🃏 Minha mão")
        return e

    def montar(self, desabilitar: bool = False) -> dict:
        self.view = TrucoView(self, desabilitar or bool(self.fim))
        return {"embed": self.embed(), "view": self.view if not self.fim else None,
                "allowed_mentions": discord.AllowedMentions(users=[j for j in self.jog if j])}

    async def atualizar(self):
        try:
            if self.message:
                await self.message.edit(**self.montar())
        except (discord.HTTPException, AttributeError):
            pass

    def checar_fim(self):
        g = self.g
        if g.fase == "fim" and not self.fim:
            self.fim = f"🏆 **{self.mencao(g.vencedor)}** venceu a partida por **{g.pontos[g.vencedor]} x {g.pontos[1 - g.vencedor]}**!"
            self.cog.liberar(self)


class HandView(CrystalView):
    """Mensagem efêmera com as cartas do jogador (é por aqui que ele joga)."""

    def __init__(self, p: Partida, seat: int):
        super().__init__(timeout=300)
        self.p, self.seat = p, seat
        g = p.g
        pode = g.fase == "jogar" and g.vez == seat and not p.fim
        for i, c in enumerate(g.maos[seat]):
            b = discord.ui.Button(label=("Carta " + str(i + 1)) if g.ferro else str(c), emoji="🂠" if g.ferro else None,
                                  style=discord.ButtonStyle.primary, disabled=not pode, row=0)
            b.callback = self._mk(i)
            self.add_item(b)

    def _mk(self, idx: int):
        async def cb(interaction: discord.Interaction):
            p = self.p
            if p.lock.locked():
                return await interaction.response.send_message("⏳ Calma, a jogada anterior ainda está sendo processada.", ephemeral=True)
            async with p.lock:
                g = p.g
                if p.fim or g.fase != "jogar" or g.vez != self.seat:
                    return await interaction.response.edit_message(content="Não é mais a sua vez.", view=None)
                carta = g.maos[self.seat][idx] if idx < len(g.maos[self.seat]) else None
                try:
                    g.jogar_carta(self.seat, idx)
                except eng.JogadaInvalida as e:
                    return await interaction.response.edit_message(content=f"❌ {e}", view=None)
                await interaction.response.edit_message(content=f"Você jogou **{carta}** ✅", view=None)
                p.checar_fim()
                await p.atualizar()
                await p.cog.rodar_bot(p)
        return cb


class TrucoView(CrystalView):
    def __init__(self, p: Partida, desabilitar: bool = False):
        super().__init__(timeout=TEMPO_INATIVO)
        self.p = p
        g = p.g
        add = self._add
        add("🃏 Minha mão", "hand", discord.ButtonStyle.secondary, row=0)
        if g.fase == "jogar":
            vez = g.vez
            humano_vez = p.jog[vez] is not None
            if humano_vez and g.pode_pedir(vez):
                prox = eng.PROXIMO[g.valor]
                add(f"🔥 {eng.NOMES_VALOR[prox].title()}!", "pedir", discord.ButtonStyle.danger, row=0)
            if humano_vez and not g.ferro:
                add("🏃 Correr", "correr", discord.ButtonStyle.secondary, row=0)
        elif g.fase == "resposta":
            add("✅ Aceitar", "aceitar", discord.ButtonStyle.success, row=0)
            if g.pedido["valor"] < 12:
                add(f"⬆️ {eng.NOMES_VALOR[eng.PROXIMO[g.pedido['valor']]].title()}!", "aumentar", discord.ButtonStyle.danger, row=0)
            add("🏃 Correr", "recusar", discord.ButtonStyle.secondary, row=0)
        elif g.fase == "decisao_mao":
            add("✅ Jogar", "mao_jogar", discord.ButtonStyle.success, row=0)
            add("🏃 Correr", "mao_correr", discord.ButtonStyle.secondary, row=0)
        elif g.fase == "fim_mao":
            add("▶️ Próxima mão", "proxima", discord.ButtonStyle.primary, row=0)
        if desabilitar:
            for it in self.children:
                it.disabled = True

    def _add(self, label, acao, estilo, row=0):
        b = discord.ui.Button(label=label, style=estilo, row=row)

        async def cb(interaction: discord.Interaction, _a=acao):
            await self.p.cog.acao(interaction, self.p, _a)
        b.callback = cb
        self.add_item(b)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.p.seat_de(interaction.user.id) is None:
            await interaction.response.send_message("🃏 Você não está nesta partida. Use `/jogar truco` para começar a sua!", ephemeral=True)
            return False
        self.p.message = interaction.message or self.p.message
        return True

    async def on_timeout(self):
        p = self.p
        if p.view is not self or p.fim:
            return
        p.fim = "⌛ Partida encerrada por inatividade."
        p.cog.liberar(p)
        try:
            await p.message.edit(embed=p.embed(), view=None)
        except (discord.HTTPException, AttributeError):
            pass


class ConviteView(CrystalView):
    def __init__(self, cog, modalidade, desafiante, oponente):
        super().__init__(timeout=90)
        self.cog, self.modalidade, self.desafiante, self.oponente = cog, modalidade, desafiante, oponente
        self.message = None
        self.resolvido = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.oponente.id:
            await interaction.response.send_message("Esse convite não é pra você 😉", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        if self.resolvido:
            return
        try:
            await self.message.edit(content="⌛ Convite de truco expirou.", embed=None, view=None)
        except (discord.HTTPException, AttributeError):
            pass

    @discord.ui.button(label="Aceitar", style=discord.ButtonStyle.success, emoji="✅")
    async def aceitar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.resolvido = True
        self.stop()
        if self.cog.em_jogo(self.desafiante.id) or self.cog.em_jogo(self.oponente.id):
            return await interaction.response.edit_message(content="❌ Um dos dois já está numa partida de truco.", embed=None, view=None)
        p = Partida(self.cog, self.modalidade, self.desafiante, self.oponente, "medio")
        self.cog.registrar(p)
        p.message = interaction.message
        await interaction.response.edit_message(content=None, **p.montar())

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.danger, emoji="❌")
    async def recusar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.resolvido = True
        self.stop()
        await interaction.response.edit_message(content=f"{self.oponente.mention} recusou o convite de truco.", embed=None, view=None)


class TrucoJogo(commands.Cog, name="TrucoJogo"):
    """Truco paulista e mineiro contra a Crystal ou outra pessoa."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.partidas: dict[int, Partida] = {}          # user_id -> partida

    # ── registro ────────────────────────────────────────────────────────
    def em_jogo(self, user_id: int) -> bool:
        return user_id in self.partidas

    def registrar(self, p: Partida):
        for j in p.jog:
            if j is not None:
                self.partidas[j.id] = p

    def liberar(self, p: Partida):
        for j in p.jog:
            if j is not None and self.partidas.get(j.id) is p:
                del self.partidas[j.id]

    # ── início ──────────────────────────────────────────────────────────
    async def iniciar(self, interaction: discord.Interaction, modalidade: str,
                      oponente: discord.Member | None, dificuldade: str = "medio"):
        user = interaction.user
        if modalidade not in eng.MODALIDADES:
            return await interaction.response.send_message("❌ Modalidade inválida.", ephemeral=True)
        if self.em_jogo(user.id):
            return await interaction.response.send_message("🃏 Você já está numa partida de truco. Termine a atual primeiro.", ephemeral=True)
        if len({id(p) for p in self.partidas.values()}) >= MAX_PARTIDAS:
            return await interaction.response.send_message("🃏 Há muitas partidas acontecendo agora. Tente de novo em instantes.", ephemeral=True)
        nivel = dificuldade if dificuldade in NIVEIS else "medio"

        if oponente is not None and oponente.bot:
            if oponente.id != self.bot.user.id:
                return await interaction.response.send_message("🤖 Esse bot não sabe jogar truco… desafie uma pessoa ou a Crystal!", ephemeral=True)
            oponente = None
        if oponente is not None:
            if oponente.id == user.id:
                return await interaction.response.send_message("Jogar truco sozinho contra você mesmo? Chame alguém (ou deixe vazio para jogar contra a Crystal)! 😅", ephemeral=True)
            if self.em_jogo(oponente.id):
                return await interaction.response.send_message(f"❌ {oponente.display_name} já está numa partida de truco.", ephemeral=True)
            view = ConviteView(self, modalidade, user, oponente)
            await interaction.response.send_message(
                content=oponente.mention,
                embed=discord.Embed(title=f"🃏 Convite de {TITULO[modalidade]}",
                                    description=f"{user.mention} desafiou você para uma partida até 12 pontos!",
                                    color=discord.Color.blurple()),
                view=view, allowed_mentions=discord.AllowedMentions(users=[oponente]))
            view.message = await interaction.original_response()
            return

        p = Partida(self, modalidade, user, None, nivel)
        self.registrar(p)
        try:
            await interaction.response.send_message(**p.montar())
            p.message = await interaction.original_response()
            await self.rodar_bot(p)          # o bot pode abrir a mão
        except Exception:
            self.liberar(p)
            raise

    # ── ações dos botões públicos ───────────────────────────────────────
    async def acao(self, interaction: discord.Interaction, p: Partida, acao: str):
        seat = p.seat_de(interaction.user.id)
        g = p.g
        if acao == "hand":
            if p.fim:
                return await interaction.response.send_message("A partida terminou.", ephemeral=True)
            cartas = g.maos[seat]
            if not cartas:
                txt = "Você já jogou todas as suas cartas nesta mão."
            elif g.ferro:
                txt = "⚔️ **Mão de ferro** — suas cartas são às cegas. Escolha uma:"
            else:
                vira = f"\nVira: `{g.vira}` (manilha **{g.manilha}**)" if g.vira else ""
                txt = "🃏 **Suas cartas:** " + "  ".join(f"`{c}`" for c in cartas) + vira
                if g.fase == "jogar" and g.vez == seat:
                    txt += "\n\n👉 É a sua vez — escolha uma carta:"
            return await interaction.response.send_message(txt, view=HandView(p, seat), ephemeral=True)

        if p.lock.locked():
            return await interaction.response.send_message("⏳ Calma, a jogada anterior ainda está sendo processada.", ephemeral=True)
        async with p.lock:
            if acao in ("pedir", "correr") and (g.fase != "jogar" or g.vez != seat):
                return await interaction.response.send_message("❌ Só dá pra fazer isso na sua vez.", ephemeral=True)
            try:
                if acao == "pedir":
                    g.pedir(seat)
                elif acao == "correr":
                    g.correr(seat)
                elif acao in ("aceitar", "aumentar"):
                    g.responder(seat, acao)
                elif acao == "recusar":
                    g.responder(seat, "correr")
                elif acao == "mao_jogar":
                    g.decidir_mao(seat, True)
                elif acao == "mao_correr":
                    g.decidir_mao(seat, False)
                elif acao == "proxima":
                    g.proxima_mao()
                else:
                    return await interaction.response.send_message("Ação desconhecida.", ephemeral=True)
            except eng.JogadaInvalida as e:
                return await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            p.checar_fim()
            await interaction.response.edit_message(**p.montar())
            p.message = interaction.message or p.message
            await self.rodar_bot(p)

    # ── turno da Crystal ────────────────────────────────────────────────
    async def rodar_bot(self, p: Partida):
        bs = p.bot_seat
        if bs is None:
            return
        g = p.g
        for _ in range(12):
            if p.fim or g.fase == "fim" or not eng.vez_do_bot(g, bs):
                break
            await asyncio.sleep(1.2)
            try:
                eng.aplicar_bot(g, bs, p.nivel)
            except eng.JogadaInvalida:
                break
            p.checar_fim()
            await p.atualizar()
        # fim de mão contra o bot: já deixa o botão "Próxima mão" disponível (nada a fazer)


async def setup(bot: commands.Bot):
    await bot.add_cog(TrucoJogo(bot))
