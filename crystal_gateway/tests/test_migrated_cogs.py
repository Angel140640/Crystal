import asyncio
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COG = ROOT / "crystal" / "bot1" / "cogs_gateway" / "display_name.py"
spec = importlib.util.spec_from_file_location("migrated_display_name", COG)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FakeREST:
    def __init__(self):
        self.calls = []

    async def patch(self, path, **kwargs):
        self.calls.append((path, kwargs))
        return {"ok": True}


class FakeBot:
    def __init__(self):
        self.rest = FakeREST()
        self.guilds = []
        self.ready = asyncio.Event()

    async def wait_until_ready(self):
        await self.ready.wait()


class MigratedDisplayNameTests(unittest.IsolatedAsyncioTestCase):
    async def test_payload_matches_original_configuration(self):
        cog = module.ProfileDecorator(FakeBot())
        self.assertEqual(cog.payload, {
            "display_name_font_id": 3,
            "display_name_effect_id": 2,
            "display_name_colors": [16738996, 16761035],
        })

    async def test_profile_uses_gateway_rest(self):
        bot = FakeBot()
        cog = module.ProfileDecorator(bot)
        guild = type("Guild", (), {"id": 123, "name": "Teste"})()
        self.assertTrue(await cog.apply_profile(guild))
        self.assertEqual(len(bot.rest.calls), 1)
        path, kwargs = bot.rest.calls[0]
        self.assertEqual(path, "/guilds/123/members/@me")
        self.assertEqual(kwargs["json"], cog.payload)

    async def test_guild_join_applies_profile(self):
        bot = FakeBot()
        cog = module.ProfileDecorator(bot)
        guild = type("Guild", (), {"id": 456, "name": "Novo"})()
        await cog.on_guild_join(guild)
        self.assertEqual(bot.rest.calls[0][0], "/guilds/456/members/@me")

    async def test_missing_rest_returns_false(self):
        bot = FakeBot()
        bot.rest = None
        cog = module.ProfileDecorator(bot)
        guild = type("Guild", (), {"id": 789, "name": "Sem REST"})()
        self.assertFalse(await cog.apply_profile(guild))

    async def test_cog_load_and_unload_manage_task(self):
        bot = FakeBot()
        cog = module.ProfileDecorator(bot)
        await cog.cog_load()
        self.assertIsNotNone(cog._startup_task)
        await cog.cog_unload()
        self.assertTrue(cog._startup_task.cancelled())


if __name__ == "__main__":
    unittest.main()
