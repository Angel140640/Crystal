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
