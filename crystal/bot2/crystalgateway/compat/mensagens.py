"""Monta o payload de envio/edição de mensagens (conteúdo, embeds, views, arquivos, menções, resposta)."""
from __future__ import annotations

import json as _json

import aiohttp

from .misc import AllowedMentions, File

FLAG_SUPPRIMIR_EMBEDS = 1 << 2
FLAG_EFEMERA = 1 << 6
FLAG_SILENCIOSA = 1 << 12
FLAG_V2 = 1 << 15
_NAO_DADO = object()


def montar(state, *, content=_NAO_DADO, embed=_NAO_DADO, embeds=_NAO_DADO, view=_NAO_DADO, tts=False,
           file=None, files=None, attachments=_NAO_DADO, allowed_mentions=None, reference=None,
           mention_author=None, silent=False, suppress_embeds=False, ephemeral=False, nonce=None):
    """Retorna (payload, lista_de_arquivos). Campos ausentes não entram no JSON (importante para PATCH)."""
    p: dict = {}
    if content is not _NAO_DADO:
        p["content"] = None if content is None else str(content)
    if embed is not _NAO_DADO and embeds is not _NAO_DADO and embed is not None and embeds is not None:
        raise TypeError("não pode usar embed e embeds juntos")
    if embeds is not _NAO_DADO:
        p["embeds"] = [e.to_dict() for e in (embeds or [])]
    elif embed is not _NAO_DADO:
        p["embeds"] = [] if embed is None else [embed.to_dict()]
    flags = 0
    if view is not _NAO_DADO:
        if view is None:
            p["components"] = []
        else:
            p["components"] = view.to_components()
            if type(view).__mro__ and any(c.__name__ == "LayoutView" for c in type(view).__mro__):
                flags |= FLAG_V2
    if tts: p["tts"] = True
    arqs: list[File] = []
    if file is not None and files is not None:
        raise TypeError("não pode usar file e files juntos")
    if file is not None: arqs = [file]
    elif files: arqs = list(files)
    if arqs:
        p["attachments"] = [{"id": i, "filename": f.filename, **({"description": f.description} if f.description else {})}
                            for i, f in enumerate(arqs)]
    elif attachments is not _NAO_DADO:
        # como no discord.py: Attachment => mantém (id); File => novo upload (ids 0..n-1 casam com files[i])
        itens = list(attachments or [])
        novos = [x for x in itens if isinstance(x, File)]
        p["attachments"] = [{"id": x.id} if hasattr(x, "id") else x for x in itens if not isinstance(x, File)]
        arqs = novos
        p["attachments"] += [{"id": i, "filename": f.filename, **({"description": f.description} if f.description else {})}
                             for i, f in enumerate(novos)]
    base = getattr(state, "allowed_mentions", None)
    am = allowed_mentions
    if am is not None and base is not None: am = base.merge(am)
    elif am is None: am = base
    if am is not None: p["allowed_mentions"] = am.to_dict()
    if reference is not None:
        ref = reference.to_reference() if hasattr(reference, "to_reference") else reference
        p["message_reference"] = ref
        if mention_author is not None:
            m = p.setdefault("allowed_mentions", AllowedMentions().to_dict() if am is None else am.to_dict())
            m["replied_user"] = bool(mention_author)
    if silent: flags |= FLAG_SILENCIOSA
    if suppress_embeds: flags |= FLAG_SUPPRIMIR_EMBEDS
    if ephemeral: flags |= FLAG_EFEMERA
    if flags: p["flags"] = flags
    if nonce is not None: p["nonce"] = nonce
    return p, arqs


def multipart(payload: dict, arquivos: list[File]) -> callable:
    """Fábrica de FormData (nova a cada tentativa, pois o corpo é consumido no envio)."""
    corpos = [(f.filename, f.read()) for f in arquivos]

    def fabricar():
        fd = aiohttp.FormData(quote_fields=False)
        fd.add_field("payload_json", _json.dumps(payload), content_type="application/json")
        for i, (nome, dados) in enumerate(corpos):
            fd.add_field(f"files[{i}]", dados, filename=nome, content_type="application/octet-stream")
        return fd
    return fabricar
