"""The entries of a legend: short texts on one line, each behind the drawing it explains."""

from __future__ import annotations

from ..page.geometry import union
from ..page.glyphs import Page
from ..page.text import Line, Word


def cut_at_drawings(lines: list[Line], page: Page) -> list[list[Line]]:
    """Part a line where a drawing stands between words, far from the first, near the second.

    Lines without such a drawing stay together. A small picture within a sentence has no more
    white in front of it than behind it.
    """
    groups: list[list[Line]] = [[]]
    for line in lines:
        parts: list[list[Word]] = [[line.words[0]]]
        for left, right in zip(line.words, line.words[1:]):
            if _drawn_between(left, right, page):
                parts.append([])
            parts[-1].append(right)
        if len(parts) == 1:
            groups[-1].append(line)
        else:
            groups += [[Line(part)] for part in parts] + [[]]
    return [group for group in groups if group]


def _drawn_between(left: Word, right: Word, page: Page) -> bool:
    size = max(left.size, right.size)
    start, stop = left.box.x1, right.box.x0
    if stop - start < 1.5 * size:
        return False
    found = [
        box
        for box in [*page.drawings, *(stroke.box for stroke in page.strokes)]
        if start - 0.1 * size < box.x0
        and box.x1 < stop + 0.1 * size
        and right.box.y0 < box.cy < right.box.y1
        and box.height < 2 * size
    ]
    if not found:
        return False
    drawing = union(found)
    before, behind = drawing.x0 - start, stop - drawing.x1
    return before > 0.8 * size and before > 1.3 * behind
