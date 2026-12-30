from __future__ import annotations
import enum


class _E(enum.Enum):
    def __int__(self):
        return int(self.value)


class ButtonStyle(_E):
    primary = 1; secondary = 2; success = 3; danger = 4; link = 5; premium = 6
    blurple = 1; grey = 2; gray = 2; green = 3; red = 4; url = 5


class TextStyle(_E):
    short = 1; paragraph = 2; long = 2


class ChannelType(_E):
    text = 0; private = 1; voice = 2; group = 3; category = 4; news = 5
    news_thread = 10; public_thread = 11; private_thread = 12; stage_voice = 13
    forum = 15; media = 16


class InteractionType(_E):
    ping = 1; application_command = 2; component = 3; autocomplete = 4; modal_submit = 5


class StickerFormatType(_E):
    png = 1; apng = 2; lottie = 3; gif = 4


class MessageType(_E):
    default = 0
    recipient_add = 1
    recipient_remove = 2
    call = 3
    channel_name_change = 4
    channel_icon_change = 5
    pins_add = 6
    new_member = 7
    premium_guild_subscription = 8
    premium_guild_tier_1 = 9
    premium_guild_tier_2 = 10
    premium_guild_tier_3 = 11
    channel_follow_add = 12
    guild_stream = 13
    guild_discovery_disqualified = 14
    guild_discovery_requalified = 15
    guild_discovery_grace_period_initial_warning = 16
    guild_discovery_grace_period_final_warning = 17
    thread_created = 18
    reply = 19
    chat_input_command = 20
    thread_starter_message = 21
    guild_invite_reminder = 22
    context_menu_command = 23
    auto_moderation_action = 24
    role_subscription_purchase = 25
    interaction_premium_upsell = 26
    stage_start = 27
    stage_end = 28
    stage_speaker = 29
    stage_raise_hand = 30
    stage_topic = 31
    guild_application_premium_subscription = 32
    guild_incident_alert_mode_enabled = 36
    guild_incident_alert_mode_disabled = 37
    guild_incident_report_raid = 38
    guild_incident_report_false_alarm = 39
    purchase_notification = 44
    poll_result = 46
    emoji_added = 63


class AppCommandOptionType(_E):
    subcommand = 1; subcommand_group = 2; string = 3; integer = 4; boolean = 5; user = 6
    channel = 7; role = 8; mentionable = 9; number = 10; attachment = 11
