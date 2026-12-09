import unittest
from crystal_gateway.interactions import Interaction, InteractionExpired, InteractionAlreadyResponded
from crystal_gateway.slash import SlashCommand, SlashCommandTree, app_command

class FakeREST:
    def __init__(self): self.calls=[]
    async def post(self,path,**kw): self.calls.append(("POST",path,kw)); return {"id":"m"}
    async def patch(self,path,**kw): self.calls.append(("PATCH",path,kw)); return {"id":"m"}
    async def put(self,path,**kw): self.calls.append(("PUT",path,kw)); return []
    async def get(self,path,**kw): self.calls.append(("GET",path,kw)); return {"id":"m"}
    async def delete(self,path,**kw): self.calls.append(("DELETE",path,kw))
class FakeBot:
    application_id="123"
    rest=FakeREST()

class InteractionTests(unittest.IsolatedAsyncioTestCase):
    def make(self,rest=None):
        return Interaction({"id":"1","application_id":"123","token":"abc","type":2,"data":{"name":"hello"}},rest or FakeREST())
    async def test_initial_response_payload(self):
        i=self.make(); await i.response.send_message("oi",ephemeral=True)
        self.assertEqual(i.rest.calls[0][1],"/interactions/1/abc/callback")
        self.assertEqual(i.rest.calls[0][2]["json"],{"type":4,"data":{"flags":64,"content":"oi"}})
    async def test_duplicate_initial_response_rejected(self):
        i=self.make(); await i.response.defer()
        with self.assertRaises(InteractionAlreadyResponded): await i.response.send_message("x")
    async def test_defer_and_edit_original(self):
        i=self.make(); await i.response.defer(ephemeral=True)
        self.assertEqual(i.rest.calls[0][2]["json"],{"type":5,"data":{"flags":64}})
        await i.edit_original_response(content="feito")
        self.assertIn("/messages/@original",i.rest.calls[1][1])
    async def test_followup(self):
        i=self.make(); await i.followup.send("extra")
        self.assertEqual(i.rest.calls[0][1],"/webhooks/123/abc")
    async def test_expired(self):
        i=self.make(); i.created_at-=901
        with self.assertRaises(InteractionExpired): await i.response.defer()
    async def test_original_fetch_and_delete(self):
        i=self.make(); await i.original_response(); await i.delete_original_response()
        self.assertEqual([x[0] for x in i.rest.calls],["GET","DELETE"])

class SlashTests(unittest.IsolatedAsyncioTestCase):
    async def test_payload_types_and_required(self):
        async def ping(interaction, count:int, loud:bool=False): pass
        p=SlashCommand(ping,"ping","Test").to_payload()
        self.assertEqual([x["type"] for x in p["options"]],[4,5])
        self.assertEqual([x["required"] for x in p["options"]],[True,False])
    async def test_dispatch(self):
        bot=FakeBot(); tree=SlashCommandTree(bot); seen=[]
        async def hi(interaction, count:int): seen.append(count)
        tree.add_command(SlashCommand(hi,"hi","Hi"))
        class I: guild_id=None; data={"name":"hi","options":[{"name":"count","value":7}]}
        self.assertTrue(await tree.dispatch(I())); self.assertEqual(seen,[7])
    async def test_sync_route(self):
        bot=FakeBot(); tree=SlashCommandTree(bot)
        async def hi(interaction): pass
        tree.add_command(SlashCommand(hi,"hi","Hi"))
        await tree.sync(guild_id=456)
        self.assertEqual(bot.rest.calls[0][1],"/applications/123/guilds/456/commands")
    async def test_decorator_metadata(self):
        @app_command(name="teste",description="Teste")
        async def test(interaction): pass
        self.assertEqual(test.__crystal_slash_command__.name,"teste")

if __name__=="__main__": unittest.main()
