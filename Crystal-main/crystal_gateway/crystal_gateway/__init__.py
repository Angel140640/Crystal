"""Crystal Gateway: implementação independente do Discord Gateway."""
from .client import CrystalGatewayClient, GatewayFatalError, GatewayState, Session
from .identify import IdentifyCoordinator
from .shard import ShardManager
from .rest import DiscordREST
from .errors import DiscordHTTPError, Unauthorized, Forbidden, NotFound, RateLimited, ServerError
from .models import User, Member, Guild, Role, Channel, Message, Attachment
from .events import EventDispatcher
from .state import ConnectionState

__all__ = [
    "CrystalGatewayClient",
    "GatewayFatalError",
    "GatewayState",
    "IdentifyCoordinator",
    "Session",
    "ShardManager",
    "DiscordREST",
    "DiscordHTTPError",
    "Unauthorized",
    "Forbidden",
    "NotFound",
    "RateLimited",
    "ServerError",
    "User", "Member", "Guild", "Role", "Channel", "Message", "Attachment",
    "EventDispatcher", "ConnectionState",
    "CrystalBot", "Cog", "GroupCog", "Context", "Command", "Group", "command", "group",
    "check", "has_permissions", "is_owner", "cooldown", "CommandError", "CommandNotFound",
    "MissingRequiredArgument", "CheckFailure", "CommandOnCooldown", "loop", "Loop", "Interaction", "InteractionResponse", "InteractionFollowup", "InteractionError", "InteractionExpired", "InteractionAlreadyResponded", "SlashCommand", "SlashCommandTree", "SlashCommandError", "app_command",
    "Item", "Button", "Select", "SelectOption", "View", "TextInput", "Modal", "ComponentError", "ComponentNotFound", "ViewExpired",
]

from .commands import (CrystalBot, Cog, GroupCog, Context, Command, Group, command, group, check, has_permissions, is_owner, cooldown, CommandError, CommandNotFound, MissingRequiredArgument, CheckFailure, CommandOnCooldown)
from .tasks import loop, Loop

from .interactions import Interaction, InteractionResponse, InteractionFollowup, InteractionError, InteractionExpired, InteractionAlreadyResponded
from .slash import SlashCommand, SlashCommandTree, SlashCommandError, app_command

from .components import Item, Button, Select, SelectOption, View, TextInput, Modal, ComponentError, ComponentNotFound, ViewExpired
