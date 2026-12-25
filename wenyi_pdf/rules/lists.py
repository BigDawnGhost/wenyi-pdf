"""The bullets and numbers that list items and notes start with."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence

from ..page.text import Line, Word

BULLET = re.compile(r"^[•●○▪■□◦‣⁃∙·*†‡§\-–—\uf000-\uf0ff]+$")
NUMBERING = re.compile(
    r"^(?:\(?(?:\d{1,3}|[a-zA-Z]|[ivxlIVXL]{1,5})[.)]|(?:\d{1,2}|[A-Z])(?:\.\d{1,2})+\.?)$"
)


def name_bullets(lines: Sequence[Line]) -> None:
    """Find bullets whose font does not say what they are, and call them "•".

    The same sign has to stand in front of several lines, at the same distance from the text, and
    the text has to be aligned. A formula that happens to begin a line does none of this twice.
    """
    found: dict[tuple[object, ...], list[tuple[Word, Word]]] = defaultdict(list)
    for line in lines:
        if len(line.words) < 2 or line.words[1].unreadable:
            continue
        first, second = line.words[:2]
        if len(first.glyphs) == 1 and first.unreadable:
            if second.box.x0 - first.box.x1 > 0.2 * first.size:
                place = (round(first.box.x0), round(second.box.x0))
                found[(first.font, round(first.size, 1), *place)].append((first, second))
    for pairs in found.values():
        if sum(not second.formula for _, second in pairs) > 1:
            for word, _ in pairs:
                word.text, word.formula = "•", False


def is_bullet(word: Word, line: Line) -> bool:
    """Word prints one of its bullets as an "o" of Courier New. In Spanish "o" is a word."""
    if word.text == "o":
        return all(other.font != word.font for other in line.words if other is not word)
    return bool(BULLET.match(word.text))


def marker_of(line: Line) -> Word | None:
    """The bullet or number a list item starts with."""
    if len(line.words) < 2:
        return None
    first, second = line.words[:2]
    gap = second.box.x0 - first.box.x1
    if first.link is not None and first.link != second.link:
        return None  # "(6)" that leads to an equation is part of the sentence.
    if is_bullet(first, line) and gap > 0.2 * first.size:
        return first
    if NUMBERING.match(first.text) and gap > 0.45 * first.size:
        return first
    lift = (line.y - first.y) / line.size
    if lift > 0.2 or (lift > 0.1 and first.size < 0.95 * line.size):
        if re.match(r"^(?:\d{1,3}|[a-z]|[*†‡§]+)$", first.text):
            return first  # The number of a footnote.
    return None


def starts_item(line: Line) -> bool:
    return marker_of(line) is not None


def without_marker(lines: list[Line], note: bool = False) -> tuple[Word | None, list[Line]]:
    """Take the marker off. Fonts with small raised digits print a ``note`` number level."""
    marker = marker_of(lines[0]) if lines else None
    if marker is None and note and len(lines[0].words) > 1:
        first, second = lines[0].words[:2]
        if re.match(r"^\d{1,3}$", first.text) and second.box.x0 - first.box.x1 > 0.2 * first.size:
            marker = first
    if marker is None:
        return None, lines
    return marker, [Line([word for word in lines[0].words if word is not marker]), *lines[1:]]
