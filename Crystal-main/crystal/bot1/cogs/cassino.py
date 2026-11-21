"""
Cog: Cassino Crystal
Grupo: /cassino <subcomando>
Jogos: Blackjack · Coinflip · Mines · Slot
"""

import math
import random
import asyncio
import io

from utils.valor import Valor, ValorT, parse_valor, SUFIXOS, SUFIXOS_RE
import discord
from discord.ext import commands
from discord import app_commands

from utils.ban_decorator import not_banned
from utils.vip_decorator import is_premium
from utils.db import economy, cassino_stats
from utils.base_view import CrystalView

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────

COR_PRINCIPAL = discord.Color.from_str("#a78bfa")
CASA_EDGE     = 0.90   # jogador recebe 90% do lucro (10% da casa)
BET_MIN       = 100
BET_MAX       = 50_000
BET_MAX_PREMIUM = 100_000   # limite de aposta maior para quem tem Premium
CASSINO_COOLDOWN_SEGUNDOS = 5   # cooldown por usuário em cada jogo do cassino

# ─────────────────────────────────────────────────────────────────────────────
# HELPERS DE ECONOMIA
# ─────────────────────────────────────────────────────────────────────────────

async def _get_wallet(user_id: int) -> int:
    doc = await economy.find_one({"user_id": user_id})
    return doc.get("wallet", 0) if doc else 0


async def _ajustar_wallet(user_id: int, delta: int) -> None:
    await economy.update_one(
        {"user_id": user_id},
        {"$inc": {"wallet": delta}},
        upsert=True,
    )


async def _atualizar_stats(
    user_id: int,
    game: str,
    ganhou: bool,
    apostado: int,
    delta: int,   # positivo = lucro, negativo = prejuízo
) -> None:
    """Atualiza a coleção cassino_stats."""
    await cassino_stats.update_one(
        {"user_id": user_id, "game": game},
        {
            "$inc": {
                "partidas":       1,
                "ganhas":         1 if ganhou else 0,
                "perdidas":       0 if ganhou else 1,
                "apostados":      apostado,
                "ganhos_total":   max(delta, 0),
                "perdidos_total": max(-delta, 0),
            }
        },
        upsert=True,
    )


async def _deduzir_aposta(user_id: int, aposta: int) -> bool:
    """
    Deduz a aposta atomicamente usando filtro condicional no MongoDB.
    Retorna True se bem-sucedido; False se o saldo for insuficiente.
    Elimina race conditions: duas requisições simultâneas nunca deduzem
    mais do que o saldo disponível.
    """
    result = await economy.update_one(
        {"user_id": user_id, "wallet": {"$gte": aposta}},
        {"$inc": {"wallet": -aposta}},
    )
    return result.modified_count == 1


async def _validar_aposta(ctx: commands.Context, aposta: int) -> bool:
    """
    Verifica limites e saldo (mensagem amigável).
    Retorna True se OK; responde com erro e retorna False caso contrário.
    Nota: use _deduzir_aposta() em seguida para garantir atomicidade.
    """
    premium = await is_premium(ctx.author.id)
    bet_max = BET_MAX_PREMIUM if premium else BET_MAX

    if aposta < BET_MIN:
        await ctx.reply(f"❌ Aposta mínima: **{BET_MIN:,} 💎**.", ephemeral=True, mention_author=False)
        return False
    if aposta > bet_max:
        dica = "" if premium else f" *(Premium sobe o limite para {BET_MAX_PREMIUM:,} 💎)*"
        await ctx.reply(f"❌ Aposta máxima: **{bet_max:,} 💎**.{dica}", ephemeral=True, mention_author=False)
        return False
    wallet = await _get_wallet(ctx.author.id)
    if wallet < aposta:
        await ctx.reply(
            f"❌ Saldo insuficiente! Você tem **{wallet:,} 💎**.",
            ephemeral=True, mention_author=False,
        )
        return False
    return True


async def _embed_stats(user: discord.Member, game: str, titulo: str) -> discord.Embed:
    doc = await cassino_stats.find_one({"user_id": user.id, "game": game}) or {}

    partidas  = doc.get("partidas", 0)
    ganhas    = doc.get("ganhas", 0)
    perdidas  = doc.get("perdidas", 0)
    apostados = doc.get("apostados", 0)
    ganhos    = doc.get("ganhos_total", 0)
    perdidos  = doc.get("perdidos_total", 0)
    liquido   = ganhos - perdidos
    wr        = round((ganhas / partidas) * 100, 1) if partidas else 0.0

    embed = discord.Embed(title=f"{titulo} · Estatísticas", color=COR_PRINCIPAL)
    embed.set_thumbnail(url=user.display_avatar.url)
    embed.add_field(name="🎮 Partidas",        value=f"`{partidas:,}`",  inline=True)
    embed.add_field(name="✅ Vitórias",         value=f"`{ganhas:,}`",   inline=True)
    embed.add_field(name="❌ Derrotas",         value=f"`{perdidas:,}`", inline=True)
    embed.add_field(name="📊 Taxa de vitória",  value=f"`{wr}%`",        inline=True)
    embed.add_field(name="💰 Total apostado",   value=f"`{apostados:,} 💎`", inline=True)
    embed.add_field(name="📈 Total ganho",      value=f"`+{ganhos:,} 💎`",   inline=True)
    embed.add_field(name="📉 Total perdido",    value=f"`-{perdidos:,} 💎`",  inline=True)
    sign = "+" if liquido >= 0 else ""
    embed.add_field(name="💵 Lucro líquido",    value=f"`{sign}{liquido:,} 💎`", inline=True)
    embed.set_footer(text=f"Solicitado por {user.display_name}")
    return embed


# ─────────────────────────────────────────────────────────────────────────────
# BLACKJACK — baralho e lógica
# ─────────────────────────────────────────────────────────────────────────────

_NAIPES = ["♠", "♥", "♦", "♣"]
_VALS   = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def _novo_baralho() -> list[str]:
    deck = [f"{v}{n}" for n in _NAIPES for v in _VALS]
    random.shuffle(deck)
    return deck


def _valor_carta(c: str) -> int:
    v = c[:-1]
    if v in ("J", "Q", "K"):
        return 10
    if v == "A":
        return 11
    return int(v)


def _calcular_mao(mao: list[str]) -> int:
    total, ases = 0, 0
    for c in mao:
        v = _valor_carta(c)
        total += v
        if v == 11:
            ases += 1
    while total > 21 and ases:
        total -= 10
        ases -= 1
    return total


def _fmt_mao(mao: list[str], esconder_segundo: bool = False) -> str:
    if esconder_segundo:
        return f"{mao[0]}  🂠"
    return "  ".join(mao)


def _embed_bj(
    aposta: int,
    mao_j: list[str],
    mao_d: list[str],
    revelar: bool = False,
    status: str = "",
) -> discord.Embed:
    total_j = _calcular_mao(mao_j)
    total_d = _calcular_mao(mao_d) if revelar else _calcular_mao([mao_d[0]])
    total_d_str = f"`{total_d}`" if revelar else "`?`"

    embed = discord.Embed(title="🃏 Blackjack", color=COR_PRINCIPAL)
    if status:
        embed.description = status
    embed.add_field(
        name=f"🏦 Dealer — {total_d_str}",
        value=_fmt_mao(mao_d, not revelar),
        inline=False,
    )
    embed.add_field(
        name=f"🎮 Você — `{total_j}`",
        value=_fmt_mao(mao_j),
        inline=False,
    )
    embed.set_footer(text=f"Aposta: {aposta:,} 💎  •  Mín {BET_MIN:,}  •  Máx {BET_MAX:,}")
    return embed


class BlackjackView(CrystalView):
    def __init__(
        self,
        ctx: commands.Context,
        aposta: int,
        deck: list[str],
        mao_j: list[str],
        mao_d: list[str],
    ):
        super().__init__(timeout=120)
        self.ctx    = ctx
        self.aposta = aposta
        self.deck   = deck
        self.mao_j  = mao_j
        self.mao_d  = mao_d
        self.message: discord.Message | None = None
        self.encerrado  = False
        self._proc_lock = asyncio.Lock()   # evita double-settlement por cliques simultâneos

    # ── utilitários ───────────────────────────────────────────────────────────

    def _lock(self) -> None:
        for c in self.children:
            c.disabled = True  # type: ignore[attr-defined]

    async def _check_user(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message("❌ Não é sua partida!", ephemeral=True)
            return False
        return True

    async def _resolver(self, interaction: discord.Interaction, resultado: str) -> None:
        self.encerrado = True
        self._lock()

        aposta = self.aposta

        if resultado == "blackjack":
            lucro  = math.floor(aposta * 1.5 * CASA_EDGE)
            status = f"🃏 **BLACKJACK!** Você ganhou **+{lucro:,} 💎**!"
            delta  = lucro
            ganhou = True
            await _ajustar_wallet(self.ctx.author.id, aposta + lucro)

        elif resultado == "win":
            lucro  = math.floor(aposta * CASA_EDGE)
            status = f"✅ **Vitória!** Você ganhou **+{lucro:,} 💎**!"
            delta  = lucro
            ganhou = True
            await _ajustar_wallet(self.ctx.author.id, aposta + lucro)

        elif resultado == "push":
            status = "🤝 **Empate!** Aposta devolvida."
            delta  = 0
            ganhou = False
            await _ajustar_wallet(self.ctx.author.id, aposta)

        elif resultado == "bust":
            status = f"💥 **Bust! Passou de 21.** Você perdeu **{aposta:,} 💎**."
            delta  = -aposta
            ganhou = False

        else:  # lose
            status = f"❌ **Derrota!** O dealer ganhou. Você perdeu **{aposta:,} 💎**."
            delta  = -aposta
            ganhou = False

        await _atualizar_stats(self.ctx.author.id, "blackjack", ganhou, aposta, delta)

        embed = _embed_bj(aposta, self.mao_j, self.mao_d, revelar=True, status=status)
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    # ── stand interno (compartilhado entre stand e hit-em-21) ─────────────────

    async def _do_stand(self, interaction: discord.Interaction) -> None:
        while _calcular_mao(self.mao_d) < 17:
            self.mao_d.append(self.deck.pop())

        total_j = _calcular_mao(self.mao_j)
        total_d = _calcular_mao(self.mao_d)

        if total_d > 21 or total_j > total_d:
            resultado = "win"
        elif total_j == total_d:
            resultado = "push"
        else:
            resultado = "lose"

        await self._resolver(interaction, resultado)

    # ── botões ────────────────────────────────────────────────────────────────

    @discord.ui.button(label="Pedir Carta", style=discord.ButtonStyle.green, emoji="➕")
    async def hit(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_user(interaction):
            return
        if self.encerrado:
            return await interaction.response.send_message("❌ Partida já encerrada.", ephemeral=True)
        if self._proc_lock.locked():
            return await interaction.response.send_message("⏳ Aguarde...", ephemeral=True)

        async with self._proc_lock:
            # desativar dobrar após 1ª carta adicional
            for item in self.children:
                if getattr(item, "label", "") == "Dobrar":
                    item.disabled = True  # type: ignore[attr-defined]

            nova = self.deck.pop()
            self.mao_j.append(nova)
            total = _calcular_mao(self.mao_j)

            if total > 21:
                await self._resolver(interaction, "bust")
            elif total == 21:
                await self._do_stand(interaction)
            else:
                await interaction.response.edit_message(
                    embed=_embed_bj(self.aposta, self.mao_j, self.mao_d),
                    view=self,
                )

    @discord.ui.button(label="Parar", style=discord.ButtonStyle.red, emoji="✋")
    async def stand(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_user(interaction):
            return
        if self.encerrado:
            return await interaction.response.send_message("❌ Partida já encerrada.", ephemeral=True)
        if self._proc_lock.locked():
            return await interaction.response.send_message("⏳ Aguarde...", ephemeral=True)
        async with self._proc_lock:
            await self._do_stand(interaction)

    @discord.ui.button(label="Dobrar", style=discord.ButtonStyle.blurple, emoji="✖️")
    async def double_down(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_user(interaction):
            return
        if self.encerrado:
            return await interaction.response.send_message("❌ Partida já encerrada.", ephemeral=True)
        if self._proc_lock.locked():
            return await interaction.response.send_message("⏳ Aguarde...", ephemeral=True)
        if len(self.mao_j) != 2:
            return await interaction.response.send_message(
                "❌ Dobrar só é permitido nas 2 primeiras cartas.", ephemeral=True
            )

        async with self._proc_lock:
            # dedução atômica da aposta extra
            if not await _deduzir_aposta(self.ctx.author.id, self.aposta):
                return await interaction.response.send_message(
                    "❌ Saldo insuficiente para dobrar.", ephemeral=True
                )
            self.aposta *= 2

        # uma carta obrigatória
        nova = self.deck.pop()
        self.mao_j.append(nova)
        total = _calcular_mao(self.mao_j)

        if total > 21:
            await self._resolver(interaction, "bust")
            return

        # força stand do dealer
        while _calcular_mao(self.mao_d) < 17:
            self.mao_d.append(self.deck.pop())

        total_d = _calcular_mao(self.mao_d)

        if total_d > 21 or total > total_d:
            resultado = "win"
        elif total == total_d:
            resultado = "push"
        else:
            resultado = "lose"

        await self._resolver(interaction, resultado)

    # ── timeout ───────────────────────────────────────────────────────────────

    async def on_timeout(self) -> None:
        if self.encerrado:
            return
        self.encerrado = True
        self._lock()
        # aposta já foi deduzida; registra como derrota por abandono
        await _atualizar_stats(
            self.ctx.author.id, "blackjack", False, self.aposta, -self.aposta
        )
        if self.message:
            try:
                await self.message.edit(
                    embed=_embed_bj(
                        self.aposta, self.mao_j, self.mao_d,
                        revelar=True,
                        status="⏰ **Tempo esgotado!** Aposta perdida por abandono.",
                    ),
                    view=self,
                )
            except Exception:
                pass


# ─────────────────────────────────────────────────────────────────────────────
# COINFLIP — cara ou coroa
# ─────────────────────────────────────────────────────────────────────────────

class CoinflipView(CrystalView):
    def __init__(self, ctx: commands.Context, aposta: int):
        super().__init__(timeout=60)
        self.ctx        = ctx
        self.aposta     = aposta
        self.encerrado  = False
        self._proc_lock = asyncio.Lock()
        self.message: discord.Message | None = None

    async def _jogar(self, interaction: discord.Interaction, escolha: str) -> None:
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("❌ Não é sua partida!", ephemeral=True)
        if self.encerrado:
            return await interaction.response.send_message("❌ Já encerrado.", ephemeral=True)
        if self._proc_lock.locked():
            return await interaction.response.send_message("⏳ Aguarde...", ephemeral=True)

        async with self._proc_lock:
            self.encerrado = True
            for c in self.children:
                c.disabled = True  # type: ignore[attr-defined]

            resultado = random.choice(["cara", "coroa"])
            ganhou    = (escolha == resultado)
            emoji     = "🪙" if resultado == "cara" else "🔴"

            if ganhou:
                lucro  = math.floor(self.aposta * CASA_EDGE)
                status = f"{emoji} **{resultado.upper()}!** Você acertou! **+{lucro:,} 💎**"
                delta  = lucro
                cor    = discord.Color.green()
                await _ajustar_wallet(self.ctx.author.id, self.aposta + lucro)
            else:
                status = f"{emoji} **{resultado.upper()}!** Você errou! **−{self.aposta:,} 💎**"
                delta  = -self.aposta
                cor    = discord.Color.red()

            await _atualizar_stats(self.ctx.author.id, "coinflip", ganhou, self.aposta, delta)

            embed = discord.Embed(
                title="🪙 Cara ou Coroa",
                description=status,
                color=cor,
            )
            embed.set_footer(text=f"Aposta: {self.aposta:,} 💎")
            await interaction.response.edit_message(embed=embed, view=self)
            self.stop()

    @discord.ui.button(label="Cara", style=discord.ButtonStyle.green, emoji="🪙")
    async def cara(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._jogar(interaction, "cara")

    @discord.ui.button(label="Coroa", style=discord.ButtonStyle.blurple, emoji="🔴")
    async def coroa(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._jogar(interaction, "coroa")

    async def on_timeout(self) -> None:
        for c in self.children:
            c.disabled = True  # type: ignore[attr-defined]
        # aposta já deduzida; registra como perda
        await _atualizar_stats(
            self.ctx.author.id, "coinflip", False, self.aposta, -self.aposta
        )
        if self.message:
            try:
                await self.message.edit(
                    embed=discord.Embed(
                        title="🪙 Cara ou Coroa",
                        description="⏰ Tempo esgotado. Aposta perdida.",
                        color=discord.Color.dark_gray(),
                    ),
                    view=self,
                )
            except Exception:
                pass


# ─────────────────────────────────────────────────────────────────────────────
# MINES — campo minado
# ─────────────────────────────────────────────────────────────────────────────

def _mines_increment(minas: int) -> float:
    """Incremento por tile seguro revelado."""
    return round(0.10 + (minas - 1) * 0.04, 2)


class MinesView(CrystalView):
    """
    Layout: 4 linhas × 5 colunas = 20 tiles (grade 4×5).
    Linha  4   → APENAS o botão [💰 Sacar].
    Total: 21 botões.
    """

    TOTAL_TILES = 20

    def __init__(self, ctx: commands.Context, aposta: int, minas: int):
        super().__init__(timeout=300)
        self.ctx        = ctx
        self.aposta     = aposta
        self.minas      = minas
        self.mult       = 1.0
        self.increment  = _mines_increment(minas)
        self.revelados  = 0
        self.encerrado  = False
        self._proc_lock = asyncio.Lock()   # evita double-settlement por cliques simultâneos
        self.message: discord.Message | None = None

        self.max_seguros = self.TOTAL_TILES - minas

        # Distribuição das minas
        self.tiles = ["mine"] * minas + ["safe"] * (self.TOTAL_TILES - minas)
        random.shuffle(self.tiles)

        self._build_buttons()

    def _build_buttons(self) -> None:
        # Tiles 0-19 nas linhas 0-3 (grade 4×5)
        for i in range(20):
            btn = discord.ui.Button(
                label="🔲",
                style=discord.ButtonStyle.secondary,
                custom_id=f"tile_{i}",
                row=i // 5,
            )
            btn.callback = self._make_tile_cb(i)
            self.add_item(btn)

        # Linha 4: APENAS o Cash-out (desativado até o 1º diamante)
        cash = discord.ui.Button(
            label="💰 Sacar",
            style=discord.ButtonStyle.success,
            custom_id="cashout",
            row=4,
            disabled=True,
        )
        cash.callback = self._cashout_cb
        self.add_item(cash)

    def _make_tile_cb(self, idx: int):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.ctx.author.id:
                return await interaction.response.send_message("❌ Não é sua partida!", ephemeral=True)
            if self.encerrado:
                return await interaction.response.send_message("❌ Partida já encerrada.", ephemeral=True)
            if self._proc_lock.locked():
                return await interaction.response.send_message("⏳ Aguarde...", ephemeral=True)

            async with self._proc_lock:
                tile = self.tiles[idx]

                if tile == "mine":
                    self.encerrado = True
                    # Revela a mina clicada e o restante do campo
                    for item in self.children:
                        cid = getattr(item, "custom_id", "")
                        if cid == f"tile_{idx}":
                            item.label    = "💣"          # type: ignore[attr-defined]
                            item.style    = discord.ButtonStyle.danger  # type: ignore[attr-defined]
                            item.disabled = True          # type: ignore[attr-defined]
                        elif cid.startswith("tile_"):
                            tidx = int(cid.split("_")[1])
                            if self.tiles[tidx] == "mine":
                                item.label = "💣"         # type: ignore[attr-defined]
                                item.style = discord.ButtonStyle.danger  # type: ignore[attr-defined]
                            elif item.label == "🔲":       # type: ignore[attr-defined]
                                item.label = "💎"         # type: ignore[attr-defined]
                            item.disabled = True          # type: ignore[attr-defined]
                        else:
                            item.disabled = True          # type: ignore[attr-defined]

                    # aposta já foi deduzida atomicamente no comando; apenas registra stats
                    await _atualizar_stats(
                        self.ctx.author.id, "mines", False, self.aposta, -self.aposta
                    )
                    await interaction.response.edit_message(
                        embed=self._embed(
                            f"💣 **MINA!** Você perdeu **{self.aposta:,} 💎**!",
                            cor=discord.Color.red(),
                        ),
                        view=self,
                    )
                    self.stop()

                else:
                    # Tile seguro
                    self.revelados += 1
                    self.mult = round(self.mult + self.increment, 2)

                    for item in self.children:
                        cid = getattr(item, "custom_id", "")
                        if cid == f"tile_{idx}":
                            item.label    = "💎"         # type: ignore[attr-defined]
                            item.style    = discord.ButtonStyle.success  # type: ignore[attr-defined]
                            item.disabled = True          # type: ignore[attr-defined]
                        elif cid == "cashout":
                            item.disabled = False         # type: ignore[attr-defined]
                            item.label    = f"💰 Sacar ({self.mult:.2f}x)"  # type: ignore[attr-defined]

                    if self.revelados >= self.max_seguros:
                        await self._do_cashout(interaction)
                        return

                    await interaction.response.edit_message(
                        embed=self._embed(f"💎 Diamante! Multiplicador atual: **{self.mult:.2f}x**"),
                        view=self,
                    )

        return callback

    async def _cashout_cb(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("❌ Não é sua partida!", ephemeral=True)
        if self.encerrado:
            return await interaction.response.send_message("❌ Partida já encerrada.", ephemeral=True)
        if self._proc_lock.locked():
            return await interaction.response.send_message("⏳ Aguarde...", ephemeral=True)
        async with self._proc_lock:
            await self._do_cashout(interaction)

    async def _do_cashout(self, interaction: discord.Interaction) -> None:
        self.encerrado = True
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]

        lucro = math.floor(self.aposta * (self.mult - 1.0) * CASA_EDGE)
        await _ajustar_wallet(self.ctx.author.id, self.aposta + lucro)
        await _atualizar_stats(
            self.ctx.author.id, "mines", True, self.aposta, lucro
        )

        await interaction.response.edit_message(
            embed=self._embed(
                f"💰 **Sacado em {self.mult:.2f}x!** Você ganhou **+{lucro:,} 💎**!",
                cor=discord.Color.gold(),
            ),
            view=self,
        )
        self.stop()

    def _embed(self, status: str = "", cor: discord.Color | None = None) -> discord.Embed:
        lucro_pot = math.floor(self.aposta * (self.mult - 1.0) * CASA_EDGE)
        embed = discord.Embed(
            title="💣 Campo Minado",
            description=status or "Clique nos blocos para revelar. Evite as minas!",
            color=cor or COR_PRINCIPAL,
        )
        embed.add_field(name="💰 Aposta",          value=f"{self.aposta:,} 💎",         inline=True)
        embed.add_field(name="🔢 Minas",           value=str(self.minas),               inline=True)
        embed.add_field(name="📈 Multiplicador",   value=f"**{self.mult:.2f}x**",       inline=True)
        embed.add_field(name="💎 Diamantes",       value=f"{self.revelados}/{self.max_seguros}", inline=True)
        embed.add_field(name="💵 Lucro potencial", value=f"+{lucro_pot:,} 💎",          inline=True)
        embed.set_footer(
            text=(
                f"Incremento por diamante: +{self.increment:.2f}x  •  "
                f"Aposta mín {BET_MIN:,}  •  A casa retém 10% do lucro"
            )
        )
        return embed

    async def on_timeout(self) -> None:
        if self.encerrado:
            return
        self.encerrado = True
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]

        if self.revelados > 0:
            # Auto-saque ao expirar se já revelou algum tile
            lucro = math.floor(self.aposta * (self.mult - 1.0) * CASA_EDGE)
            await _ajustar_wallet(self.ctx.author.id, self.aposta + lucro)
            await _atualizar_stats(
                self.ctx.author.id, "mines", True, self.aposta, lucro
            )
            status = f"⏰ Tempo esgotado! Saque automático em {self.mult:.2f}x → **+{lucro:,} 💎**."
        else:
            # Nenhum tile revelado → perde a aposta
            await _atualizar_stats(
                self.ctx.author.id, "mines", False, self.aposta, -self.aposta
            )
            status = "⏰ Tempo esgotado! Aposta perdida."

        if self.message:
            try:
                await self.message.edit(
                    embed=self._embed(status, cor=discord.Color.dark_gray()),
                    view=self,
                )
            except Exception:
                pass


# ─────────────────────────────────────────────────────────────────────────────
# SLOT — caça-níquel
# ─────────────────────────────────────────────────────────────────────────────

_SLOT_EMOJIS = ["🍒", "🍋", "🍊", "🍇", "⭐", "💎", "🔔", "🍀", "🌸", "👑"]


def _girar() -> list[str]:
    return [random.choice(_SLOT_EMOJIS) for _ in range(3)]


def _verificar_slot(slots: list[str]) -> str:
    if slots[0] == slots[1] == slots[2]:
        return "triple"
    if slots[0] == slots[1] or slots[1] == slots[2] or slots[0] == slots[2]:
        return "double"
    return "miss"


# ─────────────────────────────────────────────────────────────────────────────
# COG
# ─────────────────────────────────────────────────────────────────────────────

class Cassino(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── grupo raiz ────────────────────────────────────────────────────────────

    @commands.hybrid_group(
        name="cassino",
        description="「 Cassino 」Jogos do Cassino Crystal 🎰",
        aliases=["casino"],
        invoke_without_command=True,
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    async def cassino(self, ctx: commands.Context):
        embed = discord.Embed(
            title="🎰 Cassino Crystal",
            description=(
                "**Jogos disponíveis:**\n"
                "`/cassino blackjack <aposta>` — Blackjack 🃏\n"
                "`/cassino blackjackstats` — Seus stats no Blackjack\n"
                "`/cassino coinflipbet <aposta>` — Cara ou Coroa 🪙\n"
                "`/cassino coinflipbetstats` — Seus stats no CoinFlip\n"
                "`/cassino mines <aposta> [minas]` — Campo Minado 💣\n"
                "`/cassino minesstats` — Seus stats no Mines\n"
                "`/cassino slot <aposta>` — Caça-Níquel 🎰\n"
                "`/cassino slotstats` — Seus stats no Slot\n\n"
                f"*Aposta mínima: **{BET_MIN:,} 💎** | Máxima: **{BET_MAX:,} 💎** (**{BET_MAX_PREMIUM:,} 💎** com Premium)*\n"
                f"*A casa retém **10%** do lucro de cada vitória.*\n"
                f"*Cooldown de **{CASSINO_COOLDOWN_SEGUNDOS}s** entre jogadas.*"
            ),
            color=COR_PRINCIPAL,
        )
        await ctx.reply(embed=embed, mention_author=False)

    # ── BLACKJACK ─────────────────────────────────────────────────────────────

    @cassino.command(
        name="blackjack",
        description="「 Cassino 」Jogue uma partida real de Blackjack 🃏",
        aliases=["bj"],
    )
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @not_banned()
    @commands.cooldown(1, CASSINO_COOLDOWN_SEGUNDOS, commands.BucketType.user)
    @app_commands.describe(aposta="Quantidade de Rubis para apostar")
    async def cassino_blackjack(self, ctx: commands.Context, aposta: Valor):
        if not await _validar_aposta(ctx, aposta):
            return
        if not await _deduzir_aposta(ctx.author.id, aposta):
            return await ctx.reply("❌ Saldo insuficiente. Tente novamente.", ephemeral=True, mention_author=False)

        deck  = _novo_baralho()
        mao_j = [deck.pop(), deck.pop()]
        mao_d = [deck.pop(), deck.pop()]

        # Blackjack natural do jogador
        if _calcular_mao(mao_j) == 21:
            while _calcular_mao(mao_d) < 17:
                mao_d.append(deck.pop())

            if _calcular_mao(mao_d) == 21:
                resultado, lucro = "push", 0
                await _ajustar_wallet(ctx.author.id, aposta)
                status = "🤝 **Empate de Blackjack!** Aposta devolvida."
            else:
                lucro = math.floor(aposta * 1.5 * CASA_EDGE)
                resultado = "blackjack"
                await _ajustar_wallet(ctx.author.id, aposta + lucro)
                status = f"🃏 **BLACKJACK!** Você ganhou **+{lucro:,} 💎**!"

            await _atualizar_stats(
                ctx.author.id, "blackjack",
                resultado == "blackjack",
                aposta,
                lucro if resultado == "blackjack" else 0,
            )
            return await ctx.reply(
                embed=_embed_bj(aposta, mao_j, mao_d, revelar=True, status=status),
                mention_author=False,
            )

        view = BlackjackView(ctx, aposta, deck, mao_j, mao_d)
        msg  = await ctx.reply(
            embed=_embed_bj(aposta, mao_j, mao_d),
            view=view,
            mention_author=False,
        )
        view.message = msg

    @cassino.command(
        name="blackjackstats",
        description="「 Cassino 」Veja suas estatísticas no Blackjack",
        aliases=["bjstats"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def cassino_bj_stats(self, ctx: commands.Context):
        embed = await _embed_stats(ctx.author, "blackjack", "🃏 Blackjack")
        await ctx.reply(embed=embed, mention_author=False)

    # ── COINFLIP ──────────────────────────────────────────────────────────────

    @cassino.command(
        name="coinflipbet",
        description="「 Cassino 」Cara ou Coroa apostando Rubis 🪙",
        aliases=["cf", "coinflip"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @commands.cooldown(1, CASSINO_COOLDOWN_SEGUNDOS, commands.BucketType.user)
    @app_commands.describe(aposta="Quantidade de Rubis para apostar")
    async def cassino_coinflip(self, ctx: commands.Context, aposta: Valor):
        if not await _validar_aposta(ctx, aposta):
            return
        if not await _deduzir_aposta(ctx.author.id, aposta):
            return await ctx.reply("❌ Saldo insuficiente. Tente novamente.", ephemeral=True, mention_author=False)

        embed = discord.Embed(
            title="🪙 Cara ou Coroa",
            description="Escolha seu lado antes que a moeda caia!",
            color=COR_PRINCIPAL,
        )
        embed.set_footer(text=f"Aposta: {aposta:,} 💎  •  Ganho em caso de acerto: {math.floor(aposta * CASA_EDGE):,} 💎")

        view = CoinflipView(ctx, aposta)
        msg  = await ctx.reply(embed=embed, view=view, mention_author=False)
        view.message = msg

    @cassino.command(
        name="coinflipbetstats",
        description="「 Cassino 」Veja suas estatísticas no Cara ou Coroa",
        aliases=["cfstats"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def cassino_cf_stats(self, ctx: commands.Context):
        embed = await _embed_stats(ctx.author, "coinflip", "🪙 Cara ou Coroa")
        await ctx.reply(embed=embed, mention_author=False)

    # ── MINES ─────────────────────────────────────────────────────────────────

    @cassino.command(
        name="mines",
        description="「 Cassino 」Campo Minado — Revele diamantes, evite as minas! 💣",
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @commands.cooldown(1, CASSINO_COOLDOWN_SEGUNDOS, commands.BucketType.user)
    @app_commands.describe(
        aposta="Quantidade de Rubis para apostar",
        minas="Número de minas no campo (1 a 16, padrão: 3)",
    )
    async def cassino_mines(
        self,
        ctx: commands.Context,
        aposta: Valor,
        minas: int = 3,
    ):
        if not 1 <= minas <= 16:
            return await ctx.reply(
                "❌ O número de minas deve ser entre **1** e **16**.",
                ephemeral=True, mention_author=False,
            )
        if not await _validar_aposta(ctx, aposta):
            return
        if not await _deduzir_aposta(ctx.author.id, aposta):
            return await ctx.reply("❌ Saldo insuficiente. Tente novamente.", ephemeral=True, mention_author=False)

        view = MinesView(ctx, aposta, minas)
        msg  = await ctx.reply(embed=view._embed(), view=view, mention_author=False)
        view.message = msg

    @cassino.command(
        name="minesstats",
        description="「 Cassino 」Veja suas estatísticas no Campo Minado",
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def cassino_mines_stats(self, ctx: commands.Context):
        embed = await _embed_stats(ctx.author, "mines", "💣 Campo Minado")
        await ctx.reply(embed=embed, mention_author=False)

    # ── SLOT ──────────────────────────────────────────────────────────────────

    @cassino.command(
        name="slot",
        description="「 Cassino 」Caça-Níquel Crystal 🎰",
        aliases=["slots"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @commands.cooldown(1, CASSINO_COOLDOWN_SEGUNDOS, commands.BucketType.user)
    @app_commands.describe(aposta="Quantidade de Rubis para apostar")
    async def cassino_slot(self, ctx: commands.Context, aposta: Valor):
        if not await _validar_aposta(ctx, aposta):
            return
        if not await _deduzir_aposta(ctx.author.id, aposta):
            return await ctx.reply("❌ Saldo insuficiente. Tente novamente.", ephemeral=True, mention_author=False)

        slots     = _girar()
        resultado = _verificar_slot(slots)
        display   = "  |  ".join(slots)

        if resultado == "triple":
            lucro  = math.floor(aposta * 4 * CASA_EDGE)   # 5× payout → 4× lucro bruto
            delta  = lucro
            ganhou = True
            status = f"🎉 **JACKPOT! 3 iguais!** **+{lucro:,} 💎**"
            cor    = discord.Color.gold()
            await _ajustar_wallet(ctx.author.id, aposta + lucro)

        elif resultado == "double":
            lucro  = math.floor(aposta * 1 * CASA_EDGE)   # 2× payout → 1× lucro bruto
            delta  = lucro
            ganhou = True
            status = f"✅ **2 iguais!** **+{lucro:,} 💎**"
            cor    = discord.Color.green()
            await _ajustar_wallet(ctx.author.id, aposta + lucro)

        else:
            delta  = -aposta
            ganhou = False
            status = f"❌ Sem sorte desta vez... **−{aposta:,} 💎**"
            cor    = discord.Color.red()

        await _atualizar_stats(ctx.author.id, "slots", ganhou, aposta, delta)

        borda  = "═" * 14
        embed  = discord.Embed(title="🎰 Caça-Níquel Crystal", color=cor)
        embed.description = (
            f"```\n╔{borda}╗\n"
            f"║  {display}  ║\n"
            f"╚{borda}╝```\n"
            f"{status}"
        )
        embed.set_footer(
            text=(
                f"2 iguais = +{math.floor(aposta * CASA_EDGE):,} 💎  "
                f"│  3 iguais = +{math.floor(aposta * 4 * CASA_EDGE):,} 💎  "
                f"│  A casa retém 10%"
            )
        )
        await ctx.reply(embed=embed, mention_author=False)

    @cassino.command(
        name="slotstats",
        description="「 Cassino 」Veja suas estatísticas no Caça-Níquel",
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def cassino_slot_stats(self, ctx: commands.Context):
        embed = await _embed_stats(ctx.author, "slots", "🎰 Caça-Níquel")
        await ctx.reply(embed=embed, mention_author=False)


# ─────────────────────────────────────────────────────────────────────────────

async def setup(bot: commands.Bot):
    await bot.add_cog(Cassino(bot))

