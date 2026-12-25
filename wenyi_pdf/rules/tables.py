"""Find the cells of a table: strokes first, then how the text lines up."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass

from ..page.geometry import Box
from ..page.glyphs import Stroke
from ..page.text import Line, Word, framed, lines_of, spaced
from .contents import without_leaders
from .data import NUMBER
from .lists import is_bullet
from .paragraphs import ENDING

MISSING = {"na", "n/a", "n.a.", "nil", "—", "–", "-", "...", "…", "x"}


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


def cells_of(box: Box, words: list[Word], strokes: list[Stroke]) -> list[Cell]:
    every, words = words, without_leaders(words)
    if not words:
        return []
    kept = {id(glyph) for word in words for glyph in word.glyphs}
    # Dots lead from the end of a cell to its figure: the baseline ends a row.
    led = {round(g.y) for word in every for g in word.glyphs if id(g) not in kept}
    # A line under a figure marks a sum, or the word itself; it does not part two rows.
    under = {id(stroke) for word in words for stroke in word.underline}
    under |= {id(stroke) for stroke in strokes if _marks_sum(stroke, words)}
    inside = [
        stroke
        for stroke in strokes
        if id(stroke) not in under and box.grow(4).overlap(stroke.box.grow(0.5)) > 0
    ]
    level = [stroke.box for stroke in inside if stroke.horizontal]
    upright = [stroke.box for stroke in inside if not stroke.horizontal]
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


def _marks_sum(stroke: Stroke, words: list[Word]) -> bool:
    """Whether the stroke is about as wide as the one figure right above it."""
    if not stroke.horizontal:
        return False
    above = [
        word
        for word in words
        if word.box.x_overlap(stroke.box) > 0.5 * word.box.width
        and -0.1 * word.size < stroke.box.cy - word.y < 0.45 * word.size
    ]
    if not above or not all(NUMBER.match(word.text) for word in above):
        return False
    size = above[0].size
    return (
        stroke.box.width
        < max(word.box.x1 for word in above) - min(word.box.x0 for word in above) + 2 * size
    )


def _segments(words: list[Word], upright: list[Box]) -> list[Segment]:
    def cut(edges: list[float]) -> list[list[Segment]]:
        rows: list[list[Segment]] = []
        for line in lines_of(words):
            found: list[Segment] = []
            part = [line.words[0]]
            for left, right in zip(line.words, line.words[1:]):
                gap = right.box.x0 - left.box.x1
                size = max(left.size, right.size)
                level = (
                    min(left.size, right.size) < 0.85 * size or abs(left.y - right.y) < 0.12 * size
                )
                crossed = any(
                    left.box.cx < stroke.cx < right.box.cx and stroke.y0 < line.y < stroke.y1 + size
                    for stroke in upright
                )
                # A bullet starts a cell unless it leads the text it stands in front of.
                bullet = is_bullet(right, line) and len(right.text) == 1 and gap > 0.1 * size
                bullet = bullet and right.text not in "-–—*"
                led = len(part) == 1 and is_bullet(left, line) and gap < 3 * size
                edge = gap > 0.35 * size and any(abs(right.box.x0 - x) < 1.2 for x in edges)
                inside = framed(left, right) and gap < size  # The "·" in "O(n·d)" is no bullet.
                if crossed or not (led or inside) and (gap > size or not level or bullet or edge):
                    found.append(Segment(part, part[0].y))
                    part = []
                part.append(right)
            found.append(Segment(part, part[0].y))
            rows.append(found)
        return rows

    starts = Counter(round(segment.x0) for row in cut([]) for segment in row)
    edges = [x for x in starts if starts[x] + starts[x - 1] + starts[x + 1] >= 3]
    rows = cut(edges)
    while _join_stretched(rows):
        pass  # A line that is whole again may tell of the next one.
    return [segment for row in rows for segment in row]


def _join_stretched(rows: list[list[Segment]]) -> bool:
    """Put together a line that fell apart only because its words were spread to fill it.

    The white within its parts is wide, too, and a line right above or below it runs from the
    same edge to the same edge in one piece.
    """
    for number, row in enumerate(rows):
        near = [segment for other in rows[max(0, number - 1) : number + 2] for segment in other]
        for start in range(len(row) - 1):
            for stop in range(len(row), start + 1, -1):
                part = row[start:stop]
                if any(_spans(other, part) for other in near) and _is_stretched(part):
                    words = [word for segment in part for word in segment.words]
                    row[start:stop] = [Segment(words, part[0].y)]
                    return True
    return False


def _spans(line: Segment, part: list[Segment]) -> bool:
    size = part[0].size
    return (
        0.5 * size < abs(line.y - part[0].y) < 1.7 * size
        and abs(line.size - size) < 0.1 * size
        and abs(line.x0 - part[0].x0) < 0.35 * size
        and abs(line.x1 - part[-1].x1) < 0.35 * size
        and len(line.words) > 2
    )


def _is_stretched(part: list[Segment]) -> bool:
    if any(_is_figure(segment) for segment in part):
        return False
    size = part[0].size
    white = [b.box.x0 - a.box.x1 for s in part for a, b in zip(s.words, s.words[1:])]
    between = [right.x0 - left.x1 for left, right in zip(part, part[1:])]
    if not white:
        return False
    usual = statistics.median(white)
    return usual > 0.4 * size and max(between) < 3 * usual


def _columns(segments: list[Segment], upright: list[Box], box: Box) -> list[tuple[float, float]]:
    """Give every segment its column and return the columns from left to right."""
    borders = sorted(
        {round(stroke.cx) for stroke in upright if box.x0 + 8 < stroke.cx < box.x1 - 8}
    )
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
    """Number the stretches between strokes, counted in each column by the strokes crossing it."""
    result: dict[Segment, int] = {}
    heights: list[float] = []
    for stroke in sorted(level, key=lambda item: item.y0):
        if not heights or stroke.y0 - heights[-1] > 2.5:
            heights.append(stroke.y0)
    for segment in segments:
        x0, x1 = columns[segment.column]
        above = 0
        for index, y in enumerate(heights, 1):
            if y > segment.y - 0.3 * segment.size:
                break
            covered = sum(
                max(0.0, min(stroke.x1, x1) - max(stroke.x0, x0))
                for stroke in level
                if abs(stroke.y0 - y) <= 2.5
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
    """Rows of numbers need no strokes between them."""
    figures = [{s.column for s in line if _is_figure(s)} for line in baselines]
    if any(a & b for a, b in zip(figures, figures[1:])):
        return True
    # Nor do wrapped texts, if each begins beside a figure in a column of nothing but figures.
    texts = {s.column for line in baselines for s in line if not _is_figure(s)}
    alone = Counter(column for here in figures for column in here - texts)
    begun = [here for line, here in zip(baselines, figures) if any(s.column == 0 for s in line)]
    beside = Counter(column for here in begun for column in here - texts)
    if any(count > 1 and count == alone[column] for column, count in beside.items()):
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
    """Let each cell use the space up to its neighbours and the strokes around it."""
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
        for stroke in level:
            if stroke.y0 >= y1 - 2 and stroke.x_overlap(Box(x0, 0, x1, 1)) > 0:
                bottom = min(bottom, stroke.y0 - 1)
        for other in cells:
            for line in other.lines:
                if (
                    other is not cell
                    and line.box.y0 >= y1 - 2
                    and line.box.x_overlap(Box(x0, 0, right, 1)) > 0
                ):
                    bottom = min(bottom, line.box.y0 - 1)
        cell.room = Box(x0, y0, right, max(bottom, y1))
