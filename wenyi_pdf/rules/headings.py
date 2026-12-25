"""Headings, told by looking like the other headings of the document."""

from __future__ import annotations

from collections import Counter

from ..page.blocks import PageLayout


def body_look(pages: list[PageLayout]) -> tuple[str, float, str]:
    """The appearance most of the running text has."""
    looks: Counter[tuple[str, float, str]] = Counter()
    for page in pages:
        for block in page.blocks:
            if block.role == "body":
                looks[block.look.signature] += len(block.text)
    return looks.most_common(1)[0][0] if looks else ("", 10.0, "#000000")


def find_headings(pages: list[PageLayout]) -> None:
    body = body_look(pages)
    looks: Counter[tuple[str, float, str]] = Counter()
    for page in pages:
        for block in page.blocks:
            if block.role == "title":
                looks[block.look.signature] += 1
    for page in pages:
        for block in page.blocks:
            look = block.look.signature
            prominent = look != body and (block.look.font.bold or look[1] > 1.1 * body[1])
            short = len(block.lines) <= 6 and len(block.text) < 200
            if (
                block.role in ("body", "unknown")
                and looks[look] >= 1
                and prominent
                and short
                and block.marker is None
            ):
                block.become("title", "looks like the document's headings")
            elif block.role == "unknown" and short and look[1] > 1.3 * body[1]:
                block.become("title", "much larger than the running text")
            elif block.role == "title" and look == body and len(block.text) > 120:
                block.become("body", "looks like the running text")
