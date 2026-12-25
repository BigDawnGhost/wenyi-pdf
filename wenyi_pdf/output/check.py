"""Compare the pages before and after: what was not translated must still look the same."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium

from ..page.blocks import PageLayout
from ..page.geometry import Box
from ..page.paragraph import Paragraph
from ..typeset.job import Typeset
from .objects import Form
from .report import Report


def compare(
    source: str | Path,
    target: str | Path,
    layouts: list[PageLayout],
    paragraphs: list[Paragraph],
    objects: list[Form],
    result: Typeset,
    report: Report,
    scale: float = 1.5,
) -> None:
    """Nothing may change outside the old words and the frames of the new ones.

    A formula must bring its ink along: a drawing can be in the file and show nothing.
    """
    before, after = pdfium.PdfDocument(source), pdfium.PdfDocument(target)
    old: dict[int, list[Box]] = defaultdict(list)
    for paragraph in paragraphs:
        for chain in paragraph.places:
            for block in chain:
                old[block.page] += [line.box.grow(2, 0.3 * line.size) for line in block.lines]
                old[block.page] += [line.box.grow(1) for w in block.words for line in w.underline]
    ink: dict[tuple[int, int], tuple[float, float]] = {}
    for layout in layouts:
        a, b = (
            np.asarray(document[layout.index].render(scale=scale).to_pil().convert("L"), np.int16)
            for document in (before, after)
        )
        for number, form in enumerate(objects):
            if form.item.page == layout.index:
                ink[number, 0] = _ink(a, form.item.box, scale), form.item.box.width
            for place, (page, box) in enumerate(form.printed, 1):
                if page == layout.index:
                    ink[number, place] = _ink(b, box, scale), box.width
        changed = np.abs(a - b) > 40
        for box in [*old[layout.index], *(f.grow(2) for f in result.frames.get(layout.index, []))]:
            x0, y0, x1, y1 = (int(max(0, value * scale)) for value in box)
            changed[y0 : y1 + 2, x0 : x1 + 2] = False
        if count := int(changed.sum()):
            report.stray_pixels[layout.index + 1] = count
    before.close()
    after.close()
    for (number, place), (dark, width) in ink.items():
        wanted, whole = ink.get((number, 0), (0.0, 0.0))
        name = objects[number].item.id
        if (
            place
            and wanted > 3
            and dark < 0.3 * wanted * (width / whole) ** 2
            and name not in report.not_printed
        ):
            report.not_printed.append(name)


def _ink(pixels: np.ndarray, box: Box, scale: float) -> float:
    """How much is printed in a box, in black pixels."""
    x0, y0, x1, y1 = (int(max(0, value * scale)) for value in box)
    spot = pixels[y0 : y1 + 1, x0 : x1 + 1]
    return float((spot.max() - spot).sum()) / 255 if spot.size else 0.0
