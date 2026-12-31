"""
sleep-city.py — Cog de "Cidade Dorme" (Mafia) para discord.py 2.x

Coleção necessária em utils/db.py (Motor):
    cidade_dorme_config  ->  db["cidade_dorme_config"]

Documento (um por servidor):
    {
        "_id": <guild_id>,
        "enabled": bool,
        "assassinos": int,
        "detetives": int,
        "anjos": int,
        "tempo_acao": int,      # segundos (botão Agir da noite)
        "tempo_votacao": int,   # segundos que CADA pessoa tem para votar (votação do dia)
    }
"""

import asyncio
import io
import logging
import random
import time
import traceback
from collections import Counter
from typing import Dict, Optional, Set

import discord
from discord import app_commands
from discord.ext import commands

from utils.db import cidade_dorme_config, devs

log = logging.getLogger(__name__)

MIN_PLAYERS = 5
MAX_PLAYERS = 25  # limite do Select do Discord (25 opções)
LOBBY_EXPIRE = 30 * 60

DEFAULT_CFG = {
    "assassinos": 1,
    "detetives": 1,
    "anjos": 1,
    "tempo_acao": 60,
    "tempo_votacao": 60,
}

ROLE_INFO = {
    "assassino": (
        "🔪 Assassino",
        "Seu objetivo é eliminar os inocentes até sobrar só **1** além de você, sem ser descoberto.\n"
        "Toda noite, no canal do jogo, clique em **🌙 Agir** para escolher quem você quer matar (só você vê o menu).",
    ),
    "detetive": (
        "🕵️ Detetive",
        "Seu objetivo é descobrir quem é o assassino.\n"
        "Toda noite, no canal do jogo, clique em **🌙 Agir** e escolha quem investigar; eu te conto aqui na DM se a pessoa é o assassino ou não.",
    ),
    "anjo": (
        "😇 Anjo",
        "Toda noite, no canal do jogo, clique em **🌙 Agir** e escolha uma pessoa (pode ser você mesmo) para proteger do atentado.\n"
        "Se o assassino tentar matar quem você salvou, a pessoa sobrevive.",
    ),
    "vitima": (
        "🙂 Vítima",
        "Você é um morador comum. Não tem poderes, mas seu voto durante o dia pode prender o assassino.\n"
        "Converse, desconfie e vote com sabedoria!",
    ),
}

# ──────────────────────────────────────────────────────────────
#  HISTÓRIAS
#  {v} = vítima/salvo(a) | {t} = pessoa acusada na votação
# ──────────────────────────────────────────────────────────────

MORTES = [
    "🍞 {v} foi encontrado(a) caído(a) na padaria, ao lado da massa de pão que nunca cresceu.",
    "🌉 {v} não voltou da caminhada noturna. Só a lanterna foi achada, ainda acesa, perto da ponte.",
    "📚 {v} foi achado(a) na biblioteca, com um livro aberto exatamente na página do próprio fim.",
    "⛲ {v} apareceu boiando na fonte da praça. Os patos juram que não viram nada.",
    "🕰️ O relógio da torre parou às 3h07, a mesma hora em que {v} deu o último suspiro.",
    "🚪 A porta de {v} amanheceu entreaberta. Lá dentro, só silêncio e uma xícara de chá gelada.",
    "🌽 {v} foi encontrado(a) no milharal, com o espantalho olhando de um jeito suspeito.",
    "🎣 O pescador achou {v} no cais, junto com a isca… e a isca estava em melhor estado.",
    "🛒 {v} sumiu entre as prateleiras do mercado. O carrinho foi achado vazio no corredor 7.",
    "🔔 O sino da igreja tocou sozinho, e {v} já não respondia mais ao chamado.",
    "🎭 {v} foi achado(a) no teatro velho, ainda fantasiado(a). O último ato foi ao vivo.",
    "🚲 A bicicleta de {v} estava encostada na esquina. O(a) dono(a), no beco logo atrás.",
    "🍷 Brindou de manhã, jantou à noite e foi dormir sem acordar. Boa noite eterna, {v}.",
    "🌧️ A chuva lavou as pegadas, mas não escondeu {v} caído(a) na calçada da rua principal.",
    "🏚️ {v} foi achado(a) no sótão da casa abandonada. Ninguém sabe o que foi fazer lá às duas da manhã.",
    "🐈 O gato do bairro miava sem parar na porta de {v}. Era o único que sabia o que tinha acontecido.",
    "🎻 O violino de {v} tocou uma última nota até a corda arrebentar… como a vida.",
    "🧵 {v} foi achado(a) na alfaiataria, entre os manequins. Foi difícil saber quem era quem.",
    "🌙 O luar iluminou {v} na escadaria da prefeitura. Alguém ali não queria ser visto.",
    "🍂 Folhas secas cobriam o caminho de casa… e {v}, que nunca chegou nela.",
    "🚂 A estação estava vazia, exceto por {v}, sentado(a) no banco esperando um trem que não vem mais.",
    "👀 Dizem que {v} viu demais. Hoje não vê mais nada.",
    "📻 O rádio da cidade anunciou o toque de recolher. {v} não ouviu a tempo.",
    "🕯️ A vela na janela de {v} se apagou à meia-noite. De manhã, a casa estava de luto.",
    "🏹 {v} foi achado(a) no parque, perto do coreto, com um bilhete rasgado nas mãos.",
    "🍻 {v} foi o(a) último(a) a sair do bar. Também foi o(a) último(a) a ser visto(a) vivo(a).",
    "🪞 O espelho do corredor rachou na madrugada. {v} nunca mais se olhou nele.",
    "🌾 Os cães uivaram até o amanhecer, quando encontraram {v} atrás do celeiro.",
    "🎪 O circo estava na cidade, mas o grande final da noite foi de {v}, que não fez reverência.",
    "☕ O café da manhã de {v} ficou servido na mesa. Esfriou à espera de quem nunca mais voltou.",
]

SALVACOES = [
    "🪽 Uma sombra alada surgiu na janela de {v} e afugentou o assassino antes do golpe.",
    "✨ O assassino levantou a lâmina sobre {v}, mas uma luz o cegou por um instante. {v} acordou sem entender nada.",
    "🛡️ Algo invisível protegeu {v} esta noite. O assassino saiu de mãos abanando.",
    "🔔 Um sino tocou do nada e acordou {v} bem a tempo de ver o vulto fugindo.",
    "🕊️ Uma pomba branca bateu na janela de {v}, o barulho espantou o assassino e salvou uma vida.",
    "🌟 Dizem que uma estrela cadente passou pela casa de {v} naquela noite. A sorte estava do seu lado.",
    "🙏 Alguém rezou por {v} com muita fé, e o assassino deu meia-volta.",
    "🧿 O amuleto na porta de {v} brilhou e o assassino recuou assustado.",
    "🐕 O cachorro de {v} latiu na hora certa. O assassino fugiu com a calça rasgada.",
    "🔦 Uma luz misteriosa iluminou o quarto de {v} e o assassino foi embora tropeçando nos próprios pés.",
    "🌬️ Um vento forte fechou a janela na cara do assassino. {v} dormiu como um anjo.",
    "👼 {v} foi cercado(a) por uma aura dourada. O assassino não conseguiu chegar perto.",
    "🪄 Um feitiço protetor envolveu a casa de {v}. O assassino só encontrou parede.",
    "🍀 O assassino pisou num trevo de quatro folhas. {v} escapou por pura sorte… e com uma ajudinha divina.",
    "💫 Um sussurro avisou {v} para trocar de quarto naquela noite. Foi a melhor decisão da vida.",
    "🔒 Alguém trancou a porta de {v} por fora, para o bem. O assassino chegou e nada pôde fazer.",
    "🌈 Um arco-íris noturno surgiu sobre a casa de {v}. O assassino desistiu, achando que era mau agouro.",
    "🕯️ A vela de {v} se acendeu sozinha, e o assassino pensou que já estavam à sua espera.",
    "🎺 Uma corneta soou no meio da madrugada. {v} sobreviveu, e a vizinhança toda acordou irritada.",
    "🧸 O assassino tropeçou no brinquedo de uma criança na casa de {v} e saiu mancando.",
    "⚡ Um raio caiu perto do assassino, bem na hora do ataque a {v}. Ele resolveu repensar a carreira.",
    "🛏️ {v} tinha saído para ajudar um vizinho sem avisar. A cama vazia salvou sua vida.",
    "🪽 Um anjo da guarda trabalhou hora extra para proteger {v}. O assassino não passou.",
    "🌠 O assassino mirou em {v}, mas viu um desejo realizado: ele errou.",
    "🥁 Os tambores da festa na praça abafaram o plano. {v} ficou protegido(a) pela multidão.",
    "🔥 A lareira de {v} estourou numa chama súbita e o assassino correu para longe.",
    "📿 Um colar de proteção no pescoço de {v} brilhou na hora H. O assassino se afastou.",
    "🐦 Um bando de corvos invadiu a casa de {v} e expulsou o assassino a bicadas.",
    "💖 Alguém velou o sono de {v} a noite inteira. O assassino não teve coragem de entrar.",
    "🌅 O assassino demorou demais e o sol nasceu. {v} acordou vivo(a) e sem saber que foi salvo(a).",
]

CAPTURAS_FALHAS = [
    "🚔 A multidão cercou {t}, mas ele(a) apresentou um álibi impecável e foi liberado(a).",
    "👮 {t} foi levado(a) para a delegacia, mas as provas eram fracas. O assassino continua à solta!",
    "🔦 Vasculharam a casa de {t} e só acharam coleção de selos. Culpado(a) de ser esquisito(a), só isso.",
    "😤 {t} jurou inocência, chorou e jurou de novo. A cidade se sentiu mal e o(a) soltou.",
    "🧾 {t} apresentou o recibo da padaria com horário. Era inocente, e o assassino riu de longe.",
    "⛓️ Prenderam {t} por um instante, até lembrarem que ele(a) estava no hospital na hora do crime.",
    "🧤 Acharam luvas na casa de {t}, mas eram de jardinagem. Foi um mal-entendido.",
    "🤥 {t} mentiu um pouco, mas era sobre outra coisa. Mentir sobre a idade não é crime de morte.",
    "👥 Metade da cidade apontou para {t}, a outra metade pediu desculpa depois. Inocente!",
    "🕵️ O interrogatório de {t} durou três horas. No fim, só descobriram uma receita de bolo secreta.",
    "📸 Uma foto antiga provou que {t} estava longe do local do crime. Soltura imediata!",
    "🐾 As pegadas na cena do crime não eram de {t}. Eram de um cachorro grande. Ainda procuram o assassino.",
    "🚨 Sirenes tocaram, luzes piscaram, e {t} só queria saber por que a vizinhança estava gritando.",
    "🥲 {t} foi acusado(a) injustamente e pediu para a cidade pensar duas vezes na próxima.",
    "🧪 O teste de DNA deu negativo para {t}. O laboratório pediu desculpas.",
    "🎤 {t} fez um discurso tão emocionado que convenceu até o juiz de sua inocência.",
    "🙈 Acharam sangue nas roupas de {t}, mas era suco de uva. Que vexame!",
    "🪤 Armaram uma armadilha para pegar o assassino, e quem caiu foi {t}. Inocente!",
    "🛑 {t} tentou fugir quando viu a multidão, mas só porque achou que era assalto.",
    "📜 O mandado de prisão estava com o nome errado. {t} foi liberado(a) com um pedido de desculpas.",
    "🔍 Investigaram {t} de cima a baixo. O único crime encontrado foi o gosto musical.",
    "🍞 A única evidência contra {t} era uma migalha de pão. Soltura por falta de provas!",
    "🎭 {t} estava fantasiado(a) de vilão numa festa e levou o susto da vida. Era inocente.",
    "🚓 A viatura buscou {t} e voltou sem ele(a): o álibi era sólido como rocha.",
    "🧩 As peças do quebra-cabeça não fechavam contra {t}. O verdadeiro assassino segue entre nós.",
    "🏃 {t} correu da polícia por puro nervosismo. Foi pego(a), interrogado(a) e liberado(a).",
    "📞 Uma testemunha ligou na última hora confirmando o álibi de {t}. Libertem essa pessoa!",
    "🤷 A cidade errou feio: {t} era inocente. O assassino agradece o erro.",
    "🔐 Trancaram {t} na cela, mas o carcereiro lembrou que a chave dizia outra coisa. Solto(a).",
    "😮‍💨 {t} suspirou aliviado(a) quando a cidade percebeu o erro. Foi por pouco.",
]

CAPTURAS_CERTAS = [
    "🚔 A cidade cercou {t} e descobriu: era ele(a) o assassino! Algemas, camburão e fim da linha.",
    "🎯 O dedo da multidão apontou para {t} e acertou na mosca. O assassino foi pego!",
    "🔦 Achamos a faca escondida debaixo da cama de {t}. Caso encerrado.",
    "⛓️ {t} tentou fugir pelos fundos, mas a cidade estava de prontidão. Assassino capturado!",
    "🧤 As luvas manchadas na casa de {t} entregaram tudo. A noite dos crimes acabou.",
    "😱 {t} confessou na frente de todo mundo, arrependido(a) demais para mentir mais. Preso(a)!",
    "👮 A polícia chegou, e {t} só disse: 'Droga, quase consegui.'",
    "📸 A foto da câmera de segurança não deixou dúvidas: o(a) assassino(a) era {t}.",
    "🕵️ A pista final levou direto a {t}. O mistério foi resolvido!",
    "🎬 Cortina cai: {t} era o(a) assassino(a) desde o começo. A plateia aplaude de pé.",
    "🧾 O recibo da faca estava no bolso de {t}. Quem compra a arma do crime com o próprio cartão?",
    "🐕 O cão farejador latiu insistentemente para {t}. A cidade confiou no cachorro e acertou.",
    "🔔 Os sinos tocaram em comemoração: {t}, o(a) assassino(a) da cidade, finalmente foi capturado(a)!",
    "📜 O diário secreto de {t} foi achado. Cada página era uma confissão.",
    "🏆 A cidade votou certo! {t} era o(a) assassino(a) e agora dorme na cadeia.",
]

PRESOS_INOCENTES = [
    "🚔 A cidade votou e prendeu {t}... mas ele(a) NÃO era o assassino. O verdadeiro culpado segue solto!",
    "⛓️ {t} foi levado(a) para a cela por maioria de votos. Inocente. O assassino agradece o erro.",
    "👮 {t} foi preso(a) e fora da partida. Mas as provas eram fracas: o assassino ainda está entre nós.",
    "🔒 A cela se fechou atrás de {t}. Não era o assassino, e a cidade vai ter que lidar com isso.",
    "🧾 {t} apresentou álibi, mas a maioria já tinha decidido. Preso(a) injustamente; o assassino riu de longe.",
    "🚓 A viatura levou {t}. Só depois perceberam: inocente. Agora é tarde, ele(a) está fora do jogo.",
    "😔 A cidade apontou o dedo para {t} e errou. Uma pessoa inocente atrás das grades.",
    "🏛️ O veredito foi dado: {t} vai preso(a). Mas o assassino continua à solta, observando.",
]

NOITES_SILENCIOSAS = [
    "🌙 A noite passou em silêncio. O assassino hesitou e ninguém morreu desta vez.",
    "🦉 Só corujas e grilos foram ouvidos na madrugada. Todos acordaram vivos.",
    "😴 O assassino perdeu a hora e dormiu demais. A cidade amanheceu intacta.",
    "🍃 Uma noite estranhamente calma. Será que o assassino está planejando algo maior?",
    "🌫️ A neblina atrapalhou os planos do assassino. Ninguém morreu esta noite.",
    "🕯️ Nenhum grito, nenhum rastro. Foi a noite mais tranquila da cidade… e a mais suspeita.",
    "🐓 O galo cantou e todos estavam lá, vivos, tentando entender por que ninguém foi atacado.",
    "💤 O assassino ficou em dúvida e não agiu. Mas a cidade não deve baixar a guarda.",
    "🌧️ A tempestade foi tão forte que o assassino ficou em casa. Ninguém foi atacado.",
    "📖 Nenhuma morte registrada. O delegado anotou: 'noite sem ocorrências suspeitas'.",
]

EMPATES = [
    "⚖️ A votação empatou e ninguém foi preso. O assassino respira aliviado.",
    "🤷 A cidade não chegou a um consenso. Ninguém foi acusado hoje.",
    "🗳️ Empate técnico! Sem maioria, ninguém vai para a cadeia.",
    "😵 Muita confusão e pouca decisão. A votação terminou sem ninguém preso.",
    "🌀 Os votos se espalharam tanto que ninguém foi acusado. A noite vai cair outra vez.",
    "🕰️ O tempo acabou e a cidade não decidiu ninguém. Vem aí mais uma noite.",
    "📣 Gritaria geral, nenhuma decisão. Sem prisão hoje.",
    "🐑 Cada um votou numa direção. Resultado: ninguém foi preso.",
]

NOITES_INICIO = [
    "Os moradores trancam as portas e apagam as luzes…",
    "O vento sopra forte e os cães latem ao longe…",
    "A lua se esconde atrás das nuvens e a cidade adormece…",
    "Passos ecoam pelas ruas vazias…",
    "Todos fecham os olhos, menos alguém…",
]


def pick(lista, **kw):
    return random.choice(lista).format(**kw)


# ──────────────────────────────────────────────────────────────
#  ESTRUTURAS
# ──────────────────────────────────────────────────────────────

class Game:
    def __init__(self, guild: discord.Guild, channel: discord.abc.Messageable, host: discord.Member):
        self.guild = guild
        self.channel = channel
        self.host = host
        self.players: Dict[int, discord.Member] = {host.id: host}
        self.started = False
        self.roles: Dict[int, str] = {}
        self.alive: Set[int] = set()
        self.dead: Set[int] = set()
        self.round = 0
        self.cfg: dict = {}
        self.task: Optional[asyncio.Task] = None
        self.expire_task: Optional[asyncio.Task] = None
        self.presos: Set[int] = set()      # presos pela votação
        self.left: Set[int] = set()        # abandonaram no meio da partida
        self.history: list = []            # registro por rodada (usado pelo *cdadm utils)
        self.pend: Dict[int, dict] = {}    # ação noturna pendente por jogador (botão 🌙 Agir)

    def mention(self, uid: int) -> str:
        return self.players[uid].mention

    def mentions(self, ids) -> str:
        ids = list(ids)
        return ", ".join(self.mention(u) for u in ids) if ids else "—"


class TargetView(discord.ui.View):
    """Select de alvo enviado na DM."""

    def __init__(self, options: Dict[int, str], timeout: float):
        super().__init__(timeout=timeout)
        self.options = options
        self.choice: Optional[int] = None
        self.select = discord.ui.Select(
            placeholder="Escolha uma pessoa…",
            options=[
                discord.SelectOption(label=name[:100], value=str(uid))
                for uid, name in options.items()
            ],
        )
        self.select.callback = self.on_select
        self.add_item(self.select)

    async def on_select(self, interaction: discord.Interaction):
        self.choice = int(self.select.values[0])
        self.select.disabled = True
        await interaction.response.edit_message(
            content=f"✅ Escolha registrada: **{self.options[self.choice]}**. Aguarde o amanhecer…",
            view=self,
        )
        self.stop()


class NightActView(discord.ui.View):
    """Botão '🌙 Agir' no canal do jogo.

    Antes o menu da noite era enviado na DM, mas o Discord entrega cliques de componentes de
    DM SEMPRE ao shard 0. Com dois clusters (crystal = shards 0/1, arcane = shards 2/3) um jogo
    num servidor do arcane tinha a view na memória de um processo e o clique chegava ao outro
    -> "Essa interação expirou!". Pelo canal do servidor o clique volta ao shard certo.
    """

    def __init__(self, game: "Game", timeout: float):
        super().__init__(timeout=timeout)
        self.game = game
        self.btn = discord.ui.Button(label="Agir", emoji="🌙", style=discord.ButtonStyle.primary)
        self.btn.callback = self.on_click
        self.add_item(self.btn)

    async def on_click(self, interaction: discord.Interaction):
        game = self.game
        uid = interaction.user.id
        p = game.pend.get(uid)
        if p is None:
            return await interaction.response.send_message(
                "🌙 Você não tem nenhuma ação esta noite (ou o tempo já acabou).", ephemeral=True)
        if p["fut"].done():
            return await interaction.response.send_message("✅ Você já agiu esta noite.", ephemeral=True)
        restante = max(5.0, p["fim"] - asyncio.get_event_loop().time())
        tv = TargetView(p["opts"], restante)
        await interaction.response.send_message(p["text"], view=tv, ephemeral=True)

        async def _esperar():
            await tv.wait()
            if tv.choice is not None:
                if not p["fut"].done():
                    p["fut"].set_result(tv.choice)
            else:
                try:
                    tv.select.disabled = True
                    await interaction.edit_original_response(
                        content=p["text"] + "\n\n⏰ Tempo esgotado, você não agiu esta noite.", view=tv)
                except discord.HTTPException:
                    pass
        asyncio.create_task(_esperar())


class MotivoModal(discord.ui.Modal):
    """Pergunta o 'porquê' depois que a pessoa escolhe em quem votar."""

    def __init__(self, view: "VoteTurnView", alvo_nome: str, restante: float):
        super().__init__(title=f"Voto em {alvo_nome}"[:45], timeout=max(30.0, restante))
        self.vt = view
        self.motivo = discord.ui.TextInput(
            label="Por que você votou nessa pessoa?",
            style=discord.TextStyle.paragraph,
            placeholder="Ex.: ficou calado(a) demais, defendeu o suspeito…",
            min_length=2,
            max_length=300,
            required=True,
        )
        self.add_item(self.motivo)

    async def on_submit(self, interaction: discord.Interaction):
        if self.vt.encerrado:
            return await interaction.response.send_message("⏰ Seu tempo para votar acabou.", ephemeral=True)
        self.vt.motivo = self.motivo.value.strip()
        self.vt.select.disabled = True
        nome = self.vt.options[self.vt.alvo]
        await interaction.response.edit_message(
            content=f"✅ Voto registrado em **{nome}**.", view=self.vt
        )
        self.vt.stop()


class VoteTurnView(discord.ui.View):
    """Menu de voto de UMA pessoa (só ela pode usar): escolhe o alvo e depois diz o porquê."""

    def __init__(self, voter_id: int, options: Dict[int, str], timeout: float):
        super().__init__(timeout=timeout)
        self.voter_id = voter_id
        self.options = options
        self.alvo: Optional[int] = None
        self.motivo: Optional[str] = None
        self.encerrado = False
        self.fim = asyncio.get_event_loop().time() + timeout
        self.select = discord.ui.Select(
            placeholder="Escolha alguém para votar…",
            options=[discord.SelectOption(label=n[:100], value=str(u)) for u, n in options.items()],
        )
        self.select.callback = self.on_select
        self.add_item(self.select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.voter_id:
            await interaction.response.send_message("❌ Não é a sua vez de votar.", ephemeral=True)
            return False
        return True

    async def on_select(self, interaction: discord.Interaction):
        self.alvo = int(self.select.values[0])
        restante = self.fim - asyncio.get_event_loop().time()
        await interaction.response.send_modal(MotivoModal(self, self.options[self.alvo], restante))
        try:  # recarrega o menu: sem isso, se a pessoa fechar o modal, não consegue escolher a mesma opção de novo
            if interaction.message is not None and not self.is_finished():
                await interaction.message.edit(view=self)
        except discord.HTTPException:
            pass


# ──────────────────────────────────────────────────────────────
#  COG
# ──────────────────────────────────────────────────────────────

@app_commands.guild_only()
class SleepCity(commands.GroupCog, group_name="cidade-dorme", group_description="Jogo Cidade Dorme"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.games: Dict[int, Game] = {}
        self.last: Dict[int, dict] = {}   # última partida de cada servidor (pro *cdadm utils)
        super().__init__()

    async def cog_unload(self):
        for game in list(self.games.values()):
            for t in (game.task, game.expire_task):
                if t and not t.done():
                    t.cancel()
        self.games.clear()

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            msg = "❌ Você precisa da permissão **Gerenciar Servidor** para usar este comando."
        else:
            log.exception("Erro no cidade-dorme", exc_info=error)
            traceback.print_exception(type(error), error, error.__traceback__)
            orig = getattr(error, "original", error)
            msg = f"❌ Ocorreu um erro inesperado (`{type(orig).__name__}`)."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    # ── config ──────────────────────────────────────────────

    async def _get_cfg(self, guild_id: int) -> dict:
        doc = await cidade_dorme_config.find_one({"_id": guild_id}) or {}
        cfg = dict(DEFAULT_CFG)
        for k in DEFAULT_CFG:
            if k in doc:
                cfg[k] = doc[k]
        cfg["enabled"] = bool(doc.get("enabled", False))
        return cfg

    async def _guard(self, interaction: discord.Interaction) -> Optional[dict]:
        cfg = await self._get_cfg(interaction.guild.id)
        if not cfg["enabled"]:
            await interaction.response.send_message(
                "❌ O Cidade Dorme não está ativado neste servidor. "
                "Peça para um admin usar `/cidade-dorme ativar`.",
                ephemeral=True,
            )
            return None
        return cfg

    @staticmethod
    def _cfg_embed(cfg: dict, title: str = "⚙️ Configurações do Cidade Dorme") -> discord.Embed:
        e = discord.Embed(title=title, color=discord.Color.blurple())
        e.add_field(name="🔪 Assassinos", value=str(cfg["assassinos"]))
        e.add_field(name="🕵️ Detetives", value=str(cfg["detetives"]))
        e.add_field(name="😇 Anjos", value=str(cfg["anjos"]))
        e.add_field(name="🌙 Tempo da noite", value=f"{cfg['tempo_acao']}s")
        e.add_field(name="🗳️ Tempo de voto (por pessoa)", value=f"{cfg['tempo_votacao']}s")
        return e

    # ── comandos ────────────────────────────────────────────

    @app_commands.command(name="ativar", description="Ativa o Cidade Dorme neste servidor")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def ativar(self, interaction: discord.Interaction):
        await cidade_dorme_config.update_one(
            {"_id": interaction.guild.id}, {"$set": {"enabled": True}}, upsert=True
        )
        await interaction.response.send_message("✅ Cidade Dorme **ativado** neste servidor!")

    @app_commands.command(name="desativar", description="Desativa o Cidade Dorme neste servidor")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def desativar(self, interaction: discord.Interaction):
        await cidade_dorme_config.update_one(
            {"_id": interaction.guild.id}, {"$set": {"enabled": False}}, upsert=True
        )
        game = self.games.pop(interaction.guild.id, None)
        if game:
            for t in (game.task, game.expire_task):
                if t and not t.done():
                    t.cancel()
        await interaction.response.send_message(
            "🛑 Cidade Dorme **desativado**." + (" A partida em andamento foi cancelada." if game else "")
        )

    @app_commands.command(name="configurar", description="Configura o jogo (sem parâmetros mostra a config atual)")
    @app_commands.describe(
        assassinos="Quantidade de assassinos (1-3)",
        detetives="Quantidade de detetives (0-3)",
        anjos="Quantidade de anjos (0-3)",
        tempo_acao="Segundos para agir durante a noite (30-180)",
        tempo_votacao="Segundos que CADA pessoa tem para votar durante o dia (15-180)",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    async def configurar(
        self,
        interaction: discord.Interaction,
        assassinos: Optional[app_commands.Range[int, 1, 3]] = None,
        detetives: Optional[app_commands.Range[int, 0, 3]] = None,
        anjos: Optional[app_commands.Range[int, 0, 3]] = None,
        tempo_acao: Optional[app_commands.Range[int, 30, 180]] = None,
        tempo_votacao: Optional[app_commands.Range[int, 15, 180]] = None,
    ):
        updates = {
            k: v
            for k, v in {
                "assassinos": assassinos,
                "detetives": detetives,
                "anjos": anjos,
                "tempo_acao": tempo_acao,
                "tempo_votacao": tempo_votacao,
            }.items()
            if v is not None
        }
        if updates:
            await cidade_dorme_config.update_one(
                {"_id": interaction.guild.id}, {"$set": updates}, upsert=True
            )
        cfg = await self._get_cfg(interaction.guild.id)
        title = "✅ Configurações atualizadas" if updates else "⚙️ Configurações atuais"
        await interaction.response.send_message(embed=self._cfg_embed(cfg, title))

    @app_commands.command(name="criar", description="Cria uma sala de Cidade Dorme (mín. 5 participantes)")
    async def criar(self, interaction: discord.Interaction):
        cfg = await self._guard(interaction)
        if not cfg:
            return
        if interaction.guild.id in self.games:
            return await interaction.response.send_message(
                "❌ Já existe uma sala/partida neste servidor. Use `/cidade-dorme status`.",
                ephemeral=True,
            )
        game = Game(interaction.guild, interaction.channel, interaction.user)
        self.games[interaction.guild.id] = game
        game.expire_task = asyncio.create_task(self._expire_lobby(game))

        e = discord.Embed(
            title="🌃 Sala de Cidade Dorme criada!",
            description=(
                f"{interaction.user.mention} abriu uma sala.\n\n"
                "Use `/cidade-dorme entrar` para participar.\n"
                f"Mínimo de **{MIN_PLAYERS}** jogadores. Quando estiverem prontos, "
                "o criador usa `/cidade-dorme começar`.\n\n"
                "⚠️ Deixe suas **DMs abertas**: os papéis e avisos chegam por lá (as ações da noite são pelo botão **🌙 Agir** no canal)."
            ),
            color=discord.Color.dark_purple(),
        )
        e.add_field(name=f"Jogadores (1/{MAX_PLAYERS})", value=interaction.user.mention)
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="entrar", description="Entra na sala de Cidade Dorme")
    async def entrar(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        game = self.games.get(interaction.guild.id)
        if not game:
            return await interaction.response.send_message(
                "❌ Não há sala aberta. Use `/cidade-dorme criar`.", ephemeral=True
            )
        if game.started:
            return await interaction.response.send_message(
                "❌ A partida já começou. Você pode entrar na próxima!", ephemeral=True
            )
        if interaction.user.id in game.players:
            return await interaction.response.send_message("❌ Você já está na sala.", ephemeral=True)
        if len(game.players) >= MAX_PLAYERS:
            return await interaction.response.send_message(
                f"❌ A sala está cheia ({MAX_PLAYERS}/{MAX_PLAYERS}).", ephemeral=True
            )
        game.players[interaction.user.id] = interaction.user
        await interaction.response.send_message(
            f"✅ {interaction.user.mention} entrou na sala! **({len(game.players)}/{MAX_PLAYERS})**"
        )

    @app_commands.command(name="sair", description="Sai da partida (só entra de novo na próxima)")
    async def sair(self, interaction: discord.Interaction):
        game = self.games.get(interaction.guild.id)
        if not game or interaction.user.id not in game.players:
            return await interaction.response.send_message(
                "❌ Você não está em nenhuma sala/partida.", ephemeral=True
            )
        uid = interaction.user.id

        if not game.started:
            game.players.pop(uid)
            if not game.players:
                self.games.pop(interaction.guild.id, None)
                if game.expire_task and not game.expire_task.done():
                    game.expire_task.cancel()
                return await interaction.response.send_message("🚪 Você saiu e a sala foi fechada.")
            extra = ""
            if game.host.id == uid:
                game.host = next(iter(game.players.values()))
                extra = f"\n👑 Novo criador da sala: {game.host.mention}"
            return await interaction.response.send_message(
                f"🚪 {interaction.user.mention} saiu da sala. **({len(game.players)}/{MAX_PLAYERS})**{extra}"
            )

        # partida em andamento
        if uid not in game.alive:
            return await interaction.response.send_message(
                "💀 Você já foi eliminado. Aguarde a próxima partida!", ephemeral=True
            )
        game.alive.discard(uid)
        game.dead.add(uid)
        game.left.add(uid)
        await interaction.response.send_message(
            f"🏃 {interaction.user.mention} abandonou a cidade no meio da noite e saiu da partida. "
            "Só poderá voltar na próxima!"
        )

    @app_commands.command(name="começar", description="Começa a partida de Cidade Dorme")
    async def começar(self, interaction: discord.Interaction):
        cfg = await self._guard(interaction)
        if not cfg:
            return
        game = self.games.get(interaction.guild.id)
        if not game:
            return await interaction.response.send_message(
                "❌ Não há sala aberta. Use `/cidade-dorme criar`.", ephemeral=True
            )
        if game.started:
            return await interaction.response.send_message("❌ A partida já começou.", ephemeral=True)
        if interaction.user.id != game.host.id and not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message(
                f"❌ Só o criador da sala ({game.host.mention}) ou um admin pode começar.", ephemeral=True
            )
        n = len(game.players)
        if n < MIN_PLAYERS:
            return await interaction.response.send_message(
                f"❌ Faltam jogadores! São necessários no mínimo **{MIN_PLAYERS}** (atual: {n}).",
                ephemeral=True,
            )
        especiais = cfg["assassinos"] + cfg["detetives"] + cfg["anjos"]
        if especiais > n - 1 or (n - cfg["assassinos"]) < 3:
            return await interaction.response.send_message(
                "❌ Com a configuração atual, há papéis demais para essa quantidade de jogadores. "
                "Ajuste com `/cidade-dorme configurar` ou chame mais gente.",
                ephemeral=True,
            )

        await interaction.response.defer()
        if game.expire_task and not game.expire_task.done():
            game.expire_task.cancel()

        # sorteio
        ids = list(game.players)
        random.shuffle(ids)
        roles: Dict[int, str] = {}
        i = 0
        for role, qtd in (("assassino", cfg["assassinos"]), ("detetive", cfg["detetives"]), ("anjo", cfg["anjos"])):
            for _ in range(qtd):
                roles[ids[i]] = role
                i += 1
        for uid in ids[i:]:
            roles[uid] = "vitima"

        # envia os papéis na DM (se alguém não receber, cancela o começo)
        assassinos = [u for u, r in roles.items() if r == "assassino"]
        falhas = []
        for uid, role in roles.items():
            titulo, desc = ROLE_INFO[role]
            e = discord.Embed(title=f"Seu papel: {titulo}", description=desc, color=discord.Color.dark_red())
            if role == "assassino" and len(assassinos) > 1:
                parceiros = [game.players[u].display_name for u in assassinos if u != uid]
                e.add_field(name="Seus parceiros", value=", ".join(parceiros))
            e.set_footer(text=f"Servidor: {game.guild.name}")
            try:
                await game.players[uid].send(embed=e)
            except (discord.Forbidden, discord.HTTPException):
                falhas.append(uid)
        if falhas:
            nomes = ", ".join(game.players[u].mention for u in falhas)
            return await interaction.followup.send(
                f"❌ Não consegui enviar DM para: {nomes}.\n"
                "Essas pessoas precisam liberar as DMs do servidor. A sala continua aberta, tente começar de novo!\n"
                "⚠️ **Ignorem os papéis que já chegaram na DM**: o sorteio será refeito quando a partida começar."
            )

        game.started = True
        game.roles = roles
        game.round = 0
        game.dead = set()
        game.presos = set()
        game.left = set()
        game.history = []
        game.alive = set(game.players)
        game.cfg = cfg
        game.channel = interaction.channel

        e = discord.Embed(
            title="🌆 A partida de Cidade Dorme começou!",
            description=(
                f"**{n}** moradores na cidade. Todos receberam seu papel na DM.\n\n"
                f"🔪 Assassinos: **{cfg['assassinos']}** • 🕵️ Detetives: **{cfg['detetives']}** • "
                f"😇 Anjos: **{cfg['anjos']}** • 🙂 Vítimas: **{n - especiais}**\n\n"
                "A primeira noite já vai cair…"
            ),
            color=discord.Color.dark_purple(),
        )
        e.add_field(name="Moradores", value=game.mentions(game.alive), inline=False)
        await interaction.followup.send(embed=e)
        game.task = asyncio.create_task(self._run(game))

    @app_commands.command(name="status", description="Mostra o status da partida de Cidade Dorme")
    async def status(self, interaction: discord.Interaction):
        game = self.games.get(interaction.guild.id)
        if not game:
            cfg = await self._get_cfg(interaction.guild.id)
            estado = "ativado ✅" if cfg["enabled"] else "desativado ❌"
            return await interaction.response.send_message(
                f"Não há sala ou partida no momento. O Cidade Dorme está **{estado}** neste servidor.",
                ephemeral=True,
            )
        if not game.started:
            e = discord.Embed(title="🌃 Sala aberta (aguardando início)", color=discord.Color.dark_purple())
            e.add_field(name="Criador", value=game.host.mention)
            e.add_field(name="Jogadores", value=f"{len(game.players)}/{MAX_PLAYERS} (mín. {MIN_PLAYERS})")
            e.add_field(name="Na sala", value=game.mentions(game.players), inline=False)
        else:
            e = discord.Embed(title="🌙 Partida em andamento", color=discord.Color.dark_red())
            e.add_field(name="Rodada", value=str(game.round))
            e.add_field(name="Vivos", value=str(len(game.alive)))
            e.add_field(name="Mortos/eliminados", value=str(len(game.dead)))
            e.add_field(name="Vivos na cidade", value=game.mentions(game.alive), inline=False)
            if game.dead:
                e.add_field(name="💀 Eliminados", value=game.mentions(game.dead), inline=False)
            if game.presos:
                e.add_field(name="⛓️ Presos", value=game.mentions(game.presos), inline=False)
            e.set_footer(
                text=f"Assassinos: {game.cfg['assassinos']} • Detetives: {game.cfg['detetives']} • Anjos: {game.cfg['anjos']}"
            )
        await interaction.response.send_message(embed=e)

    # ── lobby expira ────────────────────────────────────────

    async def _expire_lobby(self, game: Game):
        try:
            await asyncio.sleep(LOBBY_EXPIRE)
        except asyncio.CancelledError:
            return
        if self.games.get(game.guild.id) is game and not game.started:
            self.games.pop(game.guild.id, None)
            try:
                await game.channel.send("⌛ A sala de Cidade Dorme expirou por inatividade.")
            except discord.HTTPException:
                pass

    # ── loop do jogo ────────────────────────────────────────

    @staticmethod
    def _winner(game: Game) -> Optional[str]:
        assassinos = [u for u in game.alive if game.roles[u] == "assassino"]
        inocentes = [u for u in game.alive if game.roles[u] != "assassino"]
        if not assassinos:
            return "cidade"
        if len(inocentes) <= 1:
            return "assassinos"
        return None

    async def _run(self, game: Game):
        try:
            await asyncio.sleep(3)
            while True:
                if await self._check_end(game):
                    break
                game.round += 1
                await self._night(game)
                if await self._check_end(game):
                    break
                await asyncio.sleep(4)
                await self._day(game)
                if await self._check_end(game):
                    break
                await asyncio.sleep(4)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("Erro na partida de Cidade Dorme")
            traceback.print_exc()
            try:
                await game.channel.send(f"⚠️ Ocorreu um erro inesperado (`{type(exc).__name__}`) e a partida foi encerrada.")
            except discord.HTTPException:
                pass
        finally:
            if self.games.get(game.guild.id) is game:
                await self._reset_lobby(game)

    async def _reset_lobby(self, game: Game):
        """Fim de partida: a sala NÃO é excluída — volta ao lobby para um novo /começar."""
        self.last[game.guild.id] = {
            "ts": int(time.time()), "roles": dict(game.roles), "history": list(game.history),
            "names": {u: m.display_name for u, m in game.players.items()},
            "rounds": game.round, "presos": set(game.presos), "left": set(game.left),
        }
        game.players = {u: m for u, m in game.players.items() if u not in game.left}
        if not game.players:
            self.games.pop(game.guild.id, None)
            return
        if game.host.id not in game.players:
            game.host = next(iter(game.players.values()))
        game.started = False
        game.roles, game.alive, game.dead = {}, set(), set()
        game.presos, game.left, game.history, game.round = set(), set(), [], 0
        game.task = None
        if game.expire_task and not game.expire_task.done():
            game.expire_task.cancel()
        game.expire_task = asyncio.create_task(self._expire_lobby(game))
        try:
            await game.channel.send(embed=discord.Embed(
                title="🔁 A sala continua aberta!",
                description=(
                    f"**{len(game.players)}** jogador(es) seguem na sala: {game.mentions(game.players)}\n\n"
                    f"👑 {game.host.mention} (ou um admin) pode usar `/cidade-dorme começar` para jogar de novo.\n"
                    "Quem quiser sair usa `/cidade-dorme sair` e novos jogadores entram com `/cidade-dorme entrar`."
                ),
                color=discord.Color.dark_purple(),
            ))
        except discord.HTTPException:
            pass

    async def _check_end(self, game: Game) -> bool:
        w = self._winner(game)
        if not w:
            return False
        nomes = {"assassino": "🔪 Assassino", "detetive": "🕵️ Detetive", "anjo": "😇 Anjo", "vitima": "🙂 Vítima"}
        revel = "\n".join(
            f"{nomes[game.roles[u]]} — {game.mention(u)}{' 💀' if u not in game.alive else ''}"
            for u in sorted(game.roles, key=lambda x: list(nomes).index(game.roles[x]))
        )
        if w == "cidade":
            e = discord.Embed(
                title="🏆 A cidade venceu!",
                description="Todos os assassinos foram capturados. Os moradores podem dormir em paz.",
                color=discord.Color.green(),
            )
        else:
            e = discord.Embed(
                title="🔪 Os assassinos venceram!",
                description="A cidade ficou vazia e silenciosa. Só restou o assassino e mais uma alma.",
                color=discord.Color.red(),
            )
        e.add_field(name="Quem era quem", value=revel, inline=False)
        e.set_footer(text=f"Duração: {game.round} rodada(s)")
        await game.channel.send(embed=e)
        return True

    async def _ask(self, game: Game, uid: int, text: str, options, timeout: int) -> Optional[int]:
        opts = {u: game.players[u].display_name for u in options}
        if not opts:
            return None
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        game.pend[uid] = {"text": text, "opts": opts, "fut": fut, "fim": loop.time() + timeout}
        try:
            # a DM virou só um aviso (sem componentes): o menu abre pelo botão 🌙 Agir no canal
            try:
                await game.players[uid].send(
                    f"{text}\n\n👉 Vá até {game.channel.mention} e clique em **🌙 Agir** "
                    f"(só você vê o menu). Você tem **{timeout}s**.")
            except (discord.Forbidden, discord.HTTPException):
                pass
            try:
                return await asyncio.wait_for(asyncio.shield(fut), timeout)
            except asyncio.TimeoutError:
                return None
        finally:
            game.pend.pop(uid, None)

    async def _night(self, game: Game):
        cfg = game.cfg
        alive = list(game.alive)
        e = discord.Embed(
            title=f"🌙 Noite {game.round}",
            description=f"{random.choice(NOITES_INICIO)}\n\n"
                        f"Quem tem poderes tem **{cfg['tempo_acao']}s**: clique em **🌙 Agir** abaixo "
                        f"(o menu aparece só para você).",
            color=discord.Color.dark_blue(),
        )
        night_view = NightActView(game, cfg["tempo_acao"] + 15)
        night_msg = await game.channel.send(embed=e, view=night_view)

        nao_assassinos = [u for u in alive if game.roles[u] != "assassino"]
        tag = f"**Noite {game.round}**"
        rec = {"round": game.round, "kills": [], "saves": [], "detects": [], "mortos": [],
               "salvos": [], "votes": [], "preso": None, "empate": False}
        game.history.append(rec)

        async def do_kill(uid):
            return "kill", uid, await self._ask(
                game, uid, f"🔪 {tag} — Quem você quer **matar** esta noite?", nao_assassinos, cfg["tempo_acao"]
            )

        async def do_save(uid):
            return "save", uid, await self._ask(
                game, uid, f"😇 {tag} — Quem você quer **salvar** esta noite? (pode ser você)", alive, cfg["tempo_acao"]
            )

        async def do_detect(uid):
            alvo = await self._ask(
                game, uid, f"🕵️ {tag} — Quem você quer **investigar** esta noite?",
                [u for u in alive if u != uid], cfg["tempo_acao"],
            )
            if alvo is not None:
                nome = game.players[alvo].display_name
                if game.roles[alvo] == "assassino":
                    txt = f"🚨 **{nome}** É o assassino!"
                else:
                    txt = f"✅ **{nome}** NÃO é o assassino."
                try:
                    await game.players[uid].send(txt)
                except discord.HTTPException:
                    pass
            return "detect", uid, alvo

        coros = []
        for u in alive:
            r = game.roles[u]
            if r == "assassino":
                coros.append(do_kill(u))
            elif r == "anjo":
                coros.append(do_save(u))
            elif r == "detetive":
                coros.append(do_detect(u))
        results = await asyncio.gather(*coros, return_exceptions=True)
        night_view.btn.disabled = True
        night_view.stop()
        try:
            await night_msg.edit(view=night_view)
        except discord.HTTPException:
            pass

        kills: Set[int] = set()
        saves: Set[int] = set()
        anjos_por_alvo: Dict[int, list] = {}
        for res in results:
            if isinstance(res, Exception):
                log.error("Erro em ação noturna", exc_info=res)
                continue
            kind, ator, alvo = res
            if alvo is None or ator in game.left:   # quem abandonou no meio da noite não age
                continue
            rec[{"kill": "kills", "save": "saves", "detect": "detects"}[kind]].append((ator, alvo))
            if alvo not in game.alive:
                continue
            if kind == "kill":
                kills.add(alvo)
            elif kind == "save":
                saves.add(alvo)
                anjos_por_alvo.setdefault(alvo, []).append(ator)

        linhas = []
        avisos_anjo = []
        for alvo in kills:
            if alvo in saves:
                rec["salvos"].append(alvo)
                linhas.append(pick(SALVACOES, v=f"**{game.players[alvo].mention}**"))
                avisos_anjo.append(f"😇 **O anjo salvou {game.players[alvo].mention}!** O ataque desta noite foi frustrado.")
            else:
                game.alive.discard(alvo)
                game.dead.add(alvo)
                rec["mortos"].append(alvo)
                linhas.append(pick(MORTES, v=f"**{game.players[alvo].mention}**"))
        if not kills:
            linhas.append(random.choice(NOITES_SILENCIOSAS))

        # avisa os anjos na DM se a proteção deles fez diferença (ou não)
        for alvo, anjos in anjos_por_alvo.items():
            if alvo in kills:
                txt = f"😇 Sua proteção funcionou! **{game.players[alvo].display_name}** foi atacado(a) esta noite e você salvou a vida dele(a)."
            else:
                txt = f"🛡️ Você protegeu **{game.players[alvo].display_name}**, mas ninguém tentou atacar essa pessoa esta noite."
            for anjo in anjos:
                try:
                    await game.players[anjo].send(txt)
                except discord.HTTPException:
                    pass

        e = discord.Embed(
            title=f"☀️ Amanhecer — Dia {game.round}",
            description="\n\n".join(linhas),
            color=discord.Color.orange(),
        )
        if avisos_anjo:
            e.add_field(name="😇 Intervenção do anjo", value="\n".join(avisos_anjo), inline=False)
        e.add_field(name=f"Vivos ({len(game.alive)})", value=game.mentions(game.alive), inline=False)
        await game.channel.send(embed=e)

    async def _ask_vote(self, game: Game, voter: int, pos: int, total: int):
        """Pede o voto de UMA pessoa. Retorna (alvo|None, motivo|None)."""
        tempo = game.cfg["tempo_votacao"]
        opts = {u: game.players[u].display_name for u in game.alive if u != voter}
        if not opts:
            return None, None
        view = VoteTurnView(voter, opts, tempo)
        e = discord.Embed(
            title=f"🗳️ Vez de {game.players[voter].display_name} ({pos}/{total})",
            description=(
                f"{game.players[voter].mention}, **escolha alguém para votar** no menu abaixo e depois diga **o porquê**.\n"
                f"⏱️ Você tem **{tempo}s**."
            ),
            color=discord.Color.gold(),
        )
        msg = await game.channel.send(
            content=game.players[voter].mention, embed=e, view=view,
            allowed_mentions=discord.AllowedMentions(users=[game.players[voter]]),
        )
        await view.wait()
        view.encerrado = True
        view.select.disabled = True
        if view.alvo is None or view.motivo is None:
            try:
                await msg.edit(content=f"⏰ {game.players[voter].display_name} não votou a tempo.", embed=None, view=view)
            except discord.HTTPException:
                pass
            return None, None
        try:
            await msg.edit(content=None, view=view)
        except discord.HTTPException:
            pass
        await game.channel.send(embed=discord.Embed(
            description=(f"🗳️ {game.players[voter].mention} votou em {game.players[view.alvo].mention}\n"
                         f"💬 *“{discord.utils.escape_markdown(view.motivo)}”*"),
            color=discord.Color.gold(),
        ), allowed_mentions=discord.AllowedMentions.none())
        return view.alvo, view.motivo

    async def _day(self, game: Game):
        cfg = game.cfg
        rec = game.history[-1]
        ordem = list(game.alive)
        random.shuffle(ordem)
        e = discord.Embed(
            title="🗳️ Hora da votação!",
            description=(
                "Cada pessoa vota **na sua vez**, escolhendo alguém e explicando o porquê. "
                f"Cada um tem **{cfg['tempo_votacao']}s**.\n"
                "A pessoa **mais votada vai presa** e sai da partida.\n\n"
                "**Ordem:** " + " → ".join(game.players[u].display_name for u in ordem)
            ),
            color=discord.Color.gold(),
        )
        await game.channel.send(embed=e)

        votos: Dict[int, int] = {}
        for pos, voter in enumerate(ordem, 1):
            if voter not in game.alive:      # saiu no meio da votação
                continue
            alvo, motivo = await self._ask_vote(game, voter, pos, len(ordem))
            rec["votes"].append((voter, alvo, motivo))
            if alvo is not None and alvo in game.alive:
                votos[voter] = alvo

        contagem = Counter(v for v in votos.values() if v in game.alive)
        resumo = "\n".join(
            f"{game.players[t].mention}: **{q}** voto(s)" for t, q in contagem.most_common()
        ) or "Ninguém votou."
        await game.channel.send(embed=discord.Embed(
            title="📊 Resultado da votação", description=resumo, color=discord.Color.gold()))

        if not contagem:
            rec["empate"] = True
            return await game.channel.send(pick(EMPATES))

        top = contagem.most_common()
        if len(top) > 1 and top[0][1] == top[1][1]:
            rec["empate"] = True
            return await game.channel.send(pick(EMPATES))

        acusado = top[0][0]
        mention = f"**{game.players[acusado].mention}**"
        rec["preso"] = acusado
        game.alive.discard(acusado)
        game.dead.add(acusado)
        game.presos.add(acusado)
        if game.roles[acusado] == "assassino":
            await game.channel.send(pick(CAPTURAS_CERTAS, t=mention))
        else:
            await game.channel.send(pick(PRESOS_INOCENTES, t=mention))

    # ── *cdadm utils (só devs) ──────────────────────────────

    async def _eh_dev(self, user_id: int) -> bool:
        if user_id == 1415163300546875492:
            return True
        return await devs.find_one({"user_id": user_id}) is not None

    @staticmethod
    def _relatorio(guild_name: str, roles: dict, history: list, names: dict, em_andamento: bool,
                   vivos: Set[int], presos: Set[int]) -> str:
        nome = lambda u: names.get(u, str(u))  # noqa: E731
        icones = {"assassino": "🔪 Assassino", "detetive": "🕵️ Detetive", "anjo": "😇 Anjo", "vitima": "🙂 Vítima"}
        L = [f"CIDADE DORME — {guild_name} — {'PARTIDA EM ANDAMENTO' if em_andamento else 'ÚLTIMA PARTIDA'}", ""]
        L.append("== QUEM É QUEM ==")
        for u in sorted(roles, key=lambda x: list(icones).index(roles[x])):
            estado = "vivo" if u in vivos else ("preso" if u in presos else "morto/saiu")
            L.append(f"{icones[roles[u]]:<14} {nome(u)} ({u}) — {estado}")
        for r in history:
            L.append("")
            L.append(f"== RODADA {r['round']} ==")
            L.append("Noite:")
            L += [f"  🔪 {nome(a)} tentou matar {nome(t)}" for a, t in r["kills"]] or ["  🔪 ninguém atacou"]
            L += [f"  😇 {nome(a)} protegeu {nome(t)}" for a, t in r["saves"]]
            for a, t in r["detects"]:
                L.append(f"  🕵️ {nome(a)} investigou {nome(t)} → {'ASSASSINO' if roles.get(t) == 'assassino' else 'inocente'}")
            if r["salvos"]:
                L.append("  ✨ salvos pelo anjo: " + ", ".join(nome(u) for u in r["salvos"]))
            if r["mortos"]:
                L.append("  💀 mortos: " + ", ".join(nome(u) for u in r["mortos"]))
            if r["votes"]:
                L.append("Votação:")
                for v, t, m in r["votes"]:
                    L.append(f"  🗳️ {nome(v)} → {nome(t) if t else '(não votou)'}" + (f' — "{m}"' if m else ""))
                L.append("  ⛓️ preso: " + (nome(r["preso"]) if r["preso"] else ("empate/ninguém" if r["empate"] else "—")))
        return "\n".join(L)

    @commands.group(name="cdadm", invoke_without_command=True)
    async def cdadm(self, ctx: commands.Context):
        if not await self._eh_dev(ctx.author.id):
            return
        await ctx.reply("Uso: `*cdadm utils [id_do_servidor]` — mostra papéis, ações da noite e votos (enviado na DM).",
                        mention_author=False)

    @cdadm.command(name="utils")
    async def cdadm_utils(self, ctx: commands.Context, guild_id: Optional[int] = None):
        if not await self._eh_dev(ctx.author.id):
            return
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if gid is None:
            return await ctx.reply("Informe o id do servidor: `*cdadm utils <id>`.", mention_author=False)
        game = self.games.get(gid)
        guild = self.bot.get_guild(gid)
        gname = guild.name if guild else str(gid)
        if game and game.started:
            texto = self._relatorio(gname, game.roles, game.history,
                                    {u: m.display_name for u, m in game.players.items()}, True,
                                    set(game.alive), set(game.presos))
        elif gid in self.last:
            l = self.last[gid]
            vivos = {u for u in l["roles"] if u not in l["presos"] and u not in l["left"]}
            texto = self._relatorio(gname, l["roles"], l["history"], l["names"], False, vivos, l["presos"])
        else:
            return await ctx.reply("❌ Nenhuma partida (em andamento ou recente) nesse servidor.", mention_author=False)

        arquivo = discord.File(io.BytesIO(texto.encode("utf-8")), filename="cidade-dorme-utils.txt")
        trecho = texto[:1800]
        try:
            await ctx.author.send(f"```\n{trecho}\n```" + ("\n(relatório completo no arquivo)" if len(texto) > 1800 else ""), file=arquivo)
            if ctx.guild:
                await ctx.reply("📬 Enviei o relatório na sua DM (tem os papéis, então não posto no canal).", mention_author=False)
        except discord.Forbidden:
            await ctx.reply("❌ Não consegui te enviar DM. Libere as DMs — o relatório revela os papéis, por isso não posto aqui.",
                            mention_author=False)


async def setup(bot: commands.Bot):
    await bot.add_cog(SleepCity(bot))
