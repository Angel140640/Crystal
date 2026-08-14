"""
Carrega e renderiza os arquivos .md de content/ para HTML, com um parser
de frontmatter bem simples (só title/description, formato fixo e
controlado por nós — não precisa de uma lib externa de YAML pra isso).
"""
import os
import re
import markdown as md

CONTENT_DIR = os.path.join(os.path.dirname(__file__), "content")

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)

_MD_EXTENSIONS = ["fenced_code", "tables", "toc", "sane_lists"]


def _parse_frontmatter(raw: str):
    m = _FRONTMATTER_RE.match(raw)
    if not m:
        return {}, raw
    fm_block, body = m.group(1), m.group(2)
    meta = {}
    for line in fm_block.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"')
    return meta, body


def render_markdown_file(relative_path: str) -> dict:
    """Lê content/<relative_path> e devolve {title, description, html}."""
    full_path = os.path.join(CONTENT_DIR, relative_path)
    with open(full_path, encoding="utf-8") as f:
        raw = f.read()

    meta, body = _parse_frontmatter(raw)

    converter = md.Markdown(extensions=_MD_EXTENSIONS)
    html = converter.convert(body)

    return {
        "title": meta.get("title", "Documentação"),
        "description": meta.get("description", ""),
        "html": html,
    }
