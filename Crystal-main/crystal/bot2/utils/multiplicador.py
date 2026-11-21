import time
from utils.db import users


async def get_multiplicador(user_id: int):
    data = await users.find_one({"user_id": user_id})

    if not data:
        return 1

    if data.get("premium_until", 0) > int(time.time()):
        return 1.5

    return 1