"""What the name and the flags of a font tell about it."""

from __future__ import annotations

import re
from typing import Any

from ..page.glyphs import UNREADABLE, Font

_SUBSET = re.compile(r"^[A-Z]{6}\+")
_BOLD = re.compile(r"bold|black|heavy|semibd|demi|-(?:bd|sb)\b|bdit|mediumcond|-(?:b|bi)$", re.I)
_ITALIC = re.compile(r"ital|obli|slanted|-it\b|bdit|kursiv|-(?:i|bi)$", re.I)
_SANS = re.compile(r"sans|arial|helvet|gothic|verdana|calibri|tahoma|univers|frutiger|gotham", re.I)
_SERIF = re.compile(
    r"serif|times|roman|garamond|georgia|minion|nimbusrom|palat|book|charter|cambria|century"
    r"|caslon|baskerv|didot|bodoni|utopia|libertin|termes|pagella|schola|stix|mincho|song"
    # Computer Modern and its descendants; their bold and italic faces do not say it otherwise.
    r"|^(?:cm|cs|ec|sf)(?:r|bx|b|ti|sl|csc|cc|bxti|bxsl)\d",
    re.I,
)
_MONO = re.compile(
    r"mono|courier|consol|typewriter|nimbusmon|^(?:cm|cs|ec|sf|lm|t1x|tcx)b?tt", re.I
)
_MATH = re.compile(
    r"^(cmmi|cmsy|cmex|msam|msbm|eufm|stix.*math|.*math)|symbol|mt-?extra"
    # Advent 3B2, which typeset many journals, names its text fonts after their families but its
    # mathematical ones AdvPSM..., AdvSPSM..., AdvPSSym or by a number, such as AdvP4C4E74.
    r"|^adv(?:s?psm|pssym|p[0-9a-f]{4,}$)",
    re.I,
)
# What those mathematical fonts print for characters their files name wrongly.
_ADVENT = re.compile(r"^AdvP[0-9A-F]{4,}$")
# TeX moves the pen for a space, so what its mathematical fonts print is never one.
_TEX = re.compile(r"^(CM(MI|MIB|SY|BSY|EX)|MS[AB]M)\d+$")
_SIGNS = {
    "ð": "(",
    "Þ": ")",
    "½": "[",
    "\x8a": "]",
    "þ": "+",
    "¼": "=",
    "!": "→",
    ";": ",",
    ":": ".",
}
# Word writes the signs of the Symbol font as private characters: U+F000 and the code in the font.
_SYMBOL = dict(
    zip(
        "()+-/0123456789<=>[]{|}\xa3\xae\xb1\xb3\xb4\xb7\xb9\xbb\xc5\xc6\xc7\xc8\xce\xd7\xe5\xf2",
        "()+−/0123456789<=>[]{|}≤→±≥×•≠≈⊕∅∩∪∈⋅∑∫",
        strict=True,
    )
)


def spelled(font: Font, text: str) -> str:
    """Return the sign that is printed where the file names another one."""
    if _ADVENT.match(font.name):
        return _SIGNS.get(text, text)
    if text.isspace() and _TEX.match(font.name):
        return UNREADABLE
    if len(text) == 1 and "\uf000" < text <= "\uf0ff" and "symbol" in font.name.casefold():
        return _SYMBOL.get(chr(ord(text) - 0xF000), text)
    return text


def describe(font: Any) -> Font:
    descriptor = getattr(font, "descriptor", None) or {}
    raw = getattr(font, "fontname", None) or getattr(font, "basefont", "") or ""
    raw = raw if isinstance(raw, str) else getattr(raw, "name", "") or str(raw)
    name = _SUBSET.sub("", raw)
    flags = descriptor.get("Flags", 0)
    flags = flags if isinstance(flags, int) else 0
    weight = descriptor.get("FontWeight", 0)
    weight = weight if isinstance(weight, (int, float)) else 0
    plain = name.replace("Sans", "")
    return Font(
        name=name,
        bold=bool(_BOLD.search(name) or flags & 1 << 18 or weight >= 600),
        italic=bool(_ITALIC.search(name) or flags & 1 << 6),
        serif=bool(not _SANS.search(name) and (flags & 1 << 1 or _SERIF.search(plain))),
        mono=bool(_MONO.search(name) or flags & 1),
        math=bool(_MATH.search(name)),
    )
