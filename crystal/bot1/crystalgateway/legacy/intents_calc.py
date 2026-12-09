"""
"Chamar somente o necessário": descobre quais Gateway Intents o bot realmente usa
e quais eventos do gateway podem ser descartados antes do parse.

Intents controlam CATEGORIAS de eventos no Discord (o Discord nem envia o que não
foi pedido). A filtragem individual (por evento) acontece aqui dentro, no
CrystalWebSocket.

Regra de segurança: só se desliga o que (a) está na lista de "opcionais" abaixo,
(b) nenhum código do projeto referencia (varredura estática + listeners em memória)
e (c) você não pediu pra manter (env CRYSTAL_KEEP_INTENTS=typing,webhooks,...).
`members`, `message_content`, `guilds`, mensagens, reações, voz, emojis e moderação
NUNCA são desligados automaticamente.
"""
import os
import re

import discord

# intent opcional -> nomes de evento (sem "on_") que dependem dela
INTENT_EVENTOS = {
    "guild_typing": {"typing"},
    "dm_typing": {"typing"},
    "webhooks": {"webhooks_update"},
    "integrations": {"integration_create", "integration_update", "guild_integrations_update",
                     "raw_integration_delete"},
    "guild_scheduled_events": {"scheduled_event_create", "scheduled_event_update", "scheduled_event_delete",
                               "scheduled_event_user_add", "scheduled_event_user_remove"},
    "auto_moderation_configuration": {"automod_rule_create", "automod_rule_update", "automod_rule_delete"},
    "auto_moderation_execution": {"automod_action"},
    "guild_polls": {"poll_vote_add", "poll_vote_remove", "raw_poll_vote_add", "raw_poll_vote_remove"},
    "dm_polls": {"poll_vote_add", "poll_vote_remove", "raw_poll_vote_add", "raw_poll_vote_remove"},
    "invites": {"invite_create", "invite_delete"},
}
# atributos do discord.py cujo cache depende da intent (se o código usa, mantém)
INTENT_ATRIBUTOS = {
    "guild_scheduled_events": [r"\.scheduled_events\b", r"get_scheduled_event\(", r"fetch_scheduled_event"],
    "auto_moderation_configuration": [r"fetch_automod_rule", r"\.automod_rules\("],
}

# eventos do gateway que não alteram o cache do discord.py: gateway -> nome do evento dispatchado.
# São descartados (sem parse) quando ninguém escuta o evento correspondente.
EVENTOS_DESCARTAVEIS = {
    "TYPING_START": {"typing"},
    "VOICE_SERVER_UPDATE": set(),                       # só voz; o bot não usa VoiceClient
    "WEBHOOKS_UPDATE": {"webhooks_update"},
    "INTEGRATION_CREATE": {"integration_create"},
    "INTEGRATION_UPDATE": {"integration_update"},
    "INTEGRATION_DELETE": {"raw_integration_delete"},
    "GUILD_INTEGRATIONS_UPDATE": {"guild_integrations_update"},
    "STAGE_INSTANCE_CREATE": {"stage_instance_create"},
    "STAGE_INSTANCE_UPDATE": {"stage_instance_update"},
    "STAGE_INSTANCE_DELETE": {"stage_instance_delete"},
    "AUTO_MODERATION_RULE_CREATE": {"automod_rule_create"},
    "AUTO_MODERATION_RULE_UPDATE": {"automod_rule_update"},
    "AUTO_MODERATION_RULE_DELETE": {"automod_rule_delete"},
    "AUTO_MODERATION_ACTION_EXECUTION": {"automod_action"},
    "MESSAGE_POLL_VOTE_ADD": {"poll_vote_add", "raw_poll_vote_add"},
    "MESSAGE_POLL_VOTE_REMOVE": {"poll_vote_remove", "raw_poll_vote_remove"},
    "ENTITLEMENT_CREATE": {"entitlement_create"},
    "ENTITLEMENT_UPDATE": {"entitlement_update"},
    "ENTITLEMENT_DELETE": {"entitlement_delete"},
    "SUBSCRIPTION_CREATE": {"subscription_create"},
    "SUBSCRIPTION_UPDATE": {"subscription_update"},
    "SUBSCRIPTION_DELETE": {"subscription_delete"},
    "GUILD_AUDIT_LOG_ENTRY_CREATE": {"audit_log_entry_create"},
    "CHANNEL_PINS_UPDATE": {"guild_channel_pins_update", "private_channel_pins_update"},
    "PRESENCE_UPDATE": {"presence_update"},
}

_RE_ON = re.compile(r"""def\s+on_([a-z_]+)\s*\(""")
_RE_WAIT = re.compile(r"""wait_for\(\s*['"]([a-z_]+)['"]""")
_RE_LISTENER = re.compile(r"""listener\(\s*(?:name\s*=\s*)?['"](?:on_)?([a-z_]+)['"]""")
_RE_ADD = re.compile(r"""add_listener\([^,]+,\s*['"](?:on_)?([a-z_]+)['"]""")
_RE_DISPATCH = re.compile(r"""\.dispatch\(\s*['"]([a-z_]+)['"]""")


def varrer_fontes(pastas) -> tuple[set, str]:
    """Varre os .py do projeto: devolve (nomes de evento referenciados, texto concatenado)."""
    eventos, texto = set(), []
    for base in pastas:
        for raiz, _, arquivos in os.walk(base):
            if "__pycache__" in raiz or os.path.basename(raiz) == "crystalgateway":
                continue
            for nome in arquivos:
                if not nome.endswith(".py"):
                    continue
                try:
                    with open(os.path.join(raiz, nome), encoding="utf-8", errors="ignore") as f:
                        src = f.read()
                except OSError:
                    continue
                texto.append(src)
                for rx in (_RE_ON, _RE_WAIT, _RE_LISTENER, _RE_ADD, _RE_DISPATCH):
                    eventos.update(rx.findall(src))
    return eventos, "\n".join(texto)


def eventos_em_memoria(bot) -> set:
    """Eventos que têm listener registrado agora (cogs carregadas + @bot.event)."""
    ev = set(getattr(bot, "extra_events", {}).keys())
    ev = {e[3:] if e.startswith("on_") else e for e in ev}
    for nome in dir(bot):
        if nome.startswith("on_") and callable(getattr(bot, nome, None)):
            ev.add(nome[3:])
    return ev


def calcular(bot, intents: discord.Intents, pastas, *, manter=None):
    """
    Devolve (intents_enxutas, desligadas, eventos_gateway_descartados).
    `intents` original NÃO é modificado.
    """
    manter = set(manter if manter is not None else
                 (x.strip() for x in os.getenv("CRYSTAL_KEEP_INTENTS", "").split(",") if x.strip()))
    estatico, fonte = varrer_fontes(pastas)
    usados = estatico | eventos_em_memoria(bot)

    novas = discord.Intents(intents.value)
    desligadas = []
    for flag, eventos in INTENT_EVENTOS.items():
        if not getattr(novas, flag, False) or flag in manter:
            continue
        if eventos & usados:
            continue
        if any(re.search(p, fonte) for p in INTENT_ATRIBUTOS.get(flag, ())):
            continue
        setattr(novas, flag, False)
        desligadas.append(flag)

    descartar = set()
    for evento_gw, nomes in EVENTOS_DESCARTAVEIS.items():
        if evento_gw.lower() in manter:
            continue
        if nomes & usados:
            continue
        if evento_gw == "PRESENCE_UPDATE" and getattr(intents, "presences", False):
            continue
        descartar.add(evento_gw)
    return novas, desligadas, descartar
