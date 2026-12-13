"""Shim `discord`: com CRYSTAL_GATEWAY=1 registra módulos `discord*` falsos apontando para a camada Crystal.

Uso (no topo do app.py, ANTES de importar qualquer cog):
    from crystalgateway.shim import ativar
    ativar()          # devolve True se o shim foi instalado; False se CRYSTAL_GATEWAY=0 (usa o discord.py real)
Nunca instala se o discord.py já foi importado (evita mistura das duas implementações).
"""
from __future__ import annotations

import os
import sys
import types

__all__ = ["ativar", "montar"]


def _mod(nome: str, **attrs) -> types.ModuleType:
    m = types.ModuleType(nome)
    m.__dict__.update(attrs)
    m.__path__ = []          # permite `import discord.ext.commands` e `from discord.ext import commands`
    return m


def montar() -> dict[str, types.ModuleType]:
    from .compat import (app_commands as ac, bot as cbot, canais, colour, commands as cmd, embed, enums, errors,
                         eventos, intents, interaction, misc, models, permissions, tasks as ctasks, ui as cui)
    from .compat import cog as ccog

    utils = _mod("discord.utils", utcnow=misc.utcnow, format_dt=misc.format_dt, get=misc.get, find=misc.find,
                 snowflake_time=misc.snowflake_time, escape_markdown=misc.escape_markdown,
                 escape_mentions=misc.escape_mentions, MISSING=None)
    abc = _mod("discord.abc", User=models.User, GuildChannel=canais._CanalGuild, Messageable=canais._Mensageavel,
               Snowflake=misc.Object)
    ui = _mod("discord.ui", **{n: getattr(cui, n) for n in dir(cui) if not n.startswith("_")})
    ui.Select = cui.Select
    ui.select = cui.select
    ui.button = cui.button
    tasks = _mod("discord.ext.tasks", loop=ctasks.loop, Loop=ctasks.Loop)
    commands = _mod("discord.ext.commands", **{n: getattr(cmd, n) for n in dir(cmd) if not n.startswith("_")})
    commands.Cog = ccog.Cog
    commands.GroupCog = ccog.GroupCog
    commands.Bot = cbot.Bot
    commands.AutoShardedBot = cbot.AutoShardedBot
    commands.AppCommandError = ac.AppCommandError
    commands.TransformerError = ac.TransformerError
    commands.Context = cmd.Context
    commands.hybrid = _mod("discord.ext.commands.hybrid", HybridCommand=cmd.HybridCommand, HybridGroup=cmd.HybridGroup, HybridAppCommand=cmd._AppHibrido)
    commands.when_mentioned = lambda bot, msg: [f"<@{bot.user.id}> ", f"<@!{bot.user.id}> "]
    commands.when_mentioned_or = lambda *p: (lambda bot, msg: [*commands.when_mentioned(bot, msg), *p])
    ext = _mod("discord.ext", commands=commands, tasks=tasks)
    app_commands = _mod("discord.app_commands", **{n: getattr(ac, n) for n in dir(ac) if not n.startswith("_")})
    http = _mod("discord.http", Route=_Route)
    discord = _mod("discord", __version__="2.7.1-crystal", version_info=types.SimpleNamespace(major=2, minor=7, micro=1),
                   utils=utils, ui=ui, ext=ext, abc=abc, app_commands=app_commands, http=http,
                   Embed=embed.Embed, Color=colour.Colour, Colour=colour.Colour, File=misc.File, Object=misc.Object,
                   AllowedMentions=misc.AllowedMentions, Intents=intents.Intents, ButtonStyle=enums.ButtonStyle, MessageType=enums.MessageType,
                   TextStyle=enums.TextStyle, ChannelType=enums.ChannelType, InteractionType=enums.InteractionType,
                   Permissions=permissions.Permissions, PermissionOverwrite=permissions.PermissionOverwrite,
                   DiscordException=errors.DiscordException, HTTPException=errors.HTTPException,
                   Forbidden=errors.Forbidden, NotFound=errors.NotFound, Member=models.Member, User=models.User,
                   Role=models.Role, Message=models.Message, Attachment=models.Attachment, Asset=models.Asset,
                   MessageReference=models.MessageReference, Guild=canais.Guild, TextChannel=canais.TextChannel,
                   VoiceChannel=canais.VoiceChannel, CategoryChannel=canais.CategoryChannel, Thread=canais.Thread,
                   ForumChannel=canais.ForumChannel, DMChannel=canais.DMChannel, Interaction=interaction.Interaction,
                   InteractionResponse=interaction.InteractionResponse, SelectOption=cui.SelectOption,
                   SeparatorSpacing=cui._Spacing, MediaGalleryItem=cui.MediaGalleryItem,
                   VoiceState=eventos.VoiceState, RawReactionActionEvent=eventos.RawReactionActionEvent, RawMessageDeleteEvent=eventos.RawMessageDeleteEvent, RawMessageUpdateEvent=eventos.RawMessageUpdateEvent, AuditLogEntry=canais.AuditLogEntry, Invite=eventos.Invite, MessageFlags=models.MessageFlags, AppCommandOptionType=enums.AppCommandOptionType,
                   PartialEmoji=eventos._PartialEmoji, Emoji=models.Emoji, GuildSticker=models.GuildSticker, Poll=models.Poll,
                   StageChannel=canais.StageChannel, StickerFormatType=enums.StickerFormatType, WebhookMessage=models.Message, InteractionMessage=models.Message, Webhook=interaction._Followup, Reaction=eventos.Reaction, Client=cbot.Bot)
    for k, v in _extras().items():
        setattr(discord, k, v)
    mods = {"discord": discord, "discord.ext": ext, "discord.ext.commands": commands, "discord.ext.commands.hybrid": commands.hybrid, "discord.ext.tasks": tasks,
            "discord.ui": ui, "discord.utils": utils, "discord.app_commands": app_commands, "discord.abc": abc,
            "discord.http": http}
    return mods


class _Route:
    BASE = "https://discord.com/api/v10"
    def __init__(self, metodo, caminho, **params):
        self.metodo = metodo
        self.caminho = caminho.format(**{k: v for k, v in params.items()}) if params else caminho
        self.url = self.BASE + self.caminho


def _extras() -> dict:
    """Constantes/enums pequenos que o discord.py expõe e as cogs referenciam."""
    import enum
    class Status(enum.Enum):
        online = "online"; offline = "offline"; idle = "idle"; dnd = "dnd"; do_not_disturb = "dnd"; invisible = "invisible"
        def __str__(self): return self.value
    class ActivityType(enum.Enum):
        unknown = -1; playing = 0; streaming = 1; listening = 2; watching = 3; custom = 4; competing = 5
    class Activity:
        def __init__(self, *, name=None, type=ActivityType.playing, url=None, state=None, **kw): self.name, self.type, self.url, self.state = name, type, url, state
    class Game(Activity):
        def __init__(self, name, **kw): super().__init__(name=name, type=ActivityType.playing)
    class Streaming(Activity):
        def __init__(self, *, name, url, **kw): super().__init__(name=name, type=ActivityType.streaming, url=url)
    class CustomActivity(Activity):
        def __init__(self, name, *, emoji=None, **kw): super().__init__(name=name, type=ActivityType.custom, state=name)
    class AuditLogAction(enum.Enum):
        guild_update = 1
        channel_create = 10
        channel_update = 11
        channel_delete = 12
        overwrite_create = 13
        overwrite_update = 14
        overwrite_delete = 15
        kick = 20
        member_prune = 21
        ban = 22
        unban = 23
        member_update = 24
        member_role_update = 25
        member_move = 26
        member_disconnect = 27
        bot_add = 28
        role_create = 30
        role_update = 31
        role_delete = 32
        invite_create = 40
        invite_update = 41
        invite_delete = 42
        webhook_create = 50
        webhook_update = 51
        webhook_delete = 52
        emoji_create = 60
        emoji_update = 61
        emoji_delete = 62
        message_delete = 72
        message_bulk_delete = 73
        message_pin = 74
        message_unpin = 75
        integration_create = 80
        integration_update = 81
        integration_delete = 82
        stage_instance_create = 83
        stage_instance_update = 84
        stage_instance_delete = 85
        sticker_create = 90
        sticker_update = 91
        sticker_delete = 92
        scheduled_event_create = 100
        scheduled_event_update = 101
        scheduled_event_delete = 102
        thread_create = 110
        thread_update = 111
        thread_delete = 112
        app_command_permission_update = 121
        soundboard_sound_create = 130
        soundboard_sound_update = 131
        soundboard_sound_delete = 132
        automod_rule_create = 140
        automod_rule_update = 141
        automod_rule_delete = 142
        automod_block_message = 143
        automod_flag_message = 144
        automod_timeout_member = 145
        automod_quarantine_user = 146
        creator_monetization_request_created = 150
        creator_monetization_terms_accepted = 151
        onboarding_prompt_create = 163
        onboarding_prompt_update = 164
        onboarding_prompt_delete = 165
        onboarding_create = 166
        onboarding_update = 167
        home_settings_create = 190
        home_settings_update = 191
    return dict(Status=Status, ActivityType=ActivityType, Activity=Activity, Game=Game, Streaming=Streaming,
                CustomActivity=CustomActivity, AuditLogAction=AuditLogAction)


def ativar(forcar: bool | None = None) -> bool:
    """Instala o shim se CRYSTAL_GATEWAY=1 (padrão 0). Falha segura: qualquer erro => segue com o discord.py real."""
    quer = forcar if forcar is not None else os.environ.get("CRYSTAL_GATEWAY", "0") not in ("0", "", "false", "off")
    if not quer:
        return False
    if "discord" in sys.modules and not getattr(sys.modules["discord"], "__version__", "").endswith("-crystal"):
        print("[crystalgateway] discord.py já foi importado; shim NÃO instalado (use CRYSTAL_GATEWAY antes de importar)")
        return False
    try:
        mods = montar()
    except Exception as e:  # noqa: BLE001
        print(f"[crystalgateway] falha ao montar o shim ({type(e).__name__}: {e}); usando o discord.py real")
        return False
    sys.modules.update(mods)
    return True
