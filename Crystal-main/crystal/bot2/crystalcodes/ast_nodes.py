"""
Crystal Codes — nós da árvore sintática (AST).
Classes bem simples, só pra dar nome aos pedaços que o parser monta e o
interpreter percorre depois. Nenhuma delas faz nada sozinha.
"""
from __future__ import annotations
from dataclasses import dataclass, field


# ── Programa ─────────────────────────────────────────────────────────────────

@dataclass
class Program:
    modulos: list["Modulo"] = field(default_factory=list)
    lapidacoes: list["LapidarDecl"] = field(default_factory=list)
    variaveis_globais: list["VarGlobalDecl"] = field(default_factory=list)


@dataclass
class Modulo:
    nome: str
    meta: dict = field(default_factory=dict)
    eventos: list["QuandoDecl"] = field(default_factory=list)
    comandos: list["ComandoDecl"] = field(default_factory=list)
    lapidacoes: list["LapidarDecl"] = field(default_factory=list)
    variaveis_globais: list["VarGlobalDecl"] = field(default_factory=list)
    line: int = 0


@dataclass
class QuandoDecl:
    evento: str
    parametros: list[str]
    corpo: list
    line: int = 0


@dataclass
class ComandoDecl:
    nome: str
    meta: dict = field(default_factory=dict)
    parametros: list["ParametroDecl"] = field(default_factory=list)
    executar_params: list[str] = field(default_factory=list)
    corpo: list = field(default_factory=list)
    line: int = 0


@dataclass
class ParametroDecl:
    nome: str
    meta: dict = field(default_factory=dict)


@dataclass
class LapidarDecl:
    nome: str
    parametros: list[str]
    corpo: list
    line: int = 0


@dataclass
class VarGlobalDecl:
    nome: str
    expr: object
    line: int = 0


# ── Statements ────────────────────────────────────────────────────────────────

@dataclass
class VarDecl:
    nome: str
    expr: object
    line: int = 0


@dataclass
class Assign:
    nome: str
    expr: object
    line: int = 0


@dataclass
class IfStmt:
    ramos: list  # lista de (condicao_expr_ou_None, bloco_de_statements)
    line: int = 0


@dataclass
class RepeatStmt:
    quantidade: object
    corpo: list
    line: int = 0


@dataclass
class ForEachStmt:
    var_nome: str
    iteravel: object
    corpo: list
    line: int = 0


@dataclass
class WhileStmt:
    condicao: object
    corpo: list
    line: int = 0


@dataclass
class ReturnStmt:
    expr: object
    line: int = 0


@dataclass
class ExprStmt:
    expr: object
    line: int = 0


@dataclass
class LapidarCall:
    nome: str
    args: list
    kwargs: dict
    line: int = 0


# ── Expressions ───────────────────────────────────────────────────────────────

@dataclass
class Literal:
    valor: object


@dataclass
class ListLiteral:
    itens: list


@dataclass
class TemplateString:
    """Texto com {expressao} embutida — partes alternam literal/expr."""
    partes: list  # cada item é ("lit", str) ou ("expr", Node)


@dataclass
class Identifier:
    nome: str
    line: int = 0


@dataclass
class MemberAccess:
    alvo: object
    campo: str
    line: int = 0


@dataclass
class Call:
    nome: str
    args: list
    kwargs: dict
    line: int = 0


@dataclass
class BinOp:
    op: str
    esq: object
    dire: object
    line: int = 0


@dataclass
class UnaryOp:
    op: str
    expr: object
    line: int = 0
