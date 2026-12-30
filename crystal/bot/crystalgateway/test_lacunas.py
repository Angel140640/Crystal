"""Lacunas achadas rodando os cogs reais: MessageType, MessageFlags, edição com File, audit_logs, Invite, hybrid.autocomplete..."""
import asyncio, io, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from crystalgateway.shim import ativar
ativar(True)
import discord
from discord.ext import commands
from crystalgateway.compat import mensagens, canais

ok = falhas = 0
def check(nome, cond):
    global ok, falhas
    if cond: ok += 1; print("PASS", nome)
    else: falhas += 1; print("FAIL", nome)

# MessageType / MessageFlags
check("MessageType.reply == 19", discord.MessageType.reply.value == 19 and discord.MessageType.default.value == 0)
class _S:  # estado mínimo
    allowed_mentions = None
f = discord.MessageFlags(1 | 64)
check("flags crossposted/ephemeral", f.crossposted and f.ephemeral and not f.suppress_embeds and f.value == 65)
f.suppress_embeds = True; check("flags setattr", f.value == 69)
check("flags aceita int()", int(f) == 69 and f == 69)

# Message.type / is_system / flags
from crystalgateway.compat.models import Message
class _Canal:
    id = 5; guild = None
msg = Message(state=type("St", (), {"_user_de_payload": lambda s, u: u, "get_guild": lambda s, i: None})(), channel=_Canal(),
              data={"id": "10", "channel_id": "5", "content": "x", "author": {"id": "1", "username": "a"}, "type": 19, "flags": 1})
check("message.type enum", msg.type == discord.MessageType.reply and not msg.is_system())
check("message.flags.crossposted", msg.flags.crossposted)

# montar(): attachments com File (edição) vs Attachment existente
arq = discord.File(io.BytesIO(b"png"), filename="a.png")
class _Att: id = 777
p, arqs = mensagens.montar(_S(), attachments=[_Att(), arq])
check("montar: File vira upload novo", arqs == [arq] and p["attachments"][0] == {"id": 777} and p["attachments"][1]["filename"] == "a.png" and p["attachments"][1]["id"] == 0)
import json; json.dumps(p); check("montar: payload serializável", True)

# Invite
check("Invite exportada", hasattr(discord, "Invite") and hasattr(discord, "RawMessageDeleteEvent"))
check("commands.hybrid.HybridAppCommand", hasattr(commands.hybrid, "HybridAppCommand"))
check("Permissions.VALID_FLAGS", "kick_members" in discord.Permissions.VALID_FLAGS)
check("AuditLogAction.channel_delete=12", discord.AuditLogAction.channel_delete.value == 12 and discord.AuditLogAction.member_role_update.value == 25)
check("AppCommandOptionType.string=3", discord.AppCommandOptionType.string.value == 3)

# Guild.audit_logs com REST falso
class _Guild:
    id = 1
    def get_member(self, i): return None
    def get_channel(self, i): return None
    def get_role(self, i): return None
chamadas = []
async def _req_falso(state, metodo, caminho, **kw):
    chamadas.append((metodo, caminho, kw.get("params")))
    return {"audit_log_entries": [{"id": "1111111111111111111", "user_id": "5", "target_id": "9", "action_type": 12}],
            "users": [{"id": "5", "username": "u"}, {"id": "9", "username": "t"}]}
canais._req = _req_falso
g = _Guild(); g._state = type("S", (), {"_user_de_payload": lambda s, u: type("U", (), {"id": int(u["id"])})()})()
async def main():
    res = [e async for e in canais._AuditLogs(g, limit=6, before=None, after=None, oldest_first=None, user=None, action=discord.AuditLogAction.channel_delete)]
    check("audit_logs: entrada", len(res) == 1 and res[0].target.id == 9 and res[0].user.id == 5 and res[0].action == discord.AuditLogAction.channel_delete)
    check("audit_logs: action_type enviado", chamadas[0][2]["action_type"] == 12)
asyncio.run(main())
print(f"{ok} ok, {falhas} falhas")
sys.exit(1 if falhas else 0)
