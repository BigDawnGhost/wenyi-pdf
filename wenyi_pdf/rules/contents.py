"""Tables of contents: entries are translated, their dots and page numbers stay in place."""

from __future__ import annotations

import re
from itertools import groupby

from ..page.glyphs import Glyph
from ..page.text import Line, Word

_LEADER = re.compile(r"^[.·…_]{2,}$|^\.$")
_ENTRY_NUMBER = re.compile(r"^(?:\d{1,3}|[A-Z])(?:\.\d{1,3})*\.?$")
PAGE_NUMBER = re.compile(
    r"^(?:page|p\.|第)?\s*[-–—]?\s*(\d{1,4}|[ivxlc]{1,7})\s*[-–—]?\s*(?:页|頁)?$", re.I
)


def entries_of(lines: list[Line]) -> list[tuple[bool, list[Line]]]:
    """Split a table of contents into entries and the page numbers that stay where they are."""
    bare = [(line, without_leaders(line.words)) for line in lines]
    rows = [(line, words) for line, words in bare if words]
    edges = [words[-1].box.x1 for _, words in rows if PAGE_NUMBER.match(words[-1].text)]
    starts = [words[0].box.x0 for _, words in rows]
    found: list[tuple[bool, list[Line]]] = []
    entry: list[Line] = []

    def close() -> None:
        nonlocal entry
        if entry:
            found.append((True, entry))
        entry = []

    for line, words in rows:
        last = words[-1]
        numbered = bool(PAGE_NUMBER.match(last.text)) and (
            len(words) == 1
            or last.box.x0 - words[-2].box.x1 > line.size
            or sum(abs(last.box.x1 - edge) < 1.5 for edge in edges) > 2
        )
        if numbered:
            words = words[:-1]
        # "Chapter 1" or "2.1" before a tab is a piece of its own and starts an entry.
        stop = int(len(words) > 1 and bool(_ENTRY_NUMBER.match(words[0].text)))
        for index, (left, right) in enumerate(zip(words, words[1:]), 1):
            if stop:
                break
            gap = (right.box.x0 - left.box.x1) / line.size
            shared = sum(abs(right.box.x0 - start) < 1 for start in starts) > 1
            if gap > 0.7 or (gap > 0.3 and shared):
                stop = index
                break
        if stop:
            close()
            found.append((True, [Line(words[:stop])]))
        if words:
            entry.append(Line(words[stop:]))
        if numbered:
            close()
            found.append((False, [Line([last])]))
    close()
    return found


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
