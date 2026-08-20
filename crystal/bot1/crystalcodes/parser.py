"""
Crystal Codes — Parser
Recursive-descent parser: pega a lista de tokens do lexer e monta a AST
(veja ast_nodes.py). Cada método `_parse_x` corresponde a uma regra da
gramática documentada em /docs/crystal-codes/sintaxe.
"""
from __future__ import annotations

from .lexer import tokenize, Token, CrystalCodesSyntaxError
from . import ast_nodes as ast


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    # ── utilidades ──────────────────────────────────────────────────────────

    @property
    def cur(self) -> Token:
        return self.tokens[self.pos]

    def _peek(self, offset=1) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def _advance(self) -> Token:
        tok = self.tokens[self.pos]
        if tok.type != "EOF":
            self.pos += 1
        return tok

    def _check(self, type_: str) -> bool:
        return self.cur.type == type_

    def _match(self, *types: str) -> bool:
        if self.cur.type in types:
            self._advance()
            return True
        return False

    def _expect(self, type_: str) -> Token:
        if self.cur.type != type_:
            raise CrystalCodesSyntaxError(
                f"esperava {type_!r}, encontrei {self.cur.type!r} ({self.cur.value!r})",
                self.cur.line,
            )
        return self._advance()

    # ── programa ────────────────────────────────────────────────────────────

    def parse_program(self) -> ast.Program:
        program = ast.Program()
        while not self._check("EOF"):
            if self._check("FACETA"):
                program.facetas.append(self._parse_faceta())
            elif self._check("LAPIDAR"):
                program.lapidacoes.append(self._parse_lapidar_decl())
            elif self._check("VAR") and self._peek().type == "GLOBAL":
                program.variaveis_globais.append(self._parse_var_global())
            else:
                raise CrystalCodesSyntaxError(
                    "só é permitido 'faceta', 'lapidar' ou 'var global' no nível do arquivo",
                    self.cur.line,
                )
        return program

    def _parse_var_global(self) -> ast.VarGlobalDecl:
        line = self.cur.line
        self._expect("VAR")
        self._expect("GLOBAL")
        nome = self._expect("IDENT").value
        self._expect("=")
        expr = self._parse_expr()
        return ast.VarGlobalDecl(nome=nome, expr=expr, line=line)

    def _parse_faceta(self) -> ast.Faceta:
        line = self.cur.line
        self._expect("FACETA")
        nome = self._expect("STRING").value
        self._expect("{")
        faceta = ast.Faceta(nome=nome, line=line)
        while not self._check("}"):
            if self._check("QUANDO"):
                faceta.eventos.append(self._parse_quando())
            elif self._check("COMANDO"):
                faceta.comandos.append(self._parse_comando())
            elif self._check("LAPIDAR"):
                faceta.lapidacoes.append(self._parse_lapidar_decl())
            elif self._check("VAR") and self._peek().type == "GLOBAL":
                faceta.variaveis_globais.append(self._parse_var_global())
            elif self._check("IDENT") and self._peek().type == ":":
                k, v = self._parse_meta_field()
                faceta.meta[k] = v
            else:
                raise CrystalCodesSyntaxError(
                    f"token inesperado dentro da faceta: {self.cur.type}", self.cur.line,
                )
        self._expect("}")
        return faceta

    def _parse_meta_field(self):
        nome = self._expect("IDENT").value
        self._expect(":")
        valor = self._parse_expr()
        return nome, valor

    def _parse_quando(self) -> ast.QuandoDecl:
        line = self.cur.line
        self._expect("QUANDO")
        evento = self._expect("IDENT").value
        self._expect("(")
        params = self._parse_ident_list()
        self._expect(")")
        corpo = self._parse_block()
        return ast.QuandoDecl(evento=evento, parametros=params, corpo=corpo, line=line)

    def _parse_ident_list(self) -> list[str]:
        params = []
        if self._check(")"):
            return params
        params.append(self._expect("IDENT").value)
        while self._match(","):
            params.append(self._expect("IDENT").value)
        return params

    def _parse_comando(self) -> ast.ComandoDecl:
        line = self.cur.line
        self._expect("COMANDO")
        nome = self._expect("STRING").value
        self._expect("{")
        comando = ast.ComandoDecl(nome=nome, line=line)
        while not self._check("}"):
            if self._check("PARAMETRO"):
                comando.parametros.append(self._parse_parametro())
            elif self._check("EXECUTAR"):
                self._expect("EXECUTAR")
                self._expect("(")
                comando.executar_params = self._parse_ident_list()
                self._expect(")")
                comando.corpo = self._parse_block()
            elif self._check("IDENT") and self._peek().type == ":":
                k, v = self._parse_meta_field()
                comando.meta[k] = v
            else:
                raise CrystalCodesSyntaxError(
                    f"token inesperado dentro do comando: {self.cur.type}", self.cur.line,
                )
        self._expect("}")
        return comando

    def _parse_parametro(self) -> ast.ParametroDecl:
        self._expect("PARAMETRO")
        nome = self._expect("IDENT").value
        self._expect("{")
        meta = {}
        while not self._check("}"):
            k, v = self._parse_meta_field()
            meta[k] = v
        self._expect("}")
        return ast.ParametroDecl(nome=nome, meta=meta)

    def _parse_lapidar_decl(self) -> ast.LapidarDecl:
        line = self.cur.line
        self._expect("LAPIDAR")
        nome = self._expect("IDENT").value
        self._expect("(")
        params = self._parse_ident_list()
        self._expect(")")
        corpo = self._parse_block()
        return ast.LapidarDecl(nome=nome, parametros=params, corpo=corpo, line=line)

    # ── blocos e statements ─────────────────────────────────────────────────

    def _parse_block(self) -> list:
        self._expect("{")
        stmts = []
        while not self._check("}"):
            stmts.append(self._parse_stmt())
        self._expect("}")
        return stmts

    def _parse_stmt(self):
        line = self.cur.line

        if self._check("VAR"):
            self._expect("VAR")
            nome = self._expect("IDENT").value
            self._expect("=")
            expr = self._parse_expr()
            return ast.VarDecl(nome=nome, expr=expr, line=line)

        if self._check("SE"):
            return self._parse_if()

        if self._check("REPETIR"):
            self._expect("REPETIR")
            qtd = self._parse_expr()
            self._expect("VEZES")
            corpo = self._parse_block()
            return ast.RepeatStmt(quantidade=qtd, corpo=corpo, line=line)

        if self._check("PARA"):
            self._expect("PARA")
            self._expect("CADA")
            var_nome = self._expect("IDENT").value
            self._expect("EM")
            iteravel = self._parse_expr()
            corpo = self._parse_block()
            return ast.ForEachStmt(var_nome=var_nome, iteravel=iteravel, corpo=corpo, line=line)

        if self._check("ENQUANTO"):
            self._expect("ENQUANTO")
            cond = self._parse_expr()
            corpo = self._parse_block()
            return ast.WhileStmt(condicao=cond, corpo=corpo, line=line)

        if self._check("DEVOLVER"):
            self._expect("DEVOLVER")
            expr = self._parse_expr()
            return ast.ReturnStmt(expr=expr, line=line)

        if self._check("LAPIDAR"):
            self._expect("LAPIDAR")
            nome = self._expect("IDENT").value
            self._expect("(")
            args, kwargs = self._parse_args()
            self._expect(")")
            return ast.LapidarCall(nome=nome, args=args, kwargs=kwargs, line=line)

        # atribuição: IDENT = expr   (senão, é uma expressão solta / chamada)
        if self._check("IDENT") and self._peek().type == "=":
            nome = self._expect("IDENT").value
            self._expect("=")
            expr = self._parse_expr()
            return ast.Assign(nome=nome, expr=expr, line=line)

        expr = self._parse_expr()
        return ast.ExprStmt(expr=expr, line=line)

    def _parse_if(self) -> ast.IfStmt:
        line = self.cur.line
        ramos = []
        self._expect("SE")
        cond = self._parse_expr()
        self._expect("ENTAO")
        corpo = []
        while not self._check("SENAO") and not self._check("FIM"):
            corpo.append(self._parse_stmt())
        ramos.append((cond, corpo))

        while self._check("SENAO") and self._peek().type == "SE":
            self._expect("SENAO")
            self._expect("SE")
            cond2 = self._parse_expr()
            self._expect("ENTAO")
            corpo2 = []
            while not self._check("SENAO") and not self._check("FIM"):
                corpo2.append(self._parse_stmt())
            ramos.append((cond2, corpo2))

        if self._check("SENAO"):
            self._expect("SENAO")
            corpo_else = []
            while not self._check("FIM"):
                corpo_else.append(self._parse_stmt())
            ramos.append((None, corpo_else))

        self._expect("FIM")
        return ast.IfStmt(ramos=ramos, line=line)

    # ── expressões (precedência crescente) ──────────────────────────────────

    def _parse_expr(self):
        return self._parse_or()

    def _parse_or(self):
        node = self._parse_and()
        while self._check("OU"):
            line = self.cur.line
            self._advance()
            node = ast.BinOp("ou", node, self._parse_and(), line=line)
        return node

    def _parse_and(self):
        node = self._parse_not()
        while self._check("E"):
            line = self.cur.line
            self._advance()
            node = ast.BinOp("e", node, self._parse_not(), line=line)
        return node

    def _parse_not(self):
        if self._check("NAO"):
            line = self.cur.line
            self._advance()
            return ast.UnaryOp("nao", self._parse_not(), line=line)
        return self._parse_comparison()

    def _parse_comparison(self):
        node = self._parse_additive()
        while self.cur.type in ("==", "!=", ">", "<", ">=", "<="):
            op = self._advance()
            node = ast.BinOp(op.type, node, self._parse_additive(), line=op.line)
        return node

    def _parse_additive(self):
        node = self._parse_multiplicative()
        while self.cur.type in ("+", "-"):
            op = self._advance()
            node = ast.BinOp(op.type, node, self._parse_multiplicative(), line=op.line)
        return node

    def _parse_multiplicative(self):
        node = self._parse_unary()
        while self.cur.type in ("*", "/", "%"):
            op = self._advance()
            node = ast.BinOp(op.type, node, self._parse_unary(), line=op.line)
        return node

    def _parse_unary(self):
        if self.cur.type == "-":
            line = self.cur.line
            self._advance()
            return ast.UnaryOp("-", self._parse_unary(), line=line)
        return self._parse_postfix()

    def _parse_postfix(self):
        node = self._parse_primary()
        while True:
            if self._check("."):
                self._advance()
                campo = self._expect("IDENT").value
                node = ast.MemberAccess(alvo=node, campo=campo, line=self.cur.line)
            else:
                break
        return node

    def _parse_primary(self):
        tok = self.cur
        line = tok.line

        if tok.type == "NUMBER":
            self._advance()
            return ast.Literal(tok.value)

        if tok.type == "STRING":
            self._advance()
            return self._parse_template_string(tok.value, line)

        if tok.type == "VERDADEIRO":
            self._advance()
            return ast.Literal(True)

        if tok.type == "FALSO":
            self._advance()
            return ast.Literal(False)

        if tok.type == "NULO":
            self._advance()
            return ast.Literal(None)

        if tok.type == "[":
            self._advance()
            itens = []
            if not self._check("]"):
                itens.append(self._parse_expr())
                while self._match(","):
                    itens.append(self._parse_expr())
            self._expect("]")
            return ast.ListLiteral(itens)

        if tok.type == "(":
            self._advance()
            node = self._parse_expr()
            self._expect(")")
            return node

        if tok.type == "IDENT":
            self._advance()
            if self._check("("):
                self._advance()
                args, kwargs = self._parse_args()
                self._expect(")")
                return ast.Call(nome=tok.value, args=args, kwargs=kwargs, line=line)
            return ast.Identifier(nome=tok.value, line=line)

        raise CrystalCodesSyntaxError(f"token inesperado em expressão: {tok.type}", line)

    def _parse_args(self):
        args, kwargs = [], {}
        if self._check(")"):
            return args, kwargs
        self._parse_one_arg(args, kwargs)
        while self._match(","):
            self._parse_one_arg(args, kwargs)
        return args, kwargs

    def _parse_one_arg(self, args: list, kwargs: dict):
        # arg nomeado: <label> ':' expr   |   arg posicional: expr
        # o rótulo pode ser qualquer identificador, inclusive uma palavra
        # que em outro lugar da gramática é palavra-chave (ex: "em:" numa
        # chamada de agendar(em: "30m", ...) — o que importa é que venha
        # seguida de ':', o que não é ambíguo com mais nada na gramática.
        if self._peek().type == ":":
            nome = self._advance().value
            self._expect(":")
            kwargs[nome] = self._parse_expr()
        else:
            args.append(self._parse_expr())

    # ── strings com {expressao} embutida ───────────────────────────────────

    def _parse_template_string(self, raw: str, line: int):
        partes = []
        buf = []
        i = 0
        n = len(raw)
        has_expr = False
        while i < n:
            c = raw[i]
            if c == "{":
                depth = 1
                j = i + 1
                while j < n and depth > 0:
                    if raw[j] == "{":
                        depth += 1
                    elif raw[j] == "}":
                        depth -= 1
                    j += 1
                if depth == 0:
                    if buf:
                        partes.append(("lit", "".join(buf)))
                        buf = []
                    inner = raw[i + 1:j - 1]
                    sub_tokens = tokenize(inner)
                    sub_parser = Parser(sub_tokens)
                    try:
                        expr_node = sub_parser._parse_expr()
                    except CrystalCodesSyntaxError as e:
                        raise CrystalCodesSyntaxError(
                            f"placeholder inválido {{{inner}}}: {e.message}", line,
                        )
                    partes.append(("expr", expr_node))
                    has_expr = True
                    i = j
                    continue
            buf.append(c)
            i += 1
        if buf:
            partes.append(("lit", "".join(buf)))
        if not has_expr:
            return ast.Literal(raw)
        return ast.TemplateString(partes)


def parse_source(source: str) -> ast.Program:
    tokens = tokenize(source)
    return Parser(tokens).parse_program()
