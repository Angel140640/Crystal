"""
Crystal Codes — Compiler
Junta todos os arquivos `.cc` de um servidor (vários Módulos, em vários
arquivos) num único `GuildProgram`, já indexado por evento e com as
lapidações (funções) de todos os arquivos disponíveis entre si.
Puro Python, sem tocar em discord.py nem em Mongo — fácil de testar isolado.

Todo `modulo` só é carregado se declarar `autorizacao: TOKEN` (veja
REQUIRED_AUTORIZACAO abaixo) — módulos sem essa declaração (ou com o valor
errado) são ignorados e viram uma entrada em `program.erros`, sem derrubar
o resto do arquivo.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ast_nodes as ast
from .lexer import CrystalCodesSyntaxError
from .parser import parse_source

# Valor exigido no campo `autorizacao:` de todo `modulo` pra ele ser
# carregado. Sem essa declaração (ou com um valor diferente), o módulo é
# ignorado — vira um erro em `program.erros`, não derruba o arquivo inteiro.
REQUIRED_AUTORIZACAO = "TOKEN"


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
    modulos: list = field(default_factory=list)           # [(ast.Modulo, nome_arquivo)]
    events_index: dict = field(default_factory=dict)      # evento -> [(ast.Modulo, ast.QuandoDecl)]
    comandos: list = field(default_factory=list)          # [(ast.Modulo, ast.ComandoDecl)]
    lapidacoes: dict = field(default_factory=dict)        # nome -> ast.LapidarDecl
    default_globals: dict = field(default_factory=dict)   # nome -> valor padrão (literal)
    erros: list = field(default_factory=list)             # [(nome_arquivo, mensagem)]

    @property
    def is_empty(self) -> bool:
        return not self.modulos and not self.comandos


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

        for modulo in parsed.modulos:
            autorizacao = meta_literal(modulo.meta.get("autorizacao"))
            if autorizacao != REQUIRED_AUTORIZACAO:
                program.erros.append((
                    filename,
                    f"módulo \"{modulo.nome}\" ignorado: precisa declarar "
                    f"'autorizacao: {REQUIRED_AUTORIZACAO}' logo no início do módulo.",
                ))
                continue

            program.modulos.append((modulo, filename))

            for lap in modulo.lapidacoes:
                program.lapidacoes[lap.nome] = lap
            for vg in modulo.variaveis_globais:
                program.default_globals[vg.nome] = meta_literal(vg.expr)

            for quando in modulo.eventos:
                program.events_index.setdefault(quando.evento, []).append((modulo, quando))

            for comando in modulo.comandos:
                program.comandos.append((modulo, comando))

    # Módulos com prioridade maior rodam primeiro no mesmo evento.
    for evento, handlers in program.events_index.items():
        handlers.sort(key=lambda par: meta_literal(par[0].meta.get("prioridade"), 0) or 0, reverse=True)

    return program
