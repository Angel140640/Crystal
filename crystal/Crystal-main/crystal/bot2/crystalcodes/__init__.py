"""
Crystal Codes — motor da linguagem de scripting da Crystal.

Ordem de leitura pra quem for mexer aqui:
  lexer.py       -> texto do .cc vira tokens
  ast_nodes.py   -> as "peças" da árvore sintática
  parser.py      -> tokens viram a árvore (AST)
  compiler.py     -> junta vários arquivos .cc de um servidor num programa só
  runtime.py     -> objetos que os scripts enxergam (membro, servidor, canal...)
  builtins.py    -> as funções nativas (enviar, dar_cargo, etc.)
  interpreter.py -> percorre a árvore e executa de verdade

Quem liga tudo isso ao discord.py é o cog em
`bot1/cogs/crystal_codes_engine.py`.

Documentação completa da linguagem: /docs/crystal-codes na doc do site.
"""
from .lexer import CrystalCodesSyntaxError
from .runtime import CrystalCodesRuntimeError
from .parser import parse_source
from .compiler import compile_program, GuildProgram
from .interpreter import Interpreter, Environment

__all__ = [
    "CrystalCodesSyntaxError",
    "CrystalCodesRuntimeError",
    "parse_source",
    "compile_program",
    "GuildProgram",
    "Interpreter",
    "Environment",
]
