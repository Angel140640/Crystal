"""
diversao.py — Cog de minijogos para o bot 🎮

Como usar:
    # No arquivo principal do bot:
    await bot.load_extension("diversao")

Requer: discord.py 2.x (pip install -U discord.py)

Comandos disponíveis (todos dentro do grupo /jogar):
    /jogar jogo-da-velha  → Jogo da velha (Xs e Os) contra outro membro
    /jogar stop           → Stop/Adedonha contra o tempo
    /jogar forca          → Forca contra o bot
    /jogar adivinhacao    → Adivinhe o número secreto
    /jogar dado           → Rolagem de dados estilo RPG
    /jogar truco paulista|mineiro → Truco contra a Crystal ou outra pessoa
"""

import asyncio
import random

import discord
from discord import app_commands
from discord.ext import commands
from utils.ban_decorator import not_banned


# ============================================================
# JOGO DA VELHA
# ============================================================

class TicTacToeButton(discord.ui.Button):
    def __init__(self, x: int, y: int):
        super().__init__(style=discord.ButtonStyle.secondary, label="\u200b", row=y)
        self.x = x
        self.y = y

    async def callback(self, interaction: discord.Interaction):
        view: "TicTacToeView" = self.view

        if interaction.user != view.current_player:
            await interaction.response.send_message("Calma, não é sua vez ainda! ⏳", ephemeral=True)
            return

        if view.board[self.y][self.x] != 0:
            await interaction.response.send_message("Essa casa já foi usada!", ephemeral=True)
            return

        marca = 1 if view.current_player == view.player1 else 2
        view.board[self.y][self.x] = marca
        self.label = "❌" if marca == 1 else "⭕"
        self.style = discord.ButtonStyle.danger if marca == 1 else discord.ButtonStyle.success
        self.disabled = True

        resultado = view.checar_vencedor()
        if resultado is not None:
            for filho in view.children:
                filho.disabled = True
            if resultado == "empate":
                embed = discord.Embed(
                    title="🎮 Jogo da Velha",
                    description="Deu velha! Empate! 🤝",
                    color=discord.Color.gold(),
                )
            else:
                vencedor = view.player1 if resultado == 1 else view.player2
                embed = discord.Embed(
                    title="🎮 Jogo da Velha",
                    description=f"🎉 {vencedor.mention} venceu a partida!",
                    color=discord.Color.green(),
                )
            view.stop()
            await interaction.response.edit_message(embed=embed, view=view)
            return

        view.current_player = view.player2 if view.current_player == view.player1 else view.player1
        embed = discord.Embed(
            title="🎮 Jogo da Velha",
            description=(
                f"{view.player1.mention} (❌) vs {view.player2.mention} (⭕)\n\n"
                f"Vez de: {view.current_player.mention}"
            ),
            color=discord.Color.blurple(),
        )
        await interaction.response.edit_message(embed=embed, view=view)


class TicTacToeView(discord.ui.View):
    def __init__(self, player1: discord.Member, player2: discord.Member):
        super().__init__(timeout=180)
        self.player1 = player1
        self.player2 = player2
        self.current_player = player1
        self.board = [[0, 0, 0] for _ in range(3)]
        self.message: discord.Message | None = None

        for y in range(3):
            for x in range(3):
                self.add_item(TicTacToeButton(x, y))

    def checar_vencedor(self):
        b = self.board
        linhas = list(b)
        linhas += [[b[r][c] for r in range(3)] for c in range(3)]
        linhas.append([b[i][i] for i in range(3)])
        linhas.append([b[i][2 - i] for i in range(3)])

        for linha in linhas:
            if linha[0] != 0 and linha[0] == linha[1] == linha[2]:
                return linha[0]

        if all(b[r][c] != 0 for r in range(3) for c in range(3)):
            return "empate"
        return None

    async def on_timeout(self):
        for filho in self.children:
            filho.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


# ============================================================
# STOP / ADEDONHA
# ============================================================

CATEGORIAS_STOP = ["Nome", "Animal", "Cor", "Fruta", "País", "Objeto"]


class StopModal(discord.ui.Modal):
    def __init__(self, letra: str, categorias: list[str]):
        super().__init__(title=f"STOP! Letra: {letra}")
        self.letra = letra
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for categoria in categorias:
            campo = discord.ui.TextInput(
                label=categoria,
                placeholder=f"{categoria} com a letra {letra}...",
                required=False,
                max_length=40,
            )
            self.inputs[categoria] = campo
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction):
        pontos = 0
        linhas = []
        for categoria, campo in self.inputs.items():
            valor = campo.value.strip()
            if valor and valor[0].upper() == self.letra:
                pontos += 10
                linhas.append(f"✅ **{categoria}:** {valor}")
            elif valor:
                linhas.append(f"❌ **{categoria}:** {valor} (não começa com {self.letra})")
            else:
                linhas.append(f"⬜ **{categoria}:** _(vazio)_")

        embed = discord.Embed(
            title=f"🛑 STOP! Resultado — Letra {self.letra}",
            description="\n".join(linhas) + f"\n\n**Pontuação total: {pontos} pontos**",
            color=discord.Color.orange(),
        )
        await interaction.response.send_message(embed=embed)


class StopButtonView(discord.ui.View):
    def __init__(self, letra: str, categorias: list[str], autor: discord.User):
        super().__init__(timeout=45)
        self.letra = letra
        self.categorias = categorias
        self.autor = autor

    @discord.ui.button(label="✍️ Responder", style=discord.ButtonStyle.primary)
    async def responder(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.autor:
            await interaction.response.send_message(
                "Esse round não é seu! Use `/jogar stop` para começar o seu. 😉", ephemeral=True
            )
            return
        await interaction.response.send_modal(StopModal(self.letra, self.categorias))

    async def on_timeout(self):
        for filho in self.children:
            filho.disabled = True


# ============================================================
# FORCA
# ============================================================

PALAVRAS_FORCA = [
    "python", "discord", "abacaxi", "computador", "javascript",
    "bicicleta", "elefante", "programacao", "servidor", "teclado",
]

FORCA_ETAPAS = [
    "```\n +---+\n     |\n     |\n     |\n    ===\n```",
    "```\n +---+\n O   |\n     |\n     |\n    ===\n```",
    "```\n +---+\n O   |\n |   |\n     |\n    ===\n```",
    "```\n +---+\n O   |\n/|   |\n     |\n    ===\n```",
    "```\n +---+\n O   |\n/|\\  |\n     |\n    ===\n```",
    "```\n +---+\n O   |\n/|\\  |\n/    |\n    ===\n```",
    "```\n +---+\n O   |\n/|\\  |\n/ \\  |\n    ===\n```",
]


# ============================================================
# COG PRINCIPAL
# ============================================================

class Diversao(commands.Cog):
    """Cog cheia de minijogos para animar o servidor 🎮"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    jogar = app_commands.Group(name="jogar", description="Jogue minijogos divertidos!")

    # ---------------- XADREZ ----------------
    @jogar.command(name="xadrez", description="Jogue xadrez contra a Crystal ou contra outra pessoa! ♟️")
    @app_commands.describe(
        oponente="Quem vai jogar contra você (deixe vazio para jogar contra a Crystal)",
        dificuldade="Nível da Crystal (só vale contra o bot)",
        cor="Sua cor: brancas, pretas ou aleatório",
    )
    @app_commands.choices(
        dificuldade=[app_commands.Choice(name="Fácil", value="facil"),
                     app_commands.Choice(name="Médio", value="medio"),
                     app_commands.Choice(name="Difícil", value="dificil")],
        cor=[app_commands.Choice(name="⬜ Brancas", value="brancas"),
             app_commands.Choice(name="⬛ Pretas", value="pretas"),
             app_commands.Choice(name="🎲 Aleatório", value="aleatorio")],
    )
    @not_banned()
    async def xadrez(self, interaction: discord.Interaction, oponente: discord.Member | None = None,
                     dificuldade: str = "medio", cor: str = "brancas"):
        cog = self.bot.get_cog("Xadrez")
        if cog is None:
            return await interaction.response.send_message("♟️ O xadrez está indisponível no momento.", ephemeral=True)
        await cog.iniciar(interaction, oponente, dificuldade, cor)

    # ---------------- TRUCO ----------------
    truco = app_commands.Group(name="truco", description="Jogue truco contra a Crystal ou contra outra pessoa! 🃏", parent=jogar)

    _OPT_DIF = [app_commands.Choice(name="Fácil", value="facil"),
                app_commands.Choice(name="Médio", value="medio"),
                app_commands.Choice(name="Difícil", value="dificil")]

    async def _truco(self, interaction: discord.Interaction, modalidade: str, oponente, dificuldade: str):
        cog = self.bot.get_cog("TrucoJogo")
        if cog is None:
            return await interaction.response.send_message("🃏 O truco está indisponível no momento.", ephemeral=True)
        await cog.iniciar(interaction, modalidade, oponente, dificuldade)

    @truco.command(name="paulista", description="Truco Paulista (a vira define a manilha) 🃏")
    @app_commands.describe(oponente="Quem vai jogar contra você (vazio = contra a Crystal)",
                           dificuldade="Nível da Crystal (só vale contra o bot)")
    @app_commands.choices(dificuldade=_OPT_DIF)
    @not_banned()
    async def truco_paulista(self, interaction: discord.Interaction, oponente: discord.Member | None = None,
                             dificuldade: str = "medio"):
        await self._truco(interaction, "paulista", oponente, dificuldade)

    @truco.command(name="mineiro", description="Truco Mineiro (manilhas fixas: zap, copeta, espadilha e pica-fumo) 🃏")
    @app_commands.describe(oponente="Quem vai jogar contra você (vazio = contra a Crystal)",
                           dificuldade="Nível da Crystal (só vale contra o bot)")
    @app_commands.choices(dificuldade=_OPT_DIF)
    @not_banned()
    async def truco_mineiro(self, interaction: discord.Interaction, oponente: discord.Member | None = None,
                            dificuldade: str = "medio"):
        await self._truco(interaction, "mineiro", oponente, dificuldade)

    # ---------------- JOGO DA VELHA ----------------
    @jogar.command(name="jogo-da-velha", description="Desafie alguém para o jogo da velha!")
    @app_commands.describe(oponente="Quem vai jogar contra você")
    @not_banned()
    async def jogo_da_velha(self, interaction: discord.Interaction, oponente: discord.Member):
        if oponente.bot:
            await interaction.response.send_message("Não dá pra jogar contra um bot ainda 🤖", ephemeral=True)
            return
        if oponente == interaction.user:
            await interaction.response.send_message("Você precisa de um adversário de verdade! 😄", ephemeral=True)
            return

        view = TicTacToeView(interaction.user, oponente)
        embed = discord.Embed(
            title="🎮 Jogo da Velha",
            description=(
                f"{interaction.user.mention} (❌) vs {oponente.mention} (⭕)\n\n"
                f"Vez de: {interaction.user.mention}"
            ),
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(embed=embed, view=view)
        view.message = await interaction.original_response()

    # ---------------- STOP ----------------
    @jogar.command(name="stop", description="Jogue Stop/Adedonha sozinho contra o tempo!")
    @not_banned()
    async def stop(self, interaction: discord.Interaction):
        letra = random.choice("ABCDEFGHIJLMNOPQRST")
        view = StopButtonView(letra, CATEGORIAS_STOP, interaction.user)
        embed = discord.Embed(
            title="🛑 STOP / Adedonha",
            description=(
                f"Letra sorteada: **{letra}**\n\n"
                f"Categorias: {', '.join(CATEGORIAS_STOP)}\n\n"
                "Clique no botão abaixo e preencha rápido! Você tem 45 segundos."
            ),
            color=discord.Color.orange(),
        )
        await interaction.response.send_message(embed=embed, view=view)

    # ---------------- FORCA ----------------
    @jogar.command(name="forca", description="Jogue forca contra o bot!")
    @not_banned()
    async def forca(self, interaction: discord.Interaction):
        palavra = random.choice(PALAVRAS_FORCA)
        letras_certas: set[str] = set()
        letras_erradas: set[str] = set()
        erros = 0
        max_erros = 6

        def render() -> str:
            exibicao = " ".join(l if l in letras_certas else "\\_" for l in palavra)
            return (
                f"{FORCA_ETAPAS[erros]}\n"
                f"Palavra: `{exibicao}`\n"
                f"Letras erradas: {', '.join(sorted(letras_erradas)) or '—'}"
            )

        await interaction.response.send_message(f"🪢 **Forca!**\n{render()}\n\nDigite uma letra por vez no chat!")

        def check(m: discord.Message) -> bool:
            return (
                m.author == interaction.user
                and m.channel == interaction.channel
                and len(m.content.strip()) == 1
                and m.content.strip().isalpha()
            )

        while erros < max_erros and (set(palavra) - letras_certas):
            try:
                msg = await self.bot.wait_for("message", check=check, timeout=45)
            except asyncio.TimeoutError:
                await interaction.followup.send(f"⌛ Tempo esgotado! A palavra era **{palavra}**.")
                return

            letra = msg.content.strip().lower()
            if letra in letras_certas or letra in letras_erradas:
                await interaction.followup.send("Você já tentou essa letra! Tente outra.")
                continue

            if letra in palavra:
                letras_certas.add(letra)
            else:
                letras_erradas.add(letra)
                erros += 1

            await interaction.followup.send(render())

        if erros >= max_erros:
            await interaction.followup.send(f"💀 Você foi enforcado! A palavra era **{palavra}**.")
        else:
            await interaction.followup.send(f"🎉 Parabéns! Você descobriu a palavra **{palavra}**!")

    # ---------------- ADIVINHAÇÃO ----------------
    @jogar.command(name="adivinhacao", description="Tente adivinhar o número secreto!")
    @app_commands.describe(maximo="Número máximo do intervalo (padrão 100)")
    @not_banned()
    async def adivinhacao(self, interaction: discord.Interaction, maximo: app_commands.Range[int, 5, 1000] = 100):
        numero = random.randint(1, maximo)
        tentativas = 0
        max_tentativas = 7

        await interaction.response.send_message(
            f"🔢 Pensei em um número entre **1** e **{maximo}**! "
            f"Você tem {max_tentativas} tentativas. Digite no chat!"
        )

        def check(m: discord.Message) -> bool:
            return (
                m.author == interaction.user
                and m.channel == interaction.channel
                and m.content.strip().lstrip("-").isdigit()
            )

        while tentativas < max_tentativas:
            try:
                msg = await self.bot.wait_for("message", check=check, timeout=30)
            except asyncio.TimeoutError:
                await interaction.followup.send(f"⌛ Tempo esgotado! O número era **{numero}**.")
                return

            tentativas += 1
            chute = int(msg.content.strip())

            if chute == numero:
                await interaction.followup.send(
                    f"🎉 Isso! **{numero}** era o número! Você acertou em {tentativas} tentativa(s)!"
                )
                return
            elif chute < numero:
                restantes = max_tentativas - tentativas
                await interaction.followup.send(f"⬆️ Maior que isso! ({restantes} tentativa(s) restante(s))")
            else:
                restantes = max_tentativas - tentativas
                await interaction.followup.send(f"⬇️ Menor que isso! ({restantes} tentativa(s) restante(s))")

        await interaction.followup.send(f"😅 Suas tentativas acabaram! O número era **{numero}**.")

    # ---------------- DADO ----------------
    @jogar.command(name="dado", description="Role dados no estilo RPG (ex: 2d6)")
    @app_commands.describe(quantidade="Quantos dados rolar", lados="Quantos lados cada dado tem")
    @not_banned()
    async def dado(
        self,
        interaction: discord.Interaction,
        quantidade: app_commands.Range[int, 1, 20] = 1,
        lados: app_commands.Range[int, 2, 100] = 6,
    ):
        resultados = [random.randint(1, lados) for _ in range(quantidade)]
        total = sum(resultados)
        embed = discord.Embed(
            title="🎲 Rolagem de dados",
            description=f"**{quantidade}d{lados}** → {' + '.join(map(str, resultados))} = **{total}**",
            color=discord.Color.purple(),
        )
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Diversao(bot))
