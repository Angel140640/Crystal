
from discord.ext import commands, tasks

from utils.db import youtube_config
from utils.youtube import (
    buscar_ultimo_video, montar_mensagem,
)

MODO_LABEL = {"text": "💬 Texto", "embed": "🎨 Embed", "both": "📋 Texto + Embed"}
COR_YT = 0xFF0000
VIDEO_EXEMPLO = {"video_id": "dQw4w9WgXcQ", "title": "Título de exemplo do vídeo"}


# ══════════════════════════════════════════════════════════════════
# LOOP — checa os canais ativos e manda a notificação quando sai vídeo novo
# ══════════════════════════════════════════════════════════════════

class LoopYoutubeMixin:

    @tasks.loop(minutes=5)
    async def loop_youtube(self):
        try:
            configs = await youtube_config.find({"ativo": True}).to_list(length=1000)
        except Exception:
            return

        for cfg in configs:
            # bot.get_guild só acha a guild no shard que é dono dela — com crystal
            # e arcane rodando juntos isso evita notificar 2x.
            guild = self.bot.get_guild(cfg.get("guild_id"))
            if not guild:
                continue

            canal = guild.get_channel(cfg.get("canal_id") or 0)
            yt_channel_id = cfg.get("yt_channel_id")
            if not canal or not yt_channel_id:
                continue

            video = await buscar_ultimo_video(self.bot.session, yt_channel_id)
            if not video or video["video_id"] == cfg.get("last_video_id"):
                continue

            try:
                content, embed = montar_mensagem(cfg, video["video_id"], video["title"])
                await canal.send(content=content, embed=embed)
            except Exception:
                pass

            await youtube_config.update_one(
                {"_id": cfg["_id"]},
                {"$set": {"last_video_id": video["video_id"]}},
            )

    @loop_youtube.before_loop
    async def before_loop_youtube(self):
        await self.bot.wait_until_ready()


# ══════════════════════════════════════════════════════════════════
# PAINEL INTERATIVO
# ══════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════
# COG
# ══════════════════════════════════════════════════════════════════

class YoutubeNotify(commands.Cog, LoopYoutubeMixin):
    def __init__(self, bot):
        self.bot = bot
        self.loop_youtube.start()

    def cog_unload(self):
        self.loop_youtube.cancel()


async def setup(bot):
    await bot.add_cog(YoutubeNotify(bot))
