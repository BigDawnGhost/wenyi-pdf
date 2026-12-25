"""Text at the edge of a figure, of which a layout model counts some in and leaves some out."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box
from .headings import body_look

# "(a) Forward", "b) Backward" or "C After removal": the title of one part of a figure.
_TITLE = re.compile(r"^(?P<open>\(?)(?P<letter>[A-Za-z])(?P<close>[).:]?)\s+(?=.*[^\W\d_]{3})")
# What is longer, or in brackets, or has a colon explains something and is worth a translation.
_LABEL = re.compile(r"^[^(\[（【:：]{1,30}$")


def find_panels(pages: list[PageLayout]) -> None:
    """Treat the titles of all parts of a figure alike, and so all its labels.

    Titles are translated, as the model would have it for at least one of them. A label outside
    the figure stays as it is, like those inside.
    """
    body = body_look(pages)[0]
    for page in pages:
        if not page.figures:
            continue
        _find_titles(page)
        if not body:
            continue
        fonts = Counter(b.look.font.name for b in page.blocks if b.role == "figure_text")
        for block in page.blocks:
            if (
                block.role == "unknown"
                and len(block.lines) == 1
                and _LABEL.match(block.text)
                and block.look.font.name != body
                and fonts[block.look.font.name] > 1
                and _is_near(block, page.figures)
            ):
                block.become("figure_text", "a label like those in the figure")


def _find_titles(page: PageLayout) -> None:
    series: dict[tuple[str, str, bool], list[tuple[str, Block]]] = defaultdict(list)
    for block in page.blocks:
        if block.role not in ("figure_text", "caption", "unknown", "note", "title"):
            continue
        if (found := _TITLE.match(block.text)) and _is_near(block, page.figures):
            letter = found["letter"]
            series[found["open"], found["close"], letter.isupper()].append((letter, block))
    for titles in series.values():
        letters = sorted(letter.lower() for letter, _ in titles)
        sizes = [block.look.size for _, block in titles]
        if (
            len(titles) > 1
            and letters == [chr(ord("a") + number) for number in range(len(letters))]
            and max(sizes) < 1.06 * min(sizes)
            and any(block.role != "figure_text" for _, block in titles)
        ):
            for _, block in titles:
                block.become("caption", "the title of a part of a figure, like the others")


def _is_near(block: Block, figures: list[Box]) -> bool:
    around = block.box.grow(0, 2.5 * block.look.size)
    return any(around.overlap(figure) > 0 for figure in figures)
