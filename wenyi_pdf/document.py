"""The whole way from a PDF to its translated copy. Only this module knows every stage."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import wenyi_core as wy

from . import layout as layouts
from . import typeset as typesetters
from .output.build import build
from .output.report import Report
from .page.blocks import PageLayout
from .page.glyphs import Page
from .page.paragraph import Paragraph
from .pdf.read import read_pages
from .rules import correct, paragraphs_of, structure_page


@dataclass
class Document:
    """A PDF that was read: its pages, what the rules made of them, and the text to translate."""

    path: Path
    pages: list[Page]
    layouts: list[PageLayout]
    paragraphs: list[Paragraph] = field(repr=False)

    @property
    def units(self) -> list[wy.Unit]:
        """The texts to translate, in reading order; they can go straight to ``wy.Engine``."""
        return [paragraph.unit for paragraph in self.paragraphs]

    def fill(self, units: Iterable[wy.Unit]) -> None:
        """Take over the translations of units that came from this document."""
        known = {paragraph.unit.id: paragraph for paragraph in self.paragraphs}
        for unit in units:
            if unit.id not in known:
                raise ValueError(f"Unit {unit.id} is not from {self.path.name}")
            known[unit.id].unit = unit

    def write(
        self,
        target: str | Path,
        units: Iterable[wy.Unit] = (),
        *,
        language: str = "zh",
        typesetter: str | typesetters.Typesetter = typesetters.DEFAULT,
    ) -> Report:
        """Write a copy of the PDF with the translations; what has none stays as it is."""
        self.fill(units)
        return build(
            self.path, target, self.pages, self.layouts, self.paragraphs, language, typesetter
        )


def read(
    path: str | Path,
    pages: Iterable[int] | None = None,
    *,
    layout: str | layouts.LayoutEngine = layouts.DEFAULT,
    without: Collection[str] = (),
) -> Document:
    """Find the text of a PDF and where it stands.

    ``pages`` counts from zero; without it, all pages are read. ``layout`` names one of
    ``wenyi_pdf.layout.ENGINES`` or is an engine itself. ``without`` leaves out rules named in
    ``wenyi_pdf.rules.DOCUMENT_RULES``.
    """
    engine = layouts.load(layout)
    read, found = [], []
    shown = pdfium.PdfDocument(path)
    try:
        for page in read_pages(path, pages):
            read.append(page)
            found.append(structure_page(page, engine(shown[page.index])))
    finally:
        shown.close()
    found = correct(found, without)
    return Document(Path(path), read, found, paragraphs_of(found))
