from __future__ import annotations
import colorsys
import random


class Colour:
    __slots__ = ("value",)

    def __init__(self, value: int):
        if not isinstance(value, int):
            raise TypeError(f"esperado int, recebido {value.__class__.__name__}")
        self.value = value

    def _c(self, n): return (self.value >> (8 * n)) & 0xFF
    r = property(lambda s: s._c(2)); g = property(lambda s: s._c(1)); b = property(lambda s: s._c(0))
    def to_rgb(self): return (self.r, self.g, self.b)
    def __eq__(self, o): return isinstance(o, Colour) and self.value == o.value
    def __ne__(self, o): return not self.__eq__(o)
    def __hash__(self): return hash(self.value)
    def __str__(self): return f"#{self.value:0>6x}"
    def __int__(self): return self.value
    def __repr__(self): return f"<Colour value={self.value}>"

    @classmethod
    def from_rgb(cls, r, g, b): return cls((r << 16) + (g << 8) + b)
    @classmethod
    def from_hsv(cls, h, s, v): return cls.from_rgb(*(int(x * 255) for x in colorsys.hsv_to_rgb(h, s, v)))
    @classmethod
    def from_str(cls, value: str):
        if value[0] == "#":
            return cls.from_rgb(*(int(value[i:i + 2], 16) for i in (1, 3, 5))) if len(value) == 7 else \
                cls.from_rgb(*(int(c * 2, 16) for c in value[1:4]))
        if value[:2] == "0x":
            return cls(int(value, 16))
        if value.lower().startswith("rgb"):
            nums = [int(x) for x in value[value.index("(") + 1:value.index(")")].split(",")]
            return cls.from_rgb(*nums)
        raise ValueError("formato de cor desconhecido")
    @classmethod
    def random(cls, *, seed=None):
        r = random.Random(seed) if seed is not None else random
        return cls.from_hsv(r.random(), 1, 1)


# valores copiados do discord.py 2.7.1 (conferidos no teste diferencial)
_CORES = {'ash_embed': 3618622, 'ash_theme': 3026484, 'blue': 3447003, 'blurple': 5793266, 'brand_green': 5763719, 'brand_red': 15548997, 'dark_blue': 2123412, 'dark_embed': 2368553, 'dark_gold': 12745742, 'dark_gray': 6323595, 'dark_green': 2067276, 'dark_grey': 6323595, 'dark_magenta': 11342935, 'dark_orange': 11027200, 'dark_purple': 7419530, 'dark_red': 10038562, 'dark_teal': 1146986, 'dark_theme': 1710622, 'darker_gray': 5533306, 'darker_grey': 5533306, 'default': 0, 'fuchsia': 15418782, 'gold': 15844367, 'green': 3066993, 'greyple': 10070709, 'light_embed': 16777215, 'light_gray': 9936031, 'light_grey': 9936031, 'light_theme': 16514043, 'lighter_gray': 9807270, 'lighter_grey': 9807270, 'magenta': 15277667, 'og_blurple': 7506394, 'onyx_embed': 1250326, 'onyx_theme': 460553, 'orange': 15105570, 'pink': 15418783, 'purple': 10181046, 'red': 15158332, 'teal': 1752220, 'yellow': 16705372}
for _n, _v in _CORES.items():
    setattr(Colour, _n, classmethod(lambda cls, _v=_v: cls(_v)))
Colour.grey = Colour.lighter_grey
Colour.gray = Colour.lighter_grey
Color = Colour
