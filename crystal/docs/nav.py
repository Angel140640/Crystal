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
]

# ── Parte 2: documentação para desenvolvedores (API) ────────────────────────
DEVS_NAV = [
    {"slug": "devs", "title": "Visão geral", "icon": "🛠️", "file": "devs/index.md"},
    {"slug": "devs/autenticacao", "title": "Autenticação", "icon": "🔑", "file": "devs/autenticacao.md"},
    {"slug": "devs/api-referencia", "title": "Referência da API", "icon": "📖", "file": "devs/api-referencia.md"},
    {"slug": "devs/exemplo-economia", "title": "Exemplo: economia", "icon": "🧪", "file": "devs/exemplo-economia.md"},
]

ALL_PAGES = {p["slug"]: p for p in DOCS_NAV + DEVS_NAV}


def flat_ordered_pages():
    """Lista ordenada de todas as páginas, pra montar navegação Anterior/Próximo."""
    return DOCS_NAV + DEVS_NAV
