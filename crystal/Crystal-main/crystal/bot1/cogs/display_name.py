import asyncio

import discord
from discord.ext import commands
from discord.http import Route

# FONTES
# 1 - Bangers
# 2 - BioRhyme
# 3 - Cherry Bomb
# 4 - Chicle
# 5 - Compagnon
# 6 - Museo Moderno
# 7 - Neo-Castel
# 8 - Pixelify Sans
# 9 - Ribes
# 10 - Sinistre
# 11 - GG Sans
# 12 - Zilla Slab

FONT_ID = 3               
EFFECT_ID = 2             # Gradient

# Verde escuro â†’ Verde claro
PRIMARY_COLOR = 16738996
SECONDARY_COLOR = 16761035


class ProfileDecorator(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        asyncio.create_task(self.apply_profile_to_all())

    # ------------------------------------------------------

    @property
    def payload(self):
        return {
            "display_name_font_id": FONT_ID,
            "display_name_effect_id": EFFECT_ID,
            "display_name_colors": [
                PRIMARY_COLOR,
                SECONDARY_COLOR
            ]
        }

    async def apply_profile(self, guild: discord.Guild):

        route = Route(
            "PATCH",
            "/guilds/{guild_id}/members/@me",
            guild_id=guild.id
        )

        try:
            await self.bot.http.request(route, json=self.payload)

            print(
                f"âœ… Perfil aplicado em "
                f"{guild.name} ({guild.id})"
            )

        except discord.HTTPException as e:

            print(
                f"âŒ {guild.name}: {e}"
            )

    # ------------------------------------------------------

    async def apply_profile_to_all(self):

        await self.bot.wait_until_ready()

        print(
            f"ðŸŽ¨ Aplicando perfil em "
            f"{len(self.bot.guilds)} servidores..."
        )

        for guild in self.bot.guilds:

            await self.apply_profile(guild)

            # Rate Limit vÃ¡ se foder
            await asyncio.sleep(0.5)

        print("ðŸ’š Perfil aplicado em todos os servidores!")

    # ------------------------------------------------------

    @commands.Cog.listener()
    async def on_guild_join(self, guild):

        print(
            f"âž• Novo servidor: {guild.name}"
        )

        await self.apply_profile(guild)


async def setup(bot):
    await bot.add_cog(ProfileDecorator(bot))
