import asyncio
import json
import tempfile
import unittest
import zlib
from pathlib import Path

from crystal_gateway import IdentifyCoordinator, ShardManager
from crystal_gateway.compression import ZlibStreamDecoder


class CompressionTests(unittest.TestCase):
    def test_single_payload(self):
        encoder = zlib.compressobj()
        raw = json.dumps({"op": 10, "d": {"heartbeat_interval": 45000}}).encode()
        frame = encoder.compress(raw) + encoder.flush(zlib.Z_SYNC_FLUSH)
        decoder = ZlibStreamDecoder()
        self.assertEqual(decoder.feed_frame(frame), [{"op": 10, "d": {"heartbeat_interval": 45000}}])

    def test_split_frame_and_multiple_payloads(self):
        encoder = zlib.compressobj()
        frames = []
        for value in ({"op": 1, "d": None}, {"op": 11, "d": None}):
            frames.append(encoder.compress(json.dumps(value).encode()) + encoder.flush(zlib.Z_SYNC_FLUSH))
        decoder = ZlibStreamDecoder()
        first = frames[0]
        self.assertEqual(decoder.feed_frame(first[:-2]), [])
        self.assertEqual(decoder.feed_frame(first[-2:]), [{"op": 1, "d": None}])
        self.assertEqual(decoder.feed_frame(frames[1]), [{"op": 11, "d": None}])


class IdentifyTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_session_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "identify.json"
            first = IdentifyCoordinator(path, max_concurrency=2)
            second = IdentifyCoordinator(path, max_concurrency=2)
            await first.configure_session_limit({"total": 2, "remaining": 2, "reset_after": 60000, "max_concurrency": 2})
            await first.wait(0)
            await second.wait(1)
            state = json.loads(path.read_text())
            self.assertEqual(state["remaining"], 0)
            self.assertGreater(state["0"], 0)
            self.assertGreater(state["1"], 0)


class ShardManagerTests(unittest.TestCase):
    def test_validates_shard_ids(self):
        coordinator = IdentifyCoordinator(Path(tempfile.gettempdir()) / "crystal-test-identify.json")
        with self.assertRaises(ValueError):
            ShardManager("x", 1, lambda *_: None, shard_ids=[4], shard_count=4, identify_coordinator=coordinator)


if __name__ == "__main__":
    unittest.main()
