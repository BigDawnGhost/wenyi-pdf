"""Definitions set as "term   meaning", without a table around them."""

from __future__ import annotations

from ..page.glyphs import Page
from ..page.text import Line, framed
from .lists import marker_of


def split_term(lines: list[Line], page: Page) -> list[list[Line]] | None:
    """Split "term   definition" at its tab stop, if other lines of the page use the same one."""
    if not lines or marker_of(lines[0]) is not None:
        return None
    for index, (left, right) in enumerate(zip(lines[0].words, lines[0].words[1:]), 1):
        if right.box.x0 - left.box.x1 > 1.1 * lines[0].size and not framed(left, right):
            stop = right.box.x0
            break
    else:
        return None
    if any(abs(line.box.x0 - stop) > 2 for line in lines[1:]):
        return None
    starts = {
        round(b.y)
        for a, b in zip(page.glyphs, page.glyphs[1:])
        if abs(b.x - stop) < 2 and b.text.strip()
    }
    if len(starts - {round(line.y) for line in lines}) < 2:
        return None
    return [[Line(lines[0].words[:index])], [Line(lines[0].words[index:]), *lines[1:]]]
