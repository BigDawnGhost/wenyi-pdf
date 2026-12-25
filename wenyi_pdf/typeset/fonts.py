"""The faces a translation is set in."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTFont

# Families by script. Latin letters keep a Latin face; Chinese has no italic, so by custom a
# brush-written face takes its place.
FONTS = {
    "zh": {
        "sans": ["Noto Sans", "Source Han Sans"],
        "serif": ["Noto Serif", "Source Han Serif"],
        "italic": "LXGW WenKai GB",
    },
}


def font_folder(language: str) -> Path:
    if chosen := os.environ.get("WENYI_PDF_FONTS"):
        return Path(chosen)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache / "wenyi-pdf" / "fonts" / language


@lru_cache(maxsize=4)
def _characters(language: str) -> frozenset[int]:
    known: set[int] = set()
    for path in font_folder(language).glob("*.[to]tf"):
        with TTFont(path, lazy=True) as font:
            known.update(font.getBestCmap())
    return frozenset(known)


def missing_characters(text: str, language: str) -> str:
    known = _characters(language)
    return "".join(
        sorted({char for char in text if ord(char) not in known and char not in "\ufffc\n\t"})
    )
