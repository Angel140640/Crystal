"""Camada de compatibilidade: reimplementa, sem discord.py, a API que as cogs da Crystal usam.
Camada A (esta): errors, enums, Colour, Embed, AllowedMentions, File, Object, utils."""
from .colour import Color, Colour
from .embed import Embed
from .enums import ButtonStyle, ChannelType, TextStyle
from .errors import DiscordException, Forbidden, HTTPException, NotFound
from .misc import AllowedMentions, File, Object
from . import misc as utils
from . import ui
from .ui import MediaGalleryItem, SelectOption
from .permissions import PermissionOverwrite, Permissions
from .models import Asset, Attachment, Member, Message, MessageReference, Role, User
from .canais import CategoryChannel, DMChannel, ForumChannel, Guild, TextChannel, Thread, VoiceChannel
from .intents import Intents
from .interaction import Interaction, InteractionResponse
from .eventos import RawReactionActionEvent, VoiceState
from .cog import Cog
from . import tasks
