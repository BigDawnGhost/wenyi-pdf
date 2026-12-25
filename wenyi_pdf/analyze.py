"""From a file to its corrected structure."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pypdfium2 as pdfium

from .blocks import PageLayout
from .layout import LayoutModel
from .read import Page, read_pages
from .structure import correct, structure_page


def analyze(
    path: str | Path, pages: Iterable[int] | None = None, model: LayoutModel | None = None
) -> tuple[list[Page], list[PageLayout]]:
    model = model or LayoutModel()
    shown = pdfium.PdfDocument(path)
    read, layouts = [], []
    try:
        for page in read_pages(path, pages):
            read.append(page)
            layouts.append(structure_page(page, model(shown[page.index])))
    finally:
        shown.close()
    return read, correct(layouts)
