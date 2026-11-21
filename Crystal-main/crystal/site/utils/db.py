from motor.motor_asyncio import AsyncIOMotorClient
import os

client = AsyncIOMotorClient(os.getenv("MONGO_URI"))

db = client["crystal"]

shards = db["shards"]
config_servidores = db["config_servidores"]