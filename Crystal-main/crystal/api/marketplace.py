"""
Crystal Marketplace — biblioteca de templates instaláveis (serviço `api`).

Um template é um conjunto de "steps" (configurar boas-vindas, enviar um embed,
criar um projeto do Crystal Flow, subir um arquivo .cc...). Instalar = rodar os
steps no servidor do usuário, chamando as MESMAS rotas internas que a dashboard
já usa (assim toda validação/limite/log existente continua valendo) e guardar o
que foi criado para poder desinstalar depois.

Registrado no final de app.py:  `marketplace.register(app, ...)`.
"""
from __future__ import annotations

import copy
import json
import re
import time
from urllib.parse import quote

import requests as http_requests
from flask import jsonify, request

from db import (
    marketplace_templates, marketplace_installs, crystal_flow_projects, crystal_codes_files,
    mensagens_auto, custom_commands,
)
from marketplace_seed import TEMPLATES, CATEGORIAS, TIPOS
from verif_util import normalizar_mensagem, _embed_rest, _bloco_rest, _cor_int

OPS = ("config", "mensagem", "automsg", "comando", "ticket_painel", "flow", "cc")
TIPOS_VAR = ("channel", "role", "text", "number")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,60}$")
TEXTO_PROIBIDO = re.compile(r'["\\\n\r\x00-\x08\x0b\x0c\x0e-\x1f]')
MAX_STEPS = 20
MAX_TEMPLATE_BYTES = 300_000
VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
OP_NOME = {"config": "Configuração", "mensagem": "Mensagem enviada", "automsg": "Mensagem automática",
           "comando": "Comando personalizado", "ticket_painel": "Painel de tickets", "flow": "Projeto do Crystal Flow",
           "cc": "Arquivo Crystal Codes"}
SECAO_NOME = {"welcome": "Boas-vindas", "leave": "Saída de membros", "xp": "Sistema de XP", "logs": "Logs de moderação",
              "starboard": "Starboard", "autorole": "Cargo automático", "tickets": "Tickets", "geral": "Geral",
              "parcerias": "Parcerias", "verificacao": "Verificação"}


class Erro(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


# ───────────────────────────── validação de template ─────────────────────────

def validar_template(t: dict) -> str | None:
    """Devolve uma mensagem de erro, ou None se o template está ok."""
    if not isinstance(t, dict):
        return "Template inválido."
    if not SLUG_RE.match(str(t.get("slug") or "")):
        return "Slug inválido (minúsculas, números e hífen; 3 a 61 caracteres)."
    nome = str(t.get("nome") or "").strip()
    if not (2 <= len(nome) <= 60):
        return "O nome precisa ter entre 2 e 60 caracteres."
    if t.get("categoria") not in CATEGORIAS:
        return "Categoria inválida."
    if t.get("tipo") not in TIPOS:
        return "Tipo inválido."
    if not str(t.get("descricao") or "").strip():
        return "Escreva uma descrição curta."
    steps = t.get("steps")
    if not isinstance(steps, list) or not (1 <= len(steps) <= MAX_STEPS):
        return f"O template precisa de 1 a {MAX_STEPS} steps."
    if len(json.dumps(t, ensure_ascii=False).encode("utf-8")) > MAX_TEMPLATE_BYTES:
        return "Template grande demais."
    chaves = set()
    for v in t.get("vars") or []:
        if not isinstance(v, dict) or not re.match(r"^[a-zA-Z0-9_]{1,30}$", str(v.get("key") or "")):
            return "Variável com chave inválida."
        if v.get("tipo") not in TIPOS_VAR:
            return f"Tipo de variável inválido em '{v.get('key')}'."
        chaves.add(v["key"])
    usadas = set(VAR_RE.findall(json.dumps(steps, ensure_ascii=False)))
    if usadas - chaves:
        return "Os steps usam variáveis não declaradas: " + ", ".join(sorted(usadas - chaves))
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict) or s.get("op") not in OPS:
            return f"Step {i}: operação inválida."
        op = s["op"]
        if op == "flow":
            try:
                from crystalflow import spec as _spec
                erros = _spec.validar_workspace(s.get("workspace"))
            except Exception:
                erros = []
            if erros:
                return f"Step {i} (flow): " + "; ".join(erros[:2])
            if not re.match(r"^[\w\- ]{1,40}$", str(s.get("name") or ""), re.U):
                return f"Step {i}: nome do flow inválido."
        if op == "cc" and not re.match(r"^[\w\-]{1,70}\.cc$", str(s.get("name") or "")):
            return f"Step {i}: nome do arquivo .cc inválido."
        if op == "config" and s.get("section") not in SECAO_NOME:
            return f"Step {i}: seção de configuração inválida."
        if op == "mensagem":
            _, err = normalizar_mensagem(s.get("dados"))
            if err:
                return f"Step {i}: {err}"
    return None


ABA_SECAO = {"welcome": "welcome", "leave": "leave", "xp": "xp", "logs": "logs", "starboard": "starboard",
             "autorole": "autorole", "tickets": "tickets", "geral": "geral", "parcerias": "parcerias", "verificacao": "verificacao"}
ABA_OP = {"automsg": "automsg", "comando": "comandos", "ticket_painel": "tickets", "flow": "crystalflow", "cc": "crystalcodes"}


def _aba(steps) -> str | None:
    """Aba da dashboard onde o usuário edita o que foi instalado (primeiro step que tem aba)."""
    for s in steps:
        a = ABA_SECAO.get(s.get("section")) if s["op"] == "config" else ABA_OP.get(s["op"])
        if a:
            return a
    return None


def _preview(steps) -> list:
    """Até 3 prévias visuais (embed/container/botões) para o modal do site. Ignora o que tem {{variável}}."""
    out = []
    for s in steps:
        op = s["op"]
        try:
            if op == "mensagem":
                d = s.get("dados") or {}
                for e in (d.get("embeds") or [])[:2]:
                    out.append({"tipo": "embed", "embed": e})
                for c in (d.get("containers") or [])[:2]:
                    out.append({"tipo": "container", "container": c})
            elif op == "config" and s.get("section") in ("welcome", "leave", "xp"):
                dd = s.get("data") or {}
                if dd.get("mode") == "embed" and dd.get("embed"):
                    out.append({"tipo": "embed", "embed": dd["embed"], "rotulo": SECAO_NOME.get(s["section"])})
            elif op == "ticket_painel":
                out.append({"tipo": "embed", "embed": s.get("panel_embed") or {},
                            "botoes": [(b.get("emoji", "") + " " + b.get("label", "")).strip() for b in (s.get("buttons") or s.get("select_options") or [])][:6],
                            "menu": s.get("panel_type") == "select"})
            elif op in ("automsg", "comando") and (s.get("embed") or {}).get("description"):
                out.append({"tipo": "embed", "embed": s["embed"], "texto": s.get("texto") or s.get("text") or "",
                            "botoes": [b.get("label", "") for b in (s.get("buttons") or [])]})
        except Exception:
            continue
        if len(out) >= 3:
            break
    return out[:3]


def _publico(d: dict, guild_id=None, instalados=None) -> dict:
    """Versão do template segura para mostrar ao usuário (sem os steps crus)."""
    resumo = []
    for s in d.get("steps", []):
        nome = OP_NOME.get(s["op"], s["op"])
        if s["op"] == "config":
            nome = f"Configuração: {SECAO_NOME.get(s.get('section'), s.get('section'))}"
        elif s["op"] in ("flow", "cc", "automsg", "comando"):
            nome += f" «{s.get('name') or s.get('nome')}»"
        resumo.append(nome)
    out = {
        "slug": d["slug"], "nome": d["nome"], "autor": d.get("autor", "Crystal Dev"), "categoria": d.get("categoria"),
        "tipo": d.get("tipo"), "icone": d.get("icone", "📦"), "premium": bool(d.get("premium")),
        "descricao": d.get("descricao", ""), "detalhes": d.get("detalhes", ""), "tags": d.get("tags", []),
        "versao": d.get("versao", 1), "instalacoes": d.get("instalacoes", 0), "vars": d.get("vars", []), "resumo": resumo,
        "aba": _aba(d.get("steps", [])), "preview": _preview(d.get("steps", [])),
    }
    if instalados is not None:
        inst = instalados.get(d["slug"])
        out["instalado"] = bool(inst)
        out["instalado_versao"] = (inst or {}).get("versao")
        out["instalado_em"] = (inst or {}).get("instalado_em")
    return out


# ───────────────────────────── seed ──────────────────────────────────────────

def seed():
    """Garante que os templates oficiais existam (e atualiza os que não foram editados no admin)."""
    for t in TEMPLATES:
        err = validar_template(t)
        if err:
            print(f"[marketplace] template '{t.get('slug')}' inválido no seed: {err}", flush=True)
            continue
        atual = marketplace_templates.find_one({"slug": t["slug"]})
        base = {**t, "versao": t.get("versao", 1), "origem": "seed"}
        if not atual:
            marketplace_templates.insert_one({**base, "publicado": True, "premium": bool(t.get("premium")),
                                              "instalacoes": 0, "criado_em": int(time.time()), "atualizado_em": int(time.time())})
        elif atual.get("origem") == "seed" and not atual.get("editado_admin") and atual.get("versao", 0) < base["versao"]:
            marketplace_templates.update_one({"_id": atual["_id"]}, {"$set": {**base, "atualizado_em": int(time.time())}})


# ───────────────────────────── instalação ────────────────────────────────────

def _subst(obj, valores: dict):
    """Troca {{chave}} em todo o JSON. Se a string for SÓ o placeholder, mantém o tipo (int)."""
    if isinstance(obj, str):
        m = VAR_RE.fullmatch(obj.strip())
        if m:
            return valores.get(m.group(1))
        return VAR_RE.sub(lambda mm: str(valores.get(mm.group(1)) if valores.get(mm.group(1)) is not None else ""), obj)
    if isinstance(obj, list):
        return [x for x in (_subst(i, valores) for i in obj) if x is not None]
    if isinstance(obj, dict):
        return {k: _subst(v, valores) for k, v in obj.items()}
    return obj


def register(app, *, require_internal_key, is_guild_premium, bot_headers, discord_api, internal_key,
             registrar_log, dash_user):
    cliente = app.test_client()

    def chamar(metodo, caminho, corpo=None, user=None):
        """Chama uma rota interna da própria API (reaproveita toda a validação existente)."""
        hdr = {"X-Internal-Key": internal_key} if internal_key else {}
        corpo = dict(corpo or {})
        if user:
            corpo["_user_id"], corpo["_user_name"] = user
        r = cliente.open(caminho, method=metodo, json=corpo if metodo in ("POST", "PUT") else None, headers=hdr)
        try:
            j = r.get_json(silent=True) or {}
        except Exception:
            j = {}
        return r.status_code, j

    def guild_info(guild_id):
        ch = http_requests.get(f"{discord_api}/guilds/{guild_id}/channels", headers=bot_headers(), timeout=8)
        rr = http_requests.get(f"{discord_api}/guilds/{guild_id}/roles", headers=bot_headers(), timeout=8)
        if ch.status_code != 200 or rr.status_code != 200:
            raise Erro("Não consegui ler os canais/cargos do servidor. O bot está nele?", 502)
        return {c["id"]: c for c in ch.json()}, {r["id"] for r in rr.json()}

    def resolver_vars(t, enviados, guild_id):
        canais, cargos = None, None
        valores = {}
        for v in t.get("vars", []):
            k, tipo = v["key"], v["tipo"]
            bruto = enviados.get(k)
            if bruto in (None, ""):
                bruto = v.get("default")
            if bruto in (None, ""):
                if v.get("obrigatorio", True):
                    raise Erro(f"Preencha: {v.get('label') or k}.")
                valores[k] = None
                continue
            if tipo in ("channel", "role"):
                sid = str(bruto).strip()
                if not sid.isdigit():
                    raise Erro(f"Valor inválido em «{v.get('label') or k}».")
                if tipo == "channel":
                    if canais is None:
                        canais, cargos = guild_info(guild_id)
                    c = canais.get(sid)
                    if not c or c.get("type") not in (0, 5):
                        raise Erro(f"«{v.get('label') or k}»: escolha um canal de texto deste servidor.")
                else:
                    if cargos is None:
                        canais, cargos = guild_info(guild_id)
                    if sid not in cargos:
                        raise Erro(f"«{v.get('label') or k}»: cargo não encontrado neste servidor.")
                valores[k] = int(sid)
            elif tipo == "number":
                try:
                    n = int(float(bruto))
                except (TypeError, ValueError):
                    raise Erro(f"«{v.get('label') or k}» precisa ser um número.")
                lo, hi = int(v.get("min", 1)), int(v.get("max", 100000))
                if not lo <= n <= hi:
                    raise Erro(f"«{v.get('label') or k}» deve ficar entre {lo} e {hi}.")
                valores[k] = n
            else:
                s = str(bruto).strip()
                if len(s) > 200 or TEXTO_PROIBIDO.search(s):
                    raise Erro(f"«{v.get('label') or k}» tem caracteres não permitidos (aspas, barra invertida ou quebra de linha).")
                valores[k] = s
        return valores

    def nome_livre(base, existe, proprios, sep="-", limite=40):
        if base in proprios or not existe(base):
            return base
        for i in range(2, 50):
            cand = f"{base[:limite - 4]}{sep}{i}"
            if cand in proprios or not existe(cand):
                return cand
        raise Erro("Não achei um nome livre para o item.")

    def executar_step(s, guild_id, user, proprios):
        """Roda um step. Devolve (descricao, artefato|None, aviso|None). Levanta Erro."""
        op = s["op"]
        if op == "config":
            st, j = chamar("POST", f"/internal/guild/{guild_id}/config/save", {"section": s["section"], **(s.get("data") or {})}, user)
            if st != 200 or j.get("ok") is False:
                raise Erro(j.get("error") or f"Falha ao configurar {SECAO_NOME.get(s['section'])}.")
            return f"{SECAO_NOME.get(s['section'])} configurado", None, None
        if op == "mensagem":
            canal = s.get("canal")
            if not canal:
                raise Erro("Canal da mensagem não definido.")
            msg, err = normalizar_mensagem(s["dados"])
            if err:
                raise Erro(err)
            if msg["tipo"] == "container":
                comps = []
                for c in msg["containers"][:3]:
                    filhos = [x for x in (_bloco_rest(b) for b in c.get("blocks", [])) if x]
                    if filhos:
                        comps.append({"type": 17, "accent_color": _cor_int(c.get("accent_color")), "components": filhos[:39]})
                payload = {"flags": 1 << 15, "components": comps}
            else:
                payload = {"embeds": [_embed_rest(e) for e in msg["embeds"][:3]]}
            r = http_requests.post(f"{discord_api}/channels/{canal}/messages", headers=bot_headers(), json=payload, timeout=10)
            if r.status_code not in (200, 201):
                raise Erro("O Discord recusou o envio (o bot tem permissão nesse canal?).")
            return "Mensagem enviada", {"op": "mensagem", "canal": canal, "message_id": r.json().get("id")}, None
        if op == "automsg":
            existe = lambda n: mensagens_auto.find_one({"guild_id": guild_id, "nome": n}) is not None
            nome = nome_livre(s["nome"], existe, proprios.get("automsg", set()), " ", 100)
            body = {k: v for k, v in s.items() if k != "op"}
            body["nome"] = nome
            body["original"] = nome if nome in proprios.get("automsg", set()) else ""
            st, j = chamar("POST", f"/internal/guild/{guild_id}/x/automsgs", body, user)
            if st != 200:
                raise Erro(j.get("error") or "Falha ao criar a mensagem automática.")
            return f"Mensagem automática «{nome}» criada", {"op": "automsg", "nome": nome}, None
        if op == "comando":
            nome = s["name"]
            if custom_commands.find_one({"guild_id": guild_id, "name": nome}) and nome not in proprios.get("comando", set()):
                raise Erro(f"Já existe um comando chamado «{nome}» — apague ou renomeie o seu antes de instalar.")
            body = {k: v for k, v in s.items() if k != "op"}
            st, j = chamar("POST", f"/internal/guild/{guild_id}/custom-commands", body, user)
            if st != 200 or j.get("ok") is False:
                raise Erro(j.get("error") or "Falha ao criar o comando.")
            return f"Comando «{nome}» criado", {"op": "comando", "name": nome}, None
        if op == "ticket_painel":
            body = {k: v for k, v in s.items() if k != "op"}
            st, j = chamar("POST", f"/internal/guild/{guild_id}/tickets/paineis", body, user)
            if st != 200 or j.get("ok") is False:
                raise Erro(j.get("error") or "Falha ao enviar o painel de tickets.")
            return "Painel de tickets enviado", {"op": "ticket_painel", "id": j.get("id")}, None
        if op == "flow":
            existe = lambda n: crystal_flow_projects.find_one({"guild_id": guild_id, "name": n}) is not None
            nome = nome_livre(s["name"], existe, proprios.get("flow", set()))
            st, j = chamar("POST", f"/internal/guild/{guild_id}/x/flow/projects/{quote(nome)}",
                           {"workspace": s["workspace"], "enabled": True}, user)
            if st != 200:
                raise Erro(j.get("error") or "Falha ao criar o projeto do Flow.")
            return f"Projeto do Flow «{nome}» criado e ligado", {"op": "flow", "name": nome}, None
        if op == "cc":
            existe = lambda n: crystal_codes_files.find_one({"guild_id": guild_id, "name": n}) is not None
            base = s["name"][:-3]
            nome = nome_livre(base, existe, {n[:-3] for n in proprios.get("cc", set())}, "-", 70) + ".cc"
            st, j = chamar("POST", f"/internal/guild/{guild_id}/crystal-codes/files/{quote(nome)}/save", {"content": s["content"]}, user)
            if st != 200 or j.get("ok") is False:
                raise Erro(j.get("error") or "Falha ao criar o arquivo .cc.")
            return f"Arquivo «{nome}» criado", {"op": "cc", "name": nome}, \
                "Para o código rodar, a Crystal Codes precisa estar ligada e ter um token (aba 💠 Crystal Codes)."
        raise Erro("Operação desconhecida.")

    def desfazer(guild_id, art):
        op = art.get("op")
        try:
            if op == "flow":
                chamar("DELETE", f"/internal/guild/{guild_id}/x/flow/projects/{quote(art['name'])}")
            elif op == "cc":
                chamar("DELETE", f"/internal/guild/{guild_id}/crystal-codes/files/{quote(art['name'])}")
            elif op == "automsg":
                chamar("DELETE", f"/internal/guild/{guild_id}/x/automsgs/{quote(art['nome'])}")
            elif op == "comando":
                chamar("DELETE", f"/internal/guild/{guild_id}/custom-commands/{quote(art['name'])}")
            elif op == "ticket_painel" and art.get("id"):
                chamar("DELETE", f"/internal/guild/{guild_id}/tickets/paineis/{art['id']}")
            elif op == "mensagem" and art.get("message_id"):
                http_requests.delete(f"{discord_api}/channels/{art['canal']}/messages/{art['message_id']}", headers=bot_headers(), timeout=8)
            else:
                return False
            return True
        except Exception:
            return False

    # ── rotas públicas (via site) ──────────────────────────────────────────────

    @app.route("/internal/marketplace/templates", methods=["GET"])
    @require_internal_key
    def mkt_list():
        filtro = {"publicado": True}
        if request.args.get("categoria") in CATEGORIAS:
            filtro["categoria"] = request.args["categoria"]
        if request.args.get("tipo") in TIPOS:
            filtro["tipo"] = request.args["tipo"]
        q = (request.args.get("q") or "").strip().lower()
        docs = list(marketplace_templates.find(filtro).sort([("instalacoes", -1), ("nome", 1)]))
        if q:
            docs = [d for d in docs if q in " ".join([d["nome"], d.get("descricao", ""), " ".join(d.get("tags", []))]).lower()]
        instalados = None
        gid = request.args.get("guild_id")
        if gid and gid.isdigit():
            instalados = {i["slug"]: i for i in marketplace_installs.find({"guild_id": int(gid)})}
        return jsonify({"templates": [_publico(d, None, instalados) for d in docs],
                        "categorias": CATEGORIAS, "tipos": TIPOS})

    @app.route("/internal/marketplace/templates/<slug>", methods=["GET"])
    @require_internal_key
    def mkt_get(slug):
        d = marketplace_templates.find_one({"slug": slug, "publicado": True})
        if not d:
            return jsonify({"error": "Template não encontrado."}), 404
        return jsonify({"template": _publico(d)})

    @app.route("/internal/guild/<int:guild_id>/marketplace/installed", methods=["GET"])
    @require_internal_key
    def mkt_installed(guild_id):
        docs = list(marketplace_installs.find({"guild_id": guild_id}))
        return jsonify({"instalados": [{"slug": d["slug"], "versao": d.get("versao"), "instalado_em": d.get("instalado_em"),
                                        "instalado_por": d.get("instalado_por_nome")} for d in docs]})

    @app.route("/internal/guild/<int:guild_id>/marketplace/install/<slug>", methods=["POST"])
    @require_internal_key
    def mkt_install(guild_id, slug):
        data = request.get_json(force=True, silent=True) or {}
        uid, uname = dash_user(data)
        user = (uid, uname)
        t = marketplace_templates.find_one({"slug": slug, "publicado": True})
        if not t:
            return jsonify({"ok": False, "error": "Template não encontrado."}), 404
        if t.get("premium") and not is_guild_premium(guild_id):
            return jsonify({"ok": False, "error": "Este template é exclusivo de servidores com Premium."}), 403
        try:
            valores = resolver_vars(t, data.get("vars") or {}, guild_id)
        except Erro as e:
            return jsonify({"ok": False, "error": str(e)}), e.status
        steps = _subst(copy.deepcopy(t["steps"]), valores)

        anterior = marketplace_installs.find_one({"guild_id": guild_id, "slug": slug})
        proprios: dict[str, set] = {}
        for a in (anterior or {}).get("artefatos", []):
            nome = a.get("name") or a.get("nome")
            if nome:
                proprios.setdefault(a["op"], set()).add(nome)

        relatorio, artefatos, avisos = [], [], []
        for s in steps:
            try:
                desc, art, aviso = executar_step(s, guild_id, user, proprios)
                relatorio.append({"ok": True, "texto": desc})
                if art:
                    artefatos.append(art)
                if aviso and aviso not in avisos:
                    avisos.append(aviso)
            except Erro as e:
                relatorio.append({"ok": False, "texto": str(e)})
            except Exception as e:  # nunca derruba a instalação inteira por um step
                relatorio.append({"ok": False, "texto": f"Erro inesperado: {type(e).__name__}"})

        ok_n = sum(1 for r in relatorio if r["ok"])
        if ok_n:
            # itens da instalação anterior que não foram recriados são apagados
            novos = {(a["op"], a.get("name") or a.get("nome") or a.get("message_id")) for a in artefatos}
            for a in (anterior or {}).get("artefatos", []):
                if a["op"] in ("flow", "cc", "automsg", "comando") and (a["op"], a.get("name") or a.get("nome")) not in novos:
                    desfazer(guild_id, a)
            marketplace_installs.update_one(
                {"guild_id": guild_id, "slug": slug},
                {"$set": {"versao": t.get("versao", 1), "vars": {k: v for k, v in valores.items() if v is not None},
                          "artefatos": artefatos, "instalado_em": int(time.time()),
                          "instalado_por": uid, "instalado_por_nome": uname}}, upsert=True)
            if not anterior:
                marketplace_templates.update_one({"_id": t["_id"]}, {"$inc": {"instalacoes": 1}})
            registrar_log("marketplace", uname, uid, f'instalou o template "{t["nome"]}"', guild_id)
        total = len(relatorio)
        return jsonify({"ok": ok_n > 0, "parcial": 0 < ok_n < total, "relatorio": relatorio, "avisos": avisos,
                        "error": None if ok_n else "Nenhuma etapa foi concluída: " + (relatorio[0]["texto"] if relatorio else "")}), \
            (200 if ok_n else 400)

    @app.route("/internal/guild/<int:guild_id>/marketplace/uninstall/<slug>", methods=["POST"])
    @require_internal_key
    def mkt_uninstall(guild_id, slug):
        data = request.get_json(force=True, silent=True) or {}
        uid, uname = dash_user(data)
        inst = marketplace_installs.find_one({"guild_id": guild_id, "slug": slug})
        if not inst:
            return jsonify({"ok": False, "error": "Esse template não está instalado."}), 404
        removidos = sum(1 for a in inst.get("artefatos", []) if desfazer(guild_id, a))
        marketplace_installs.delete_one({"_id": inst["_id"]})
        t = marketplace_templates.find_one({"slug": slug})
        registrar_log("marketplace", uname, uid, f'desinstalou o template "{(t or {}).get("nome", slug)}"', guild_id)
        return jsonify({"ok": True, "removidos": removidos,
                        "aviso": "As configurações nativas (boas-vindas, XP, logs…) continuam como estão — edite-as na dashboard."})

    # ── rotas do admin (admin.crystalbot.xyz) ──────────────────────────────────

    @app.route("/internal/admin/marketplace/templates", methods=["GET"])
    @require_internal_key
    def admin_mkt_list():
        docs = list(marketplace_templates.find({}).sort([("categoria", 1), ("nome", 1)]))
        return jsonify({"templates": [{
            "slug": d["slug"], "nome": d["nome"], "tipo": d.get("tipo"), "categoria": d.get("categoria"), "icone": d.get("icone"),
            "publicado": bool(d.get("publicado")), "premium": bool(d.get("premium")), "origem": d.get("origem", "admin"),
            "versao": d.get("versao", 1), "instalacoes": d.get("instalacoes", 0), "atualizado_em": d.get("atualizado_em", 0),
        } for d in docs], "categorias": CATEGORIAS, "tipos": TIPOS})

    @app.route("/internal/admin/marketplace/templates/<slug>", methods=["GET"])
    @require_internal_key
    def admin_mkt_get(slug):
        d = marketplace_templates.find_one({"slug": slug}, {"_id": 0})
        if not d:
            return jsonify({"error": "Template não encontrado."}), 404
        return jsonify({"template": d})

    @app.route("/internal/admin/marketplace/templates", methods=["POST"])
    @require_internal_key
    def admin_mkt_save():
        data = request.get_json(force=True, silent=True) or {}
        t = data.get("template")
        err = validar_template(t)
        if err:
            return jsonify({"error": err}), 400
        existente = marketplace_templates.find_one({"slug": t["slug"]})
        doc = {k: t[k] for k in ("slug", "nome", "categoria", "tipo", "descricao", "steps") if k in t}
        doc.update({
            "autor": str(t.get("autor") or "Crystal Dev")[:40], "icone": str(t.get("icone") or "📦")[:8],
            "detalhes": str(t.get("detalhes") or "")[:3000], "tags": [str(x)[:24] for x in (t.get("tags") or [])][:10],
            "vars": t.get("vars") or [], "premium": bool(t.get("premium")), "publicado": bool(t.get("publicado", True)),
            "versao": max(1, int(t.get("versao") or 1)), "atualizado_em": int(time.time()), "editado_admin": True,
        })
        if existente:
            marketplace_templates.update_one({"_id": existente["_id"]}, {"$set": doc})
        else:
            marketplace_templates.insert_one({**doc, "origem": "admin", "instalacoes": 0, "criado_em": int(time.time())})
        return jsonify({"ok": True})

    @app.route("/internal/admin/marketplace/templates/<slug>/publicar", methods=["POST"])
    @require_internal_key
    def admin_mkt_publish(slug):
        data = request.get_json(force=True, silent=True) or {}
        r = marketplace_templates.update_one({"slug": slug}, {"$set": {"publicado": bool(data.get("publicado"))}})
        return jsonify({"ok": bool(r.matched_count)})

    @app.route("/internal/admin/marketplace/templates/<slug>", methods=["DELETE"])
    @require_internal_key
    def admin_mkt_delete(slug):
        r = marketplace_templates.delete_one({"slug": slug})
        return jsonify({"ok": bool(r.deleted_count)})

    try:
        seed()
    except Exception as e:  # banco fora do ar não pode impedir a API de subir
        print(f"[marketplace] seed falhou: {e!r}", flush=True)
