"""
Cog: Xadrez ♟️

`/jogar xadrez [oponente] [dificuldade] [cor]` (o comando fica no grupo /jogar da
cog Diversão e chama esta cog). Sem oponente → joga contra a Crystal.

• Lances por botão "♟ Fazer jogada" → janela onde se digita o lance:
  notação SAN (e4, Nf3, Bxc6, O-O, e8=Q) ou UCI (e2e4, g1f3).
• Tabuleiro em imagem (desenhado na hora, sem arquivos extras).
• Empate (oferta/aceite), desistência, xeque, xeque-mate, afogamento,
  repetição, regra dos 50 lances, material insuficiente.
• Partidas ficam só em memória; 10 min sem jogar encerra a partida.
"""
import asyncio
import io
import random
import re

import discord
from discord.ext import commands

try:
    import chess
    from utils import xadrez_engine as motor
except ImportError:        # python-chess ausente → a cog simplesmente não carrega
    chess = None
    motor = None

from utils.base_view import CrystalView

TEMPO_INATIVO = 600
MAX_PARTIDAS = 80
UCI_RE = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$")
NOMES_NIVEL = {"facil": "Fácil", "medio": "Médio", "dificil": "Difícil"}


def _nome(jogador, nivel: str) -> str:
    return jogador.mention if jogador else f"🤖 **Crystal** ({NOMES_NIVEL.get(nivel, 'Médio')})"


class Partida:
    def __init__(self, cog, brancas, pretas, nivel: str):
        self.cog = cog
        self.board = chess.Board()
        self.jog = {chess.WHITE: brancas, chess.BLACK: pretas}   # None = Crystal
        self.nivel = nivel
        self.sans: list[str] = []
        self.ultimo = None
        self.oferta: int | None = None      # id de quem ofereceu empate
        self.fim: str | None = None
        self.view: "XadrezView | None" = None
        self.message: discord.Message | None = None
        self.lock = asyncio.Lock()
        self.arquivo_atual = "xadrez-0.png"

    # ── infos ────────────────────────────────────────────────────────────
    @property
    def humanos(self) -> list[int]:
        return [j.id for j in self.jog.values() if j]

    @property
    def vs_bot(self) -> bool:
        return any(j is None for j in self.jog.values())

    @property
    def vez(self):
        return self.jog[self.board.turn]

    @property
    def virar(self) -> bool:
        return self.jog[chess.WHITE] is None and self.jog[chess.BLACK] is not None

    def nome(self, cor: bool) -> str:
        return _nome(self.jog[cor], self.nivel)

    def fmt_lances(self) -> str:
        if not self.sans:
            return "—"
        toks = [f"{i // 2 + 1}. {s}" if i % 2 == 0 else s for i, s in enumerate(self.sans)]
        corte = toks[-14:]
        if corte and not corte[0][0].isdigit():            # começa em lance preto: marca o número
            n = (len(self.sans) - len(corte)) // 2 + 1
            corte[0] = f"{n}... {corte[0]}"
        return "`" + " ".join(corte) + "`"

    # ── fim de jogo ──────────────────────────────────────────────────────
    def checar_fim(self):
        out = self.board.outcome(claim_draw=True)
        if not out:
            return
        T = chess.Termination
        if out.termination == T.CHECKMATE:
            self.fim = f"♚ Xeque-mate! {self.nome(out.winner)} venceu!"
        elif out.termination == T.STALEMATE:
            self.fim = "🤝 Empate por afogamento."
        elif out.termination == T.INSUFFICIENT_MATERIAL:
            self.fim = "🤝 Empate por material insuficiente."
        elif out.termination in (T.THREEFOLD_REPETITION, T.FIVEFOLD_REPETITION):
            self.fim = "🤝 Empate por repetição de posição."
        else:
            self.fim = "🤝 Empate pela regra dos 50 lances."

    # ── lances ───────────────────────────────────────────────────────────
    def interpretar(self, texto: str):
        """Devolve (lance, erro)."""
        t = texto.strip().replace("0-0-0", "O-O-O").replace("0-0", "O-O").replace("×", "x").rstrip("+#!?")
        if not t:
            return None, "Digite um lance, por exemplo `e4` ou `Nf3`."
        compacto = re.sub(r"[\s\-]", "", t).lower()
        if UCI_RE.match(compacto):
            mv = chess.Move.from_uci(compacto)
            if mv not in self.board.legal_moves and len(compacto) == 4:
                mv = chess.Move.from_uci(compacto + "q")          # promoção automática em dama
            if mv in self.board.legal_moves:
                return mv, None
            return None, f"`{texto}` não é um lance legal agora."
        tentativas = [t]
        if t[0] in "nrqk":
            tentativas.append(t[0].upper() + t[1:])
        if t[0] in "oO":
            tentativas.append(t.upper())
        if len(t) > 1 and t[0] in "ABCDEFGH" and (t[1].isdigit() or t[1] in "xX"):
            tentativas.append(t.lower())            # "E4" → "e4"
        for tent in tentativas:
            try:
                return self.board.parse_san(tent), None
            except chess.AmbiguousMoveError:
                return None, f"`{texto}` é ambíguo — informe a casa de origem (ex.: `Nbd2` ou `b1d2`)."
            except (chess.IllegalMoveError, chess.InvalidMoveError):
                continue
        return None, f"`{texto}` não é um lance legal. Use **💡 Lances legais** para ver as opções."

    def aplicar(self, mv) -> str:
        san = self.board.san(mv)
        self.board.push(mv)
        self.sans.append(san)
        self.ultimo = mv
        self.oferta = None
        self.checar_fim()
        return san

    async def jogada_bot(self):
        async with self.cog.motor_sem:
            try:
                mv = await asyncio.to_thread(motor.escolher_lance, self.board, self.nivel)
            except Exception as e:
                print(f"[Xadrez] motor falhou: {e!r}")
                mv = random.choice(list(self.board.legal_moves))
        self.aplicar(mv)

    # ── apresentação ─────────────────────────────────────────────────────
    def embed(self) -> discord.Embed:
        cor = discord.Color.blurple()
        if self.fim:
            cor = discord.Color.gold() if "venceu" in self.fim else discord.Color.light_grey()
        e = discord.Embed(title="♟️ Xadrez", color=cor)
        linhas = [f"⬜ **Brancas:** {self.nome(chess.WHITE)}", f"⬛ **Pretas:** {self.nome(chess.BLACK)}", ""]
        if self.fim:
            linhas.append(f"🏁 **{self.fim}**")
        else:
            emoji = "⬜" if self.board.turn == chess.WHITE else "⬛"
            linhas.append(f"**Vez de:** {emoji} {self.nome(self.board.turn)}")
            if self.board.is_check():
                linhas.append("⚠️ **Xeque!**")
            if self.oferta:
                linhas.append(f"🤝 <@{self.oferta}> ofereceu **empate** — o oponente pode aceitar no botão **Empate**.")
        e.description = "\n".join(linhas)
        e.add_field(name="Lances", value=self.fmt_lances(), inline=False)
        e.set_image(url=f"attachment://{self.arquivo_atual}")
        e.set_footer(text="♟ Fazer jogada → digite o lance: e4 · Nf3 · O-O · e8=Q · ou UCI (g1f3)")
        return e

    async def arquivo(self) -> discord.File:
        png = await asyncio.to_thread(motor.render_tabuleiro, self.board, self.ultimo, self.virar)
        self.arquivo_atual = f"xadrez-{len(self.sans)}.png"
        return discord.File(io.BytesIO(png), filename=self.arquivo_atual)

    def nova_view(self, desabilitar: bool = False):
        if self.view:
            self.view.stop()
        self.view = None if self.fim else XadrezView(self, desabilitar)
        return self.view

    async def montar(self, desabilitar: bool = False) -> dict:
        arq = await self.arquivo()
        return {"embed": self.embed(), "attachments": [arq], "view": self.nova_view(desabilitar)}

    def encerrar(self):
        self.cog.liberar(self)


# ══════════════════════════════════════════════════════════════════════════════
# VIEWS / MODAL
# ══════════════════════════════════════════════════════════════════════════════
class JogadaModal(discord.ui.Modal, title="♟️ Fazer jogada"):
    lance = discord.ui.TextInput(label="Seu lance", placeholder="Ex.: e4 · Nf3 · Bxc6 · O-O · e8=Q · g1f3", max_length=12)

    def __init__(self, partida: Partida):
        super().__init__(timeout=180)
        self.p = partida

    async def on_submit(self, interaction: discord.Interaction):
        p = self.p
        async with p.lock:
            if p.fim:
                return await interaction.response.send_message("🏁 Essa partida já terminou.", ephemeral=True)
            if p.vez is None or interaction.user.id != p.vez.id:
                return await interaction.response.send_message("⏳ Não é a sua vez.", ephemeral=True)
            mv, erro = p.interpretar(self.lance.value)
            if erro:
                return await interaction.response.send_message(f"❌ {erro}", ephemeral=True)
            p.message = interaction.message or p.message
            p.aplicar(mv)
            if not p.fim and p.vez is None:                       # vez da Crystal
                await interaction.response.edit_message(**await p.montar(desabilitar=True))
                await p.jogada_bot()
                await interaction.edit_original_response(**await p.montar())
            else:
                await interaction.response.edit_message(**await p.montar())
            if p.fim:
                p.encerrar()

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        print(f"[Xadrez] erro no modal: {error!r}")
        try:
            if interaction.response.is_done():
                await interaction.followup.send("❌ Algo deu errado nessa jogada.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Algo deu errado nessa jogada.", ephemeral=True)
        except discord.HTTPException:
            pass


class ConfirmaDesistir(CrystalView):
    def __init__(self, partida: Partida, usuario: discord.abc.User):
        super().__init__(timeout=30)
        self.p, self.u = partida, usuario

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.u.id

    @discord.ui.button(label="Desistir", style=discord.ButtonStyle.danger, emoji="🏳️")
    async def sim(self, interaction: discord.Interaction, button: discord.ui.Button):
        p = self.p
        self.stop()
        async with p.lock:
            if p.fim:
                return await interaction.response.edit_message(content="🏁 A partida já terminou.", view=None)
            cor = chess.WHITE if p.jog[chess.WHITE] and p.jog[chess.WHITE].id == self.u.id else chess.BLACK
            p.fim = f"🏳️ {p.nome(cor)} desistiu. {p.nome(not cor)} venceu!"
            await interaction.response.edit_message(content="🏳️ Você desistiu.", view=None)
            try:
                dados = await p.montar()
                await p.message.edit(**dados)
            except (discord.HTTPException, AttributeError) as e:
                print(f"[Xadrez] não consegui atualizar após desistência: {e!r}")
            p.encerrar()

    @discord.ui.button(label="Continuar jogando", style=discord.ButtonStyle.secondary)
    async def nao(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="👍 Seguimos!", view=None)


class XadrezView(CrystalView):
    def __init__(self, partida: Partida, desabilitar: bool = False):
        super().__init__(timeout=TEMPO_INATIVO)
        self.p = partida
        if desabilitar:
            for item in self.children:
                item.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in self.p.humanos:
            await interaction.response.send_message("♟️ Você não está nesta partida. Use `/jogar xadrez` para começar a sua!", ephemeral=True)
            return False
        self.p.message = interaction.message or self.p.message
        return True

    async def on_timeout(self):
        p = self.p
        if p.view is not self or p.fim:
            return
        p.fim = "⌛ Partida encerrada por inatividade."
        p.view = None
        try:
            await p.message.edit(embed=p.embed(), view=None)
        except (discord.HTTPException, AttributeError):
            pass
        p.encerrar()

    @discord.ui.button(label="Fazer jogada", style=discord.ButtonStyle.primary, emoji="♟️", row=0)
    async def jogar(self, interaction: discord.Interaction, button: discord.ui.Button):
        p = self.p
        if p.vez is None or interaction.user.id != p.vez.id:
            return await interaction.response.send_message("⏳ Não é a sua vez.", ephemeral=True)
        await interaction.response.send_modal(JogadaModal(p))

    @discord.ui.button(label="Lances legais", style=discord.ButtonStyle.secondary, emoji="💡", row=0)
    async def legais(self, interaction: discord.Interaction, button: discord.ui.Button):
        b = self.p.board
        sans = sorted(b.san(m) for m in b.legal_moves)
        texto = ", ".join(f"`{s}`" for s in sans)
        if len(texto) > 1800:
            texto = texto[:1800].rsplit(",", 1)[0] + " …"
        await interaction.response.send_message(f"💡 **{len(sans)} lances legais:**\n{texto}", ephemeral=True)

    @discord.ui.button(label="Empate", style=discord.ButtonStyle.secondary, emoji="🤝", row=0)
    async def empate(self, interaction: discord.Interaction, button: discord.ui.Button):
        p = self.p
        async with p.lock:
            if p.fim:
                return await interaction.response.send_message("🏁 Essa partida já terminou.", ephemeral=True)
            if p.vs_bot:
                # a Crystal aceita se a posição está equilibrada (ou ela está pior)
                pontos_quem_joga = motor.pontos_para_quem_joga(p.board)      # do ponto de vista de quem joga
                pontos_bot = pontos_quem_joga if p.vez is None else -pontos_quem_joga
                if pontos_bot <= 40:
                    p.fim = "🤝 Empate por acordo — a Crystal aceitou."
                    await interaction.response.edit_message(**await p.montar())
                    return p.encerrar()
                return await interaction.response.send_message("🤖 A Crystal recusou o empate — ela está melhor na posição. 😏", ephemeral=True)
            if p.oferta and p.oferta != interaction.user.id:
                p.fim = "🤝 Empate por acordo."
                await interaction.response.edit_message(**await p.montar())
                return p.encerrar()
            if p.oferta == interaction.user.id:
                return await interaction.response.send_message("🤝 Você já ofereceu empate. Aguarde o oponente.", ephemeral=True)
            p.oferta = interaction.user.id
            await interaction.response.edit_message(embed=p.embed(), view=p.view)

    @discord.ui.button(label="Desistir", style=discord.ButtonStyle.danger, emoji="🏳️", row=0)
    async def desistir(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "🏳️ Tem certeza que deseja desistir?", view=ConfirmaDesistir(self.p, interaction.user), ephemeral=True
        )


class ConviteView(CrystalView):
    def __init__(self, cog, desafiante: discord.Member, oponente: discord.Member, cor_desafiante: bool):
        super().__init__(timeout=120)
        self.cog, self.des, self.opo, self.cor = cog, desafiante, oponente, cor_desafiante
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in (self.opo.id, self.des.id):
            await interaction.response.send_message("♟️ Este convite não é para você.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        self.cog.convites.discard(self.des.id)
        if self.message:
            try:
                await self.message.edit(content=f"⌛ {self.opo.mention} não respondeu ao convite de xadrez.", embed=None, view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Aceitar", style=discord.ButtonStyle.success, emoji="✅")
    async def aceitar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.opo.id:
            return await interaction.response.send_message("Só quem foi desafiado pode aceitar.", ephemeral=True)
        self.stop()
        self.cog.convites.discard(self.des.id)
        if self.cog.ocupado(self.des.id) or self.cog.ocupado(self.opo.id):
            return await interaction.response.edit_message(content="❌ Um dos jogadores já está em outra partida.", embed=None, view=None)
        brancas, pretas = (self.des, self.opo) if self.cor else (self.opo, self.des)
        p = Partida(self.cog, brancas, pretas, "medio")
        self.cog.registrar(p)
        p.message = interaction.message
        await interaction.response.edit_message(content=None, **await p.montar())

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.danger, emoji="❌")
    async def recusar(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        self.cog.convites.discard(self.des.id)
        quem = "recusou" if interaction.user.id == self.opo.id else "cancelou"
        await interaction.response.edit_message(content=f"❌ {interaction.user.mention} {quem} o convite de xadrez.", embed=None, view=None)


# ══════════════════════════════════════════════════════════════════════════════
# COG
# ══════════════════════════════════════════════════════════════════════════════
class Xadrez(commands.Cog):
    """Xadrez contra a Crystal ou contra outra pessoa ♟️"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.partidas: dict[int, Partida] = {}      # user_id → partida
        self.convites: set[int] = set()             # user_ids com convite pendente
        self.motor_sem = asyncio.Semaphore(1)

    # ── registro ─────────────────────────────────────────────────────────
    def ocupado(self, user_id: int) -> bool:
        return user_id in self.partidas

    def registrar(self, p: Partida):
        for uid in p.humanos:
            self.partidas[uid] = p

    def liberar(self, p: Partida):
        for uid in p.humanos:
            if self.partidas.get(uid) is p:
                del self.partidas[uid]

    async def cog_unload(self):
        for p in {id(x): x for x in self.partidas.values()}.values():
            if p.view:
                p.view.stop()
        self.partidas.clear()

    # ── início (chamado por /jogar xadrez) ───────────────────────────────
    async def iniciar(self, interaction: discord.Interaction, oponente: discord.Member | None,
                      dificuldade: str = "medio", cor: str = "brancas"):
        user = interaction.user
        if chess is None:
            return await interaction.response.send_message("♟️ O xadrez está indisponível no momento.", ephemeral=True)
        if oponente is not None and oponente.id == self.bot.user.id:
            oponente = None
        if oponente is not None and oponente.bot:
            return await interaction.response.send_message("🤖 Bots não jogam xadrez — deixe o oponente vazio para jogar contra a Crystal!", ephemeral=True)
        if oponente is not None and oponente.id == user.id:
            return await interaction.response.send_message("Você precisa de um adversário de verdade! 😄", ephemeral=True)
        if self.ocupado(user.id) or user.id in self.convites:
            return await interaction.response.send_message("♟️ Você já tem uma partida (ou convite) em andamento.", ephemeral=True)
        if oponente is not None and (self.ocupado(oponente.id) or oponente.id in self.convites):
            return await interaction.response.send_message(f"♟️ {oponente.display_name} já está em outra partida.", ephemeral=True)
        if len({id(p) for p in self.partidas.values()}) >= MAX_PARTIDAS:
            return await interaction.response.send_message("♟️ Muitas partidas em andamento agora. Tente de novo em instantes.", ephemeral=True)

        brancas_eh_user = {"brancas": True, "pretas": False}.get(cor, random.random() < 0.5)
        if cor == "aleatorio":
            brancas_eh_user = random.random() < 0.5

        # ── contra outra pessoa: convite ────────────────────────────────
        if oponente is not None:
            self.convites.add(user.id)
            view = ConviteView(self, user, oponente, brancas_eh_user)
            cor_txt = "⬜ brancas" if brancas_eh_user else "⬛ pretas"
            await interaction.response.send_message(
                content=oponente.mention,
                embed=discord.Embed(
                    title="♟️ Convite de xadrez",
                    description=f"{user.mention} desafiou você para uma partida!\nQuem desafiou joga de **{cor_txt}**.",
                    color=discord.Color.blurple(),
                ),
                view=view,
                allowed_mentions=discord.AllowedMentions(users=[oponente]),
            )
            view.message = await interaction.original_response()
            return

        # ── contra a Crystal ─────────────────────────────────────────────
        await interaction.response.defer()
        brancas, pretas = (user, None) if brancas_eh_user else (None, user)
        p = Partida(self, brancas, pretas, dificuldade if dificuldade in NOMES_NIVEL else "medio")
        self.registrar(p)
        try:
            if p.vez is None:                       # Crystal abre
                await p.jogada_bot()
            dados = await p.montar()
            dados["files"] = dados.pop("attachments")      # followup.send usa files=, não attachments=
            msg = await interaction.followup.send(**dados, wait=True)
            p.message = msg
        except Exception:
            self.liberar(p)
            raise


async def setup(bot: commands.Bot):
    await bot.add_cog(Xadrez(bot))
