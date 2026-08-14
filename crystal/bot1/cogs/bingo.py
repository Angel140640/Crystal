import discord
from discord import app_commands
from discord.ext import commands
import random
import asyncio
from typing import Optional

from utils.db import games_col, cards_col
from utils.ban_decorator import not_banned
from utils.base_view import CrystalView

BINGO_COLUMNS = {
    "B": list(range(1, 16)),
    "I": list(range(16, 31)),
    "N": list(range(31, 46)),
    "G": list(range(46, 61)),
    "O": list(range(61, 76)),
}

LETTER_EMOJI = {"B": "🟦", "I": "🟩", "N": "🟨", "G": "🟧", "O": "🟥"}


def num_to_letter(num: int) -> str:
    for letter, rng in BINGO_COLUMNS.items():
        if num in rng:
            return letter
    return "?"


def generate_grid() -> list[list[Optional[int]]]:
    cols = [random.sample(BINGO_COLUMNS[letter], 5) for letter in "BINGO"]
    grid = [[cols[col][row] for col in range(5)] for row in range(5)]
    grid[2][2] = None  # FREE
    return grid


def make_marked(grid: list, called: list) -> list[list[bool]]:
    marked = [[False] * 5 for _ in range(5)]
    marked[2][2] = True
    for row in range(5):
        for col in range(5):
            if grid[row][col] is not None and grid[row][col] in called:
                marked[row][col] = True
    return marked


def check_full_card(marked: list[list[bool]]) -> bool:
    return all(marked[r][c] for r in range(5) for c in range(5))


def display_called(called: list[int]) -> str:
    by_col: dict[str, list] = {l: [] for l in "BINGO"}
    for num in called:
        by_col[num_to_letter(num)].append(num)
    lines = ["```"]
    for letter, nums in by_col.items():
        s = ", ".join(str(n) for n in sorted(nums)) if nums else "—"
        lines.append(f"{letter} ({BINGO_COLUMNS[letter][0]:2d}-{BINGO_COLUMNS[letter][-1]:2d}): {s}")
    lines.append(f"\n{len(called)} de 75 números sorteados")
    lines.append("```")
    return "\n".join(lines)


# ── auto-draw tasks (in-memory only, not persisted) ───────────────────────────
_auto_tasks: dict[int, asyncio.Task] = {}


# ── Card View ─────────────────────────────────────────────────────────────────

class NumberButton(discord.ui.Button):
    def __init__(self, number: Optional[int], grid_row: int, grid_col: int, marked: bool):
        self.number = number
        self.grid_row = grid_row
        self.grid_col = grid_col

        if number is None:
            super().__init__(label="★", style=discord.ButtonStyle.success, disabled=True, row=grid_row)
        elif marked:
            super().__init__(label=f"✓ {number}", style=discord.ButtonStyle.success, disabled=True, row=grid_row)
        else:
            super().__init__(label=str(number), style=discord.ButtonStyle.secondary, disabled=False, row=grid_row)

    async def callback(self, interaction: discord.Interaction):
        view: BingoCardView = self.view

        if interaction.user.id != view.player_id:
            await interaction.response.send_message("❌ Esta não é a sua cartela!", ephemeral=True)
            return

        game = await games_col.find_one({"channel_id": view.channel_id})
        if not game:
            await interaction.response.send_message("❌ A partida já foi encerrada.", ephemeral=True)
            return

        called: list[int] = game.get("called_numbers", [])

        if self.number not in called:
            letter = num_to_letter(self.number)
            await interaction.response.send_message(
                f"❌ O número **{letter}-{self.number}** ainda não foi sorteado!\n"
                "Aguarde o host sortear esse número antes de marcá-lo.",
                ephemeral=True,
            )
            return

        await cards_col.update_one(
            {"channel_id": view.channel_id, "player_id": view.player_id},
            {"$set": {f"marked.{self.grid_row}.{self.grid_col}": True}},
        )

        self.style = discord.ButtonStyle.success
        self.label = f"✓ {self.number}"
        self.disabled = True

        card_doc = await cards_col.find_one({"channel_id": view.channel_id, "player_id": view.player_id})
        marked = card_doc["marked"] if card_doc else None
        marked_count = sum(marked[r][c] for r in range(5) for c in range(5)) if marked else 0

        embed = view.build_embed(marked_count)
        await interaction.response.edit_message(embed=embed, view=view)

        if marked and check_full_card(marked):
            await interaction.followup.send(
                "🎉 Você completou a cartela inteira! Use `/bingo bingo` para reivindicar sua vitória!",
                ephemeral=True,
            )


class BingoCardView(CrystalView):
    def __init__(self, player_id: int, player_name: str, grid: list, marked: list,
                 channel_id: int):
        super().__init__(timeout=14400)
        self.player_id = player_id
        self.player_name = player_name
        self.channel_id = channel_id

        for row in range(5):
            for col in range(5):
                self.add_item(NumberButton(
                    number=grid[row][col],
                    grid_row=row,
                    grid_col=col,
                    marked=marked[row][col],
                ))

    def build_embed(self, marked_count: int = 1) -> discord.Embed:
        embed = discord.Embed(
            title=f"🃏 Cartela de {self.player_name}",
            description=(
                "🟦 **B** (1–15) · 🟩 **I** (16–30) · 🟨 **N** (31–45) · 🟧 **G** (46–60) · 🟥 **O** (61–75)\n\n"
                "Clique nos números assim que forem sorteados para marcá-los.\n"
                "✓ = marcado · ★ = FREE"
            ),
            color=discord.Color.blue(),
        )
        embed.set_footer(text=f"{marked_count} número(s) marcado(s) · Use /bingo bingo ao completar a cartela inteira!")
        return embed

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message is None:
            return
        try:
            await self.message.edit(
                content="⏰ **Essa cartela expirou!** Execute `/bingo entrar` novamente se a partida ainda estiver rolando.",
                view=self,
            )
        except discord.HTTPException:
            pass


# ── Slash command group ───────────────────────────────────────────────────────

class Bingo(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_group(name="bingo", description="Comandos do Bingo 🎱")
    async def bingo_cmd(self, ctx: commands.Context):
        if ctx.invoked_subcommand is None:
            await ctx.send("Use `/bingo entrar` para participar ou `/bingo iniciar` para começar uma partida!", ephemeral=True)

    @bingo_cmd.command(name="iniciar", description="Inicia uma nova partida de Bingo neste canal")
    @app_commands.describe(titulo="Título opcional para a partida")
    @not_banned()
    async def iniciar(self, ctx: commands.Context, titulo: str = "Bingo"):
        channel_id = ctx.channel.id
        existing = await games_col.find_one({"channel_id": channel_id})
        if existing:
            await ctx.send("❌ Já existe uma partida em andamento neste canal! Use `/bingo encerrar` para finalizá-la.", ephemeral=True)
            return

        remaining = list(range(1, 76))
        random.shuffle(remaining)

        await games_col.insert_one({
            "channel_id": channel_id,
            "host_id": ctx.author.id,
            "host_name": ctx.author.display_name,
            "titulo": titulo,
            "called_numbers": [],
            "remaining": remaining,
            "winners": [],
            "player_ids": [],
        })

        embed = discord.Embed(
            title=f"🎱 {titulo}",
            description=(
                "Uma nova partida de Bingo foi iniciada!\n\n"
                "**Como jogar:**\n"
                "• Use `/bingo entrar` para receber sua cartela interativa\n"
                "• Clique nos números da cartela quando forem sorteados para marcá-los\n"
                "• Use `/bingo bingo` ao completar a cartela inteira para vencer!\n\n"
                "⏳ Aguardando jogadores..."
            ),
            color=discord.Color.green(),
        )
        embed.set_footer(text=f"Host: {ctx.author.display_name}")
        await ctx.send(embed=embed)

    @bingo_cmd.command(name="entrar", description="Entre na partida e receba sua cartela interativa")
    @not_banned()
    async def entrar(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento. Use `/bingo iniciar` para começar.", ephemeral=True)
            return

        existing_card = await cards_col.find_one({"channel_id": channel_id, "player_id": ctx.author.id})
        if existing_card:
            marked = existing_card["marked"]
            marked_count = sum(marked[r][c] for r in range(5) for c in range(5))
            view = BingoCardView(
                player_id=ctx.author.id,
                player_name=ctx.author.display_name,
                grid=existing_card["grid"],
                marked=marked,
                channel_id=channel_id,
            )
            embed = view.build_embed(marked_count)
            await ctx.send("ℹ️ Você já tem uma cartela!", embed=embed, view=view, ephemeral=True)
            return

        grid = generate_grid()
        called: list[int] = game.get("called_numbers", [])
        marked = make_marked(grid, called)

        await cards_col.insert_one({
            "channel_id": channel_id,
            "player_id": ctx.author.id,
            "player_name": ctx.author.display_name,
            "grid": grid,
            "marked": marked,
        })

        await games_col.update_one(
            {"channel_id": channel_id},
            {"$addToSet": {"player_ids": ctx.author.id}},
        )

        player_count = len(game.get("player_ids", [])) + 1
        view = BingoCardView(
            player_id=ctx.author.id,
            player_name=ctx.author.display_name,
            grid=grid,
            marked=marked,
            channel_id=channel_id,
        )
        embed = view.build_embed()
        await ctx.send(embed=embed, view=view, ephemeral=True)
        await ctx.send(f"✅ **{ctx.author.display_name}** entrou na partida! ({player_count} jogador(es))")

    @bingo_cmd.command(name="sortear", description="Sorteia o próximo número (apenas o host)")
    @not_banned()
    async def sortear(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        is_admin = ctx.author.guild_permissions.administrator if ctx.guild else False
        if ctx.author.id != game["host_id"] and not is_admin:
            await ctx.send("❌ Apenas o host ou administradores podem sortear números.", ephemeral=True)
            return

        if not game.get("player_ids"):
            await ctx.send("❌ Nenhum jogador entrou ainda! Use `/bingo entrar` para participar.", ephemeral=True)
            return

        remaining: list[int] = game.get("remaining", [])
        if not remaining:
            await ctx.send("🏁 Todos os 75 números foram sorteados!", ephemeral=True)
            return

        number = remaining.pop()
        called: list[int] = game.get("called_numbers", []) + [number]

        await games_col.update_one(
            {"channel_id": channel_id},
            {"$push": {"called_numbers": number}, "$pop": {"remaining": 1}},
        )

        letter = num_to_letter(number)
        emoji = LETTER_EMOJI.get(letter, "🎱")

        embed = discord.Embed(
            title=f"{emoji} {letter} — **{number}**",
            description=f"Número sorteado: **{letter}-{number}**\nMarque o número na sua cartela!",
            color=discord.Color.gold(),
        )
        embed.add_field(name="📊 Sorteados", value=f"{len(called)}/75", inline=True)
        embed.add_field(name="👥 Jogadores", value=str(len(game.get("player_ids", []))), inline=True)
        embed.set_footer(text="Use /bingo bingo ao completar a cartela inteira!")
        await ctx.send(embed=embed)

    @bingo_cmd.command(name="automatico", description="Sorteio automático com intervalo (apenas o host)")
    @app_commands.describe(intervalo="Intervalo entre sorteios em segundos (mínimo 5)")
    @not_banned()
    async def automatico(self, ctx: commands.Context, intervalo: int = 10):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        is_admin = ctx.author.guild_permissions.administrator if ctx.guild else False
        if ctx.author.id != game["host_id"] and not is_admin:
            await ctx.send("❌ Apenas o host ou administradores podem ativar o sorteio automático.", ephemeral=True)
            return

        if not game.get("player_ids"):
            await ctx.send("❌ Nenhum jogador entrou ainda!", ephemeral=True)
            return

        if intervalo < 5:
            await ctx.send("❌ O intervalo mínimo é de 5 segundos.", ephemeral=True)
            return

        if channel_id in _auto_tasks and not _auto_tasks[channel_id].done():
            await ctx.send("⚠️ O sorteio automático já está ativo! Use `/bingo parar_auto` para parar.", ephemeral=True)
            return

        await ctx.send(f"🤖 Sorteio automático ativado! Um número a cada **{intervalo}s**.\nUse `/bingo parar_auto` para parar.")

        async def auto_draw():
            channel = ctx.channel
            while True:
                await asyncio.sleep(intervalo)
                g = await games_col.find_one({"channel_id": channel_id})
                if not g:
                    break
                remaining: list[int] = g.get("remaining", [])
                if not remaining:
                    await channel.send("🏁 Todos os 75 números foram sorteados! Sorteio automático encerrado.")
                    break
                number = remaining[-1]
                called_count = len(g.get("called_numbers", [])) + 1
                await games_col.update_one(
                    {"channel_id": channel_id},
                    {"$push": {"called_numbers": number}, "$pop": {"remaining": 1}},
                )
                letter = num_to_letter(number)
                emoji = LETTER_EMOJI.get(letter, "🎱")
                embed = discord.Embed(
                    title=f"{emoji} {letter} — **{number}**",
                    description=f"🤖 Sorteio automático | **{letter}-{number}**\nMarque o número na sua cartela!",
                    color=discord.Color.gold(),
                )
                embed.add_field(name="📊 Sorteados", value=f"{called_count}/75", inline=True)
                embed.set_footer(text="Use /bingo bingo ao completar a cartela inteira!")
                await channel.send(embed=embed)
            _auto_tasks.pop(channel_id, None)

        task = asyncio.create_task(auto_draw())
        _auto_tasks[channel_id] = task

    @bingo_cmd.command(name="parar_auto", description="Para o sorteio automático (apenas o host)")
    @not_banned()
    async def parar_auto(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        is_admin = ctx.author.guild_permissions.administrator if ctx.guild else False
        if ctx.author.id != game["host_id"] and not is_admin:
            await ctx.send("❌ Apenas o host ou administradores podem parar o sorteio automático.", ephemeral=True)
            return

        task = _auto_tasks.get(channel_id)
        if not task or task.done():
            await ctx.send("⚠️ O sorteio automático não está ativo.", ephemeral=True)
            return

        task.cancel()
        _auto_tasks.pop(channel_id, None)
        await ctx.send("⏹️ Sorteio automático parado.")

    @bingo_cmd.command(name="cartela", description="Veja sua cartela interativa")
    @not_banned()
    async def cartela(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        card = await cards_col.find_one({"channel_id": channel_id, "player_id": ctx.author.id})
        if not card:
            await ctx.send("❌ Você não está participando! Use `/bingo entrar` primeiro.", ephemeral=True)
            return

        marked = card["marked"]
        marked_count = sum(marked[r][c] for r in range(5) for c in range(5))
        view = BingoCardView(
            player_id=ctx.author.id,
            player_name=ctx.author.display_name,
            grid=card["grid"],
            marked=marked,
            channel_id=channel_id,
        )
        embed = view.build_embed(marked_count)
        await ctx.send(embed=embed, view=view, ephemeral=True)

    @bingo_cmd.command(name="numeros", description="Veja todos os números já sorteados")
    @not_banned()
    async def numeros(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        called: list[int] = game.get("called_numbers", [])
        last = called[-1] if called else None
        last_str = f"**{num_to_letter(last)}-{last}**" if last else "Nenhum ainda"

        embed = discord.Embed(title="📋 Números Sorteados", color=discord.Color.purple())
        embed.add_field(name="Último número", value=last_str, inline=False)
        embed.description = display_called(called)
        await ctx.send(embed=embed)

    @bingo_cmd.command(name="bingo", description="Reivindique BINGO quando completar a cartela inteira!")
    @not_banned()
    async def bingo(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        card = await cards_col.find_one({"channel_id": channel_id, "player_id": ctx.author.id})
        if not card:
            await ctx.send("❌ Você não está participando desta partida.", ephemeral=True)
            return

        if not check_full_card(card["marked"]):
            embed = discord.Embed(
                title="❌ Ainda não é BINGO!",
                description="Você ainda não marcou a cartela inteira.\nContinue marcando os números sorteados e tente novamente!",
                color=discord.Color.red(),
            )
            await ctx.send(embed=embed, ephemeral=True)
            return

        winners: list[int] = game.get("winners", [])
        if ctx.author.id in winners:
            await ctx.send("✅ Você já foi registrado como vencedor desta partida!", ephemeral=True)
            return

        await games_col.update_one(
            {"channel_id": channel_id},
            {"$push": {"winners": ctx.author.id}},
        )
        winners.append(ctx.author.id)

        task = _auto_tasks.get(channel_id)
        if task and not task.done():
            task.cancel()
            _auto_tasks.pop(channel_id, None)

        is_first = len(winners) == 1
        if is_first:
            embed = discord.Embed(
                title="🏆 BINGO! Temos um vencedor!",
                description=f"🎉 **{ctx.author.mention}** venceu com **{len(game.get('called_numbers', []))} números sorteados!**",
                color=discord.Color.yellow(),
            )
        else:
            embed = discord.Embed(
                title=f"🎊 BINGO! #{len(winners)}º vencedor!",
                description=f"**{ctx.author.mention}** também completou a cartela!",
                color=discord.Color.orange(),
            )
        embed.add_field(name="📊 Números sorteados", value=str(len(game.get("called_numbers", []))), inline=True)
        await ctx.send(embed=embed)

    @bingo_cmd.command(name="status", description="Veja o status atual da partida")
    @not_banned()
    async def status(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento neste canal.", ephemeral=True)
            return

        winners_list = []
        for i, wid in enumerate(game.get("winners", []), 1):
            member = ctx.guild.get_member(wid) if ctx.guild else None
            name = member.display_name if member else f"ID {wid}"
            winners_list.append(f"{i}. {name}")

        called: list[int] = game.get("called_numbers", [])
        last = called[-1] if called else None
        task = _auto_tasks.get(channel_id)
        auto_ativo = task is not None and not task.done()

        embed = discord.Embed(title="📊 Status da Partida", color=discord.Color.blurple())
        embed.add_field(name="🎙️ Host", value=game.get("host_name", "?"), inline=True)
        embed.add_field(name="👥 Jogadores", value=str(len(game.get("player_ids", []))), inline=True)
        embed.add_field(name="🔢 Sorteados", value=f"{len(called)}/75", inline=True)
        embed.add_field(name="🔁 Sorteio Auto", value="✅ Ativo" if auto_ativo else "⏹️ Parado", inline=True)
        embed.add_field(
            name="🎱 Último Número",
            value=f"{num_to_letter(last)}-{last}" if last else "Nenhum ainda",
            inline=True,
        )
        if winners_list:
            embed.add_field(name="🏆 Vencedores", value="\n".join(winners_list), inline=False)

        await ctx.send(embed=embed)

    @bingo_cmd.command(name="encerrar", description="Encerra a partida atual (apenas o host)")
    @not_banned()
    async def encerrar(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        game = await games_col.find_one({"channel_id": channel_id})

        if not game:
            await ctx.send("❌ Não há partida em andamento.", ephemeral=True)
            return

        is_admin = ctx.author.guild_permissions.administrator if ctx.guild else False
        if ctx.author.id != game["host_id"] and not is_admin:
            await ctx.send("❌ Apenas o host ou administradores podem encerrar a partida.", ephemeral=True)
            return

        task = _auto_tasks.pop(channel_id, None)
        if task and not task.done():
            task.cancel()

        winners_list = []
        for i, wid in enumerate(game.get("winners", []), 1):
            member = ctx.guild.get_member(wid) if ctx.guild else None
            name = member.display_name if member else f"ID {wid}"
            winners_list.append(f"{i}. {name}")

        total_called = len(game.get("called_numbers", []))
        total_players = len(game.get("player_ids", []))

        await games_col.delete_one({"channel_id": channel_id})
        await cards_col.delete_many({"channel_id": channel_id})

        embed = discord.Embed(title="🏁 Partida Encerrada", color=discord.Color.red())
        embed.add_field(
            name="📊 Resumo",
            value=f"Números sorteados: {total_called}/75\nJogadores: {total_players}",
            inline=False,
        )
        embed.add_field(
            name="🏆 Vencedores",
            value="\n".join(winners_list) if winners_list else "Nenhum vencedor nesta partida.",
            inline=False,
        )
        embed.set_footer(text=f"Encerrado por {ctx.author.display_name}")
        await ctx.send(embed=embed)

async def setup(bot: commands.Bot):
    await bot.add_cog(Bingo(bot))
