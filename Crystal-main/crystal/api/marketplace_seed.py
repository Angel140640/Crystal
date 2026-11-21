"""
Catálogo inicial do Marketplace (templates oficiais da Crystal).

Cada template é um dict com:
  slug, nome, autor, categoria, tipo, icone, premium, versao, descricao, detalhes, tags,
  vars  -> o que o instalador pergunta ao usuário (canal, cargo, texto, número)
  steps -> o que é feito no servidor (cada step vira uma chamada às rotas da própria API)

Tipos de step (ver marketplace.py → EXECUTORES):
  config        {section, data}                 → /config/save (boas-vindas, xp, logs, tickets, starboard…)
  mensagem      {canal, dados:{embeds|containers}}  → envia embed/container num canal
  automsg       {nome, canal_id, intervalo, modo, texto, embed, ativo}
  comando       {name, type, text, embed, buttons}  → comando personalizado (prefixo)
  ticket_painel {channel_id, panel_embed, panel_type, buttons|select_options}
  flow          {name, workspace}               → projeto do Crystal Flow (já ligado)
  cc            {name, content}                 → arquivo .cc da Crystal Codes
Dentro dos steps, "{{chave}}" é trocado pelo valor que o usuário escolheu em `vars`.
"""

AUTOR = "Crystal Dev"


# ── helpers para montar workspaces do Crystal Flow (mesmo formato do Blockly) ──

def B(type_, fields=None, inputs=None, nxt=None):
    b = {"type": type_}
    if fields:
        b["fields"] = fields
    if inputs:
        b["inputs"] = {}
        for k, v in inputs.items():
            if isinstance(v, str):
                b["inputs"][k] = {"shadow": {"type": "shadow_text", "fields": {"TEXT": v}}}
            elif isinstance(v, (int, float)):
                b["inputs"][k] = {"shadow": {"type": "shadow_num", "fields": {"NUM": v}}}
            else:
                b["inputs"][k] = {"block": v}
    if nxt:
        b["next"] = {"block": nxt}
    return b


def S(type_, fields=None, inputs=None, stmts=None, nxt=None):
    b = B(type_, fields, inputs, nxt)
    b.setdefault("inputs", {})
    for k, v in (stmts or {}).items():
        b["inputs"][k] = {"block": v}
    return b


def WS(*topo):
    return {"blocks": {"languageVersion": 0,
                       "blocks": [dict(x=40, y=40 + i * 280, **b) for i, b in enumerate(topo)]}}


def V(key, tipo, label, obrigatorio=True, default=None, ajuda=None):
    d = {"key": key, "tipo": tipo, "label": label, "obrigatorio": obrigatorio}
    if default is not None:
        d["default"] = default
    if ajuda:
        d["ajuda"] = ajuda
    return d


CANAL = lambda key="canal", label="Canal": V(key, "channel", label)
CARGO = lambda key="cargo", label="Cargo": V(key, "role", label)


# ── mensagens (embeds e containers) ──────────────────────────────────────────

def _embed_msg(slug, nome, icone, desc, detalhes, embeds, tags=()):
    return {
        "slug": slug, "nome": nome, "autor": AUTOR, "categoria": "mensagens", "tipo": "embed", "icone": icone,
        "descricao": desc, "detalhes": detalhes, "tags": list(tags), "vars": [CANAL("canal", "Canal onde a mensagem será enviada")],
        "steps": [{"op": "mensagem", "canal": "{{canal}}", "dados": {"embeds": embeds}}],
    }


def _container_msg(slug, nome, icone, desc, detalhes, containers, tags=()):
    return {
        "slug": slug, "nome": nome, "autor": AUTOR, "categoria": "mensagens", "tipo": "container", "icone": icone,
        "descricao": desc, "detalhes": detalhes, "tags": list(tags), "vars": [CANAL("canal", "Canal onde a mensagem será enviada")],
        "steps": [{"op": "mensagem", "canal": "{{canal}}", "dados": {"containers": containers}}],
    }


def _t(txt):
    return {"tipo": "texto", "conteudo": txt}


SEP = {"tipo": "separador", "divisor": True}

TEMPLATES = [
    # ═════════ CONFIGURAÇÕES DE FUNÇÕES NATIVAS ═════════
    {
        "slug": "boas-vindas-moderno", "nome": "Boas-vindas Moderno", "autor": AUTOR, "categoria": "comunidade", "tipo": "config",
        "icone": "👋", "descricao": "Recepção com embed bonito e DM de boas-vindas para quem entra.",
        "detalhes": "Liga o sistema de **Boas-vindas** com um embed roxo, contador de membros e uma DM amigável. Tudo pode ser editado depois na aba 👋 Boas-vindas.",
        "tags": ["boas-vindas", "entrada", "embed"], "vars": [CANAL("canal", "Canal de boas-vindas")],
        "steps": [{"op": "config", "section": "welcome", "data": {
            "enabled": True, "channel": "{{canal}}", "mode": "embed", "message": "",
            "embed": {"title": "👋 Bem-vindo(a) ao {guild}!", "color": "#8B5CF6",
                      "description": "Olá {user}! Você é o **membro #{members}**.\nLeia as regras, apresente-se e aproveite o servidor! 💎",
                      "footer": "Crystal • Boas-vindas", "thumbnail": "", "image": ""},
            "dm_enabled": True, "dm_mode": "text",
            "dm_message": "Oi, {user.name}! 👋 Seja muito bem-vindo(a) ao **{guild}**. Qualquer dúvida, é só chamar a equipe!", "dm_embed": {}}}],
    },
    {
        "slug": "despedida-elegante", "nome": "Despedida Elegante", "autor": AUTOR, "categoria": "comunidade", "tipo": "config",
        "icone": "🚪", "descricao": "Aviso discreto quando alguém sai do servidor.",
        "detalhes": "Liga a mensagem de **Saída de Membros** com um embed simples e o total atualizado de membros.",
        "tags": ["saída", "despedida"], "vars": [CANAL("canal", "Canal de despedidas")],
        "steps": [{"op": "config", "section": "leave", "data": {
            "enabled": True, "channel": "{{canal}}", "mode": "embed", "message": "",
            "embed": {"title": "🚪 Até logo!", "color": "#EF4444", "description": "**{user.name}** saiu do servidor.\nAgora somos **{members}** membros.",
                      "footer": "", "thumbnail": "", "image": ""}}}],
    },
    {
        "slug": "niveis-completo", "nome": "Sistema de Níveis (XP)", "autor": AUTOR, "categoria": "comunidade", "tipo": "config",
        "icone": "⭐", "descricao": "XP por mensagens com aviso de level up e cargos por nível.",
        "detalhes": "Ativa o **Sistema de XP** com mensagem de level up em embed. Opcionalmente já configura 3 cargos de recompensa (níveis 5, 10 e 20) — deixe vazio para pular.",
        "tags": ["xp", "nível", "ranking"],
        "vars": [CANAL("canal", "Canal dos avisos de level up"),
                 V("cargo5", "role", "Cargo do nível 5", False), V("cargo10", "role", "Cargo do nível 10", False),
                 V("cargo20", "role", "Cargo do nível 20", False)],
        "steps": [{"op": "config", "section": "xp", "data": {
            "levelup_channel_id": None, "channel": "{{canal}}", "mode": "embed", "message": "", "levelup_enabled": True, "system_enabled": True,
            "embed": {"title": "⭐ Level Up!", "color": "#F59E0B", "description": "Parabéns {user}! Você chegou ao **nível {level}** 🎉",
                      "footer": "{guild}", "thumbnail": "", "image": ""},
            "level_roles": [{"level": 5, "role_id": "{{cargo5}}"}, {"level": 10, "role_id": "{{cargo10}}"}, {"level": 20, "role_id": "{{cargo20}}"}]}}],
    },
    {
        "slug": "logs-moderacao", "nome": "Logs de Moderação Completos", "autor": AUTOR, "categoria": "moderacao", "tipo": "config",
        "icone": "📋", "descricao": "Registra punições, mensagens editadas/apagadas, cargos, entradas e saídas.",
        "detalhes": "Define o canal de logs e ativa **todos** os tipos de registro: moderação, mensagens editadas e excluídas, avatar, nome, apelido, cargos, entrada, saída, canais criados e excluídos.",
        "tags": ["logs", "auditoria"], "vars": [CANAL("canal", "Canal de logs")],
        "steps": [{"op": "config", "section": "logs", "data": {"channel": "{{canal}}", "tipos": [
            "moderacao", "mensagem_editada", "mensagem_excluida", "avatar_alterado", "username_alterado", "nickname_alterado",
            "cargo_alterado", "membro_entrou", "membro_saiu", "canal_criado", "canal_excluido"]}}],
    },
    {
        "slug": "starboard-estrelas", "nome": "Starboard (Mural de Estrelas)", "autor": AUTOR, "categoria": "comunidade", "tipo": "config",
        "icone": "🌟", "descricao": "Mensagens com 5 ⭐ vão para um mural de destaques.",
        "detalhes": "Ativa o **Starboard**: mensagens que recebem a quantidade mínima de ⭐ são destacadas no canal escolhido.",
        "tags": ["starboard", "estrela"], "vars": [CANAL("canal", "Canal do mural"), V("minimo", "number", "Mínimo de estrelas", True, 5)],
        "steps": [{"op": "config", "section": "starboard", "data": {"channel": "{{canal}}", "emoji": "⭐", "min": "{{minimo}}", "enabled": True}}],
    },
    {
        "slug": "cargo-automatico", "nome": "Cargo Automático", "autor": AUTOR, "categoria": "automacao", "tipo": "config",
        "icone": "🤖", "descricao": "Todo mundo que entra recebe um cargo automaticamente.",
        "detalhes": "Define o **Cargo Automático** dado a cada novo membro.", "tags": ["cargo", "entrada"], "vars": [CARGO("cargo", "Cargo para novos membros")],
        "steps": [{"op": "config", "section": "autorole", "data": {"role_id": "{{cargo}}"}}],
    },
    {
        "slug": "tickets-suporte", "nome": "Tickets de Suporte (pronto)", "autor": AUTOR, "categoria": "utilidades", "tipo": "pacote",
        "icone": "🎫", "descricao": "Painel de tickets com botões + logs e cargo da equipe configurados.",
        "detalhes": "Configura o **Sistema de Tickets** (categoria, cargo da staff e canal de logs) **e já envia o painel** com 3 botões: Suporte, Denúncia e Parceria.",
        "tags": ["tickets", "suporte", "painel"],
        "vars": [CANAL("painel", "Canal onde o painel será enviado"), V("logs", "channel", "Canal de logs dos tickets", False), CARGO("staff", "Cargo da equipe de suporte")],
        "steps": [
            {"op": "config", "section": "tickets", "data": {"log_channel": "{{logs}}", "category_name": "Tickets", "staff_roles": ["{{staff}}"]}},
            {"op": "ticket_painel", "channel_id": "{{painel}}", "panel_type": "buttons",
             "panel_embed": {"title": "🎫 Central de Atendimento", "color": "#8B5CF6", "footer": "Crystal Tickets", "thumbnail": "", "image": "",
                             "description": "Precisa de ajuda? Escolha uma opção abaixo e um canal privado será aberto só para você e a equipe."},
             "buttons": [{"label": "Suporte", "emoji": "🛠️"}, {"label": "Denúncia", "emoji": "🚨"}, {"label": "Parceria", "emoji": "🤝"}]},
        ],
    },
    {
        "slug": "tickets-select", "nome": "Tickets com Menu de Seleção", "autor": AUTOR, "categoria": "utilidades", "tipo": "config",
        "icone": "📨", "descricao": "Painel de tickets em menu suspenso, com descrição de cada categoria.",
        "detalhes": "Envia um painel com **menu de seleção** (Dúvidas, Compras, Bugs, Outros). Requer que o sistema de tickets já esteja configurado — este template também define a equipe.",
        "tags": ["tickets", "menu"],
        "vars": [CANAL("painel", "Canal onde o painel será enviado"), CARGO("staff", "Cargo da equipe de suporte")],
        "steps": [
            {"op": "config", "section": "tickets", "data": {"log_channel": None, "category_name": "Tickets", "staff_roles": ["{{staff}}"]}},
            {"op": "ticket_painel", "channel_id": "{{painel}}", "panel_type": "select",
             "panel_embed": {"title": "📨 Abra um ticket", "color": "#3B82F6", "footer": "Crystal Tickets", "thumbnail": "", "image": "",
                             "description": "Escolha o assunto no menu abaixo."},
             "select_options": [
                 {"label": "Dúvidas", "description": "Perguntas sobre o servidor", "emoji": "❓"},
                 {"label": "Compras", "description": "Pagamentos e produtos", "emoji": "🛒"},
                 {"label": "Bugs", "description": "Algo não funciona direito", "emoji": "🐞"},
                 {"label": "Outros", "description": "Qualquer outro assunto", "emoji": "💬"}]},
        ],
    },

    # ═════════ PACOTES ═════════
    {
        "slug": "comunidade-starter", "nome": "Kit Comunidade (pacote)", "autor": AUTOR, "categoria": "comunidade", "tipo": "pacote",
        "icone": "🏠", "descricao": "Boas-vindas, despedida, logs, XP e regras num clique só.",
        "detalhes": "O jeito mais rápido de montar um servidor: instala **boas-vindas**, **despedida**, **logs de moderação**, **sistema de XP** e envia um **embed de regras**.",
        "tags": ["pacote", "starter", "servidor novo"],
        "vars": [CANAL("boasvindas", "Canal de boas-vindas e despedidas"), CANAL("logs", "Canal de logs"), CANAL("niveis", "Canal dos level ups"), CANAL("regras", "Canal de regras")],
        "steps": [
            {"op": "config", "section": "welcome", "data": {"enabled": True, "channel": "{{boasvindas}}", "mode": "embed", "message": "",
                "embed": {"title": "👋 Bem-vindo(a)!", "color": "#8B5CF6", "description": "Olá {user}! Você é o membro **#{members}** do {guild}.", "footer": "", "thumbnail": "", "image": ""},
                "dm_enabled": False, "dm_mode": "text", "dm_message": "", "dm_embed": {}}},
            {"op": "config", "section": "leave", "data": {"enabled": True, "channel": "{{boasvindas}}", "mode": "text", "message": "**{user.name}** saiu do servidor. 😢", "embed": {}}},
            {"op": "config", "section": "logs", "data": {"channel": "{{logs}}", "tipos": ["moderacao", "mensagem_editada", "mensagem_excluida", "cargo_alterado", "membro_entrou", "membro_saiu"]}},
            {"op": "config", "section": "xp", "data": {"channel": "{{niveis}}", "mode": "text", "message": "🎉 {user} subiu para o **nível {level}**!", "embed": {}, "levelup_enabled": True, "system_enabled": True}},
            {"op": "mensagem", "canal": "{{regras}}", "dados": {"embeds": [{
                "title": "📜 Regras do Servidor", "color": "#8B5CF6",
                "description": "**1.** Respeite todos os membros.\n**2.** Sem spam, flood ou divulgação sem permissão.\n**3.** Sem conteúdo ofensivo ou NSFW.\n**4.** Siga as regras do Discord.\n**5.** Dúvidas? Fale com a equipe.",
                "footer": "O descumprimento pode gerar punições."}]}},
        ],
    },

    # ═════════ EMBEDS ═════════
    _embed_msg("embed-regras", "Embed de Regras", "📜", "Regras do servidor em um embed organizado.",
               "Envia um embed com 6 regras básicas prontas. Depois é só editar a mensagem como quiser.",
               [{"title": "📜 Regras do Servidor", "color": "#8B5CF6", "footer": "Ao permanecer aqui você concorda com as regras.",
                 "description": "Leia com atenção antes de participar.",
                 "fields": [{"name": "🤝 Respeito", "value": "Trate todos com educação. Sem ofensas, discriminação ou assédio."},
                            {"name": "🚫 Spam", "value": "Nada de flood, spam ou divulgação sem autorização."},
                            {"name": "🔞 Conteúdo", "value": "Proibido conteúdo NSFW, violento ou ilegal."},
                            {"name": "📢 Canais", "value": "Use cada canal para o seu propósito."},
                            {"name": "⚖️ Discord", "value": "Siga os Termos de Serviço e as Diretrizes do Discord."},
                            {"name": "🛡️ Staff", "value": "As decisões da equipe devem ser respeitadas."}]}], ("regras", "servidor")),
    _embed_msg("embed-anuncio", "Embed de Anúncio", "📢", "Modelo de anúncio com destaque e rodapé.",
               "Um anúncio estilizado, perfeito para novidades, eventos e avisos importantes.",
               [{"title": "📢 Anúncio Importante", "color": "#F59E0B", "description": "Escreva aqui a sua novidade!\n\n> Edite esta mensagem para personalizar o texto.",
                 "footer": "Equipe do servidor", "fields": [{"name": "📅 Quando", "value": "Em breve", "inline": True}, {"name": "📍 Onde", "value": "Aqui no servidor", "inline": True}]}], ("anúncio", "aviso")),
    _embed_msg("embed-sobre", "Embed Sobre o Servidor", "ℹ️", "Apresentação do servidor com links e canais principais.",
               "Cartão de apresentação do servidor: descrição, o que tem aqui e como participar.",
               [{"title": "ℹ️ Sobre o Servidor", "color": "#3B82F6",
                 "description": "Uma comunidade feita para você se divertir, aprender e conhecer pessoas.",
                 "fields": [{"name": "💬 Conversar", "value": "Bate-papo em vários canais temáticos.", "inline": True},
                            {"name": "🎮 Jogar", "value": "Encontre parceiros para jogar.", "inline": True},
                            {"name": "🎁 Eventos", "value": "Sorteios e eventos frequentes.", "inline": True}],
                 "footer": "Seja bem-vindo(a)!"}], ("sobre", "apresentação")),
    _embed_msg("embed-faq", "Embed de Perguntas Frequentes", "❓", "FAQ com as dúvidas mais comuns.",
               "Responda às perguntas mais comuns de novos membros em um único embed.",
               [{"title": "❓ Perguntas Frequentes", "color": "#10B981",
                 "fields": [{"name": "Como pego cargos?", "value": "Veja o canal de cargos ou fale com a equipe."},
                            {"name": "Como falo com a equipe?", "value": "Abra um ticket no canal de suporte."},
                            {"name": "Posso divulgar meu canal?", "value": "Somente nos canais permitidos e com autorização."}]}], ("faq", "dúvidas")),
    _embed_msg("embed-parceria", "Embed de Parcerias", "🤝", "Cartão para divulgar parceiros ou pedir parceria.",
               "Mostra os requisitos para parceria e como entrar em contato.",
               [{"title": "🤝 Seja um Parceiro", "color": "#EC4899", "description": "Quer firmar parceria com a gente?",
                 "fields": [{"name": "✅ Requisitos", "value": "• Servidor ativo\n• Sem conteúdo proibido\n• Mínimo de membros combinado"},
                            {"name": "📩 Como pedir", "value": "Abra um ticket no canal de suporte."}]}], ("parceria",)),

    # ═════════ CONTAINERS (Components V2) ═════════
    _container_msg("container-regras", "Container de Regras", "📋", "Regras no formato novo de container do Discord.",
                   "Regras em um **container** (Components V2) com cor de destaque e separadores.",
                   [{"accent_color": "#8B5CF6", "blocks": [_t("## 📋 Regras do Servidor"), SEP,
                                                           _t("**1.** Respeite todos os membros\n**2.** Sem spam ou flood\n**3.** Sem conteúdo NSFW\n**4.** Siga os Termos do Discord"), SEP,
                                                           _t("-# O descumprimento pode gerar punições.")]}], ("regras", "container")),
    _container_msg("container-boas-vindas", "Container de Boas-vindas", "🎉", "Painel de boas-vindas com passos para começar.",
                   "Um painel acolhedor com os **primeiros passos** para novos membros.",
                   [{"accent_color": "#10B981", "blocks": [_t("## 🎉 Seja bem-vindo(a)!"), _t("Estamos felizes de ter você aqui. Veja como começar:"), SEP,
                                                           _t("**1️⃣** Leia as regras\n**2️⃣** Apresente-se no chat\n**3️⃣** Pegue seus cargos\n**4️⃣** Divirta-se!")]}], ("boas-vindas", "container")),
    _container_msg("container-loja", "Container de Loja / Produtos", "🛒", "Vitrine de produtos ou planos do servidor.",
                   "Um painel de **vitrine** com 3 produtos de exemplo — troque nomes e preços depois.",
                   [{"accent_color": "#F59E0B", "blocks": [_t("## 🛒 Nossa Loja"), SEP,
                                                           _t("**🥉 Básico** — R$ 5,00\nAcesso ao canal exclusivo."), SEP,
                                                           _t("**🥈 Plus** — R$ 15,00\nTudo do Básico + cargo personalizado."), SEP,
                                                           _t("**🥇 Premium** — R$ 30,00\nTudo do Plus + benefícios VIP."), SEP,
                                                           _t("-# Para comprar, abra um ticket.")]}], ("loja", "produtos")),
    _container_msg("container-eventos", "Container de Eventos", "📅", "Agenda de eventos da semana.",
                   "Calendário semanal em container: eventos por dia, fácil de editar.",
                   [{"accent_color": "#3B82F6", "blocks": [_t("## 📅 Agenda da Semana"), SEP,
                                                           _t("**Segunda** — Noite de filmes 🎬\n**Quarta** — Quiz do servidor 🧠\n**Sexta** — Jogatina 🎮\n**Domingo** — Sorteio 🎁")]}], ("eventos", "agenda")),
    _container_msg("container-staff", "Container da Equipe", "🛡️", "Lista da staff por cargo.",
                   "Apresente a equipe do servidor em um container organizado.",
                   [{"accent_color": "#EF4444", "blocks": [_t("## 🛡️ Nossa Equipe"), SEP, _t("**👑 Dono** — @nome\n**⚖️ Administradores** — @nome\n**🔨 Moderadores** — @nome\n**🤝 Ajudantes** — @nome")]}], ("staff", "equipe")),

    # ═════════ AUTOMAÇÃO: MENSAGENS AUTOMÁTICAS E COMANDOS ═════════
    {
        "slug": "lembrete-regras", "nome": "Lembrete de Regras (6h)", "autor": AUTOR, "categoria": "automacao", "tipo": "automsg",
        "icone": "⏰", "descricao": "Posta um lembrete das regras no canal a cada 6 horas.",
        "detalhes": "Cria uma **mensagem automática** com embed que se repete a cada 6 horas.", "tags": ["automática", "regras"],
        "vars": [CANAL("canal", "Canal do lembrete"), V("intervalo", "number", "Intervalo em minutos", True, 360)],
        "steps": [{"op": "automsg", "nome": "Lembrete de regras", "canal_id": "{{canal}}", "intervalo": "{{intervalo}}", "modo": "embed", "texto": "",
                   "embed": {"title": "📜 Lembrete", "description": "Respeite as regras e trate todos com educação. Dúvidas? Fale com a equipe!", "color": "#8B5CF6", "footer": "", "thumbnail": "", "image": ""}, "ativo": True}],
    },
    {
        "slug": "divulgue-convite", "nome": "Divulgação do Servidor (12h)", "autor": AUTOR, "categoria": "automacao", "tipo": "automsg",
        "icone": "📣", "descricao": "Mensagem recorrente incentivando a convidar amigos.",
        "detalhes": "Mensagem automática que lembra os membros de **convidar amigos** para o servidor.", "tags": ["convite", "divulgação"],
        "vars": [CANAL("canal", "Canal da mensagem")],
        "steps": [{"op": "automsg", "nome": "Chame seus amigos", "canal_id": "{{canal}}", "intervalo": 720, "modo": "text", "texto": "💎 Gostando daqui? **Convide seus amigos** para fazer parte da comunidade!", "embed": {}, "ativo": True}],
    },
    {
        "slug": "comando-regras", "nome": "Comando *regras", "autor": AUTOR, "categoria": "utilidades", "tipo": "comando",
        "icone": "💬", "descricao": "Um comando de prefixo que mostra as regras quando alguém pedir.",
        "detalhes": "Cria o comando personalizado `*regras` (o prefixo é o do seu servidor) que responde com um embed.", "tags": ["comando", "regras"], "vars": [],
        "steps": [{"op": "comando", "name": "regras", "type": "embed", "text": "",
                   "embed": {"title": "📜 Regras", "description": "1. Respeito sempre\n2. Sem spam\n3. Sem NSFW\n4. Siga os termos do Discord", "color": "#8B5CF6", "footer": "", "thumbnail": "", "image": "", "fields": []}, "buttons": []}],
    },
    {
        "slug": "comando-redes", "nome": "Comando *redes", "autor": AUTOR, "categoria": "utilidades", "tipo": "comando",
        "icone": "🔗", "descricao": "Mostra suas redes sociais com botões de link.",
        "detalhes": "Cria o comando `*redes` com **botões de link** para suas redes. Informe os endereços.", "tags": ["comando", "redes", "links"],
        "vars": [V("youtube", "text", "Link do YouTube", True, "https://youtube.com/"), V("site", "text", "Link do site/Instagram", True, "https://crystalbot.xyz")],
        "steps": [{"op": "comando", "name": "redes", "type": "both", "text": "🔗 Nossas redes:", "embed": {"title": "Siga a gente!", "description": "Escolha uma rede abaixo.", "color": "#3B82F6", "footer": "", "thumbnail": "", "image": "", "fields": []},
                   "buttons": [{"label": "YouTube", "url": "{{youtube}}"}, {"label": "Site", "url": "{{site}}"}]}],
    },

    # ═════════ CRYSTAL FLOWS ═════════
    {
        "slug": "flow-boas-vindas", "nome": "Flow: Boas-vindas", "autor": AUTOR, "categoria": "automacao", "tipo": "flow",
        "icone": "🧱", "descricao": "Quando um membro entra, manda uma mensagem de boas-vindas (feito com blocos).",
        "detalhes": "Um projeto do **Crystal Flow** pronto: *quando um membro entrar → enviar mensagem no canal*. Abra no editor para mudar o texto ou adicionar mais blocos.",
        "tags": ["flow", "blocos", "boas-vindas"], "vars": [CANAL("canal", "Canal de boas-vindas")],
        "steps": [{"op": "flow", "name": "boas-vindas", "workspace": WS(
            B("evt_member_join", None, None,
              B("msg_send", None, {"TEXT": "Bem-vindo(a) {membro} ao **{servidor}**! 🎉 Agora somos {servidor.membros} membros.", "CH": "{{canal}}"})))}],
    },
    {
        "slug": "flow-anti-link", "nome": "Flow: Anti-link", "autor": AUTOR, "categoria": "moderacao", "tipo": "flow",
        "icone": "🚫", "descricao": "Apaga mensagens com links de quem não é administrador e avisa.",
        "detalhes": "*Quando alguém mandar mensagem → se tiver link e a pessoa não for admin → apagar a mensagem e avisar.*",
        "tags": ["flow", "anti-link", "moderação"], "vars": [],
        "steps": [{"op": "flow", "name": "anti-link", "workspace": WS(
            B("evt_message", {"MODE": "any"}, {"TEXT": ""},
              S("ctl_if", None, {"COND": B("op_and", None, {"A": B("tx_has_link", None, {"T": B("ev_text")}),
                                                            "B": B("op_not", None, {"A": B("mb_is_admin", None, {"M": ""})})})},
                {"DO": B("msg_delete_event", None, None, B("msg_send", None, {"TEXT": "{membro}, links não são permitidos aqui! 🚫", "CH": ""}))})))}],
    },
    {
        "slug": "flow-anti-convite", "nome": "Flow: Anti-convite (com aviso)", "autor": AUTOR, "categoria": "moderacao", "tipo": "flow",
        "icone": "🛑", "descricao": "Apaga convites de outros servidores e dá um aviso formal.",
        "detalhes": "*Mensagem com convite do Discord, de quem não é admin → apaga, registra um aviso (warn) e responde.*",
        "tags": ["flow", "convite", "warn"], "vars": [],
        "steps": [{"op": "flow", "name": "anti-convite", "workspace": WS(
            B("evt_message", {"MODE": "any"}, {"TEXT": ""},
              S("ctl_if", None, {"COND": B("op_and", None, {"A": B("tx_has_invite", None, {"T": B("ev_text")}),
                                                            "B": B("op_not", None, {"A": B("mb_is_admin", None, {"M": ""})})})},
                {"DO": B("msg_delete_event", None, None,
                         B("mb_warn", None, {"M": "", "REASON": "Divulgação de convite"},
                           B("msg_send", None, {"TEXT": "{membro}, divulgação de convites é proibida. ⚠️ Você recebeu um aviso.", "CH": ""})))})))}],
    },
    {
        "slug": "flow-comando-ola", "nome": "Flow: Comando *ola", "autor": AUTOR, "categoria": "utilidades", "tipo": "flow",
        "icone": "👋", "descricao": "Um comando simples feito com blocos — ótimo para aprender.",
        "detalhes": "*Quando alguém usar o comando `ola` → responder.* O melhor jeito de entender como o Crystal Flow funciona.", "tags": ["flow", "comando", "iniciante"], "vars": [],
        "steps": [{"op": "flow", "name": "comando-ola", "workspace": WS(
            B("evt_command", {"NAME": "ola"}, None, B("msg_reply", None, {"TEXT": "Olá, {membro.nome}! Eu sou o Crystal Flow 💎"})))}],
    },
    {
        "slug": "flow-cargo-botao", "nome": "Flow: Cargo por Botão", "autor": AUTOR, "categoria": "automacao", "tipo": "flow",
        "icone": "🎭", "descricao": "O comando *painel envia um botão que liga/desliga um cargo.",
        "detalhes": "*Comando `painel` → envia um botão. Clique no botão → alterna o cargo escolhido e responde só para quem clicou.*",
        "tags": ["flow", "cargo", "botão"], "vars": [CARGO("cargo", "Cargo que o botão alterna")],
        "steps": [{"op": "flow", "name": "cargo-por-botao", "workspace": WS(
            B("evt_command", {"NAME": "painel"}, None,
              B("msg_buttons", {"STYLE": "success", "ID": "pegar-cargo"}, {"TEXT": "Clique para pegar (ou tirar) o cargo:", "CH": "", "LABEL": "Pegar cargo"})),
            B("evt_button", {"ID": "pegar-cargo"}, None,
              B("mb_role_toggle", None, {"R": "{{cargo}}", "M": ""},
                B("msg_answer", {"EPH": "1"}, {"TEXT": "Pronto! Cargo alternado ✅"}))))}],
    },
    {
        "slug": "flow-contador-msgs", "nome": "Flow: Contador de Mensagens", "autor": AUTOR, "categoria": "comunidade", "tipo": "flow",
        "icone": "🔢", "descricao": "Conta as mensagens de cada membro e mostra com *msgs.",
        "detalhes": "*Toda mensagem soma 1 na memória do membro. O comando `msgs` mostra o total.* Usa a **memória por membro** do Flow.",
        "tags": ["flow", "contador", "memória"], "vars": [],
        "steps": [{"op": "flow", "name": "contador-de-mensagens", "workspace": WS(
            B("evt_message", {"MODE": "any"}, {"TEXT": ""}, B("mv_change", {"NAME": "mensagens"}, {"M": "", "VALUE": 1})),
            B("evt_command", {"NAME": "msgs"}, None,
              B("msg_reply", None, {"TEXT": B("tx_join", None, {"A": "Você já mandou ", "B": B("mv_get", {"NAME": "mensagens"}, {"M": ""})})})))}],
    },
    {
        "slug": "flow-bom-dia", "nome": "Flow: Bom dia Diário", "autor": AUTOR, "categoria": "automacao", "tipo": "flow",
        "icone": "🌅", "descricao": "Todo dia, no horário escolhido, manda um bom dia no canal.",
        "detalhes": "*Todo dia às HH:MM (horário de Brasília) → enviar mensagem no canal.*", "tags": ["flow", "agendado", "diário"],
        "vars": [CANAL("canal", "Canal da mensagem"), V("hora", "text", "Horário (HH:MM)", True, "08:00")],
        "steps": [{"op": "flow", "name": "bom-dia", "workspace": WS(
            B("evt_daily", {"TIME": "{{hora}}"}, None, B("msg_send", None, {"TEXT": "☀️ Bom dia, pessoal! Que o dia de vocês seja incrível! 💎", "CH": "{{canal}}"})))}],
    },
    {
        "slug": "flow-saida-log", "nome": "Flow: Aviso de Saída", "autor": AUTOR, "categoria": "comunidade", "tipo": "flow",
        "icone": "👋", "descricao": "Avisa em um canal quando alguém sai.",
        "detalhes": "*Quando um membro sair → enviar mensagem no canal escolhido.*", "tags": ["flow", "saída"], "vars": [CANAL("canal", "Canal do aviso")],
        "steps": [{"op": "flow", "name": "aviso-de-saida", "workspace": WS(
            B("evt_member_leave", None, None, B("msg_send", None, {"TEXT": "**{membro.nome}** saiu do servidor. 😢", "CH": "{{canal}}"})))}],
    },
    {
        "slug": "flow-bonus-nivel", "nome": "Flow: Bônus ao Subir de Nível", "autor": AUTOR, "categoria": "comunidade", "tipo": "flow",
        "icone": "🎁", "descricao": "Quem sobe de nível ganha moedas de bônus.",
        "detalhes": "*Quando subir de nível → dar 500 moedas e avisar.* Usa a economia do bot.", "tags": ["flow", "xp", "economia"], "vars": [CANAL("canal", "Canal do aviso")],
        "steps": [{"op": "flow", "name": "bonus-de-nivel", "workspace": WS(
            B("evt_level_up", None, None,
              B("ec_add", None, {"N": 500, "M": ""},
                B("msg_send", None, {"TEXT": "🎁 {membro} chegou ao nível {nivel} e ganhou **500 moedas**!", "CH": "{{canal}}"}))))}],
    },

    # ═════════ CRYSTAL CODES ═════════
    {
        "slug": "cc-boas-vindas", "nome": "Codes: Boas-vindas com Embed", "autor": AUTOR, "categoria": "automacao", "tipo": "codes",
        "icone": "💠", "descricao": "Módulo .cc que recebe novos membros com um embed.",
        "detalhes": "Um arquivo **Crystal Codes** pronto. Precisa que a Crystal Codes esteja ligada no servidor (aba 💠 Crystal Codes).", "tags": ["codes", "boas-vindas"],
        "vars": [V("canal", "text", "Nome do canal (ex.: #geral)", True, "#geral")],
        "steps": [{"op": "cc", "name": "boas-vindas.cc", "content": (
            'modulo "boas_vindas" {\n    autorizacao: TOKEN\n    descricao: "Recebe novos membros com um embed"\n\n'
            '    quando membro_entrou(membro) {\n        var embed = criar_embed(\n            titulo: "Bem-vindo(a)!",\n'
            '            descricao: "Olá, {membro.mencao}! Leia as regras e divirta-se.",\n            cor: "#8B5CF6"\n        )\n'
            '        enviar_embed(canal: "{{canal}}", embed: embed)\n    }\n}\n')}],
    },
    {
        "slug": "cc-comando-ping", "nome": "Codes: Comando *ping", "autor": AUTOR, "categoria": "utilidades", "tipo": "codes",
        "icone": "🏓", "descricao": "Comando de prefixo simples escrito em Crystal Codes.",
        "detalhes": "Cria o comando `*ping` em Crystal Codes — um bom ponto de partida para seus próprios comandos.", "tags": ["codes", "comando"], "vars": [],
        "steps": [{"op": "cc", "name": "ping.cc", "content": (
            'modulo "ping" {\n    autorizacao: TOKEN\n    descricao: "Comando de teste"\n\n'
            '    comando "ping" {\n        descricao: "Responde pong"\n\n        executar(ctx) {\n'
            '            responder(ctx, texto: "🏓 Pong!")\n        }\n    }\n}\n')}],
    },
    {
        "slug": "cc-suporte-tickets", "nome": "Codes: Aviso de Tickets", "autor": AUTOR, "categoria": "utilidades", "tipo": "codes",
        "icone": "🎫", "descricao": "Avisa a staff num canal sempre que um ticket é aberto.",
        "detalhes": "Módulo que escuta `ticket_aberto` e manda um aviso para o canal da equipe.", "tags": ["codes", "tickets"],
        "vars": [V("canal", "text", "Nome do canal da staff (ex.: #staff)", True, "#staff")],
        "steps": [{"op": "cc", "name": "aviso-tickets.cc", "content": (
            'modulo "aviso_tickets" {\n    autorizacao: TOKEN\n    descricao: "Avisa a staff quando um ticket abre"\n\n'
            '    quando ticket_aberto(ticket) {\n        enviar(canal: "{{canal}}", texto: "🎫 Novo ticket de {ticket.autor} — assunto: {ticket.assunto}")\n    }\n}\n')}],
    },
]

CATEGORIAS = {
    "comunidade": "Comunidade", "moderacao": "Moderação", "automacao": "Automação",
    "utilidades": "Utilidades", "mensagens": "Mensagens",
}
TIPOS = {
    "config": "Configuração", "embed": "Embed", "container": "Container", "flow": "Crystal Flow",
    "codes": "Crystal Codes", "automsg": "Mensagem automática", "comando": "Comando", "pacote": "Pacote",
}
