"""Links follow the words they belong to."""

from __future__ import annotations

from typing import Any

import pikepdf
from pdfminer.utils import apply_matrix_pt
from pikepdf import Array, Dictionary

from ..page.geometry import Box, union
from ..page.glyphs import Page
from ..page.paragraph import Paragraph
from ..pdf.write import inverse


def relink(
    pdf: pikepdf.Pdf,
    target: pikepdf.Page,
    page: Page,
    paragraphs: list[Paragraph],
    annotations: dict[int, list[Any]],
    links: list[tuple[str, Box]],
) -> None:
    """Move link annotations from the old words to the new ones."""
    gone = {
        word.link
        for paragraph in paragraphs
        for chain in paragraph.places
        for block in chain
        if block.page == page.index
        for word in block.words
        if word.link is not None
    }
    if not gone and not links:
        return
    kept = [item for index, item in enumerate(annotations[page.index]) if index not in gone]
    back = inverse(page.matrix)
    for name, box in _joined(links):
        number, _, index = name.partition("/")
        old = annotations[int(number) - 1][int(index)]
        entries = {
            k: v
            for k, v in old.items()
            if k not in ("/Rect", "/QuadPoints", "/AP", "/StructParent", "/P")
        }
        a = apply_matrix_pt(back, (box.x0, page.height - box.y1))
        b = apply_matrix_pt(back, (box.x1, page.height - box.y0))
        entries["/Rect"] = Array(
            [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
        )
        kept.append(pdf.make_indirect(Dictionary(entries)))
    target.obj.Annots = Array(kept)


def _joined(links: list[tuple[str, Box]]) -> list[tuple[str, Box]]:
    """The typesetter tells the place of every word: one line needs one rectangle."""
    found: list[tuple[str, Box]] = []
    for name, box in links:
        if found and found[-1][0] == name:
            before = found[-1][1]
            if abs(before.y1 - box.y1) < 1 and 0 <= box.x0 - before.x1 + 1 < box.height:
                found[-1] = (name, union([before, box]))
                continue
        found.append((name, box))
    return found
