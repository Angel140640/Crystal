"""
Motor de xadrez da Crystal — sem dependências além de `python-chess` e Pillow.

  • render_tabuleiro(board, ...)  → bytes PNG (peças desenhadas na mão, sem fontes)
  • escolher_lance(board, nivel)  → chess.Move (busca alfa-beta com tempo limitado;
                                    chame dentro de asyncio.to_thread)
"""
from __future__ import annotations

import io
import random
import time

import chess
from PIL import Image, ImageDraw, ImageFont

# ═════════════════════════════════════════════════════════════════════════════
# RENDER
# ═════════════════════════════════════════════════════════════════════════════
CASA = 60                  # px por casa
MARGEM = 22                # px para as coordenadas
COR_CLARA = (240, 217, 181)
COR_ESCURA = (181, 136, 99)
SS = 4                     # supersampling das peças

# Formas das peças numa caixa 100x100 (y para baixo): lista de ("poly"|"circ"|"rect", dados)
_FORMAS = {
    "P": [("circ", (50, 30, 13)), ("poly", [(40, 46), (60, 46), (68, 74), (32, 74)]), ("rect", (26, 74, 74, 86))],
    "R": [("rect", (24, 76, 76, 88)), ("poly", [(32, 76), (36, 38), (64, 38), (68, 76)]),
          ("rect", (28, 24, 40, 40)), ("rect", (44, 24, 56, 40)), ("rect", (60, 24, 72, 40)),
          ("rect", (28, 34, 72, 42))],
    "N": [("rect", (24, 78, 76, 88)),
          ("poly", [(30, 78), (34, 58), (44, 44), (34, 42), (38, 30), (50, 18), (52, 8), (60, 16), (70, 22),
                    (78, 44), (72, 62), (70, 78)])],
    "B": [("rect", (26, 78, 74, 88)), ("poly", [(36, 78), (42, 52), (58, 52), (64, 78)]),
          ("circ", (50, 38, 15)), ("circ", (50, 17, 6))],
    "Q": [("rect", (24, 78, 76, 88)), ("poly", [(30, 78), (34, 48), (66, 48), (70, 78)]),
          ("poly", [(26, 50), (20, 26), (38, 40), (44, 20), (50, 38), (56, 20), (62, 40), (80, 26), (74, 50)]),
          ("circ", (20, 24, 5)), ("circ", (44, 17, 5)), ("circ", (56, 17, 5)), ("circ", (80, 24, 5))],
    "K": [("rect", (24, 78, 76, 88)), ("poly", [(30, 78), (34, 52), (66, 52), (70, 78)]),
          ("poly", [(30, 54), (24, 36), (38, 44), (50, 34), (62, 44), (76, 36), (70, 54)]),
          ("rect", (46, 6, 54, 34)), ("rect", (38, 13, 62, 21))],
}
_cache_pecas: dict[tuple[str, bool], Image.Image] = {}


def _peca(simbolo: str, branca: bool) -> Image.Image:
    chave = (simbolo, branca)
    if chave in _cache_pecas:
        return _cache_pecas[chave]
    tam = CASA * SS
    k = tam / 100
    img = Image.new("RGBA", (tam, tam), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fill = (250, 250, 250, 255) if branca else (45, 45, 48, 255)
    line = (25, 25, 28, 255) if branca else (235, 235, 235, 255)
    esp = max(2, int(2.2 * SS))
    for tipo, dados in _FORMAS[simbolo]:
        if tipo == "poly":
            pts = [(x * k, y * k) for x, y in dados]
            d.polygon(pts, fill=fill)
            d.line(pts + [pts[0]], fill=line, width=esp, joint="curve")
        elif tipo == "circ":
            cx, cy, r = dados
            d.ellipse(((cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k), fill=fill, outline=line, width=esp)
        else:
            x0, y0, x1, y1 = dados
            d.rounded_rectangle((x0 * k, y0 * k, x1 * k, y1 * k), radius=3 * k, fill=fill, outline=line, width=esp)
    if simbolo == "N":    # olho
        d.ellipse((55 * k, 27 * k, 61 * k, 33 * k), fill=line)
    if simbolo == "B":    # fenda da mitra
        d.line((50 * k, 30 * k, 58 * k, 40 * k), fill=line, width=esp)
    if simbolo == "K":    # faixa do corpo
        d.line((33 * k, 62 * k, 67 * k, 62 * k), fill=line, width=esp)
    img = img.resize((CASA, CASA), Image.LANCZOS)
    _cache_pecas[chave] = img
    return img


_FONTE = None
_FONTE_VETOR = False


def _fonte():
    """Fonte vetorial se o Pillow tiver FreeType; senão a fonte bitmap embutida
    (Termux costuma vir sem FreeType — aí o texto é ampliado 2x)."""
    global _FONTE, _FONTE_VETOR
    if _FONTE is None:
        try:
            _FONTE = ImageFont.load_default(size=13)
            _FONTE_VETOR = True
        except Exception:
            _FONTE = ImageFont.load_default()
            _FONTE_VETOR = False
    return _FONTE


def _texto(img: Image.Image, xy: tuple[int, int], s: str, cor, fonte):
    if _FONTE_VETOR:
        ImageDraw.Draw(img).text(xy, s, fill=cor, font=fonte)
        return
    mascara = Image.new("L", (8 * len(s) + 2, 14), 0)
    ImageDraw.Draw(mascara).text((0, 0), s, fill=255, font=fonte)
    mascara = mascara.resize((mascara.width * 2, mascara.height * 2), Image.NEAREST)
    img.paste(cor, (xy[0], xy[1] - 2), mascara)


def render_tabuleiro(board: chess.Board, ultimo: chess.Move | None = None, virar: bool = False) -> bytes:
    n = CASA * 8 + MARGEM * 2
    img = Image.new("RGB", (n, n), (38, 36, 33))
    d = ImageDraw.Draw(img, "RGBA")
    fonte = _fonte()

    def xy(sq: int) -> tuple[int, int]:
        col, lin = chess.square_file(sq), chess.square_rank(sq)
        if virar:
            col, lin = 7 - col, 7 - lin
        return MARGEM + col * CASA, MARGEM + (7 - lin) * CASA

    for sq in chess.SQUARES:
        x, y = xy(sq)
        clara = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
        d.rectangle((x, y, x + CASA, y + CASA), fill=COR_CLARA if clara else COR_ESCURA)
    if ultimo:
        for sq in (ultimo.from_square, ultimo.to_square):
            x, y = xy(sq)
            d.rectangle((x, y, x + CASA, y + CASA), fill=(205, 210, 106, 140))
    if board.is_check():
        rei = board.king(board.turn)
        if rei is not None:
            x, y = xy(rei)
            d.ellipse((x + 2, y + 2, x + CASA - 2, y + CASA - 2), fill=(235, 60, 60, 150))
    for sq, p in board.piece_map().items():
        x, y = xy(sq)
        img.paste(_peca(p.symbol().upper(), p.color == chess.WHITE), (x, y), _peca(p.symbol().upper(), p.color == chess.WHITE))
    cor_txt = (190, 188, 184)
    for i in range(8):
        arq = "abcdefgh"[7 - i if virar else i]
        lin = str(i + 1 if virar else 8 - i)
        _texto(img, (MARGEM + i * CASA + CASA // 2 - 4, n - MARGEM + 4), arq, cor_txt, fonte)
        _texto(img, (MARGEM + i * CASA + CASA // 2 - 4, 3), arq, cor_txt, fonte)
        _texto(img, (7, MARGEM + i * CASA + CASA // 2 - 8), lin, cor_txt, fonte)
        _texto(img, (n - MARGEM + 7, MARGEM + i * CASA + CASA // 2 - 8), lin, cor_txt, fonte)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False)
    return buf.getvalue()


# ═════════════════════════════════════════════════════════════════════════════
# MOTOR
# ═════════════════════════════════════════════════════════════════════════════
VALOR = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330, chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
MATE = 100000


class _Tempo(Exception):
    pass


def _centro(sq: int) -> int:
    """0 (canto) .. 6 (centro): quão central é a casa."""
    f, r = chess.square_file(sq), chess.square_rank(sq)
    return 6 - int(abs(f - 3.5) + abs(r - 3.5))


def avaliar(board: chess.Board) -> int:
    """Pontuação em centipeões do ponto de vista de quem JOGA agora."""
    pecas = board.piece_map()
    fim = len(pecas) <= 12
    total = 0
    for sq, p in pecas.items():
        v = VALOR[p.piece_type]
        rank = chess.square_rank(sq) if p.color == chess.WHITE else 7 - chess.square_rank(sq)
        if p.piece_type == chess.PAWN:
            v += rank * 8 + (_centro(sq) * 3 if rank < 6 else 0) + (rank - 4) * 12 * (rank > 4)
        elif p.piece_type in (chess.KNIGHT, chess.BISHOP):
            v += _centro(sq) * 7 - (12 if rank == 0 else 0)
        elif p.piece_type == chess.ROOK:
            v += (14 if rank == 6 else 0)
        elif p.piece_type == chess.QUEEN:
            v += _centro(sq) * 2
        else:  # rei
            v += _centro(sq) * 8 if fim else (14 if sq in (chess.G1, chess.C1, chess.G8, chess.C8) else -6 * rank)
        total += v if p.color == board.turn else -v
    return total


def _ordem(board: chess.Board, lances):
    def chave(m: chess.Move) -> int:
        s = 0
        if board.is_capture(m):
            vit = board.piece_at(m.to_square)
            atq = board.piece_at(m.from_square)
            s += 10 * (VALOR[vit.piece_type] if vit else 100) - (VALOR[atq.piece_type] if atq else 0) // 10 + 1000
        if m.promotion:
            s += 900
        if board.gives_check(m):
            s += 50
        return -s
    return sorted(lances, key=chave)


class _Busca:
    def __init__(self, limite: float):
        self.fim = time.monotonic() + limite
        self.nos = 0

    def tick(self):
        self.nos += 1
        if self.nos & 255 == 0 and time.monotonic() > self.fim:
            raise _Tempo

    def quiesce(self, board, alfa, beta, prof) -> int:
        self.tick()
        base = avaliar(board)
        if prof <= 0:
            return base
        if base >= beta:
            return base
        alfa = max(alfa, base)
        for m in _ordem(board, list(board.generate_legal_captures())):
            board.push(m)
            v = -self.quiesce(board, -beta, -alfa, prof - 1)
            board.pop()
            if v >= beta:
                return v
            alfa = max(alfa, v)
        return alfa

    def negamax(self, board, prof, alfa, beta, ply) -> int:
        self.tick()
        lances = list(board.legal_moves)
        if not lances:
            return -(MATE - ply) if board.is_check() else 0
        if board.is_insufficient_material() or board.halfmove_clock >= 100:
            return 0
        if prof <= 0:
            return self.quiesce(board, alfa, beta, 3)
        melhor = -MATE
        for m in _ordem(board, lances):
            board.push(m)
            v = -self.negamax(board, prof - 1, -beta, -alfa, ply + 1)
            board.pop()
            if v > melhor:
                melhor = v
            alfa = max(alfa, v)
            if alfa >= beta:
                break
        return melhor


# nível → (profundidade máxima, tempo em s, tolerância p/ variar entre lances parecidos, chance de lance aleatório)
NIVEIS = {"facil": (1, 0.25, 80, 0.12), "medio": (2, 0.7, 20, 0.0), "dificil": (3, 1.5, 6, 0.0)}


def pontuar_lances(board: chess.Board, prof: int, limite: float, tol: int = 0) -> list[tuple[int, chess.Move]]:
    """Busca com aprofundamento iterativo. Devolve [(pontos, lance)], melhor primeiro.
    Se o tempo acabar no meio de um nível, aproveita os lances já avaliados nele
    (o melhor do nível anterior é sempre testado primeiro)."""
    busca = _Busca(limite)
    lances = _ordem(board, list(board.legal_moves))
    resultado = [(0, m) for m in lances]
    for p in range(1, prof + 1):
        parcial: list[tuple[int, chess.Move]] = []
        melhor = -MATE
        try:
            for m in lances:
                board.push(m)
                try:
                    v = -busca.negamax(board, p - 1, -MATE, -(melhor - tol - 1), 1)
                finally:
                    board.pop()
                parcial.append((v, m))
                melhor = max(melhor, v)
        except _Tempo:
            if parcial:
                parcial.sort(key=lambda t: -t[0])
                return parcial
            return resultado
        parcial.sort(key=lambda t: -t[0])
        resultado = parcial
        lances = [m for _, m in parcial]
        if resultado[0][0] > MATE - 50:
            break
    return resultado


def escolher_lance(board: chess.Board, nivel: str = "medio") -> chess.Move:
    prof, limite, tol, p_aleat = NIVEIS.get(nivel, NIVEIS["medio"])
    b = board.copy(stack=False)
    lances = list(b.legal_moves)
    if not lances:
        raise ValueError("sem lances legais")
    if len(lances) == 1:
        return lances[0]
    if p_aleat and random.random() < p_aleat:
        return random.choice(lances)
    try:
        ranking = pontuar_lances(b, prof, limite, tol)
    except _Tempo:
        return random.choice(lances)
    topo = ranking[0][0]
    if topo > MATE - 50:                       # mate à vista: joga
        return ranking[0][1]
    candidatos = [m for v, m in ranking if v >= topo - tol]
    return random.choice(candidatos)


def pontos_para_quem_joga(board: chess.Board) -> int:
    """Avaliação estática rápida (usada para o bot decidir se aceita empate)."""
    return avaliar(board)
