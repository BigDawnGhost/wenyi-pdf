"""What a page holds before anything is decided: glyphs, drawn strokes and links."""

from __future__ import annotations

from dataclasses import dataclass, field

from .geometry import Box

UNREADABLE = "\ufffd"
Matrix = tuple[float, float, float, float, float, float]
# The forms an operation sits in, from the page inwards, each named by the position of the
# Do operation that draws it. A form drawn twice is two different places on the page.
StreamPath = tuple[int, ...]


@dataclass(frozen=True)
class Font:
    name: str
    bold: bool
    italic: bool
    serif: bool
    mono: bool
    math: bool


@dataclass
class Glyph:
    """One printed character. ``stream``, ``op``, ``piece`` and ``code`` say where it comes from."""

    text: str
    box: Box
    x: float  # Origin on the baseline.
    y: float
    size: float
    angle: int  # Degrees, counterclockwise, 0 for ordinary text.
    font: Font
    hidden: bool
    stream: StreamPath
    op: int  # Index among the show operations of its stream.
    piece: int  # Element of the TJ array.
    code: tuple[int, int] | None  # Byte range in that element; None if it cannot be cut.
    advance: float  # Displacement as a TJ number, so removing the glyph can keep the pen moving.
    color: str = "#000000"
    mark: int | str | None = None  # Marked content: its number, or "Artifact" and its subtype.
    ink: Box | None = None  # What is really drawn, which may be far from the baseline.

    @property
    def is_large(self) -> bool:
        """A sum, a root or a tall bracket, whatever the file calls its font and its character.

        Letters stand on the baseline. Such signs hang from it, or are taller than any letter.
        """
        if self.ink is None or self.angle:
            return False
        if self.ink.cy > self.y + 0.25 * self.size:
            return self.ink.height > 0.5 * self.size
        return self.ink.height > 1.4 * self.size and not any(map(str.isalpha, self.text))

    @property
    def is_bar(self) -> bool:
        """A flat piece of a line that the file calls a letter."""
        return (
            self.ink is not None
            and 0 < self.ink.height < 0.1 * self.size
            and self.text.isascii()
            and self.text.isalpha()
        )


@dataclass(frozen=True)
class Stroke:
    """A straight line, or a filled bar or solid image thin enough to be one."""

    box: Box
    horizontal: bool
    stream: StreamPath
    paint: int  # Index among the painting operations of its stream.
    alone: bool  # Nothing else is drawn by that operation, so it can be removed.

    @property
    def is_long(self) -> bool:
        """Shorter ones are bars of small fractions, or pieces of a dashed line."""
        return max(self.box.width, self.box.height) > 4


@dataclass(frozen=True)
class Link:
    box: Box
    annotation: int  # Position in the page's /Annots.


@dataclass
class Page:
    index: int
    width: float
    height: float
    matrix: Matrix  # From PDF user space to displayed space, y still growing upwards.
    glyphs: list[Glyph]
    strokes: list[Stroke]
    links: list[Link]
    drawings: list[Box] = field(default_factory=list)  # Pictures, curves and coloured areas.
    # How many operations of a kind each stream was read to hold; the writer checks them.
    shows: dict[StreamPath, int] = field(default_factory=dict)
    paints: dict[StreamPath, int] = field(default_factory=dict)

    @property
    def short_strokes(self) -> list[Stroke]:
        return [stroke for stroke in self.strokes if not stroke.is_long]

    @property
    def long_strokes(self) -> list[Stroke]:
        """The strokes that may underline a word or part the rows of a table."""
        return [stroke for stroke in self.strokes if stroke.is_long]
