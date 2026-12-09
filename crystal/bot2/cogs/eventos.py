from utils.cache import cached_find_one, invalidate
import discord
from discord.ext import commands, tasks
import aiohttp 
from datetime import datetime
from utils.db import prefixes, afk_users 
import socket
import os

DEFAULT_PREFIX = "*"

class Eventos(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.index = 0
        self.ja_enviou_boot = False 
        self.status_loop.start()

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return

        # =========================
        # VERIFICAR MENÇÕES AFK
        # =========================
        for user in message.mentions:
            # CORREÇÃO: Usamos 'afk_users' direto, SEM 'self.bot.db'
            data = await cached_find_one(afk_users, {"user_id": user.id}, ttl=12)

            if data:
                await message.reply(f"<:zzz:1486951569600811130> {user.name} está AFK: {data['motivo']}")

        # =========================
        # REMOVER AFK DE QUEM FALOU
        # =========================
        # CORREÇÃO: Usamos 'afk_users' direto
        data = await cached_find_one(afk_users, {"user_id": message.author.id}, ttl=12)

        if data:
            await afk_users.delete_one({"user_id": message.author.id})
            invalidate(afk_users, {"user_id": message.author.id})
            await message.reply("<:acenando:1487106441369223198> | Bem-vindo de volta! Você saiu do AFK.")

        # =========================
        # MENÇÃO AO BOT (PREFIXO)
        # =========================
        if message.content.strip() in [f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"] and not message.reference:
            
            # CORREÇÃO: Usamos 'prefixes' direto
            data = await cached_find_one(prefixes, {"guild_id": message.guild.id}, ttl=30)
            
            server_prefix = data["prefix"] if data and "prefix" in data else DEFAULT_PREFIX

            embed = discord.Embed(
                description=f"<:acenando:1487106441369223198> Olá {message.author.mention}! "
                            f"O meu prefixo neste servidor é: `{server_prefix}`!\n"
                            f"Utilize o comando `{server_prefix}crystal` para ver todas as minhas funcionalidades!",
                color=0xF07EE1 # Cor Ciano/Crystal
            )
            embed.set_author(name=self.bot.user.name, icon_url=self.bot.user.display_avatar.url)

            view = discord.ui.View()
            view.add_item(discord.ui.Button(label="Top.gg", url="https://top.gg/bot/1467485433289248952?s=0b09c76e493d9"))
            view.add_item(discord.ui.Button(label="Website", url="https://site.crystalbot.xyz"))

            await message.channel.send(embed=embed, view=view)

    @tasks.loop(seconds=15)
    async def status_loop(self):
        await self.bot.wait_until_ready()

        shard_id = self.bot.shard_ids[0] if self.bot.shard_ids else 0 
      
        status_list = [
            f" {DEFAULT_PREFIX}crystal | Crystal ★",
            " Desenvolvido por arc4NG3Lane",
            f" A Janja quer me colocar no Vasco 😭"
        ]

        activity = discord.Activity(type=discord.ActivityType.playing, name=status_list[self.index])
        await self.bot.change_presence(activity=activity)
        self.index = (self.index + 1) % len(status_list)

    @status_loop.before_loop
    async def before_status(self):
        await self.bot.wait_until_ready()

async def setup(bot):
    await bot.add_cog(Eventos(bot))
