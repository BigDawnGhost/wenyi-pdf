"""Put glyphs together into words and lines, by where they stand."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .geometry import Box, union
from .glyphs import UNREADABLE, Font, Glyph, Stroke

ROOT = "√"


@dataclass(eq=False)
class Word:
    glyphs: list[Glyph]
    formula: bool = False
    underline: tuple[Stroke, ...] = ()  # The strokes drawn below it, often one.
    link: int | None = None
    bar: Stroke | None = None  # What it is, if it was drawn and not printed.
    frame: int | None = None  # The number of the formula the layout model put a box around.

    def __post_init__(self) -> None:
        self.box = union(glyph.box for glyph in self.glyphs)
        self.y = self.glyphs[0].y
        self.size = self.glyphs[0].size
        self.text = "".join(glyph.text for glyph in self.glyphs)
        self.font: Font = Counter(glyph.font for glyph in self.glyphs).most_common(1)[0][0]
        self.color = self.glyphs[0].color

    @property
    def unreadable(self) -> bool:
        return UNREADABLE in self.text

    @property
    def is_root(self) -> bool:
        return self.text == ROOT

    @property
    def hangs(self) -> bool:
        """A large sign such as a sum or a root, drawn down from its origin."""
        return (
            (self.font.math or self.is_large)
            and self.box.cy > self.y
            and self.box.height > 0.5 * self.size
        )

    @property
    def is_large(self) -> bool:
        return any(glyph.is_large for glyph in self.glyphs)


@dataclass(eq=False)
class Line:
    words: list[Word]
    box: Box = field(init=False)
    y: float = field(init=False)
    size: float = field(init=False)

    def __post_init__(self) -> None:
        self.words.sort(key=lambda word: word.box.x0)
        self.box = union(word.box for word in self.words)
        weights: Counter[float] = Counter()
        # A long exponent has more letters than the words beside it.
        for word in [word for word in self.words if not word.formula] or self.words:
            weights[round(word.size, 1)] += len(word.glyphs)
        self.size = weights.most_common(1)[0][0]
        near = [w for w in self.words if abs(w.size - self.size) < 0.1 * self.size + 0.1]
        near = [word for word in near if not word.is_root] or near
        level = [word for word in near if not word.hangs] or near
        level = [word for word in level if word.frame is None] or level
        self.y = statistics.median(word.y for word in level)

    @property
    def text(self) -> str:
        parts: list[str] = []
        for index, word in enumerate(self.words):
            if index and has_space(self.words[index - 1], word):
                parts.append(" ")
            parts.append(word.text)
        return "".join(parts)


def framed(left: Word, right: Word) -> bool:
    """Whether the layout model put one box around both, as parts of one formula."""
    return left.frame is not None and left.frame == right.frame


def has_space(left: Word, right: Word) -> bool:
    gap = right.box.x0 - left.box.x1
    if is_wide(left.text[-1:]) and is_wide(right.text[:1]):
        return gap > 0.6 * max(left.size, right.size)
    return gap > 0.13 * max(left.size, right.size)


def raised(word: Word, line: Line) -> int:
    """1 for a superscript, -1 for a subscript, 0 for text on the baseline."""
    if word.size > 0.85 * line.size:
        return int(word.y < line.y - 0.2 * line.size and len(word.text) <= 6)
    if word.y < line.y - 0.12 * line.size:
        return 1
    return -1 if word.y > line.y + 0.05 * line.size else 0


def is_wide(text: str) -> bool:
    """Whether the character belongs to a script written without spaces."""
    return bool(text) and (
        "\u2e80" <= text <= "\u9fff" or "\uf900" <= text <= "\ufaff" or "\uff00" <= text <= "\uffef"
    )


def words_of(glyphs: Iterable[Glyph]) -> list[Word]:
    """Follow the order of printing, which holds within a word, and break at any gap."""
    words: list[Word] = []
    run: list[Glyph] = []

    def finish() -> None:
        if run:
            words.append(Word(list(run)))
            run.clear()

    for glyph in glyphs:
        if glyph.hidden or glyph.angle or not glyph.text.strip():
            finish()
            continue
        if run:
            last = run[-1]
            gap = glyph.box.x0 - last.box.x1
            if (
                abs(glyph.y - last.y) > 0.1 * last.size
                or abs(glyph.size - last.size) > 0.05 * last.size
                or not -0.5 * last.size < gap < 0.13 * last.size
                or glyph.font != last.font
                or glyph.color != last.color
                or glyph.is_large != last.is_large
                or (is_wide(glyph.text) and is_wide(last.text) and gap > 0.6 * last.size)
            ):
                finish()
        run.append(glyph)
    finish()
    return _with_roots(words)


def _with_roots(words: list[Word]) -> list[Word]:
    """Make one word of the sign of a root and the pieces of its bar.

    Some fonts draw the bar with a row of short pieces, which files call letters such as "ffi".
    """
    bars = [word for word in words if sum(glyph.is_bar for glyph in word.glyphs) > 1]
    if not bars:
        return words
    used = {id(bar) for bar in bars}
    roots = []
    for bar in bars:
        glyphs = list(bar.glyphs)
        whole = not all(glyph.is_bar for glyph in glyphs)  # The sign stands in the same word.
        for word in words if not whole else ():
            if (
                id(word) not in used
                and (word.font.math or word.is_large)
                and len(word.glyphs) == 1
                and abs(word.y - bar.y) < 0.05 * bar.size
                and abs(word.box.x1 - bar.box.x0) < 0.15 * bar.size
            ):
                glyphs.insert(0, word.glyphs[0])
                used.add(id(word))
                break
        root = Word(glyphs)
        root.text = ROOT
        # It is drawn from its bar down to the line below, whatever the font says of its height.
        root.box = Box(root.box.x0, bar.y - 0.05 * bar.size, root.box.x1, bar.y + 0.95 * bar.size)
        roots.append(root)
    return [word for word in words if id(word) not in used] + roots


def lines_of(words: Sequence[Word], *, gap: float | None = None) -> list[Line]:
    """Gather words into lines from top to bottom, cutting a line at gaps above ``gap`` ems."""
    if not words:
        return []
    usual = statistics.median(word.size for word in words for _ in word.glyphs)
    rows: list[list[Word]] = []
    small: list[Word] = []
    hanging: list[Word] = []
    roots: list[Word] = []
    for word in sorted(words, key=lambda item: item.y):
        if word.is_root:
            roots.append(word)
        elif word.hangs:
            hanging.append(word)
        elif word.size < 0.8 * usual and len(word.text) <= 6:
            small.append(word)  # Perhaps raised or lowered; it joins the line it touches.
        elif rows and abs(word.y - rows[-1][-1].y) < 0.35 * min(word.size, rows[-1][-1].size):
            rows[-1].append(word)
        else:
            rows.append([word])
    loose: list[Word] = []
    for word in hanging:
        # A large sign stands around the baseline of its line, not on it.
        around = [row for row in rows if word.box.y0 < _level(row) < word.box.y1]
        best = min(around, key=lambda row: abs(_level(row) - word.box.cy), default=None)
        if best is None:
            loose.append(word)
        else:
            best.append(word)
    # From left to right, so that every letter of a long exponent has the one before it to touch.
    for word in sorted(small, key=lambda item: item.box.x0):
        best = max(rows, key=lambda row: _touch(word, row), default=None)
        if best is not None and _touch(word, best) > 0.4 * word.box.height:
            best.append(word)
        else:
            loose.append(word)
    for word in loose:
        rows.append([word])
    for word in roots:
        # What stands below its bar tells the line it belongs to.
        below = [
            (other.y - word.y, index)
            for index, row in enumerate(rows)
            for other in row
            if other.box.x_overlap(word.box) > 0 and 0 < other.y - word.y < 1.6 * word.size
        ]
        if below:
            rows[min(below)[1]].append(word)
        else:
            rows.append([word])
    rows = _join_framed(_join_raised(_join_level(rows)))
    lines: list[Line] = []
    for row in rows:
        row.sort(key=lambda word: word.box.x0)
        part = [row[0]]
        for left, right in zip(row, row[1:]):
            if gap is not None and right.box.x0 - left.box.x1 > gap * max(left.size, right.size):
                lines.append(Line(part))
                part = []
            part.append(right)
        lines.append(Line(part))
    return sorted(lines, key=lambda line: (round(line.y), line.box.x0))


def _level(row: list[Word]) -> float:
    return statistics.median([word.y for word in row if not word.hangs] or [word.y for word in row])


def _touch(word: Word, row: list[Word]) -> float:
    """How far a small word reaches into a row, if it stands next to one of the row's words."""
    near = [
        other
        for other in row
        if other.box.x0 - word.size < word.box.x1 and word.box.x0 < other.box.x1 + 3 * word.size
    ]
    return max((word.box.y_overlap(_reach(other, word)) for other in near), default=0.0)


def _reach(base: Word, small: Word) -> Box:
    """An exponent right behind a letter with an accent stands higher than the letter."""
    behind = -0.1 * base.size < small.box.x0 - base.box.x1 < 0.35 * base.size
    if base.formula and behind and small.y < base.y:
        return base.box.grow(0, 0.4 * base.size)
    return base.box


def _join_raised(rows: list[list[Word]]) -> list[list[Word]]:
    """Some fonts raise the number of a note without making it smaller. Put it into its line."""
    kept = list(rows)
    for row in sorted(rows, key=len):
        if len(row) > 3 or any(len(word.text) > 6 for word in row):
            continue
        # Large signs have a baseline of their own.
        signs = all(word.font.math or word.is_large for word in row)
        for other in kept:
            if len(other) <= len(row):
                continue
            shift = abs(row[0].y - statistics.median(word.y for word in other))
            if (signs or shift < 0.6 * row[0].size) and all(
                _beside(word, [*other, *row]) for word in row
            ):
                other.extend(row)
                kept.remove(row)
                break
    return kept


def _beside(word: Word, row: list[Word]) -> bool:
    return any(
        other is not word
        and other.box.y_overlap(word.box) > 0.4 * min(word.box.height, other.box.height)
        and -0.1 * word.size
        < max(word.box.x0 - other.box.x1, other.box.x0 - word.box.x1)
        < 0.5 * word.size
        for other in row
    )


def _join_framed(rows: list[list[Word]]) -> list[list[Word]]:
    """Give a formula in a box of the layout model to one line, with its fractions and indices.

    That is the line in which text goes on beside the box. If there are two of them, the box
    holds two lines, and they stay two. A mere fraction has nothing level with the text: its line
    is the one that passes between its halves.
    """
    places: dict[int, list[list[Word]]] = defaultdict(list)
    for row in rows:
        for frame in dict.fromkeys(word.frame for word in row if word.frame is not None):
            places[frame].append(row)
    for frame, found in places.items():
        if len(found) < 2:
            continue
        beside = [row for row in found if _goes_on(row, frame)]
        if len(beside) > 1:
            continue
        parts = [word for row in found for word in row if word.frame == frame]
        beside = beside or [row for row in rows if _passes(row, parts)][:1]
        middle = union(word.box for word in parts).cy
        home = beside[0] if beside else min(found, key=lambda row: abs(_middle(row) - middle))
        level, size = _level(home), max(word.size for word in home)
        for row in found:
            for word in list(row) if row is not home else ():
                # Another line is further away, unless it is printed smaller, as in a fraction.
                reach = 0.95 if word.size > 0.85 * size else 1.6
                if word.frame == frame and abs(word.y - level) < reach * size:
                    row.remove(word)
                    home.append(word)
    return [row for row in rows if row]


def _goes_on(row: list[Word], frame: int) -> bool:
    """Whether a row has text outside of all formulas, and a part of this one level with it."""
    text = [word for word in row if word.frame is None and not word.hangs]
    if not text:
        return False
    level = statistics.median(word.y for word in text)
    size = max(word.size for word in text)
    return any(
        word.frame == frame and word.size > 0.85 * size and abs(word.y - level) < 0.1 * size
        for word in row
    )


def _passes(row: list[Word], parts: list[Word]) -> bool:
    """Whether a row of text runs between the upper and the lower half of a formula."""
    box = union(word.box for word in parts)
    return any(
        word.frame is None
        and not word.hangs
        and min(part.y for part in parts) < word.y - 0.1 * word.size
        and max(part.y for part in parts) > word.y + 0.1 * word.size
        and max(box.x0 - word.box.x1, word.box.x0 - box.x1) < word.size
        and word.size > max(part.size for part in parts)
        for word in row
    )


def _middle(row: list[Word]) -> float:
    return statistics.median(word.box.cy for word in row)


def _join_level(rows: list[list[Word]]) -> list[list[Word]]:
    """Put back together rows of loose small words that share a baseline."""
    rows.sort(key=lambda row: row[0].y)
    joined: list[list[Word]] = []
    for row in rows:
        if joined and abs(joined[-1][0].y - row[0].y) < 0.2 * min(joined[-1][0].size, row[0].size):
            joined[-1].extend(row)
        else:
            joined.append(row)
    return joined


def spaced(words: list[Word]) -> str:
    parts: list[str] = []
    for index, word in enumerate(words):
        if index and has_space(words[index - 1], word):
            parts.append(" ")
        parts.append(word.text)
    return "".join(parts)
