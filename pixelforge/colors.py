"""Cores em texto e as rampas de simbolos."""

from __future__ import annotations

# ";" fica de fora: no comeco da linha da paleta ele abre comentario, e a cor
# sumiria ao reabrir o arquivo
RAMP = "@%#W&8B$MKXDAPQERSZUYTVCLJ753210ocvxrtjl!=+~-:,'`"
# todo ASCII visivel menos "." e ";", por quantidade de tinta na Consolas.
# So para paleta travada que nao cabe na RAMP (uma .gpl de NES tem ate 64)
RAMP_LONG = ("@&Qg0M$BNW8%DO#GRHAmdqbp96UX4KZwEPhVySkae52oj3CfI1unF]Y[tx{}lszJi7Tv"
             "()|Lc?r+/\\*=!<>~^\"_,:'-`")
TRANSPARENT = "."


def parse_color(text: str):
    """'#rgb' / '#rrggbb' / '#rrggbbaa' / 'none' -> (r, g, b, a)"""
    text = text.strip().lower()
    if text in ("none", "transparent", "-", "null"):
        return (0, 0, 0, 0)
    if not text.startswith("#"):
        raise ValueError(f"cor invalida: {text!r}")
    h = text[1:]
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 6:
        h += "ff"
    if len(h) != 8:
        raise ValueError(f"cor invalida: {text!r}")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))


def format_color(rgba) -> str:
    r, g, b, a = rgba
    if a == 0:
        return "none"
    if a == 255:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"#{r:02x}{g:02x}{b:02x}{a:02x}"


def luminance(rgba) -> float:
    r, g, b, _ = rgba
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
