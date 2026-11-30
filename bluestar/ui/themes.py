"""Twenty colour themes, each in a light and a dark version (dark can also be OLED black).

A theme sets the accent colour, tints the surfaces toward its own hue, and can bring an animated backdrop
(see backdrop.py). "Homebrew" is modelled on the Homebrew Channel for the Wii
(https://github.com/fail0verflow/hbc): rising bubbles you can pop and slow waves along the bottom, on a
white-and-blue (light) or deep-navy (dark) background. Its look is recreated here with original drawing
code - none of the Homebrew Channel's code or images are used (that project is GPL-2.0-only).
"""
from __future__ import annotations

import colorsys
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    accent: Optional[str]          # None = the game's own accent (CrossWorlds blue)
    hue: Optional[float] = None    # tint the surfaces toward this hue (0..1); None = neutral grey
    tint: float = 0.0              # how strongly (0..1)
    backdrop: str = "none"         # animated background: none | hbc | waves | stars | particles | meteors |
    #                                 dots | retrogrid | scanlines | flicker | rain | storm
    note: str = ""


def _h(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)[0]


THEMES: list[Theme] = [
    Theme("classic", "Classic", None, note="The Modrinth App's surfaces with the game's colour"),
    Theme("homebrew", "Homebrew", "#33aaff", _h("#33aaff"), 0.55, "hbc",
          "Homebrew Channel style: bubbles you can pop and waves"),
    Theme("gold", "Gold rush", "#f5b400", _h("#f5b400"), 0.30, "none", "Warm gold, like a fistful of rings"),
    Theme("emerald", "Emerald", "#1fc98a", _h("#1fc98a"), 0.35, "none", "Deep green with a gem-bright accent"),
    Theme("turbo", "Turbo", "#ff4d3a", _h("#ff4d3a"), 0.35, "none", "Hot red-orange for full boost"),
    Theme("crossworlds", "CrossWorlds", "#1e6cff", _h("#1e6cff"), 0.40, "retrogrid", "Speedy blue with a grid"),
    Theme("pipboy", "Pip-Boy", "#1aff80", _h("#1aff80"), 0.45, "scanlines", "Green phosphor and scanlines"),
    Theme("material", "Material You", "#7c5cff", _h("#7c5cff"), 0.30, "none", "Soft purple surfaces"),
    Theme("lucide", "Lucide", "#f43f5e", None, 0.0, "none", "Clean neutral greys, rose accent"),
    Theme("magic", "Magic", "#9c40ff", _h("#9c40ff"), 0.35, "particles", "Magic UI purple with particles"),
    Theme("motion", "Motion", "#ffd23f", _h("#ffd23f"), 0.15, "dots", "Motion's yellow on a dot grid"),
    Theme("transitions", "Transitions", "#14b8a6", _h("#14b8a6"), 0.30, "none", "Calm teal"),
    Theme("bluestar", "Blue Star", "#3a7bfd", _h("#3a7bfd"), 0.40, "stars", "Night blue with twinkling stars"),
    Theme("roastedduck", "Roasted Duck", "#f59e0b", _h("#f59e0b"), 0.30, "none", "Amber and toast"),
    Theme("ocean", "Ocean", "#0ea5e9", _h("#0ea5e9"), 0.50, "waves", "Sea blues with rolling waves"),
    Theme("sunset", "Sunset", "#fb7185", _h("#fb923c"), 0.35, "none", "Pink and orange dusk"),
    Theme("forest", "Forest", "#22c55e", _h("#22c55e"), 0.35, "none", "Deep greens"),
    Theme("midnight", "Midnight", "#818cf8", _h("#4338ca"), 0.45, "meteors", "Indigo night with meteors"),
    Theme("sakura", "Sakura", "#f472b6", _h("#f472b6"), 0.35, "hbc", "Pink, with drifting bubbles"),
    Theme("mono", "Mono", "#d4d4d4", None, 0.0, "storm", "Black, white and grey, with a terminal thunderstorm"),
]
BY_KEY = {t.key: t for t in THEMES}
BACKDROPS = {"The theme's own": "theme", "None": "none", "Homebrew bubbles + waves": "hbc", "Waves": "waves",
             "Stars": "stars", "Particles": "particles", "Meteors": "meteors", "Dot grid": "dots",
             "Retro grid": "retrogrid", "Scanlines": "scanlines", "Flickering grid": "flicker",
             "Terminal rain": "rain", "Thunderstorm (rain + lightning)": "storm",
             "Liquid glass blobs": "glass", "CRT terminal (scanlines + flicker)": "crt",
             "Sine wave": "sine", "Achievement rings": "achievement"}
MODES = {"Dark": "dark", "Light": "light", "OLED (black)": "oled"}


def get(key: str) -> Theme:
    return BY_KEY.get(key, THEMES[0])


# --------------------------------------------------------------------------- #
# colour maths
# --------------------------------------------------------------------------- #
def _rgb(c: str) -> tuple[float, float, float]:
    return tuple(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _hex(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v * 255))):02x}" for v in (r, g, b))


def tint(color: str, hue: Optional[float], amount: float, sat: float = 0.35) -> str:
    """Pull a neutral surface colour toward `hue` (keeps its lightness)."""
    if hue is None or amount <= 0:
        return color
    h, l, s = colorsys.rgb_to_hls(*_rgb(color))
    r, g, b = colorsys.hls_to_rgb(hue, l, max(s, sat * amount))
    r0, g0, b0 = _rgb(color)
    k = min(1.0, amount)
    return _hex(r0 + (r - r0) * k, g0 + (g - g0) * k, b0 + (b - b0) * k)


def shade(color: str, dl: float) -> str:
    h, l, s = colorsys.rgb_to_hls(*_rgb(color))
    return _hex(*colorsys.hls_to_rgb(h, max(0.0, min(1.0, l + dl)), s))


def readable_on(color: str) -> str:
    r, g, b = _rgb(color)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#111318" if lum > 0.55 else "#ffffff"


def palette(theme_key: str, mode: str, base: dict, game_accent: Optional[dict] = None) -> dict:
    """The full colour set for a theme in a mode, built on the base surfaces for that mode."""
    t = get(theme_key)
    c = dict(base)
    surfaces = ("bg", "bg2", "raised", "button", "hover", "divider")
    if t.key == "homebrew" and mode == "light":
        # the Homebrew Channel's white-and-sky-blue
        c.update(bg="#eef7fd", bg2="#ddeffa", raised="#ffffff", button="#d7ebf8", hover="#c5e2f5",
                 divider="#c9e1f2", text="#29455a", muted="#5d7c92", contrast="#10283a")
    elif t.key == "homebrew":
        c.update(bg="#071a2c", bg2="#0b2440", raised="#10304f", button="#174068", hover="#1f4f7e",
                 divider="#174068", text="#b9d8ee", muted="#86aac4", contrast="#ffffff")
    else:
        amount = t.tint * (0.55 if mode == "light" else 1.0) * (0.6 if mode == "oled" else 1.0)
        for k in surfaces:
            c[k] = tint(c[k], t.hue, amount)
    if t.accent is None:
        if game_accent:
            c.update(game_accent)
    else:
        acc = t.accent
        if mode == "light" and t.key in ("motion", "mono", "pipboy"):
            acc = shade(acc, -0.28)        # pale accents need more contrast on white
        c["brand"] = acc
        c["brand_hover"] = shade(acc, 0.07 if mode != "light" else -0.06)
        c["brand_fg"] = readable_on(acc)
    return c
