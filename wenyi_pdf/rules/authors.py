"""The names below the title of a document. They stay as they are printed.

How a name is written in another script is known to its owner, not to a model; and the numbers
and icons beside the names point from each author to an institute or a page of their own.
"""

from __future__ import annotations

import re

from ..page.blocks import Block, PageLayout
from ..page.text import Line, Word, raised

# A mark may also stand on the line: "E. Turkel *". A number behind a space may be a date.
_MARK = re.compile(
    r"(?:\d+|\s*[*∗⁎†‡§¶#]+)(?:\s*,\s*[\d*∗⁎†‡§¶#]+)*(?=\s*(?:[|;,·•&]|and\b|AND\b|$))"
)
_BETWEEN = re.compile(r"\s*(?:[|;,·•&]|\band\b|\bAND\b)\s*")
_PARTICLE = r"(?:van|von|de|der|den|di|da|del|du|la|le|bin|al|ter|zu)"
_WORD = r"[^\W\d_](?:[^\W\d_]|[-'’.](?=[^\W\d_])|\.)*"
_NAME = re.compile(rf"{_WORD}(?: (?:{_PARTICLE} )*{_WORD}){{0,3}}")
_NOBODY = re.compile(
    r"\b(?:universi|institut|departm|college|laborator|school|cent(?:er|re)\b|survey|bureau|agency|"
    r"offic|service|academy|faculty|division|ministry|force|report|journal|press\b|inc\b|ltd\b|"
    r"secretary|director|editor|chair|president|states\b|kingdom\b|china\b|usa\b)",
    re.I,
)
_INITIAL = re.compile(r"\b[^\W\d_]\.")
_HOME = re.compile(r"universi|institut|college|laborator|\w@\w", re.I)
_END = re.compile(r"(?:abstract|summary|contents|introduction|keywords)\b", re.I)


def find_authors(pages: list[PageLayout]) -> None:
    for page in pages:
        titles = [index for index, block in enumerate(page.blocks) if block.label == "doc_title"]
        if not titles:
            continue
        below = page.blocks[titles[-1] + 1 :]
        for number, block in enumerate(below):
            names = names_in(block)
            if (
                names
                and block.role in ("body", "title", "note", "unknown")
                and _proven(block, names, below[number + 1 : number + 3])
            ):
                # A single word may be a name, too, but only where names are to be expected.
                if number == 0 or all(" " in name for name in names):
                    block.become("authors", "names below the title of the document")
            elif block.role == "title" or len(block.lines) > 5 or _END.match(block.text):
                break


def names_of(pages: list[PageLayout]) -> list[str]:
    """The full names of the authors; one word alone may mean something else in the text."""
    found = [
        name
        for page in pages
        for block in page.blocks
        if block.role == "authors"
        for name in names_in(block)
        if " " in name
    ]
    return list(dict.fromkeys(found))


def _proven(block: Block, names: list[str], below: list[Block]) -> bool:
    """Whether anything but capitals says that these are people.

    "Section A, Statistical Analysis" looks like two names, too. People have marks behind them,
    "By" in front, initials, a line for each of them, or the place where they work below.
    """
    if _is_marked(block):
        return True
    return len(names) > 1 and (
        any(_INITIAL.search(name) for name in names)
        or len(block.lines) == len(names) > 2
        or any(_HOME.search(other.text) for other in below)
    )


def names_in(block: Block) -> list[str]:
    """The names a block consists of, or none if there is anything else in it."""
    if block.marker is not None:
        return []
    text = _plain(block)
    if _NOBODY.search(text):
        return []
    names = _split(text)
    if len(names) == 1 and len(block.lines) > 1:
        names = [name for line in block.lines for name in _split(_without_marks(line))]
    if not all(_is_name(name) for name in names) or not any(" " in name for name in names):
        return []
    return names


def _plain(block: Block) -> str:
    text = " ".join(_without_marks(line) for line in block.lines).strip()
    return re.sub(r"^by\s+", "", text, flags=re.I)


def _is_marked(block: Block) -> bool:
    return _plain(block) != block.text.strip()


def _without_marks(line: Line) -> str:
    level: list[Word] = [word for word in line.words if raised(word, line) != 1]
    return _MARK.sub("", Line(level).text) if level else ""


def _split(text: str) -> list[str]:
    return [part for part in _BETWEEN.split(text) if part.strip(" .")]


def _is_name(text: str) -> bool:
    words = [word for word in text.split() if not re.fullmatch(_PARTICLE, word)]
    return bool(_NAME.fullmatch(text)) and all(word[0].isupper() for word in words)
