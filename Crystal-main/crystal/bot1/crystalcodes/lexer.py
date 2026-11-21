"""
Crystal Codes — Lexer
Transforma o texto de um arquivo .cc numa lista de tokens. É a primeira
etapa do motor (lexer -> parser -> interpreter), veja crystalcodes/README.md
pra visão geral de como as três peças se encaixam.
"""
from __future__ import annotations

KEYWORDS = {
    "var", "global", "se", "entao", "senao", "fim",
    "repetir", "vezes", "para", "cada", "em", "enquanto",
    "lapidar", "devolver", "modulo", "quando", "comando",
    "executar", "parametro", "e", "ou", "nao",
    "verdadeiro", "falso", "nulo",
}

# símbolos de dois caracteres precisam vir antes dos de um caractere
_SYMBOLS_2 = ["==", "!=", ">=", "<="]
_SYMBOLS_1 = list("{}()[],:.=+-*/%><")


class CrystalCodesSyntaxError(Exception):
    def __init__(self, message: str, line: int):
        super().__init__(f"linha {line}: {message}")
        self.message = message
        self.line = line


class Token:
    __slots__ = ("type", "value", "line")

    def __init__(self, type_: str, value, line: int):
        self.type = type_
        self.value = value
        self.line = line

    def __repr__(self):
        return f"Token({self.type!r}, {self.value!r})"


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    line = 1
    n = len(source)

    while i < n:
        ch = source[i]

        if ch == "\n":
            line += 1
            i += 1
            continue

        if ch in " \t\r":
            i += 1
            continue

        # comentário de linha
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                i += 1
            continue

        # comentário de bloco
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                if source[i] == "\n":
                    line += 1
                i += 1
            i += 2
            continue

        # string entre aspas duplas (permite {expressao} embutida, sem parse aqui)
        if ch == '"':
            start_line = line
            i += 1
            buf = []
            while i < n and source[i] != '"':
                c = source[i]
                if c == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
                    i += 2
                    continue
                if c == "\n":
                    line += 1
                buf.append(c)
                i += 1
            if i >= n:
                raise CrystalCodesSyntaxError("string não fechada (faltou a aspa final)", start_line)
            i += 1
            tokens.append(Token("STRING", "".join(buf), start_line))
            continue

        # número
        if ch.isdigit():
            start = i
            while i < n and (source[i].isdigit() or source[i] == "."):
                i += 1
            texto_num = source[start:i]
            try:
                # Inteiro sem ponto fica como int de verdade: IDs do Discord
                # (18-19 dígitos) perderiam precisão se virassem float.
                valor_num = float(texto_num) if "." in texto_num else int(texto_num)
            except ValueError:
                raise CrystalCodesSyntaxError(f"número inválido: {texto_num!r}", line)
            tokens.append(Token("NUMBER", valor_num, line))
            continue

        # identificador / palavra-chave
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
            word = source[start:i]
            if word in KEYWORDS:
                tokens.append(Token(word.upper(), word, line))
            else:
                tokens.append(Token("IDENT", word, line))
            continue

        matched = False
        for sym in _SYMBOLS_2:
            if source.startswith(sym, i):
                tokens.append(Token(sym, sym, line))
                i += 2
                matched = True
                break
        if matched:
            continue

        if ch in _SYMBOLS_1:
            tokens.append(Token(ch, ch, line))
            i += 1
            continue

        raise CrystalCodesSyntaxError(f"caractere inesperado: {ch!r}", line)

    tokens.append(Token("EOF", None, line))
    return tokens
