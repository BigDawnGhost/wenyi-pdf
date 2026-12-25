"""The captions of tables and figures."""

from __future__ import annotations

import re

from ..page.blocks import PageLayout

CAPTION = re.compile(
    r"^(?:table|figure|fig\.?|chart|exhibit|box|plate|map|appendix table|表|图|圖|図)\s*"
    r"[A-Z]?\s?\d*(?:[.\-–]\d+)*[A-Za-z]?\s*(?:[.:：|–—-]|$|(?=[A-Z\u2e80-\u9fff]))",
    re.I,
)


def find_captions(pages: list[PageLayout]) -> None:
    for page in pages:
        things = [*page.tables, *page.figures]
        for index, block in enumerate(page.blocks):
            if block.role not in ("title", "unknown", "body") or not CAPTION.match(block.text):
                continue
            near = [
                thing
                for thing in things
                if thing.x_overlap(block.box) > 0
                and min(abs(thing.y0 - block.box.y1), abs(block.box.y0 - thing.y1)) < 70
            ]
            if near or block.role == "title":
                block.become("caption", "starts like a caption")
                # The rest of a caption stands between its first line and the thing it names.
                for other in page.blocks:
                    if other.role in ("unknown", "title") and any(
                        block.box.y1 - 3 <= other.box.y0
                        and other.box.y1 <= thing.y0 + 3
                        and other.box.x_overlap(thing) > 0
                        for thing in near
                    ):
                        other.become("caption", "between a caption and its table or figure")
