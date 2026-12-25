"""Paragraphs that go on in the next column, on the next page or after a displayed formula."""

from __future__ import annotations

import re

from ..page.blocks import Block, PageLayout
from .paragraphs import ENDING
from .roles import ASIDE

_FINAL = re.compile(r"[.!?。！？][\"'”’)\]]*$")


def join_paragraphs(pages: list[PageLayout]) -> None:
    last: Block | None = None
    interrupted = False
    shown: list[Block] = []  # Displayed formulas since the last text.
    for page in pages:
        for block in page.blocks:
            if block.role == "formula":
                shown.append(block)
            if last is not None and not interrupted and block.role in ("title", "unknown"):
                if _ends_address(last, block):
                    block.become("body", "the rest of an address")
            if block.role in ASIDE or block.role == "unknown":
                continue
            if block.role != "body":
                interrupted = True
                if block.role == "title":
                    last = None
                continue
            if last is not None and not interrupted:
                if shown and block.page - last.page <= 1:
                    # "Put (formula) where x is ..." is one sentence, on one page or on two.
                    start = block.text.lstrip()[:1]
                    if start.islower() and block.marker is None and not _FINAL.search(last.text):
                        last.after, block.before, block.shown = block, last, shown
                elif _goes_on(last, block):
                    last.after, block.before = block, last
            last, interrupted, shown = block, False, []


def _justified(block: Block) -> bool:
    """Whether all lines but the last reach the same right edge."""
    edges = [line.box.x1 for line in block.lines[:-1]]
    return len(edges) >= 2 and max(edges) - min(edges) < 0.15 * block.look.size


def _starts_plain(block: Block) -> bool:
    first, look = block.lines[0].words[0], block.look
    return first.font.bold == look.font.bold and first.font.italic == look.font.italic


def _ends_address(first: Block, second: Block) -> bool:
    """Whether an address goes on in the next column. It is broken anywhere, as before "#a"."""
    last, word = first.words[-1], second.words[0]
    return (
        (second.page != first.page or second.box.y0 < first.box.y0)
        and second.page - first.page <= 1
        and last.link is not None
        and word.link is not None
        and last.font == word.font
        and "/" in last.text
        and not _FINAL.search(last.text)
    )


def _goes_on(first: Block, second: Block) -> bool:
    if second.marker is not None or second.page - first.page > 1:
        return False
    if _ends_address(first, second):
        return True
    if second.words[0].font.bold and not second.look.font.bold and not first.look.font.bold:
        return False  # "Proposition 3.3" begins something, whatever the sentence before lacks.
    if abs(first.look.size - second.look.size) > 0.06 * first.look.size:
        return False
    moved = second.page != first.page or second.box.y0 < first.box.y0
    end, start = first.text.rstrip(), second.text.lstrip()
    if ENDING.search(end):
        # In justified text the last line of a paragraph is hardly ever a full one.
        return (
            moved
            and _justified(first)
            and first.lines[-1].box.x1 > first.box.x1 - 0.15 * first.look.size
            and second.lines[0].box.x0 < second.box.x0 + 0.5 * second.look.size
            and _starts_plain(second)
            and first.look.signature == second.look.signature
        )
    if start[:1].islower() or end.endswith("-"):
        return True
    full = first.lines[-1].box.width > 0.8 * first.box.width and len(first.lines) > 1
    return moved and full and first.look.font.name == second.look.font.name
