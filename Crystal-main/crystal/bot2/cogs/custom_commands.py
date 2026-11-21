"""
Comandos personalizados criados pela dashboard.
Cada servidor pode ter até 50 comandos de PREFIXO próprios (ex.: `*boasvindas`),
guardados no Mongo (collection `custom_commands`) e executados aqui via
`on_message`, usando o mesmo prefixo configurado pelo servidor (cogs/prefix.py)
— não são mais slash commands, então não é preciso registrar nada no
`bot.tree` nem esperar sincronização de comandos do Discord.
"""
from utils.cache import cached_find_one, invalidate
import discord
from discord.ext import commands, tasks

from utils.db import custom_commands, prefixes
from utils.ban_decorator import _is_user_banned, _is_server_banned

DEFAULT_PREFIX = "*"  # precisa bater com DEFAULT_PREFIX em app.py


def _apply_placeholders(text: str, message: discord.Message) -> str:
    if not text:
        return text
    user = message.author
    guild = message.guild
    channel = message.channel
    out = (
        text
        .replace("{user}", user.mention)
        .replace("{user.mention}", user.mention)
        .replace("{user.name}", getattr(user, "display_name", user.name))
        .replace("{user.tag}", str(user))
        .replace("{user.id}", str(user.id))
    )
    if guild:
        out = (
            out
            .replace("{guild}", guild.name)
            .replace("{guild.name}", guild.name)
            .replace("{server}", guild.name)
            .replace("{guild.id}", str(guild.id))
            .replace("{guild.size}", str(guild.member_count))
            .replace("{members}", str(guild.member_count))
            .replace("{member_count}", str(guild.member_count))
        )
    if channel:
        out = out.replace("{channel}", getattr(channel, "mention", getattr(channel, "name", ""))).replace("{channel.id}", str(channel.id))
    return out


def _build_embed(cfg: dict, message: discord.Message) -> discord.Embed | None:
    if not cfg:
        return None
    if not (cfg.get("title") or cfg.get("description") or cfg.get("footer")):
        return None
    color_str = (cfg.get("color") or "#5865F2").lstrip("#")
    try:
        color = int(color_str, 16)
    except ValueError:
        color = 0x5865F2
    embed = discord.Embed(color=color)
    if cfg.get("title"):
        embed.title = _apply_placeholders(cfg["title"], message)
    if cfg.get("description"):
        embed.description = _apply_placeholders(cfg["description"], message)
    if cfg.get("footer"):
        embed.set_footer(text=_apply_placeholders(cfg["footer"], message))
    if cfg.get("thumbnail") == "user_avatar":
        embed.set_thumbnail(url=str(message.author.display_avatar.url))
    elif cfg.get("thumbnail") == "guild_icon" and message.guild and message.guild.icon:
        embed.set_thumbnail(url=str(message.guild.icon.url))
    elif cfg.get("thumbnail", "").startswith("http"):
        embed.set_thumbnail(url=cfg["thumbnail"])
    if cfg.get("image"):
        embed.set_image(url=cfg["image"])
    for field in (cfg.get("fields") or []):
        embed.add_field(
            name=_apply_placeholders(field.get("name") or "\u200b", message),
            value=_apply_placeholders(field.get("value") or "\u200b", message),
            inline=bool(field.get("inline", False)),
        )
    return embed


def _build_view(buttons: list[dict]) -> discord.ui.View | None:
    if not buttons:
        return None
    view = discord.ui.View(timeout=None)
    for b in buttons[:5]:
        url = b.get("url", "")
        if not url.startswith("http"):
            continue
        view.add_item(discord.ui.Button(
            label=(b.get("label") or "Link")[:80],
            url=url,
            emoji=b.get("emoji") or None,
            style=discord.ButtonStyle.link,
        ))
    return view


class CustomCommands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # guild_id -> {nome: doc}
        self._cache: dict[int, dict[str, dict]] = {}
        self._synced_hash: dict[int, str] = {}

    async def cog_load(self):
        self.sync_loop.start()

    async def cog_unload(self):
        self.sync_loop.cancel()

    async def _get_prefix(self, guild_id: int) -> str:
        doc = await cached_find_one(prefixes, {"guild_id": guild_id}, ttl=30)
        return (doc or {}).get("prefix", DEFAULT_PREFIX)

    async def _executar(self, message: discord.Message, doc: dict):
        cmd_type = doc.get("type", "text")
        text = doc.get("text", "")
        embed_cfg = doc.get("embed") or {}
        buttons = doc.get("buttons") or []

        content = _apply_placeholders(text, message) if cmd_type in ("text", "both") and text else None
        embed = _build_embed(embed_cfg, message) if cmd_type in ("embed", "both") else None
        view = _build_view(buttons)
        if not content and not embed:
            content = "\u200b"
        await message.reply(content=content, embed=embed, view=view, mention_author=False)

    async def sync_all(self):
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            docs = await custom_commands.find({"guild_id": guild.id}).to_list(length=100)
            h = str(sorted((d.get("name"), d.get("type"), d.get("text"), str(d.get("embed")), str(d.get("buttons"))) for d in docs))
            if self._synced_hash.get(guild.id) == h:
                continue
            self._synced_hash[guild.id] = h
            self._cache[guild.id] = {d["name"]: d for d in docs if d.get("name")}
            print(f"✅ {len(docs)} comando(s) personalizado(s) atualizado(s) em {guild.name}")

    @tasks.loop(seconds=60)
    async def sync_loop(self):
        try:
            await self.sync_all()
        except Exception as e:
            print(f"⚠️ Erro no loop de comandos personalizados: {e}")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        docs = self._cache.get(message.guild.id)
        if not docs:
            return

        prefixo = await self._get_prefix(message.guild.id)
        if not message.content.startswith(prefixo):
            return
        resto = message.content[len(prefixo):].strip()
        if not resto:
            return
        nome = resto.split(maxsplit=1)[0].lower()

        doc = docs.get(nome)
        if doc is None:
            return

        # não deixa um comando personalizado sobrepor um comando nativo do
        # bot (ex.: alguém criando um comando chamado "ban" pela dashboard).
        ctx = await self.bot.get_context(message)
        if ctx.valid:
            return

        # usuário/servidor banido não executa comandos dinâmicos (mesma regra do @not_banned)
        if await _is_user_banned(message.author.id) or await _is_server_banned(message.guild.id):
            return

        try:
            await self._executar(message, doc)
        except discord.HTTPException as e:
            print(f"❌ Erro ao executar comando personalizado {nome} em {message.guild.id}: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(CustomCommands(bot))
