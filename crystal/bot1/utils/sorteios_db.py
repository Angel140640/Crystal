"""
sorteios_db.py
Camada de persistência para a cog de sorteios — usa as collections
compartilhadas do Crystal (utils/db.py), sem abrir conexão própria com o Mongo.

Collections usadas (definidas em utils/db.py):
    giveaway_configs     -> documento principal de cada sorteio
    giveaway_entradas    -> participantes + nº de entradas de cada sorteio
    giveaway_vencedores  -> vencedores atuais (pra permitir ressorteio)
    giveaway_templates   -> templates salvos por servidor
    giveaway_counters    -> contador pro ID sequencial curto (#12, #13...)

Observação: `giveaways` (a collection antiga) NÃO é usada aqui de propósito,
pra não colidir com dados de um sistema de sorteio anterior.
"""

import time
from typing import Any, Dict, List, Optional

from utils.db import (
    giveaway_configs,
    giveaway_entradas,
    giveaway_vencedores,
    giveaway_templates,
    giveaway_counters,
)

DRAFT_FIELDS = [
    "titulo", "descricao", "fim_ts", "vencedores_qtd", "channel_id",
    "modo_entradas", "cargos_permitidos", "modo_permitidos",
    "cargos_bloqueados", "modo_bloqueados", "cargos_bonus",
    "requer_tag", "tag_guild_id",
]


class SorteiosDB:
    def __init__(self):
        self.giveaways = giveaway_configs
        self.entradas = giveaway_entradas
        self.vencedores = giveaway_vencedores
        self.templates = giveaway_templates
        self.counters = giveaway_counters

    async def init_db(self) -> None:
        await self.entradas.create_index([("sorteio_id", 1), ("user_id", 1)], unique=True)
        await self.vencedores.create_index([("sorteio_id", 1), ("user_id", 1)], unique=True)
        await self.templates.create_index([("guild_id", 1), ("nome", 1)], unique=True)
        await self.giveaways.create_index([("guild_id", 1), ("status", 1)])
        await self.giveaways.create_index([("guild_id", 1), ("nome", 1)])

    @staticmethod
    def _normalize(doc: dict) -> Dict[str, Any]:
        d = dict(doc)
        d["id"] = d.pop("_id")
        return d

    async def _next_id(self) -> int:
        doc = await self.counters.find_one_and_update(
            {"_id": "giveaways"},
            {"$inc": {"seq": 1}},
            upsert=True,
            return_document=True,  # equivalente a ReturnDocument.AFTER
        )
        return doc["seq"]

    # ---------- giveaways ----------

    async def create_draft(self, guild_id: int, host_id: int) -> int:
        giveaway_id = await self._next_id()
        doc = {
            "_id": giveaway_id,
            "guild_id": guild_id,
            "channel_id": None,
            "message_id": None,
            "host_id": host_id,
            "nome": None,
            "titulo": "Sorteio",
            "descricao": "",
            "fim_ts": None,
            "vencedores_qtd": 1,
            "status": "rascunho",
            "modo_entradas": "soma",
            "cargos_permitidos": [],
            "modo_permitidos": "qualquer",
            "cargos_bloqueados": [],
            "modo_bloqueados": "qualquer",
            "cargos_bonus": {},
            "requer_tag": False,
            "tag_guild_id": None,
            "criado_em": int(time.time()),
            "finalizado_em": None,
        }
        await self.giveaways.insert_one(doc)
        return giveaway_id

    async def update_fields(self, giveaway_id: int, **fields) -> None:
        if not fields:
            return
        await self.giveaways.update_one({"_id": giveaway_id}, {"$set": fields})

    async def set_status(self, giveaway_id: int, status: str, finalizado_em: Optional[int] = None) -> None:
        update = {"status": status}
        if finalizado_em is not None:
            update["finalizado_em"] = finalizado_em
        await self.giveaways.update_one({"_id": giveaway_id}, {"$set": update})

    async def set_message(self, giveaway_id: int, channel_id: int, message_id: int) -> None:
        await self.giveaways.update_one(
            {"_id": giveaway_id},
            {"$set": {"channel_id": channel_id, "message_id": message_id}},
        )

    async def get(self, giveaway_id: int) -> Optional[Dict[str, Any]]:
        doc = await self.giveaways.find_one({"_id": giveaway_id})
        return self._normalize(doc) if doc else None

    async def find_by_name_or_id(self, guild_id: int, identifier: str) -> Optional[Dict[str, Any]]:
        if identifier.isdigit():
            doc = await self.giveaways.find_one({"_id": int(identifier), "guild_id": guild_id})
            if doc:
                return self._normalize(doc)
        doc = await self.giveaways.find_one(
            {"guild_id": guild_id, "nome": identifier}, sort=[("criado_em", -1)]
        )
        return self._normalize(doc) if doc else None

    async def list_active(self, guild_id: int) -> List[Dict[str, Any]]:
        cursor = self.giveaways.find({"guild_id": guild_id, "status": "ativo"}).sort("fim_ts", 1)
        return [self._normalize(d) async for d in cursor]

    async def list_due(self) -> List[Dict[str, Any]]:
        """Sorteios ativos cujo tempo já acabou (para a task de finalização)."""
        cursor = self.giveaways.find({"status": "ativo", "fim_ts": {"$lte": int(time.time())}})
        return [self._normalize(d) async for d in cursor]

    async def list_all_active_for_restore(self) -> List[Dict[str, Any]]:
        """Usado no startup do bot para re-registrar Views persistentes."""
        cursor = self.giveaways.find({"status": "ativo"})
        return [self._normalize(d) async for d in cursor]

    # ---------- entradas ----------

    async def add_entry(self, giveaway_id: int, user_id: int, entradas: int) -> bool:
        """Retorna True se era uma entrada nova, False se já existia (atualiza contagem)."""
        existing = await self.entradas.find_one({"sorteio_id": giveaway_id, "user_id": user_id})
        await self.entradas.update_one(
            {"sorteio_id": giveaway_id, "user_id": user_id},
            {"$set": {"entradas": entradas}},
            upsert=True,
        )
        return existing is None

    async def get_entries(self, giveaway_id: int) -> List[Dict[str, Any]]:
        cursor = self.entradas.find({"sorteio_id": giveaway_id})
        return [{"user_id": d["user_id"], "entradas": d["entradas"]} async for d in cursor]

    async def count_participants(self, giveaway_id: int) -> int:
        return await self.entradas.count_documents({"sorteio_id": giveaway_id})

    # ---------- vencedores ----------

    async def set_winners(self, giveaway_id: int, user_ids: List[int]) -> None:
        await self.vencedores.delete_many({"sorteio_id": giveaway_id})
        if user_ids:
            await self.vencedores.insert_many(
                [{"sorteio_id": giveaway_id, "user_id": uid, "rerolado": False} for uid in user_ids]
            )

    async def replace_winners(self, giveaway_id: int, old_ids: List[int], new_ids: List[int]) -> None:
        if old_ids:
            await self.vencedores.delete_many(
                {"sorteio_id": giveaway_id, "user_id": {"$in": old_ids}}
            )
        if new_ids:
            await self.vencedores.insert_many(
                [{"sorteio_id": giveaway_id, "user_id": uid, "rerolado": True} for uid in new_ids]
            )

    async def get_winners(self, giveaway_id: int) -> List[int]:
        cursor = self.vencedores.find({"sorteio_id": giveaway_id})
        return [d["user_id"] async for d in cursor]

    # ---------- templates ----------

    async def save_template(self, guild_id: int, nome: str, dados: Dict[str, Any]) -> None:
        await self.templates.update_one(
            {"guild_id": guild_id, "nome": nome},
            {"$set": {"dados": dados}},
            upsert=True,
        )

    async def get_template(self, guild_id: int, nome: str) -> Optional[Dict[str, Any]]:
        doc = await self.templates.find_one({"guild_id": guild_id, "nome": nome})
        return doc["dados"] if doc else None

    async def list_templates(self, guild_id: int) -> List[str]:
        cursor = self.templates.find({"guild_id": guild_id}).sort("nome", 1)
        return [d["nome"] async for d in cursor]
