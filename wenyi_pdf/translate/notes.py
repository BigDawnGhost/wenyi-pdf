"""Put the numbers of institutes and authors back where they were in their list.

"¹Department of Physics | ²Department of Chemistry": every number begins or ends one part of the
list. Where it belongs is a matter of counting, and no model has to be asked.
"""

from __future__ import annotations

import re
from dataclasses import replace
from itertools import takewhile

import wenyi_core as wy

_OBJECT = "\ufffc"
_BETWEEN = (re.compile(r"[|｜]"), re.compile(r"[;；]"))


def place_notes(source: wy.RichText, target: wy.RichText) -> wy.RichText:
    """``target`` with the note marks of ``source`` in their parts, if both have the same parts."""
    for between in _BETWEEN:
        marks = _marks_by_part(source, between)
        if marks is not None and len(marks) == len(between.findall(target.text)) + 1:
            return _with_marks(target, marks, between)
    return target


Marks = tuple[list[wy.Placeholder], list[wy.Placeholder]]  # In front of a part, and behind it.


def _marks_by_part(source: wy.RichText, between: re.Pattern[str]) -> list[Marks] | None:
    """The marks of every part, or None if one of them stands within the words."""
    items = iter(source.placeholders)
    parts: list[Marks] = []
    for text in between.split(source.text):
        own = [next(items) for _ in range(text.count(_OBJECT))]
        words = text.strip(_OBJECT + " ")
        if not words:
            return None
        front, _, back = text.partition(words)
        before = list(takewhile(_is_note, own[: front.count(_OBJECT)]))
        after = list(takewhile(_is_note, reversed(own[len(own) - back.count(_OBJECT) :])))[::-1]
        if any(map(_is_note, own[len(before) : len(own) - len(after)])):
            return None
        parts.append((before, after))
    return parts if len(parts) > 1 and any(a or b for a, b in parts) else None


def _is_note(item: wy.Placeholder) -> bool:
    return item.note


def _with_marks(target: wy.RichText, marks: list[Marks], between: re.Pattern[str]) -> wy.RichText:
    items = iter(target.placeholders)
    known = {i: next(items) for i, char in enumerate(target.text) if char == _OBJECT}
    letters = [i for i in range(len(target.text)) if i not in known or not known[i].note]
    ends = [match.start() for match in between.finditer(target.text)]
    pieces: list[tuple[str, int | None, wy.Placeholder | None]] = []  # Letter, old place, object.
    start = 0
    for (before, after), end in zip(marks, [*ends, len(target.text)]):
        own = [i for i in letters if start <= i < end]
        while own and target.text[own[0]].isspace():
            own.pop(0)
        while own and target.text[own[-1]].isspace():
            own.pop()
        if not own:
            return target
        pieces += [(_OBJECT, None, mark) for mark in before]
        pieces += [(target.text[i], i, known.get(i)) for i in own]
        pieces += [(_OBJECT, None, mark) for mark in after]
        if end < len(target.text):
            bar = target.text[end] in "|｜"
            pieces += [(" ", None, None)] * bar + [(target.text[end], end, None)]
            pieces += [(" ", None, None)] * (bar or target.text[end] == ";")
        start = end + 1
    spans = []
    for span in target.spans:
        inside = [
            n for n, (_, i, _) in enumerate(pieces) if i is not None and span.start <= i < span.end
        ]
        if inside:
            spans.append(replace(span, start=inside[0], end=inside[-1] + 1))
    return wy.RichText(
        "".join(letter for letter, _, _ in pieces),
        tuple(item for _, _, item in pieces if item is not None),
        tuple(spans),
        tuple(item for item in target.unresolved if not getattr(item, "note", False)),
    )
