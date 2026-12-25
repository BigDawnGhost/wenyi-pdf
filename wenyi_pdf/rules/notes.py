"""Footnotes: small, marked and below the running text."""

from __future__ import annotations

import re

from ..page.blocks import PageLayout
from .headings import body_look

_NOTE_MARK = re.compile(r"^(?:\d{1,3}|[*†‡§]+|[a-z])$")


def find_footnotes(pages: list[PageLayout]) -> None:
    body = body_look(pages)
    for page in pages:
        prose = [
            b for b in page.blocks if b.role == "body" and b.look.signature[1] >= body[1] - 0.3
        ]
        for block in page.blocks:
            if block.role not in ("body", "unknown") or block.look.size > 0.93 * body[1]:
                continue
            mark = block.marker or block.words[0]
            above = [b for b in prose if b.box.x_overlap(block.box) > 0]
            if (
                _NOTE_MARK.match(mark.text)
                and (mark is block.marker or mark.size < 0.85 * block.look.size)
                and block.box.y0 > 0.4 * page.height
                and all(b.box.y1 <= block.box.y0 + 3 for b in above)
            ):
                block.become("footnote", "small, marked and below the text")
