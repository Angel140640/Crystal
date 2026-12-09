"""
Estrutura de navegação da documentação. Cada entrada aponta para um
arquivo .md dentro de content/. Isso é o que gera a sidebar e valida
quais slugs existem (evita servir qualquer caminho arbitrário do disco).
"""

# ── Parte 1: documentação de uso ────────────────────────────────────────────
DOCS_NAV = [
    {"slug": "intro", "title": "Introdução", "icon": "🏠", "file": "intro.md"},
    {"slug": "economia", "title": "Economia", "icon": "💎", "file": "docs/economia.md"},
    {"slug": "moderacao", "title": "Moderação", "icon": "🛡️", "file": "docs/moderacao.md"},
    {"slug": "tickets", "title": "Tickets", "icon": "🎫", "file": "docs/tickets.md"},
    {"slug": "xp", "title": "Sistema de XP", "icon": "⭐", "file": "docs/xp.md"},
    {"slug": "diversao", "title": "Diversão e Xadrez", "icon": "♟️", "file": "docs/diversao.md"},
    {"slug": "apps-mensagem", "title": "Apps de mensagem", "icon": "🎙️", "file": "docs/apps-mensagem.md"},
    {"slug": "crystal-flow", "title": "Crystal Flow (blocos)", "icon": "🧱", "file": "docs/crystal-flow.md"},
    {"slug": "agente-admin", "title": "Agente Admin (IA)", "icon": "🛡️", "file": "docs/agente-admin.md"},
    {"slug": "dashboard", "title": "Dashboard (configuração)", "icon": "🖥️", "file": "docs/dashboard.md"},
]

# ── Parte 2: documentação para desenvolvedores (API) ────────────────────────
DEVS_NAV = [
    {"slug": "devs", "title": "Visão geral", "icon": "🛠️", "file": "devs/index.md"},
    {"slug": "devs/autenticacao", "title": "Autenticação", "icon": "🔑", "file": "devs/autenticacao.md"},
    {"slug": "devs/api-referencia", "title": "Referência da API", "icon": "📖", "file": "devs/api-referencia.md"},
    {"slug": "devs/exemplo-economia", "title": "Exemplo: economia", "icon": "🧪", "file": "devs/exemplo-economia.md"},
]

# ── Parte 3: Crystal Codes — linguagem de scripting em português ───────────
CRYSTAL_CODES_NAV = [
    {"slug": "crystal-codes", "title": "Visão geral", "icon": "💠", "file": "crystal-codes/index.md"},
    {"slug": "crystal-codes/comecando", "title": "Começando", "icon": "🚀", "file": "crystal-codes/comecando.md"},
    {"slug": "crystal-codes/painel", "title": "Painel (Console)", "icon": "🖥️", "file": "crystal-codes/painel.md"},
    {"slug": "crystal-codes/sintaxe", "title": "Sintaxe da linguagem", "icon": "✍️", "file": "crystal-codes/sintaxe.md"},
    {"slug": "crystal-codes/modulos", "title": "Módulos", "icon": "🧩", "file": "crystal-codes/modulos.md"},
    {"slug": "crystal-codes/eventos", "title": "Eventos", "icon": "⚡", "file": "crystal-codes/eventos.md"},
    {"slug": "crystal-codes/funcoes", "title": "Funções nativas", "icon": "📦", "file": "crystal-codes/funcoes.md"},
    {"slug": "crystal-codes/comandos", "title": "Comandos personalizados", "icon": "⌨️", "file": "crystal-codes/comandos.md"},
    {"slug": "crystal-codes/variaveis", "title": "Variáveis e placeholders", "icon": "🔤", "file": "crystal-codes/variaveis.md"},
    {"slug": "crystal-codes/exemplo-completo", "title": "Exemplo completo", "icon": "🧪", "file": "crystal-codes/exemplo-completo.md"},
]

ALL_PAGES = {p["slug"]: p for p in DOCS_NAV + DEVS_NAV + CRYSTAL_CODES_NAV}


def flat_ordered_pages():
    """Lista ordenada de todas as páginas, pra montar navegação Anterior/Próximo."""
    return DOCS_NAV + CRYSTAL_CODES_NAV + DEVS_NAV
