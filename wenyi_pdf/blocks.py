"""What the structure of a page is made of."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .geometry import Box, union
from .read import Font, Glyph, Link, Rule
from .text import Line, Word, has_space

# Roles a reader would name. Only "title" and "body" are prose to Wenyi.
TRANSLATED = {"title", "body", "caption", "footnote", "note", "header", "footer", "cell"}
TRANSLATED |= {"toc", "unknown"}
KEPT = {"page_number", "formula", "code", "reference", "figure_text", "number_cell"}

BULLET = re.compile(r"^[•●○▪■□◦‣⁃∙·*†‡§\-–—\uf000-\uf0ff]+$|^o$")
NUMBERING = re.compile(
    r"^(?:\(?(?:\d{1,3}|[a-zA-Z]|[ivxlIVXL]{1,5})[.)]|(?:\d{1,2}|[A-Z])(?:\.\d{1,2})+\.?)$"
)
ENDING = re.compile(r"[.!?:;。！？：；…][\"'”’)\]）」』]*$")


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
    rules: list[Rule]
    links: list[Link]
    glyphs: list[Glyph]


def split_paragraphs(lines: list[Line], *, prose: bool = True) -> list[list[Line]]:
    """Cut the lines of one region where a new paragraph starts."""
    if len(lines) < 2:
        return [lines] if lines else []
    pitches = [b.y - a.y for a, b in zip(lines, lines[1:])]
    usual = sorted(pitches)[len(pitches) // 2]
    left = min(line.box.x0 for line in lines)
    right = max(line.box.x1 for line in lines)
    parts = [[lines[0]]]
    # Where most lines end early, as in an index, every one of them is an entry.
    early = sum(_fits(a, b, right) for a, b in zip(lines, lines[1:]))
    entries = early >= (2 if prose else 3) and early >= 0.5 * (len(lines) - 1)
    for index, line in enumerate(lines[1:], 1):
        previous = lines[index - 1]
        size = line.size
        fresh = (
            pitches[index - 1] > (1.35 * usual if len(lines) > 2 else 1.9 * size)
            or abs(line.size - previous.size) > 0.12 * size
            or _changes_style(previous, line)
            or starts_item(line)
            or _steps_out(parts[-1], line, _fits(previous, line, right))
            or (entries and _fits(previous, line, right) and not line.text[:1].islower())
        )
        if prose and not fresh:
            # The first word would have fitted on the line above, so that line was ended.
            room = right - previous.box.x1
            ended = _fits(previous, line, right)
            indented = 0.8 * size < line.box.x0 - left < 5 * size and (
                previous.box.x0 - left < 0.5 * size
            )
            sentence = bool(ENDING.search(previous.text))
            fresh = (ended and (sentence or room > 0.35 * (right - left))) or (
                indented and sentence and not starts_item(parts[-1][0])
            )
        if fresh:
            parts.append([])
        parts[-1].append(line)
    return parts


def _changes_style(previous: Line, line: Line) -> bool:
    """Whether bold or grey italic text gives way to other text exactly between the lines.

    A run-in heading may fill its line; then the style changes inside a line, not between two.
    """
    if _style(line) == _style(previous) or re.search(r"[-\u2010\u00ad]$", previous.text):
        return False
    last, first = previous.words[-1], line.words[0]
    return (
        last.font.bold != first.font.bold
        or last.font.italic != first.font.italic
        or (last.color != first.color)
    )


def _style(line: Line) -> tuple[bool, bool]:
    """Whether the whole line is bold, and whether all of it is a coloured or grey italic."""
    letters = sum(len(word.glyphs) for word in line.words)
    bold = sum(len(word.glyphs) for word in line.words if word.font.bold)
    side = sum(
        len(word.glyphs) for word in line.words if word.font.italic and word.color != "#000000"
    )
    return bold > 0.8 * letters, side > 0.95 * letters


def _fits(previous: Line, line: Line, right: float) -> bool:
    """Whether the first word of ``line`` had room above; then the line above was ended."""
    room = right - previous.box.x1 - 0.3 * line.size
    return room > line.words[0].box.width + 0.5 * line.size and not previous.text.endswith("-")


def _steps_out(part: list[Line], line: Line, ended: bool) -> bool:
    """A line further left than the text of a list item no longer belongs to the item."""
    marker = marker_of(part[0])
    if marker is None:
        return False
    text = part[0].words[1].box.x0
    if not marker.box.x0 - line.size < line.box.x0 < text - 0.5 * line.size:
        return False
    return ended or (len(part) > 1 and abs(part[1].box.x0 - text) < 0.5 * line.size)


def starts_item(line: Line) -> bool:
    return marker_of(line) is not None


def marker_of(line: Line) -> Word | None:
    """The bullet or number a list item starts with."""
    if len(line.words) < 2:
        return None
    first, second = line.words[:2]
    gap = second.box.x0 - first.box.x1
    if BULLET.match(first.text) and gap > 0.2 * first.size:
        return first
    if NUMBERING.match(first.text) and gap > 0.45 * first.size:
        return first
    lift = (line.y - first.y) / line.size
    if lift > 0.2 or (lift > 0.1 and first.size < 0.95 * line.size):
        if re.match(r"^(?:\d{1,3}|[a-z]|[*†‡§]+)$", first.text):
            return first  # The number of a footnote.
    return None


def without_marker(lines: list[Line], *, note: bool = False) -> tuple[Word | None, list[Line]]:
    """Take the marker off. Fonts with small raised digits print a ``note`` number level."""
    marker = marker_of(lines[0]) if lines else None
    if marker is None and note and len(lines[0].words) > 1:
        first, second = lines[0].words[:2]
        if re.match(r"^\d{1,3}$", first.text) and second.box.x0 - first.box.x1 > 0.2 * first.size:
            marker = first
    if marker is None:
        return None, lines
    return marker, [Line([word for word in lines[0].words if word is not marker]), *lines[1:]]


def is_data(text: str) -> bool:
    """Constants, hashes and bit strings: long hexadecimal numbers, or hardly a word at all."""
    tokens = text.split()
    if tokens and all(re.fullmatch(r"(?:0x)?[0-9a-fA-F]{8,}", token) for token in tokens):
        return True
    words = [t for t in tokens if re.fullmatch(r"[\"'(“‘]*[^\W\d_]{2,}[\"')”’.,;:!?]*", t)]
    codes = [t for t in tokens if re.search(r"\d", t)]
    if any(re.search(r"[^\W\d_]{4}", word) and not word.isupper() for word in words):
        return False
    return len(tokens) >= 3 and len(words) < 0.2 * len(tokens) and len(codes) > 0.6 * len(tokens)


def spaced(words: list[Word]) -> str:
    parts: list[str] = []
    for index, word in enumerate(words):
        if index and has_space(words[index - 1], word):
            parts.append(" ")
        parts.append(word.text)
    return "".join(parts)
