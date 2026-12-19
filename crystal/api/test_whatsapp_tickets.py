"""Testes do whatsapp_tickets (Mongo em memória + WhatsApp falso). Rode: python3 test_whatsapp_tickets.py"""
import hashlib, hmac, json, os, sys, types
import mongomock
os.environ.update(WA_PHONE_NUMBER_ID="123", WA_ACCESS_TOKEN="tok", WA_VERIFY_TOKEN="vt", WA_APP_SECRET="segredo",
                  WA_ADMIN_NUMBERS="5511900000001, 5511900000002", WA_PUBLIC_BASE="https://api.crystalbot.xyz")
fake_db = types.ModuleType("db"); fake_db.db = mongomock.MongoClient()["crystal"]; sys.modules["db"] = fake_db
sys.path.insert(0, os.path.dirname(__file__))
import whatsapp_tickets as W
from flask import Flask

enviados = []     # (tipo, para, conteudo)
W._wa_enviar = lambda p: (enviados.append((p["type"], p["to"], p)) or (True, "ok"))
W.wa_documento = lambda para, nome, c, leg: (enviados.append(("doc", para, c)) or (True, "ok"))
W._avisar_discord = lambda t: None
app = Flask(__name__); W.register(app); c = app.test_client()
ok = falhas = 0
def check(n, cond):
    global ok, falhas
    if cond: ok += 1; print("PASS", n)
    else: falhas += 1; print("FAIL", n)

def hook(msg, nome="Ana", assinar=True, sig=None):
    corpo = json.dumps({"entry": [{"changes": [{"value": {"contacts": [{"wa_id": msg["from"], "profile": {"name": nome}}], "messages": [msg]}}]}]}).encode()
    h = {"X-Hub-Signature-256": sig or "sha256=" + hmac.new(b"segredo", corpo, hashlib.sha256).hexdigest()} if assinar else {}
    return c.post("/whatsapp/webhook", data=corpo, headers=h, content_type="application/json")

# verificação do webhook
check("verify ok", c.get("/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=vt&hub.challenge=777").data == b"777")
check("verify token errado", c.get("/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=x&hub.challenge=1").status_code == 403)
# assinatura
check("sem assinatura => 403", hook({"from": "5511988887777", "id": "w0", "type": "text", "text": {"body": "oi"}}, assinar=False).status_code == 403)
check("assinatura errada => 403", hook({"from": "5511988887777", "id": "w0", "type": "text", "text": {"body": "oi"}}, sig="sha256=00").status_code == 403)
check("nada enviado por webhook inválido", enviados == [])

# 1) primeira mensagem => boas-vindas com botão
U = "5511988887777"
check("webhook 200", hook({"from": U, "id": "w1", "type": "text", "text": {"body": "oi"}}).status_code == 200)
b = [e for e in enviados if e[0] == "interactive"]
check("boas-vindas com botão 'Abrir atendimento'", len(b) == 1 and b[0][2]["interactive"]["action"]["buttons"][0]["reply"]["title"] == "Abrir atendimento"
      and "Seja bem-vindo ao canal da Crystal ★!" in b[0][2]["interactive"]["body"]["text"])
# repetido (retry da Meta) e nova msg dentro de 6 h não repetem
hook({"from": U, "id": "w1", "type": "text", "text": {"body": "oi"}}); hook({"from": U, "id": "w2", "type": "text", "text": {"body": "alguem?"}})
check("não repete boas-vindas / dedup", len([e for e in enviados if e[0] == "interactive"]) == 1)

# 2) clicar no botão abre o ticket
enviados.clear()
hook({"from": U, "id": "w3", "type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": "abrir_atendimento", "title": "Abrir atendimento"}}})
tk = W._tickets().find_one({"phone": U})
check("ticket criado", tk and tk["status"] == "open" and len(tk["_id"]) == 24 and tk["name"] == "Ana")
link = f"https://api.crystalbot.xyz/whatsapp/tickets/{tk['_id']}"
para_user = [e for e in enviados if e[1] == U and e[0] == "text"]
check("usuário recebe o link do ticket", para_user and link in para_user[0][2]["text"]["body"])
adm_msgs = [e for e in enviados if e[1] in ("5511900000001", "5511900000002")]
check("os 2 admins são avisados com link próprio (?adm=)", len(adm_msgs) == 2 and all("?adm=" in e[2]["text"]["body"] for e in adm_msgs)
      and adm_msgs[0][2]["text"]["body"] != adm_msgs[1][2]["text"]["body"])
# digitar "abrir atendimento" de novo não duplica
enviados.clear(); hook({"from": U, "id": "w4", "type": "text", "text": {"body": " Abrir   Atendimento "}})
check("não duplica ticket aberto", W._tickets().count_documents({"phone": U}) == 1 and not [e for e in enviados if e[1] != U])

# 3) página: criador (link puro), admin (token), estranho
tid = tk["_id"]; tokA = W._token_admin(tid, "5511900000001")
check("página do criador", c.get(f"/whatsapp/tickets/{tid}").status_code == 200)
check("página admin", c.get(f"/whatsapp/tickets/{tid}?adm={tokA}").status_code == 200)
check("token de admin inválido => 404", c.get(f"/whatsapp/tickets/{tid}?adm=abc").status_code == 404)
check("id inexistente => 404", c.get("/whatsapp/tickets/" + "0" * 24).status_code == 404)
check("id fora do formato => 404", c.get("/whatsapp/tickets/../../etc").status_code == 404)
check("token de outro ticket não vale", c.get(f"/whatsapp/tickets/{tid}?adm={W._token_admin('f'*24, '5511900000001')}").status_code == 404)

# 4) conversa
r = c.post(f"/whatsapp/tickets/{tid}/messages", json={"text": "<b>oi</b> preciso de ajuda"})
check("criador envia pelo site", r.status_code == 200)
enviados.clear()
r = c.post(f"/whatsapp/tickets/{tid}/messages?adm={tokA}", json={"text": "Olá! Como posso ajudar?"})
check("admin responde", r.status_code == 200)
check("resposta do admin vai para o WhatsApp de quem abriu", any(e[1] == U and "Olá! Como posso ajudar?" in e[2]["text"]["body"] for e in enviados))
check("responsável = admin que respondeu", W._tickets().find_one({"_id": tid})["responsavel"] == "5511900000001")
hook({"from": U, "id": "w5", "type": "text", "text": {"body": "resposta pelo whatsapp"}})
j = c.get(f"/whatsapp/tickets/{tid}/messages").get_json()
check("msg do WhatsApp entra no ticket", any(m["texto"] == "resposta pelo whatsapp" and m["de"] == "creator" for m in j["messages"]))
check("polling incremental (after)", c.get(f"/whatsapp/tickets/{tid}/messages?after=999").get_json()["messages"] == [])
check("vazio => 400", c.post(f"/whatsapp/tickets/{tid}/messages", json={"text": "  "}).status_code == 400)
check("texto longo é truncado", c.post(f"/whatsapp/tickets/{tid}/messages", json={"text": "a" * 5000}).status_code == 200
      and max(len(m["texto"]) for m in c.get(f"/whatsapp/tickets/{tid}/messages").get_json()["messages"]) <= 1500)
check("estranho não escreve", c.post(f"/whatsapp/tickets/{tid}/messages?adm=zzz", json={"text": "x"}).status_code == 404)

# 5) fechar => transcript por WhatsApp
enviados.clear()
r = c.post(f"/whatsapp/tickets/{tid}/close?adm={tokA}")
check("fechar ok", r.status_code == 200 and W._tickets().find_one({"_id": tid})["status"] == "closed")
docs = [e for e in enviados if e[0] == "doc"]
check("transcript enviado a quem abriu e ao admin responsável (só a ele)", sorted(d[1] for d in docs) == sorted([U, "5511900000001"]))
html_t = docs[0][2].decode()
check("transcript escapa HTML", "&lt;b&gt;oi&lt;/b&gt;" in html_t and "<b>oi</b>" not in html_t)
check("fechar de novo => 409", c.post(f"/whatsapp/tickets/{tid}/close?adm={tokA}").status_code == 409)
check("fechado não aceita mensagem", c.post(f"/whatsapp/tickets/{tid}/messages", json={"text": "x"}).status_code == 409)
check("transcript acessível ao criador e admin", c.get(f"/whatsapp/tickets/{tid}/transcript").status_code == 200
      and c.get(f"/whatsapp/tickets/{tid}/transcript?adm={tokA}").status_code == 200)

# 6) após fechar, novo contato recebe boas-vindas de novo só depois do intervalo; novo ticket é outro id
W._contatos().update_one({"_id": U}, {"$set": {"welcome_ts": 0}})
enviados.clear(); hook({"from": U, "id": "w6", "type": "text", "text": {"body": "oi de novo"}})
check("após fechar, volta a receber boas-vindas", any(e[0] == "interactive" for e in enviados))
hook({"from": U, "id": "w7", "type": "text", "text": {"body": "abrir atendimento"}})
check("novo ticket com id diferente", W._tickets().count_documents({"phone": U}) == 2 and W._ticket_aberto_de(U)["_id"] != tid)

# 7) admin lista tickets
enviados.clear(); hook({"from": "5511900000002", "id": "w8", "type": "text", "text": {"body": "tickets"}}, nome="Adm")
check("admin lista tickets abertos com link próprio", any("?adm=" in e[2]["text"]["body"] for e in enviados))
check("não-admin 'tickets' não lista", not (lambda: (enviados.clear(), hook({"from": "5511977776666", "id": "w9", "type": "text", "text": {"body": "tickets"}}), any("?adm=" in str(e[2]) for e in enviados))[2])())
print(f"{ok} ok, {falhas} falhas"); sys.exit(1 if falhas else 0)

