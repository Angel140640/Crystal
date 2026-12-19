"""Motor de Truco (1x1) — Paulista e Mineiro. Sem dependência de Discord: só regras + IA do bot.

Baralho de 40 cartas (sem 8, 9, 10). Partida até 12 pontos. Melhor de 3 rodadas por mão.

PAULISTA: a "vira" define a manilha (a carta seguinte na ordem 4 5 6 7 Q J K A 2 3).
          Força das manilhas por naipe: paus > copas > espadas > ouros.
MINEIRO:  manilhas FIXAS — 4♣ (zap) > 7♥ (copeta) > A♠ (espadilha) > 7♦ (pica-fumo);
          depois 3 > 2 > A > K > J > Q > 7 > 6 > 5 > 4.

Apostas: 1 → 3 (truco) → 6 → 9 → 12. Quem aceitou não pode aumentar de novo logo em seguida
(só o adversário pode "voltar"). Mão de onze (paulista) / mão de dez (mineiro): quem tem
11 (ou 10) pontos vê as cartas e escolhe jogar (vale 3) ou correr (adversário ganha 1).
Os dois com 11 (ou 10): "mão de ferro" — cartas às cegas, vale 1, sem aumento.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

RANKS = ["4", "5", "6", "7", "Q", "J", "K", "A", "2", "3"]          # fraco → forte
NAIPES = ["♦", "♠", "♥", "♣"]                                       # ouros < espadas < copas < paus
PROXIMO = {1: 3, 3: 6, 6: 9, 9: 12}
NOMES_VALOR = {3: "TRUCO", 6: "SEIS", 9: "NOVE", 12: "DOZE"}
META = 12

MODALIDADES = ("paulista", "mineiro")
FIXAS_MINEIRO = [("4", "♣"), ("7", "♥"), ("A", "♠"), ("7", "♦")]  # fortes → mais fortes (índice maior = mais forte)


@dataclass(frozen=True)
class Carta:
    rank: str
    naipe: str

    def __str__(self):
        return f"{self.rank}{self.naipe}"


def baralho() -> list[Carta]:
    return [Carta(r, n) for r in RANKS for n in NAIPES]


def manilha_da_vira(vira: Carta) -> str:
    return RANKS[(RANKS.index(vira.rank) + 1) % len(RANKS)]


def forca(carta: Carta, modalidade: str, manilha: str | None) -> int:
    """Quanto maior, mais forte. Cartas de mesma força empatam."""
    if modalidade == "mineiro":
        par = (carta.rank, carta.naipe)
        if par in FIXAS_MINEIRO:
            return 100 + (len(FIXAS_MINEIRO) - FIXAS_MINEIRO.index(par))      # zap=104 … pica-fumo=101
        ordem = ["4", "5", "6", "7", "Q", "J", "K", "A", "2", "3"]
        return ordem.index(carta.rank)
    if carta.rank == manilha:
        return 100 + NAIPES.index(carta.naipe)
    return RANKS.index(carta.rank)


class JogadaInvalida(Exception):
    pass


@dataclass
class Rodada:
    cartas: list = field(default_factory=lambda: [None, None])
    vencedor: int | None = None          # 0 / 1 / -1 (empate / "embuchou")


class Truco:
    """Estado de uma partida. Assentos: 0 e 1."""

    def __init__(self, modalidade: str = "paulista", rng: random.Random | None = None):
        if modalidade not in MODALIDADES:
            raise ValueError("modalidade inválida")
        self.modalidade = modalidade
        self.rng = rng or random.Random()
        self.pontos = [0, 0]
        self.mao_inicial = 1                  # quem abre a 1ª mão: a nova_mao() alterna → seat 0 abre
        self.vencedor: int | None = None
        self.fase = "jogar"
        self.log: list[str] = []
        self.nova_mao()

    # ── propriedades ────────────────────────────────────────────────────────
    @property
    def limite_especial(self) -> int:
        return 11 if self.modalidade == "paulista" else 10

    def forca(self, carta: Carta) -> int:
        return forca(carta, self.modalidade, self.manilha)

    # ── mão ─────────────────────────────────────────────────────────────────
    def nova_mao(self):
        self.mao_inicial = 1 - self.mao_inicial
        baralho_ = baralho()
        self.rng.shuffle(baralho_)
        self.maos = [baralho_[0:3], baralho_[3:6]]
        self.vira = baralho_[6] if self.modalidade == "paulista" else None
        self.manilha = manilha_da_vira(self.vira) if self.vira else None
        self.rodadas: list[Rodada] = [Rodada()]
        self.valor = 1
        self.vez = self.mao_inicial
        self.pedido: dict | None = None          # {"de": seat, "valor": novo}
        self.ultimo_pedinte: int | None = None
        self.ferro = False
        self.decide_mao: int | None = None
        self.resultado_mao: str | None = None
        self.fase = "jogar"
        esp = [i for i in (0, 1) if self.pontos[i] == self.limite_especial]
        if len(esp) == 2:
            self.ferro, self.valor = True, 1
            self.log.append("⚔️ **Mão de ferro!** Cartas às cegas, vale 1 ponto.")
        elif len(esp) == 1:
            self.decide_mao, self.valor, self.fase = esp[0], 3, "decisao_mao"
            nome = "onze" if self.modalidade == "paulista" else "dez"
            self.log.append(f"🃏 **Mão de {nome}!** Valendo 3 pontos.")

    def _pontuar(self, seat: int, pts: int, motivo: str):
        self.pontos[seat] = min(META, self.pontos[seat] + pts)
        self.resultado_mao = motivo
        self.log.append(motivo)
        if self.pontos[seat] >= META:
            self.vencedor, self.fase = seat, "fim"
        else:
            self.fase = "fim_mao"

    # ── ações ───────────────────────────────────────────────────────────────
    def decidir_mao(self, seat: int, jogar: bool):
        if self.fase != "decisao_mao" or seat != self.decide_mao:
            raise JogadaInvalida("Não é sua decisão.")
        if jogar:
            self.fase = "jogar"
            self.log.append("✅ Decidiu **jogar** a mão (vale 3).")
        else:
            self._pontuar(1 - seat, 1, "🏃 Correu da mão — o adversário leva **1** ponto.")

    def jogar_carta(self, seat: int, idx: int):
        if self.fase != "jogar" or seat != self.vez:
            raise JogadaInvalida("Não é sua vez.")
        if not 0 <= idx < len(self.maos[seat]):
            raise JogadaInvalida("Carta inválida.")
        carta = self.maos[seat].pop(idx)
        r = self.rodadas[-1]
        r.cartas[seat] = carta
        self.log.append(f"🃏 Jogou **{'🂠' if self.ferro else carta}**." if self.ferro else f"🃏 Jogou **{carta}**.")
        if r.cartas[1 - seat] is None:
            self.vez = 1 - seat
            return
        # rodada completa
        f0, f1 = self.forca(r.cartas[0]), self.forca(r.cartas[1])
        r.vencedor = 0 if f0 > f1 else 1 if f1 > f0 else -1
        v = self._vencedor_da_mao()
        if v is not None:
            self._pontuar(v, self.valor, f"🏆 Mão decidida — **{self.valor}** ponto(s).")
            self._ultimo_vencedor_mao = v
            return
        # próxima rodada: quem venceu abre; empate → quem abriu a rodada abre de novo
        self.vez = r.vencedor if r.vencedor in (0, 1) else self._abridor(len(self.rodadas) - 1)
        self.rodadas.append(Rodada())

    def _abridor(self, n: int) -> int:
        return self.mao_inicial if n == 0 else self.rodadas[n - 1].vencedor if self.rodadas[n - 1].vencedor in (0, 1) else self._abridor(n - 1)

    def _vencedor_da_mao(self) -> int | None:
        r = [x.vencedor for x in self.rodadas if x.vencedor is not None]
        if len(r) < 2:
            return None
        a, b = r[0], r[1]
        if a != -1 and a == b:
            return a
        if a == -1 and b != -1:
            return b
        if a != -1 and b == -1:
            return a
        if len(r) < 3:
            return None                       # a≠b (ambos vencedores) ou a=b=empate → terceira rodada
        c = r[2]
        if a == -1 and b == -1:
            return c if c != -1 else self.mao_inicial
        return c if c != -1 else a

    def pode_pedir(self, seat: int) -> bool:
        return (self.fase == "jogar" and not self.ferro and self.valor in PROXIMO and self.valor != 12
                and self.decide_mao is None and self.ultimo_pedinte != seat and self.pedido is None
                and self.valor < 12)

    def pedir(self, seat: int):
        if not self.pode_pedir(seat):
            raise JogadaInvalida("Você não pode pedir agora.")
        novo = PROXIMO[self.valor]
        self.pedido = {"de": seat, "valor": novo}
        self.fase = "resposta"
        self.log.append(f"🔥 **{NOMES_VALOR[novo]}!** (vale {novo})")

    def responder(self, seat: int, acao: str):
        """acao: 'aceitar' | 'correr' | 'aumentar'."""
        if self.fase != "resposta" or self.pedido is None or seat == self.pedido["de"]:
            raise JogadaInvalida("Nada para responder.")
        pedido = self.pedido
        if acao == "correr":
            self.pedido = None
            self._pontuar(pedido["de"], self.valor, f"🏃 Correu do {NOMES_VALOR[pedido['valor']]} — o adversário leva **{self.valor}**.")
        elif acao == "aceitar":
            self.valor, self.ultimo_pedinte = pedido["valor"], pedido["de"]
            self.pedido, self.fase = None, "jogar"
            self.log.append(f"✅ Aceitou! Agora vale **{self.valor}**.")
        elif acao == "aumentar":
            if pedido["valor"] >= 12:
                raise JogadaInvalida("Já está no máximo.")
            self.valor = pedido["valor"]
            self.ultimo_pedinte = pedido["de"]
            novo = PROXIMO[self.valor]
            self.pedido = {"de": seat, "valor": novo}
            self.log.append(f"⬆️ Aceitou e pediu **{NOMES_VALOR[novo]}** (vale {novo})!")
        else:
            raise JogadaInvalida("Ação inválida.")

    def correr(self, seat: int):
        """Correr durante a própria vez, sem pedido pendente."""
        if self.fase != "jogar" or self.ferro:
            raise JogadaInvalida("Não dá para correr agora.")
        self._pontuar(1 - seat, self.valor, f"🏃 Correu da mão — o adversário leva **{self.valor}**.")

    def proxima_mao(self):
        if self.fase != "fim_mao":
            raise JogadaInvalida("A mão ainda não acabou.")
        self.log = []
        self.nova_mao()

    # ── consultas ───────────────────────────────────────────────────────────
    def mesa(self) -> list[tuple]:
        return [tuple(r.cartas) for r in self.rodadas]

    def carta_do_adversario(self, seat: int):
        return self.rodadas[-1].cartas[1 - seat]


# ═══════════════════════════ IA do bot ═══════════════════════════════════════
MAX_FORCA = 105


def _norm(g: Truco, c: Carta) -> float:
    return g.forca(c) / MAX_FORCA if g.forca(c) >= 100 else (g.forca(c) + 1) / 12.0 * 0.6


def forca_da_mao(g: Truco, seat: int) -> float:
    """0..1 — média das duas melhores cartas restantes (ou da única)."""
    cs = sorted((_norm(g, c) for c in g.maos[seat]), reverse=True)
    if not cs:
        return 0.0
    return sum(cs[:2]) / len(cs[:2])


def _rodadas_ganhas(g: Truco, seat: int) -> tuple[int, int]:
    eu = sum(1 for r in g.rodadas if r.vencedor == seat)
    el = sum(1 for r in g.rodadas if r.vencedor == 1 - seat)
    return eu, el


def bot_decidir(g: Truco, seat: int, nivel: str = "medio"):
    """Devolve uma tupla: ('decidir', bool) | ('responder', acao) | ('jogar', idx) | ('pedir',) | ('correr',)."""
    rng = g.rng
    f = forca_da_mao(g, seat) if not g.ferro else 0.5

    if g.fase == "decisao_mao":
        limiar = {"facil": 0.25, "medio": 0.38, "dificil": 0.45}[nivel]
        return ("decidir", f >= limiar or rng.random() < 0.15)

    if g.fase == "resposta":
        novo = g.pedido["valor"]
        eu, el = _rodadas_ganhas(g, seat)
        ajuste = 0.08 * (eu - el)
        if nivel == "facil":
            return ("responder", "aceitar" if rng.random() < 0.45 else "correr")
        limiar = {"medio": 0.42, "dificil": 0.38}[nivel] + 0.03 * (PROXIMO_INDICE(novo))
        if f + ajuste >= limiar:
            if novo < 12 and f + ajuste >= (0.82 if nivel == "dificil" else 0.9) and rng.random() < 0.55:
                return ("responder", "aumentar")
            return ("responder", "aceitar")
        if nivel == "dificil" and rng.random() < 0.12:
            return ("responder", "aceitar")           # blefe de coragem
        return ("responder", "correr")

    # fase "jogar" — vez do bot
    # 1) pedir truco?
    if g.pode_pedir(seat):
        eu, el = _rodadas_ganhas(g, seat)
        chance = 0.0
        if nivel == "medio" and f >= 0.78:
            chance = 0.35
        elif nivel == "dificil":
            chance = 0.5 if f >= 0.7 else 0.1 if f < 0.35 else 0.0       # blefa com mão fraca
            if eu > el and f >= 0.55:
                chance = 0.5
        elif nivel == "facil" and f >= 0.9:
            chance = 0.1
        if chance and rng.random() < chance:
            return ("pedir",)

    mao = g.maos[seat]
    ordem = sorted(range(len(mao)), key=lambda i: g.forca(mao[i]))     # fraca → forte
    if nivel == "facil":
        return ("jogar", rng.choice(range(len(mao))))
    adv = g.carta_do_adversario(seat)
    if adv is not None:
        melhores = [i for i in ordem if g.forca(mao[i]) > g.forca(adv)]
        if melhores:
            return ("jogar", melhores[0])                        # a mais fraca que ainda vence
        empates = [i for i in ordem if g.forca(mao[i]) == g.forca(adv)]
        if empates and len(g.rodadas) == 1:
            return ("jogar", empates[0])                         # empata a 1ª para decidir na 2ª
        return ("jogar", ordem[0])                               # não vence: joga a mais fraca
    # abrindo a rodada
    eu, el = _rodadas_ganhas(g, seat)
    if len(g.rodadas) == 1:
        if nivel == "dificil" and f < 0.45:
            return ("jogar", ordem[0])
        return ("jogar", ordem[-1] if f >= 0.7 else ordem[len(ordem) // 2])
    if eu > el:
        return ("jogar", ordem[-1] if nivel == "facil" else ordem[0] if len(ordem) > 1 and f > 0.6 else ordem[-1])
    return ("jogar", ordem[-1])


def PROXIMO_INDICE(valor: int) -> int:
    return {3: 0, 6: 1, 9: 2, 12: 3}.get(valor, 0)


def aplicar_bot(g: Truco, seat: int, nivel: str):
    """Executa uma ação do bot. Devolve a tupla escolhida."""
    a = bot_decidir(g, seat, nivel)
    if a[0] == "decidir":
        g.decidir_mao(seat, a[1])
    elif a[0] == "responder":
        g.responder(seat, a[1])
    elif a[0] == "jogar":
        g.jogar_carta(seat, a[1])
    elif a[0] == "pedir":
        g.pedir(seat)
    return a


def vez_do_bot(g: Truco, seat: int) -> bool:
    """O bot (assento `seat`) precisa agir agora?"""
    if g.fase == "jogar":
        return g.vez == seat
    if g.fase == "resposta":
        return g.pedido is not None and g.pedido["de"] != seat
    if g.fase == "decisao_mao":
        return g.decide_mao == seat
    return False
