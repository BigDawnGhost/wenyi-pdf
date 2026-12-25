"""Running heads, running feet and page numbers."""

from __future__ import annotations

import re
from collections import defaultdict

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box
from .captions import CAPTION
from .contents import PAGE_NUMBER

_ROMAN = re.compile(r"^[ivxlcdm]+$", re.I)


def find_running_heads(pages: list[PageLayout]) -> None:
    """Text that comes back at the same height; only its digits may change from page to page."""
    places: dict[tuple[str, bool], dict[int, tuple[Block, float]]] = defaultdict(dict)
    for page in pages:
        boxes = [block.box for block in page.blocks]
        for block in page.blocks:
            if len(block.lines) > 2 or block.role in ("cell", "number_cell", "formula", "toc"):
                continue
            if CAPTION.match(block.text):
                continue
            box = block.box
            # Margins differ; what counts is that at most one more row stands further out.
            top = box.y1 < 0.3 * page.height and _rows_beyond(boxes, box, -1) <= 1
            bottom = box.y0 > 0.7 * page.height and _rows_beyond(boxes, box, 1) <= 1
            if not top and not bottom:
                continue
            text = block.text.strip()
            if PAGE_NUMBER.match(text) and not (text.isalpha() and not _ROMAN.match(text)):
                block.become("page_number", "a number alone in the margin")
                continue
            key = re.sub(r"\d+", "#", text.casefold())
            places[key, top][page.index] = (block, box.y0)
    for (_, top), found in places.items():
        heights = [y for _, y in found.values()]
        if len(found) >= 2 and max(heights) - min(heights) < 12:
            for block, _ in found.values():
                block.become("header" if top else "footer", f"repeated on {len(found)} pages")


def _rows_beyond(boxes: list[Box], box: Box, side: int) -> int:
    """How many rows of text stand between a block and the edge of the page."""
    heights = [
        other.cy
        for other in boxes
        if (other.y1 <= box.y0 + 1 if side < 0 else other.y0 >= box.y1 - 1)
    ]
    rows = 0
    last = None
    for y in sorted(heights):
        if last is None or y - last > 6:
            rows += 1
            last = y
    return rows
