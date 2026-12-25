"""What the structure of a page is made of."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .geometry import Box, union
from .glyphs import Font, Glyph, Link, Stroke
from .text import Line, Word


@dataclass(frozen=True)
class Look:
    """The dominant appearance of a block."""

    font: Font
    size: float
    color: str

    @property
    def signature(self) -> tuple[str, float, str]:
        return (self.font.name, round(self.size * 2) / 2, self.color)


@dataclass(eq=False)
class Block:
    """A paragraph, or the part of one that stands in one column."""

    role: str
    lines: list[Line]
    page: int
    label: str = ""  # What the layout model called it.
    room: Box | None = None  # A cell or region the text must stay in.
    marker: Word | None = None  # A bullet or number in front, which stays on the page.
    after: Block | None = None  # The paragraph goes on there, in the next column or page.
    before: Block | None = None
    shown: list[Block] = field(default_factory=list)  # Displayed formulas between it and before.
    table: int | None = None
    row: int = 0
    column: int = 0
    reasons: list[str] = field(default_factory=list)  # Rules that changed the role.

    @property
    def words(self) -> list[Word]:
        return [word for line in self.lines for word in line.words]

    @property
    def box(self) -> Box:
        return union(line.box for line in self.lines)

    @property
    def text(self) -> str:
        return " ".join(line.text for line in self.lines)

    @property
    def look(self) -> Look:
        fonts: Counter[Font] = Counter()
        colors: Counter[str] = Counter()
        sizes: Counter[float] = Counter()
        for word in self.words:
            count = len(word.glyphs)
            if not word.formula:
                fonts[word.font] += count
                colors[word.color] += count
            sizes[round(word.size, 2)] += count
        # An address or a name from a program is in a face of its own, and may be the longest part.
        words = Counter({font: count for font, count in fonts.items() if not font.mono})
        if words.total() > 0.1 * fonts.total():
            fonts = words
        font = fonts.most_common(1)[0][0] if fonts else self.words[0].font
        color = colors.most_common(1)[0][0] if colors else self.words[0].color
        return Look(font, sizes.most_common(1)[0][0], color)

    def become(self, role: str, reason: str) -> None:
        if role != self.role:
            self.reasons.append(f"{self.role} → {role}: {reason}")
            self.role = role


@dataclass
class PageLayout:
    index: int
    width: float
    height: float
    blocks: list[Block]  # In reading order.
    tables: list[Box]
    figures: list[Box]
    strokes: list[Stroke]
    links: list[Link]
    glyphs: list[Glyph]
    short_strokes: list[Stroke] = field(default_factory=list)  # Bars of small fractions.
    drawings: list[Box] = field(default_factory=list)  # What is drawn and cannot be moved.
