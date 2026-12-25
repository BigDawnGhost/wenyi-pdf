"""One text for the translator, with the places it occupies on the pages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import wenyi_core as wy

from .blocks import Block, Look
from .geometry import Box
from .glyphs import Glyph, Stroke


@dataclass(eq=False)
class Object:
    """Glyphs that move with the sentence but are printed as they are, such as a formula."""

    id: str
    page: int
    glyphs: list[Glyph]
    box: Box
    y: float  # Baseline.
    size: float
    gap: float = 0.0  # Space before it, if a line may break there inside a formula.
    strokes: list[Stroke] | None = None  # Its lines, if known; else they are looked for.


@dataclass(eq=False)
class Paragraph:
    """One unit with the places it occupies. Running heads occupy one on each page."""

    unit: wy.Unit
    look: Look
    role: str
    places: list[list[Block]]  # For every copy, the blocks its text runs through.
    whole: dict[str, Any] = field(
        default_factory=dict
    )  # What holds for all of it: link, underline.
    objects: dict[str, list[Object]] = field(default_factory=dict)  # Formulas, in pieces.
    apart: float = 0.0  # White beside an upright bar between words, in ems.
