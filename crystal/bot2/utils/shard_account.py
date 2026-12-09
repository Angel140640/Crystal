import time
import traceback
from discord.ext import tasks
from utils.db import shards
import os
from dotenv import load_dotenv

load_dotenv()
INSTANCE_ID = os.getenv("INSTANCE_ID", "default")

def create_shard_stats(bot):

    @tasks.loop(seconds=30)
    async def update_shards():
        print("========== SHARD UPDATE ==========")

        print(f"Instance: {getattr(bot, INSTANCE_ID, 'SEM_INSTANCE_ID')}")
        print(f"Guilds totais: {len(bot.guilds)}")
        print(f"Users em cache: {len(bot.users)}")
        print(f"Shards: {list(bot.shards.keys())}")

        for shard_id, shard in bot.shards.items():
            guilds = [
                guild
                for guild in bot.guilds
                if guild.shard_id == shard_id
            ]

            guild_count = len(guilds)
            member_count = sum(g.member_count or 0 for g in guilds)

            print(
                f"Shard {shard_id}: "
                f"{guild_count} guild(s) | "
                f"{member_count} membro(s)"
            )

            try:
                result = await shards.update_one(
                    {
                        "instance": getattr(bot, "instance_id", "default"),
                        "shard_id": shard_id,
                    },
                    {
                        "$set": {
                            "instance": getattr(bot, "instance_id", "default"),
                            "shard_id": shard_id,
                            "guilds": guild_count,
                            "members": member_count,
                            "users_cache": len(bot.users),
                            "latency": round(shard.latency * 1000),
                            "updated_at": int(time.time()),
                        }
                    },
                    upsert=True,
                )

                print(
                    f"Mongo OK | "
                    f"matched={result.matched_count} "
                    f"modified={result.modified_count} "
                    f"upserted={result.upserted_id}"
                )

            except Exception:
                print("ERRO AO SALVAR NO MONGO:")
                traceback.print_exc()

        print("==================================")

    @update_shards.before_loop
    async def before_update():
        await bot.wait_until_ready()
        print("Shard updater iniciado.")

    return update_shards    