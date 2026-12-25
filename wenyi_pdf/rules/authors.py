"""The names below the title of a document. They stay as they are printed.

How a name is written in another script is known to its owner, not to a model; and the numbers
and icons beside the names point from each author to an institute or a page of their own.
"""

from __future__ import annotations

import re

from ..page.blocks import Block, PageLayout
from ..page.text import Line, Word, raised

# A mark may also stand on the line: "E. Turkel *".
_MARK = re.compile(r"\s*[\d*∗⁎†‡§¶#]+(?:\s*,\s*[\d*∗⁎†‡§¶#]+)*(?=\s*(?:[|;,·•&]|and\b|AND\b|$))")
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
_END = re.compile(r"(?:abstract|summary|contents|introduction|keywords)\b", re.I)


def find_authors(pages: list[PageLayout]) -> None:
    for page in pages:
        titles = [index for index, block in enumerate(page.blocks) if block.label == "doc_title"]
        if not titles:
            continue
        for number, block in enumerate(page.blocks[titles[-1] + 1 :]):
            names = names_in(block)
            if names and block.role in ("body", "title", "note", "unknown"):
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


def names_in(block: Block) -> list[str]:
    """The names a block consists of, or none if there is anything else or any doubt.

    Capitals alone prove nothing, as headings have them, too. There must be several names with
    something between them, marks behind them, or "By" in front.
    """
    if block.marker is not None:
        return []
    text = " ".join(_without_marks(line) for line in block.lines).strip()
    if _NOBODY.search(text):
        return []
    plain = re.sub(r"^by\s+", "", text, flags=re.I)
    names = _split(plain)
    if len(names) == 1 and len(block.lines) > 1:
        names = [name for line in block.lines for name in _split(_without_marks(line))]
    if not all(_is_name(name) for name in names) or not any(" " in name for name in names):
        return []
    marked = plain != block.text.strip()
    return names if len(names) > 1 or marked else []


def _without_marks(line: Line) -> str:
    level: list[Word] = [word for word in line.words if raised(word, line) != 1]
    return _MARK.sub("", Line(level).text) if level else ""


def _split(text: str) -> list[str]:
    return [part for part in _BETWEEN.split(text) if part.strip(" .")]


def _is_name(text: str) -> bool:
    words = [word for word in text.split() if not re.fullmatch(_PARTICLE, word)]
    return bool(_NAME.fullmatch(text)) and all(word[0].isupper() for word in words)
