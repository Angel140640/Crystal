"""
Crystal Codes — Compiler
Junta todos os arquivos `.cc` de um servidor (várias Facetas, em vários
arquivos) num único `GuildProgram`, já indexado por evento e com as
lapidações (funções) de todos os arquivos disponíveis entre si.
Puro Python, sem tocar em discord.py nem em Mongo — fácil de testar isolado.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ast_nodes as ast
from .lexer import CrystalCodesSyntaxError
from .parser import parse_source


def meta_literal(node, default=None):
    """Meta-campos (`descricao:`, `tipo:`, `prioridade:`...) são resolvidos
    em tempo de compilação, não em tempo de execução — por isso um valor
    tipo `tipo: membro` (identificador solto, sem aspas) vira a string
    "membro" em vez de tentar ler uma variável chamada `membro`."""
    if node is None:
        return default
    if isinstance(node, ast.Literal):
        return node.valor
    if isinstance(node, ast.Identifier):
        return node.nome
    return default


@dataclass
class GuildProgram:
    facetas: list = field(default_factory=list)          # [(ast.Faceta, nome_arquivo)]
    events_index: dict = field(default_factory=dict)      # evento -> [(ast.Faceta, ast.QuandoDecl)]
    comandos: list = field(default_factory=list)          # [(ast.Faceta, ast.ComandoDecl)]
    lapidacoes: dict = field(default_factory=dict)        # nome -> ast.LapidarDecl
    default_globals: dict = field(default_factory=dict)   # nome -> valor padrão (literal)
    erros: list = field(default_factory=list)             # [(nome_arquivo, mensagem)]

    @property
    def is_empty(self) -> bool:
        return not self.facetas and not self.comandos


def compile_program(files: dict[str, str]) -> GuildProgram:
    program = GuildProgram()

    for filename, source in files.items():
        try:
            parsed = parse_source(source)
        except CrystalCodesSyntaxError as e:
            program.erros.append((filename, str(e)))
            continue
        except Exception as e:  # nunca deixa um arquivo ruim derrubar o resto
            program.erros.append((filename, f"erro inesperado ao interpretar o arquivo: {e}"))
            continue

        for lap in parsed.lapidacoes:
            program.lapidacoes[lap.nome] = lap
        for vg in parsed.variaveis_globais:
            program.default_globals[vg.nome] = meta_literal(vg.expr)

        for faceta in parsed.facetas:
            program.facetas.append((faceta, filename))

            for lap in faceta.lapidacoes:
                program.lapidacoes[lap.nome] = lap
            for vg in faceta.variaveis_globais:
                program.default_globals[vg.nome] = meta_literal(vg.expr)

            for quando in faceta.eventos:
                program.events_index.setdefault(quando.evento, []).append((faceta, quando))

            for comando in faceta.comandos:
                program.comandos.append((faceta, comando))

    # Facetas com prioridade maior rodam primeiro no mesmo evento.
    for evento, handlers in program.events_index.items():
        handlers.sort(key=lambda par: meta_literal(par[0].meta.get("prioridade"), 0) or 0, reverse=True)

    return program
