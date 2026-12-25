"""Find the cells of a table: rules first, then how the text lines up."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass
from itertools import groupby

from .blocks import BULLET, ENDING, spaced
from .geometry import Box
from .read import Glyph, Rule
from .text import Line, Word, lines_of

NUMBER = re.compile(r"^[\s\d.,:;%‰$€£¥#°+\-–−—()\[\]<>=≤≥≈~±×*/†‡|]*$")
MISSING = {"na", "n/a", "n.a.", "nil", "—", "–", "-", "...", "…", "x"}
_LEADER = re.compile(r"^[.·…_]{2,}$|^\.$")


@dataclass(eq=False)
class Segment:
    """The text of one cell on one baseline."""

    words: list[Word]
    y: float
    column: int = -1

    @property
    def x0(self) -> float:
        return self.words[0].box.x0

    @property
    def x1(self) -> float:
        return self.words[-1].box.x1

    @property
    def size(self) -> float:
        return max(word.size for word in self.words)

    @property
    def text(self) -> str:
        return spaced(self.words)


@dataclass(eq=False)
class Cell:
    row: int
    column: int
    lines: list[Line]
    room: Box

    @property
    def is_number(self) -> bool:
        return bool(NUMBER.match("".join(line.text for line in self.lines)))


def cells_of(box: Box, words: list[Word], rules: list[Rule]) -> list[Cell]:
    every, words = words, without_leaders(words)
    if not words:
        return []
    kept = {id(glyph) for word in words for glyph in word.glyphs}
    # Dots lead from the end of a cell to its figure: the baseline ends a row.
    led = {round(g.y) for word in every for g in word.glyphs if id(g) not in kept}
    # A line under a figure marks a sum, or the word itself; it does not part two rows.
    under = {id(word.underline) for word in words}
    under |= {id(rule) for rule in rules if _marks_sum(rule, words)}
    inside = [
        rule
        for rule in rules
        if id(rule) not in under and box.grow(4).overlap(rule.box.grow(0.5)) > 0
    ]
    level = [rule.box for rule in inside if rule.horizontal]
    upright = [rule.box for rule in inside if not rule.horizontal]
    segments = _segments(words, upright)
    columns = _columns(segments, upright, box)
    bands = _bands(segments, columns, level)
    bands_found = len(set(bands.values()))
    ruled = bands_found >= 3 and not led
    cells: list[Cell] = []
    row = 0
    for band in sorted(set(bands.values())):
        members = [segment for segment in segments if bands[segment] == band]
        for group in _rows(members, columns, ruled, led):
            for column in sorted({segment.column for segment in group}):
                own = [segment for segment in group if segment.column == column]
                own.sort(key=lambda segment: (segment.y, segment.x0))
                cells.append(Cell(row, column, _lines(own), box))
            row += 1
    _give_room(cells, columns, level, box)
    return cells


def _marks_sum(rule: Rule, words: list[Word]) -> bool:
    """Whether the rule is about as wide as the one figure right above it."""
    if not rule.horizontal:
        return False
    above = [
        word
        for word in words
        if word.box.x_overlap(rule.box) > 0.5 * word.box.width
        and -0.1 * word.size < rule.box.cy - word.y < 0.45 * word.size
    ]
    if not above or not all(NUMBER.match(word.text) for word in above):
        return False
    size = above[0].size
    return (
        rule.box.width
        < max(word.box.x1 for word in above) - min(word.box.x0 for word in above) + 2 * size
    )


def without_leaders(words: list[Word]) -> list[Word]:
    """Leave out the rows of dots that lead the eye to a number."""
    words = [part for word in words for part in _unglue(word)]
    return [_without_leader(word, words) for word in words if not _is_leader(word, words)]


def _unglue(word: Word) -> list[Word]:
    """Take "Purpose......12" apart, where the dots touch the words."""
    parts: list[list[Glyph]] = [[]]
    for dots, run in groupby(word.glyphs, key=lambda glyph: glyph.text in (".", "·", "…", "_")):
        glyphs = list(run)
        if dots and len(glyphs) >= 4:
            parts += [glyphs, []]
        else:
            parts[-1] += glyphs
    if len(parts) == 1:
        return [word]
    return [Word(part, word.formula, word.underline, word.link) for part in parts if part]


def _is_leader(word: Word, words: list[Word]) -> bool:
    if not _LEADER.match(word.text):
        return False
    if len(word.text) > 2:
        return True
    return any(
        other is not word
        and _LEADER.match(other.text)
        and abs(other.y - word.y) < 1
        and abs(other.box.cx - word.box.cx) < 2 * word.size
        for other in words
    )


def _without_leader(word: Word, words: list[Word]) -> Word:
    """Give the first dot of a row of leaders back to the row."""
    if word.text.endswith(".") and len(word.glyphs) > 1:
        if any(
            _LEADER.match(other.text)
            and abs(other.y - word.y) < 1
            and 0 < other.box.x0 - word.box.x1 < word.size
            for other in words
        ):
            return Word(word.glyphs[:-1], word.formula, word.underline, word.link)
    return word


def _segments(words: list[Word], upright: list[Box]) -> list[Segment]:
    def cut(edges: list[float]) -> list[Segment]:
        found: list[Segment] = []
        for line in lines_of(words):
            part = [line.words[0]]
            for left, right in zip(line.words, line.words[1:]):
                gap = right.box.x0 - left.box.x1
                size = max(left.size, right.size)
                level = (
                    min(left.size, right.size) < 0.85 * size or abs(left.y - right.y) < 0.12 * size
                )
                crossed = any(
                    left.box.cx < rule.cx < right.box.cx and rule.y0 < line.y < rule.y1 + size
                    for rule in upright
                )
                # A bullet starts a cell unless it leads the text it stands in front of.
                bullet = BULLET.match(right.text) and len(right.text) == 1 and gap > 0.1 * size
                bullet = bullet and right.text not in "-–—*"
                led = len(part) == 1 and BULLET.match(left.text) and gap < 3 * size
                edge = gap > 0.35 * size and any(abs(right.box.x0 - x) < 1.2 for x in edges)
                if (gap > size or crossed or not level or bullet or edge) and not (
                    led and not crossed
                ):
                    found.append(Segment(part, part[0].y))
                    part = []
                part.append(right)
            found.append(Segment(part, part[0].y))
        return found

    first = cut([])
    starts = Counter(round(segment.x0) for segment in first)
    edges = [x for x in starts if starts[x] + starts[x - 1] + starts[x + 1] >= 3]
    return cut(edges)


def _columns(segments: list[Segment], upright: list[Box], box: Box) -> list[tuple[float, float]]:
    """Give every segment its column and return the columns from left to right."""
    borders = sorted({round(rule.cx) for rule in upright if box.x0 + 8 < rule.cx < box.x1 - 8})
    merged: list[float] = []
    for x in borders:
        if not merged or x - merged[-1] > 6:
            merged.append(x)
    columns: list[list[Segment]] = []
    if merged:
        edges = [box.x0 - 99, *merged, box.x1 + 99]
        columns = [[] for _ in edges[1:]]
        for segment in segments:
            # A heading above several columns belongs to the first of them.
            middle = min(segment.x0 + segment.size, (segment.x0 + segment.x1) / 2)
            index = next(i for i in range(len(edges) - 1) if edges[i] <= middle < edges[i + 1])
            columns[index].append(segment)
        columns = [column for column in columns if column]
    else:
        for segment in sorted(segments, key=lambda item: item.x1 - item.x0):
            hit = [
                column
                for column in columns
                if min(segment.x1, max(s.x1 for s in column))
                - max(segment.x0, min(s.x0 for s in column))
                > 1
            ]
            if not hit:
                columns.append([segment])
            elif len(hit) == 1 or not _side_by_side(hit):
                for column in hit[1:]:
                    hit[0].extend(column)
                    columns.remove(column)
                hit[0].append(segment)
            else:  # It spans columns that are apart elsewhere.
                hit.sort(key=lambda column: min(s.x0 for s in column))
                segment.column = -2
                hit[0].append(segment)
    columns.sort(key=lambda column: min(s.x0 for s in column))
    result = []
    for index, column in enumerate(columns):
        narrow = [segment for segment in column if segment.column != -2] or column
        for segment in column:
            segment.column = index
        result.append((min(s.x0 for s in narrow), max(s.x1 for s in narrow)))
    return result


def _side_by_side(columns: list[list[Segment]]) -> bool:
    """Whether two of the columns ever hold text on the same baseline."""
    for index, one in enumerate(columns):
        for other in columns[index + 1 :]:
            if any(abs(a.y - b.y) < 0.35 * a.size for a in one for b in other):
                return True
    return False


def _bands(
    segments: list[Segment], columns: list[tuple[float, float]], level: list[Box]
) -> dict[Segment, int]:
    """Number the stretches between rules, counted in each column by the rules crossing it."""
    result: dict[Segment, int] = {}
    heights: list[float] = []
    for rule in sorted(level, key=lambda item: item.y0):
        if not heights or rule.y0 - heights[-1] > 2.5:
            heights.append(rule.y0)
    for segment in segments:
        x0, x1 = columns[segment.column]
        above = 0
        for index, y in enumerate(heights, 1):
            if y > segment.y - 0.3 * segment.size:
                break
            covered = sum(
                max(0.0, min(rule.x1, x1) - max(rule.x0, x0))
                for rule in level
                if abs(rule.y0 - y) <= 2.5
            )
            if covered > 0.6 * (x1 - x0):
                above = index
        result[segment] = above
    return result


def _rows(
    segments: list[Segment], columns: list[tuple[float, float]], ruled: bool, led: set[int]
) -> list[list[Segment]]:
    """Cut one band into rows, keeping the lines of a wrapped cell together."""
    baselines: list[list[Segment]] = []
    for segment in sorted(segments, key=lambda item: item.y):
        if baselines and segment.y - baselines[-1][0].y < 0.4 * segment.size:
            baselines[-1].append(segment)
        else:
            baselines.append([segment])
    if len(baselines) < 2:
        return baselines
    if ruled and not _is_grid(baselines):
        return [segments]
    pitch = statistics.median(b[0].y - a[0].y for a, b in zip(baselines, baselines[1:]))
    rows = [list(baselines[0])]
    for above, below in zip(baselines, baselines[1:]):
        ended = any(abs(above[0].y - y) < 1.5 for y in led)
        if not ended and _continues(above, below, rows[-1], columns, pitch):
            rows[-1].extend(below)
        else:
            rows.append(list(below))
    return rows


def _is_grid(baselines: list[list[Segment]]) -> bool:
    """Rows of numbers need no rules between them."""
    figures = [{s.column for s in line if _is_figure(s)} for line in baselines]
    if any(a & b for a, b in zip(figures, figures[1:])):
        return True
    if len(baselines) < 3:
        return False
    numbers = sum(
        sum(bool(NUMBER.match(segment.text)) for segment in line) >= max(1, len(line) // 2)
        and len(line) > 1
        for line in baselines
    )
    return numbers >= 0.6 * len(baselines)


def _continues(
    above: list[Segment],
    below: list[Segment],
    row: list[Segment],
    columns: list[tuple[float, float]],
    pitch: float,
) -> bool:
    """Whether the baseline ``below`` goes on with the wrapped cells of the row above it."""
    size = below[0].size
    distance = below[0].y - above[0].y
    if distance > max(1.75 * size, 1.4 * pitch):
        return False
    filled = {segment.column for segment in row}
    here = {segment.column for segment in below}
    figures = {segment.column for segment in row if _is_figure(segment)}
    if any(_is_figure(segment) and segment.column in figures for segment in below):
        return False  # Two figures below each other belong to two rows.
    if 0 not in here and 0 in filled and here < filled:
        return True
    stubs = [s for s in row if s.column == 0], [s for s in below if s.column == 0]
    if all(stubs) and len(here) > 1:
        room = columns[0][1] - stubs[0][-1].x1 - 0.3 * size
        if room > stubs[1][0].words[0].box.width + 0.5 * size:
            return False  # The next word had room above, so that cell was finished.
    for segment in below:
        last = next((s for s in reversed(above) if s.column == segment.column), None)
        if last is None or _is_figure(last):
            continue
        x0, x1 = columns[segment.column]
        wide = last.x1 - x0 > 0.55 * (x1 - x0)
        if segment.text[:1].islower() and wide and not ENDING.search(last.text):
            return True
    return False


def _is_figure(segment: Segment) -> bool:
    text = segment.text
    if text.casefold() in MISSING:
        return True
    text = re.sub(r"^[a-z](?=\d)|(?<=\d)[a-z]$", "", text)  # The mark of a note, as in "e88,000".
    return bool(NUMBER.match(text)) and any(map(str.isdigit, text))


def _lines(segments: list[Segment]) -> list[Line]:
    lines: list[list[Word]] = []
    last: Segment | None = None
    for segment in segments:
        if last is not None and abs(segment.y - last.y) < 0.35 * segment.size:
            lines[-1].extend(segment.words)
        else:
            lines.append(list(segment.words))
        last = segment
    return [Line(words) for words in lines]


def _give_room(
    cells: list[Cell], columns: list[tuple[float, float]], level: list[Box], box: Box
) -> None:
    """Let each cell use the space up to its neighbours and the rules around it."""
    for cell in cells:
        text = [line.box for line in cell.lines]
        x0, x1 = min(b.x0 for b in text), max(b.x1 for b in text)
        y0, y1 = min(b.y0 for b in text), max(b.y1 for b in text)
        right = box.x1 - 2
        for other in cells:
            for line in other.lines:
                if (
                    other is not cell
                    and line.box.x0 >= x1 - 1
                    and line.box.y_overlap(Box(0, y0, 1, y1)) > 0
                ):
                    right = min(right, line.box.x0 - 4)
        right = max(x1, right)
        if cell.column + 1 < len(columns) and x1 < columns[cell.column + 1][0]:
            right = max(x1, min(right, columns[cell.column + 1][0] - 4))
        bottom = box.y1
        for rule in level:
            if rule.y0 >= y1 - 2 and rule.x_overlap(Box(x0, 0, x1, 1)) > 0:
                bottom = min(bottom, rule.y0 - 1)
        for other in cells:
            for line in other.lines:
                if (
                    other is not cell
                    and line.box.y0 >= y1 - 2
                    and line.box.x_overlap(Box(x0, 0, right, 1)) > 0
                ):
                    bottom = min(bottom, line.box.y0 - 1)
        cell.room = Box(x0, y0, right, max(bottom, y1))
