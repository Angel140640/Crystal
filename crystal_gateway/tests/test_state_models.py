import asyncio
import unittest

from crystal_gateway import ConnectionState, EventDispatcher, User, Guild, Channel, Message


class ModelTests(unittest.TestCase):
    def test_user_and_mentions(self):
        user = User.from_payload({"id": "123", "username": "crystal", "global_name": "Crystal"})
        self.assertEqual(user.display_name, "Crystal")
        self.assertEqual(user.mention, "<@123>")

    def test_guild_nested_objects(self):
        guild = Guild.from_payload({
            "id": "1", "name": "Test",
            "roles": [{"id": "2", "name": "Admin", "permissions": "8"}],
            "channels": [{"id": "3", "type": 0, "name": "geral"}],
            "members": [{"user": {"id": "4", "username": "Ana"}, "roles": ["2"]}],
        })
        self.assertEqual(guild.roles["2"].name, "Admin")
        self.assertEqual(guild.channels["3"].name, "geral")
        self.assertEqual(guild.members["4"].display_name, "Ana")


class StateTests(unittest.IsolatedAsyncioTestCase):
    async def test_dispatch_populates_cache(self):
        state = ConnectionState(message_cache_size=2)
        await state.process("READY", {"user": {"id": "10", "username": "bot"}, "guilds": [{"id": "1"}]})
        self.assertEqual(state.user.id, "10")
        self.assertTrue(state.get_guild("1").unavailable)
        await state.process("GUILD_CREATE", {"id": "1", "name": "Guild", "channels": [{"id": "20", "type": 0}]})
        await state.process("MESSAGE_CREATE", {"id": "100", "channel_id": "20", "content": "oi", "author": {"id": "11", "username": "u"}})
        self.assertEqual(state.get_message("100").content, "oi")
        self.assertEqual(state.get_channel("20").name, None)
        await state.process("MESSAGE_CREATE", {"id": "101", "channel_id": "20", "content": "2"})
        await state.process("MESSAGE_CREATE", {"id": "102", "channel_id": "20", "content": "3"})
        self.assertIsNone(state.get_message("100"))

    async def test_message_update_merges_cached_payload(self):
        state = ConnectionState()
        await state.process("MESSAGE_CREATE", {"id": "1", "channel_id": "2", "content": "before"})
        await state.process("MESSAGE_UPDATE", {"id": "1", "channel_id": "2", "edited_timestamp": "now"})
        self.assertEqual(state.get_message("1").content, "before")
        self.assertEqual(state.get_message("1").edited_timestamp, "now")

    async def test_dispatcher_listener_and_wait_for(self):
        events = EventDispatcher()
        seen = []
        events.add_listener(lambda value: seen.append(value), "on_ready")
        waiter = asyncio.create_task(events.wait_for("ready", timeout=1))
        await asyncio.sleep(0)
        await events.dispatch("READY", "ok")
        self.assertEqual(seen, ["ok"])
        self.assertEqual(await waiter, "ok")


if __name__ == "__main__":
    unittest.main()
