import asyncio, unittest
from types import SimpleNamespace
from crystal_gateway.commands import (CrystalBot, Cog, command, group, has_permissions, cooldown, CommandOnCooldown)
from crystal_gateway.models import User, Message, Channel, Guild, Member
from crystal_gateway.tasks import loop

class FakeChannel:
    id='10'
    async def send(self, content=None, **kwargs): return content

class CommandFrameworkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot=CrystalBot(command_prefix='!',intents=0)
        self.bot.state.channels['10']=FakeChannel()
        self.author=User('20','tester')
        self.message=Message('30','10','!ping',self.author)
    async def test_prefix_command(self):
        called=[]
        @self.bot.command(name='ping',aliases=['p'])
        async def ping(ctx): called.append(ctx.author.id)
        await self.bot.process_commands(self.message)
        self.assertEqual(called,['20'])

    async def test_gateway_message_dispatch_runs_command(self):
        called=[]
        @self.bot.command(name='ping')
        async def ping(ctx): called.append(ctx.author.id)
        payload={"id":"31","channel_id":"10","content":"!ping","author":{"id":"20","username":"tester"}}
        await self.bot._on_gateway_event("MESSAGE_CREATE",payload)
        self.assertEqual(called,['20'])
    async def test_cog_command_and_listener(self):
        called=[]
        class Example(Cog):
            @command()
            async def hello(self,ctx,name): called.append(name)
            async def on_message(self,message): called.append('event')
        await self.bot.add_cog(Example())
        self.message.content='!hello Crystal'
        await self.bot.process_commands(self.message)
        self.assertEqual(called,['Crystal'])
    async def test_group_subcommand(self):
        called=[]
        class Example(Cog):
            @group()
            async def config(self,ctx): called.append('root')
            @config.command(name='set')
            async def config_set(self,ctx,key,value): called.append((key,value))
        await self.bot.add_cog(Example())
        self.message.content='!config set prefix ?'
        await self.bot.process_commands(self.message)
        self.assertEqual(called,[('prefix','?')])
    async def test_cooldown(self):
        called=[]
        class Example(Cog):
            @command()
            @cooldown(1,60)
            async def once(self,ctx): called.append(True)
        errors=[]
        self.bot.add_listener(lambda ctx, exc: errors.append(exc), "on_command_error")
        await self.bot.add_cog(Example()); self.message.content='!once'
        await self.bot.process_commands(self.message)
        await self.bot.process_commands(self.message)
        self.assertEqual(called,[True])
        self.assertIsInstance(errors[0], CommandOnCooldown)
    async def test_extension_load(self):
        import tempfile, pathlib, sys
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d); (path/'sample_ext.py').write_text('from crystal_gateway.commands import Cog, command\nclass X(Cog):\n @command()\n async def x(self, ctx): pass\nasync def setup(bot):\n await bot.add_cog(X())\n')
            sys.path.insert(0,d)
            try:
                await self.bot.load_extension('sample_ext')
                self.assertIn('x',self.bot._commands)
            finally: sys.path.remove(d); sys.modules.pop('sample_ext',None)
    async def test_remove_cog_unregisters_command(self):
        class Example(Cog):
            @command()
            async def hello(self,ctx): pass
        await self.bot.add_cog(Example()); await self.bot.remove_cog('Example')
        self.assertNotIn('hello',self.bot._commands)

    async def test_cog_periodic_task_starts_and_stops(self):
        calls=[]
        class Example(Cog):
            @loop(seconds=0.01, count=1)
            async def pulse(self): calls.append(True)
        cog=Example(); await self.bot.add_cog(cog)
        task=cog.pulse.get_task()
        await asyncio.wait_for(task, timeout=0.5)
        self.assertEqual(calls,[True])

if __name__=='__main__': unittest.main()
