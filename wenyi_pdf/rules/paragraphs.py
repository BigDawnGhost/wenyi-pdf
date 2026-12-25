"""Where a paragraph ends within one region."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass

from ..page.text import Line, raised
from .lists import marker_of, starts_item

_HYPHEN = re.compile(r"[-\u2010\u00ad]$")
_GOES_ON = re.compile(r"[-\u2010\u00ad.;,]$")
ENDING = re.compile(r"[.!?:;。！？：；…][\"'”’)\]）」』]*$")


@dataclass(frozen=True)
class Place:
    """A place between two lines of a region, where a new paragraph may start."""

    previous: Line
    line: Line
    below: Line | None  # The one after ``line``.
    part: list[Line]  # The paragraph so far.
    pitch: float
    widest: float  # The largest pitch within a paragraph.
    left: float
    right: float
    entries: bool  # Whether most lines of the region end early, as in an index.

    @property
    def ended(self) -> bool:
        """Whether the first word would have fitted above; then the line above was ended."""
        return _fits(self.previous, self.line, self.right)


def split_paragraphs(
    lines: list[Line], prose: bool = True, without: Collection[str] = ()
) -> list[list[Line]]:
    """Cut the lines of one region where a new paragraph starts."""
    if len(lines) < 2:
        return [lines] if lines else []
    pitches = [b.y - a.y for a, b in zip(lines, lines[1:])]
    middle = sorted(pitches)[len(pitches) // 2]
    left = min(line.box.x0 for line in lines)
    right = max(line.box.x1 for line in lines)
    early = sum(_fits(a, b, right) for a, b in zip(lines, lines[1:]))
    entries = early >= (2 if prose else 3) and early >= 0.5 * (len(lines) - 1)
    rules = [
        rule
        for name, rule in PARAGRAPH_RULES.items()
        if name not in without and (prose or name not in _PROSE_ONLY)
    ]
    parts = [[lines[0]]]
    for previous, line, below, pitch in zip(lines, lines[1:], [*lines[2:], None], pitches):
        widest = 1.35 * middle if len(lines) > 2 else 1.9 * line.size
        place = Place(previous, line, below, parts[-1], pitch, widest, left, right, entries)
        if any(rule(place) for rule in rules):
            parts.append([])
        parts[-1].append(line)
    return parts


def _wide_gap(place: Place) -> bool:
    return place.pitch > place.widest


def _new_size(place: Place) -> bool:
    """Whether the letters get larger or smaller exactly between the lines, and not in a word.

    After a small run-in heading the first line may have more small letters than large ones.
    """
    previous, line = place.previous, place.line
    if abs(line.size - previous.size) < 0.12 * line.size or _HYPHEN.search(previous.text):
        return False
    last = [word for word in previous.words if not raised(word, previous)] or previous.words
    first = [word for word in line.words if not raised(word, line)] or line.words
    return abs(first[0].size - last[-1].size) > 0.12 * line.size


def _new_style(place: Place) -> bool:
    """Whether a heading ends exactly between the lines, by its bold or grey italic letters.

    A link may fill a line of its own within a sentence, and a run-in heading with its full stop
    the first one. So all of the paragraph has to look like the heading, without a stop at its
    end; and if it is the text below that is bold, the letters must differ in size, too.
    """
    previous, line = place.previous, place.line
    heading = _style(previous)
    if _style(line) == heading or _GOES_ON.search(previous.text):
        return False
    if not any(heading) and abs(line.size - previous.size) < 0.05 * line.size:
        return False
    if any(_style(other) != heading for other in place.part):
        return False
    if _is_rest(line):
        return False
    last, first = previous.words[-1], line.words[0]
    return (
        last.font.bold != first.font.bold
        or last.font.italic != first.font.italic
        or (last.color != first.color)
    )


def _list_item(place: Place) -> bool:
    return starts_item(place.line)


def _left_of_item(place: Place) -> bool:
    """A line further left than the text of a list item no longer belongs to the item."""
    part, line = place.part, place.line
    marker = marker_of(part[0])
    if marker is None:
        return False
    text = part[0].words[1].box.x0
    if not marker.box.x0 - line.size < line.box.x0 < text - 0.5 * line.size:
        return False
    return _line_ended(place) or (len(part) > 1 and abs(part[1].box.x0 - text) < 0.5 * line.size)


def _one_per_line(place: Place) -> bool:
    """Where most lines end early, as in an index, every one of them is an entry."""
    return place.entries and place.ended and not _is_rest(place.line)


def _line_ended(place: Place) -> bool:
    """The line above was ended after a sentence; or very early, and nothing goes on below."""
    if not place.ended or ENDING.search(place.previous.text):
        return place.ended
    room = place.right - place.previous.box.x1
    goes_on = _is_rest(place.line) or place.previous.text.endswith(",")
    return room > 0.35 * (place.right - place.left) and not goes_on


def _indented(place: Place) -> bool:
    """A sentence ended above, and only the first line below it is indented.

    In a list of references, all lines of an entry are but the first one.
    """
    size, left, below = place.line.size, place.left, place.below
    return (
        0.8 * size < place.line.box.x0 - left < 5 * size
        and place.previous.box.x0 - left < 0.5 * size
        and below is not None
        and below.box.x0 - left < 0.5 * size
        and bool(ENDING.search(place.previous.text))
        and not starts_item(place.part[0])
    )


# Each of these alone starts a new paragraph.
PARAGRAPH_RULES: dict[str, Callable[[Place], bool]] = {
    "wide-gap": _wide_gap,
    "new-size": _new_size,
    "new-style": _new_style,
    "list-item": _list_item,
    "left-of-item": _left_of_item,
    "one-per-line": _one_per_line,
    "line-ended": _line_ended,
    "indented": _indented,
}
_PROSE_ONLY = ("line-ended", "indented")


def _is_rest(line: Line) -> bool:
    """Whether a line begins as only the rest of a sentence does."""
    return line.text[0].islower() or line.text[0] == "("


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
