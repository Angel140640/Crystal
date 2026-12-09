"""Aplica a personalização de nome do bot em todos os servidores.

Migração independente de discord.py: usa apenas a API REST própria do
Crystal Gateway e os modelos básicos do Gateway.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("crystal.cogs.display_name")

FONT_ID = 3
EFFECT_ID = 2
PRIMARY_COLOR = 16738996
SECONDARY_COLOR = 16761035


class ProfileDecorator:
    def __init__(self, bot: Any):
        self.bot = bot
        self._startup_task: asyncio.Task | None = None

    @property
    def payload(self) -> dict[str, Any]:
        return {
            "display_name_font_id": FONT_ID,
            "display_name_effect_id": EFFECT_ID,
            "display_name_colors": [PRIMARY_COLOR, SECONDARY_COLOR],
        }

    async def cog_load(self) -> None:
        self._startup_task = asyncio.create_task(
            self.apply_profile_to_all(), name="crystal-profile-apply-all"
        )

    async def cog_unload(self) -> None:
        if self._startup_task and not self._startup_task.done():
            self._startup_task.cancel()
            try:
                await self._startup_task
            except asyncio.CancelledError:
                pass

    async def apply_profile(self, guild: Any) -> bool:
        rest = getattr(self.bot, "rest", None)
        if rest is None:
            log.warning("REST ainda não está conectado; perfil não aplicado em %s", guild.id)
            return False
        try:
            await rest.patch(f"/guilds/{guild.id}/members/@me", json=self.payload)
            log.info("Perfil aplicado em %s (%s)", guild.name, guild.id)
            return True
        except Exception:
            log.exception("Falha ao aplicar perfil em %s (%s)", guild.name, guild.id)
            return False

    async def apply_profile_to_all(self) -> None:
        await self.bot.wait_until_ready()
        guilds = list(self.bot.guilds)
        log.info("Aplicando perfil em %s servidores", len(guilds))
        for guild in guilds:
            await self.apply_profile(guild)
            await asyncio.sleep(0.5)
        log.info("Aplicação inicial do perfil concluída")

    async def on_guild_join(self, guild: Any) -> None:
        log.info("Novo servidor: %s (%s)", guild.name, guild.id)
        await self.apply_profile(guild)


async def setup(bot: Any) -> None:
    await bot.add_cog(ProfileDecorator(bot))
