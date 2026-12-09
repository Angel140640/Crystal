import unittest

from crystal_gateway import DiscordREST, DiscordHTTPError, Forbidden


class FakeResponse:
    def __init__(self, status, payload, headers=None):
        self.status = status
        self.payload = payload
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def text(self):
        return str(self.payload)

    async def json(self, content_type=None):
        return self.payload


class FakeSession:
    closed = False

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


class RESTTests(unittest.IsolatedAsyncioTestCase):
    def test_route_key_preserves_major_parameters(self):
        key = DiscordREST._route_key("GET", "/channels/123/messages/456")
        self.assertEqual(key, "GET /channels/123/messages/:id")

    async def test_request_auth_and_json(self):
        session = FakeSession([FakeResponse(200, {"id": "42"})])
        rest = DiscordREST("test-token", session=session)
        result = await rest.get("/users/@me")
        self.assertEqual(result, {"id": "42"})
        self.assertEqual(session.calls[0][2]["headers"]["Authorization"], "Bot test-token")
        await rest.close()

    async def test_429_is_retried(self):
        session = FakeSession([
            FakeResponse(429, {"retry_after": 0.01, "global": False}),
            FakeResponse(200, {"ok": True}),
        ])
        rest = DiscordREST("test-token", session=session, max_retries=1)
        result = await rest.get("/users/@me")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(session.calls), 2)
        await rest.close()

    async def test_http_error_mapping(self):
        session = FakeSession([FakeResponse(403, {"message": "Missing Permissions", "code": 50013})])
        rest = DiscordREST("test-token", session=session)
        with self.assertRaises(Forbidden) as caught:
            await rest.get("/guilds/123")
        self.assertEqual(caught.exception.code, 50013)
        await rest.close()


if __name__ == "__main__":
    unittest.main()
