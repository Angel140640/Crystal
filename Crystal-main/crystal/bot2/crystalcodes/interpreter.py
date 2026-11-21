"""
Crystal Codes — Interpreter
Percorre a AST (montada pelo parser) e executa de fato, chamando as
funções nativas de builtins.py e manipulando objetos discord.py de
verdade. Um `Interpreter` é criado por execução de evento/comando —
curto prazo, sem estado entre chamadas (quem guarda estado entre
execuções é o `Environment` global, ver crystal_codes_engine.py).
"""
from __future__ import annotations

import re
import time

from . import ast_nodes as ast
from .runtime import CrystalCodesRuntimeError, cc_str
from .builtins import BUILTINS

# ── limites de segurança (evita que um script trave o bot) ──────────────────
# O limite de TEMPO total por execução foi removido de propósito (antes eram
# 8s) — ele inviabilizava `esperar` e `agendar` com durações reais tipo "2
# minutos". A proteção contra script travado/em loop agora é só por
# quantidade de operações (MAX_CHAMADAS_POR_EXECUCAO) e por iteração de laço
# (MAX_ITERACOES_LOOP) abaixo.
MAX_CHAMADAS_POR_EXECUCAO = 200      # funções nativas chamadas num único evento/comando
MAX_ITERACOES_LOOP = 500             # por laço (repetir/para cada/enquanto)
MAX_PROFUNDIDADE_LAPIDAR = 50        # lapidar chamando lapidar chamando lapidar...

# ── `agendar(em:, executar:)` ────────────────────────────────────────────────
_TEMPO_UNIDADES_CC = {
    "s": 1, "seg": 1, "segundo": 1, "segundos": 1,
    "m": 60, "min": 60, "minuto": 60, "minutos": 60,
    "h": 3600, "hora": 3600, "horas": 3600,
    "d": 86400, "dia": 86400, "dias": 86400,
}
# mesmo formato aceito pelo /mod mute do bot (cogs/moderação.py): "1h30m",
# "2 horas", "10s", "300" (bruto, assume segundos)
_PADRAO_TEMPO_CC = re.compile(
    r"(\d+)\s*(segundos?|seg|s|minutos?|min|m|horas?|h|dias?|d)(?![a-zA-Z])", re.IGNORECASE
)


def _parse_tempo_cc(texto: str) -> float | None:
    texto = (texto or "").strip().lower()
    if not texto:
        return None
    encontrados = _PADRAO_TEMPO_CC.findall(texto)
    if encontrados:
        return float(sum(int(qtd) * _TEMPO_UNIDADES_CC[unidade] for qtd, unidade in encontrados))
    if texto.isdigit():
        return float(texto)
    return None


class ReturnSignal(Exception):
    def __init__(self, value):
        self.value = value


class Environment:
    __slots__ = ("vars", "parent")

    def __init__(self, parent: "Environment | None" = None):
        self.vars: dict = {}
        self.parent = parent

    def define(self, name: str, value):
        self.vars[name] = value

    def get(self, name: str):
        env = self
        while env is not None:
            if name in env.vars:
                return env.vars[name]
            env = env.parent
        raise KeyError(name)

    def set_existing(self, name: str, value):
        env = self
        while env is not None:
            if name in env.vars:
                env.vars[name] = value
                return
            env = env.parent
        # não existia em nenhum escopo visível: cria como variável local aqui mesmo
        self.vars[name] = value


def truthy(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value != ""
    if isinstance(value, list):
        return len(value) > 0
    return True


def _get_field(value, campo: str, line: int):
    if isinstance(value, list) and campo == "tamanho":
        return float(len(value))
    if isinstance(value, dict):
        if campo in value:
            return value[campo]
        raise CrystalCodesRuntimeError(f"objeto não tem o campo '{campo}'", line)
    getter = getattr(value, "get", None)
    if callable(getter) and not isinstance(value, dict):
        try:
            return getter(campo)
        except CrystalCodesRuntimeError as e:
            e.line = e.line or line
            raise
    raise CrystalCodesRuntimeError(
        f"não é possível acessar '.{campo}' em um valor do tipo {type(value).__name__}", line,
    )


class Interpreter:
    """
    Uma instância por execução (um evento disparado ou um comando usado).
    `global_env` é compartilhado entre execuções do mesmo servidor — é onde
    moram as `var global` (ver crystal_codes_engine.py, que persiste os
    nomes marcados como sujos no Mongo depois da execução).
    """

    def __init__(self, *, bot, guild, global_env: Environment, lapidacoes: dict,
                 xp_users, economy, mod_config, tickets_db=None, modulo_nome: str = "",
                 agendar_callback=None):
        self.bot = bot
        self.guild = guild
        self.global_env = global_env
        self.lapidacoes = lapidacoes  # nome -> ast.LapidarDecl
        self.xp_users = xp_users
        self.economy = economy
        self.mod_config = mod_config
        self.tickets_db = tickets_db
        self.modulo_nome = modulo_nome
        # callback(segundos, nome_lapidar, valores_args, line, modulo_nome) -> None
        # setado pelo cog (crystal_codes_engine.py) — é ele quem sabe criar um
        # novo Interpreter e persistir globals/logs quando a lapidação agendada
        # rodar, depois do evento atual já ter terminado. Sem callback (ex.:
        # uso isolado/testes), agendar() só avisa que não está disponível.
        self.agendar_callback = agendar_callback

        self.dirty_globals: set[str] = set()
        self._pending_logs: list[str] = []
        self._budget_calls = 0
        self._budget_started = time.monotonic()
        self._lapidar_depth = 0
        # async def responder(texto: str) -> None — setado pelo engine quando é
        # execução de `comando` (funciona tanto pra prefixo quanto pra qualquer
        # outro tipo de "canal de resposta" que o engine queira usar).
        self._responder = None

    # ── infraestrutura de segurança / logs ──────────────────────────────────

    async def checar_orcamento(self, line: int):
        self._budget_calls += 1
        if self._budget_calls > MAX_CHAMADAS_POR_EXECUCAO:
            raise CrystalCodesRuntimeError(
                "limite de operações por execução atingido — script interrompido por segurança", line,
            )

    def avisar_nao_implementado(self, nome_funcao: str, line: int):
        self._pending_logs.append(
            f"⚠️ `{nome_funcao}()` ainda não é suportada nesta versão do motor (linha {line})."
        )

    async def registrar_log(self, texto: str):
        self._pending_logs.append(cc_str(texto))

    async def responder_comando(self, texto: str):
        if self._responder is None:
            self._pending_logs.append(f"(responder chamado fora de um comando: {texto})")
            return
        await self._responder(texto)

    # ── chamadas de função ──────────────────────────────────────────────────

    async def _eval_args(self, args_nodes: list, kwargs_nodes: dict, env: Environment):
        args = [await self.eval_expr(a, env) for a in args_nodes]
        kwargs = {k: await self.eval_expr(v, env) for k, v in kwargs_nodes.items()}
        return args, kwargs

    async def call_lapidar(self, nome: str, args: list, line: int, kwargs: dict | None = None):
        if nome not in self.lapidacoes:
            raise CrystalCodesRuntimeError(f"função desconhecida: '{nome}'", line)
        if self._lapidar_depth >= MAX_PROFUNDIDADE_LAPIDAR:
            raise CrystalCodesRuntimeError(
                f"'{nome}' foi chamada recursivamente demais (limite de {MAX_PROFUNDIDADE_LAPIDAR} níveis)", line,
            )
        await self.checar_orcamento(line)
        decl: ast.LapidarDecl = self.lapidacoes[nome]
        kwargs = kwargs or {}
        local_env = Environment(parent=self.global_env)
        for i, pname in enumerate(decl.parametros):
            if i < len(args):
                local_env.define(pname, args[i])
            else:
                local_env.define(pname, kwargs.get(pname))
        self._lapidar_depth += 1
        try:
            await self.exec_block(decl.corpo, local_env)
        except ReturnSignal as r:
            return r.value
        finally:
            self._lapidar_depth -= 1
        return None

    async def eval_call(self, nome: str, args_nodes: list, kwargs_nodes: dict, env: Environment, line: int):
        args, kwargs = await self._eval_args(args_nodes, kwargs_nodes, env)
        if nome in BUILTINS:
            try:
                return await BUILTINS[nome](self, env, args, kwargs, line)
            except CrystalCodesRuntimeError as e:
                # erros levantados dentro de helpers (ex.: canal não encontrado)
                # não sabem a linha — completa aqui, senão aparecia "linha 0".
                if not e.line:
                    e.line = line
                raise
            except Exception as e:  # qualquer erro do discord.py etc vira erro "amigável"
                raise CrystalCodesRuntimeError(f"erro ao executar {nome}(): {e}", line)
        if nome in self.lapidacoes:
            return await self.call_lapidar(nome, args, line, kwargs)
        raise CrystalCodesRuntimeError(f"função desconhecida: '{nome}'", line)

    async def _eval_agendar(self, node: "ast.Call", env: Environment):
        """`agendar(em: "30m", executar: minha_funcao(args))`.

        Precisa ser tratado à parte (em vez de cair no eval_call/BUILTINS
        normal) porque o argumento `executar:` tem que continuar como nó da
        AST, sem ser avaliado agora — se avaliássemos normalmente, o
        `_eval_args` genérico já chamaria `minha_funcao(args)` na hora,
        rodando a lapidação imediatamente em vez de adiada.
        """
        em_node = node.kwargs.get("em")
        executar_node = node.kwargs.get("executar")
        if em_node is None or executar_node is None:
            raise CrystalCodesRuntimeError(
                "agendar precisa de 'em' e 'executar', ex: "
                'agendar(em: "30m", executar: minha_funcao())', node.line,
            )

        em_texto = cc_str(await self.eval_expr(em_node, env))
        segundos = _parse_tempo_cc(em_texto)
        if segundos is None or segundos <= 0:
            raise CrystalCodesRuntimeError(
                f"agendar: não entendi o tempo '{em_texto}' (use algo como \"30m\", \"1h\", \"10s\")",
                node.line,
            )

        if not isinstance(executar_node, ast.Call):
            raise CrystalCodesRuntimeError(
                "agendar: 'executar' precisa ser uma chamada de lapidar, ex: executar: minha_funcao(arg)",
                node.line,
            )
        nome_lapidar = executar_node.nome
        if nome_lapidar not in self.lapidacoes:
            raise CrystalCodesRuntimeError(f"agendar: função desconhecida '{nome_lapidar}'", node.line)

        # os argumentos da lapidação agendada são avaliados AGORA (valores
        # "congelados" no momento do agendar), só a execução em si é adiada.
        valores = [await self.eval_expr(a, env) for a in executar_node.args]

        if self.agendar_callback is None:
            self.avisar_nao_implementado("agendar", node.line)
            return None

        self.agendar_callback(segundos, nome_lapidar, valores, node.line, self.modulo_nome)
        return None

    # ── expressões ────────────────────────────────────────────────────────

    async def eval_expr(self, node, env: Environment):
        if isinstance(node, ast.Literal):
            return node.valor

        if isinstance(node, ast.ListLiteral):
            return [await self.eval_expr(i, env) for i in node.itens]

        if isinstance(node, ast.TemplateString):
            partes = []
            for kind, val in node.partes:
                if kind == "lit":
                    partes.append(val)
                else:
                    partes.append(cc_str(await self.eval_expr(val, env)))
            return "".join(partes)

        if isinstance(node, ast.Identifier):
            try:
                return env.get(node.nome)
            except KeyError:
                raise CrystalCodesRuntimeError(f"variável '{node.nome}' não definida", node.line)

        if isinstance(node, ast.MemberAccess):
            alvo = await self.eval_expr(node.alvo, env)
            return _get_field(alvo, node.campo, node.line)

        if isinstance(node, ast.Call):
            if node.nome == "agendar":
                return await self._eval_agendar(node, env)
            return await self.eval_call(node.nome, node.args, node.kwargs, env, node.line)

        if isinstance(node, ast.UnaryOp):
            if node.op == "nao":
                return not truthy(await self.eval_expr(node.expr, env))
            if node.op == "-":
                v = await self.eval_expr(node.expr, env)
                if not isinstance(v, (int, float)):
                    raise CrystalCodesRuntimeError("'-' só funciona com números", node.line)
                return -v

        if isinstance(node, ast.BinOp):
            return await self._eval_binop(node, env)

        raise CrystalCodesRuntimeError(f"nó de expressão não suportado: {type(node).__name__}", 0)

    async def _eval_binop(self, node: ast.BinOp, env: Environment):
        if node.op == "e":
            esq = await self.eval_expr(node.esq, env)
            if not truthy(esq):
                return False
            return truthy(await self.eval_expr(node.dire, env))
        if node.op == "ou":
            esq = await self.eval_expr(node.esq, env)
            if truthy(esq):
                return True
            return truthy(await self.eval_expr(node.dire, env))

        esq = await self.eval_expr(node.esq, env)
        dire = await self.eval_expr(node.dire, env)

        try:
            if node.op == "+":
                if isinstance(esq, str) or isinstance(dire, str):
                    return cc_str(esq) + cc_str(dire)
                if isinstance(esq, list) and isinstance(dire, list):
                    return esq + dire
                return esq + dire
            if node.op == "-":
                return esq - dire
            if node.op == "*":
                return esq * dire
            if node.op == "/":
                if dire == 0:
                    raise CrystalCodesRuntimeError("divisão por zero", node.line)
                return esq / dire
            if node.op == "%":
                if dire == 0:
                    raise CrystalCodesRuntimeError("divisão por zero", node.line)
                return esq % dire
            if node.op == "==":
                return esq == dire
            if node.op == "!=":
                return esq != dire
            if node.op == ">":
                return esq > dire
            if node.op == "<":
                return esq < dire
            if node.op == ">=":
                return esq >= dire
            if node.op == "<=":
                return esq <= dire
        except CrystalCodesRuntimeError:
            raise
        except TypeError:
            raise CrystalCodesRuntimeError(
                f"não é possível usar '{node.op}' entre esses tipos de valor", node.line,
            )

        raise CrystalCodesRuntimeError(f"operador desconhecido: {node.op}", node.line)

    # ── statements ────────────────────────────────────────────────────────

    async def exec_block(self, stmts: list, env: Environment):
        for stmt in stmts:
            await self.exec_stmt(stmt, env)

    async def exec_stmt(self, node, env: Environment):
        if isinstance(node, ast.VarDecl):
            env.define(node.nome, await self.eval_expr(node.expr, env))
            return

        if isinstance(node, ast.Assign):
            value = await self.eval_expr(node.expr, env)
            env.set_existing(node.nome, value)
            if node.nome in self.global_env.vars:
                self.dirty_globals.add(node.nome)
            return

        if isinstance(node, ast.IfStmt):
            for cond, corpo in node.ramos:
                if cond is None or truthy(await self.eval_expr(cond, env)):
                    await self.exec_block(corpo, Environment(parent=env))
                    return
            return

        if isinstance(node, ast.RepeatStmt):
            n = await self.eval_expr(node.quantidade, env)
            if isinstance(n, bool) or not isinstance(n, (int, float)):
                raise CrystalCodesRuntimeError("'repetir' precisa de um número de vezes", node.line)
            n = int(min(max(n, 0), MAX_ITERACOES_LOOP))
            for _ in range(n):
                await self.checar_orcamento(node.line)
                await self.exec_block(node.corpo, Environment(parent=env))
            return

        if isinstance(node, ast.ForEachStmt):
            iteravel = await self.eval_expr(node.iteravel, env)
            if not isinstance(iteravel, list):
                raise CrystalCodesRuntimeError("'para cada ... em ...' precisa de uma lista", node.line)
            for item in iteravel[:MAX_ITERACOES_LOOP]:
                await self.checar_orcamento(node.line)
                child = Environment(parent=env)
                child.define(node.var_nome, item)
                await self.exec_block(node.corpo, child)
            return

        if isinstance(node, ast.WhileStmt):
            count = 0
            while truthy(await self.eval_expr(node.condicao, env)):
                count += 1
                if count > MAX_ITERACOES_LOOP:
                    raise CrystalCodesRuntimeError(
                        "'enquanto' excedeu o limite de iterações (possível loop infinito)", node.line,
                    )
                await self.checar_orcamento(node.line)
                await self.exec_block(node.corpo, Environment(parent=env))
            return

        if isinstance(node, ast.ReturnStmt):
            value = await self.eval_expr(node.expr, env) if node.expr is not None else None
            raise ReturnSignal(value)

        if isinstance(node, ast.LapidarCall):
            args, kwargs = await self._eval_args(node.args, node.kwargs, env)
            await self.call_lapidar(node.nome, args, node.line, kwargs)
            return

        if isinstance(node, ast.ExprStmt):
            await self.eval_expr(node.expr, env)
            return

        raise CrystalCodesRuntimeError(f"statement não suportado: {type(node).__name__}", 0)

    # ── pontos de entrada ────────────────────────────────────────────────

    async def run_quando(self, decl: ast.QuandoDecl, valores: list):
        env = Environment(parent=self.global_env)
        for i, pname in enumerate(decl.parametros):
            env.define(pname, valores[i] if i < len(valores) else None)
        try:
            await self.exec_block(decl.corpo, env)
        except ReturnSignal:
            pass

    async def run_comando(self, decl: ast.ComandoDecl, ctx_obj, valores_parametros: list, responder):
        self._responder = responder
        env = Environment(parent=self.global_env)
        nomes = decl.executar_params or ["ctx"]
        env.define(nomes[0], ctx_obj)
        for i, pname in enumerate(nomes[1:]):
            env.define(pname, valores_parametros[i] if i < len(valores_parametros) else None)
        try:
            await self.exec_block(decl.corpo, env)
        except ReturnSignal:
            pass
