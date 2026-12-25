"""Where a paragraph ends within one region."""

from __future__ import annotations

import re

from ..page.text import Line
from .lists import marker_of, starts_item

ENDING = re.compile(r"[.!?:;。！？：；…][\"'”’)\]）」』]*$")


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
