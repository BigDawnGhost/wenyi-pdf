"""The whole way from a PDF to its translated copy. Only this module knows every stage.

What fails is left out, in as small a piece as possible, and named in the report: a rule, a
paragraph or a page. Only a document of which nothing can be used is refused.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import wenyi_core as wy

from . import layout as layouts
from . import typeset as typesetters
from .output.build import build
from .output.report import Report
from .page.blocks import PageLayout
from .page.glyphs import Page
from .page.paragraph import Paragraph
from .page.problems import Problems, Unusable
from .page.regions import Region
from .pdf.read import read_pages
from .rules import RuleFailed, check_names, correct, names_of, paragraphs_of, structure_page


@dataclass
class Document:
    """A PDF that was read: its pages, what the rules made of them, and the text to translate."""

    path: Path
    pages: list[Page]
    layouts: list[PageLayout]
    paragraphs: list[Paragraph] = field(repr=False)
    problems: Problems = field(default_factory=Problems, repr=False)

    @property
    def units(self) -> list[wy.Unit]:
        """The texts to translate, in reading order; they can go straight to ``wy.Engine``."""
        return [paragraph.unit for paragraph in self.paragraphs]

    @property
    def names(self) -> list[str]:
        """The authors, whose names stay as they are wherever the text mentions them."""
        return self.problems.attempt("names of the authors", names_of, self.layouts, default=[])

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
            self.path,
            target,
            self.pages,
            self.layouts,
            self.paragraphs,
            language,
            typesetter,
            self.problems,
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
    ``wenyi_pdf.rules.RULES``.

    What fails on the way is left out and named in ``Document.problems``. ``Unusable`` is raised
    if the file cannot be opened, or if not one of its pages can be read.
    """
    check_names(without)
    engine = layouts.load(layout)
    problems = Problems()
    read: list[Page] = []
    regions: dict[int, list[Region]] = {}
    shown = _open(path)
    try:
        for page in read_pages(path, pages, problems):
            seen = problems.attempt(
                f"page {page.index + 1}, layout",
                lambda page: list(engine(shown[page.index])),
                page,
                default=None,
            )
            if seen is None:
                if len(problems.found) >= 3 and not read:
                    break  # The model does not work at all.
                continue
            read.append(page)
            regions[page.index] = seen
    finally:
        shown.close()
    if not read:
        reason = problems.found[0] if problems.found else "it has no pages"
        raise Unusable(f"No page of {Path(path).name} could be read: {reason}")
    found = _structure(read, regions, without, problems)
    known = {layout.index for layout in found}
    read = [page for page in read if page.index in known]
    return Document(Path(path), read, found, paragraphs_of(found, problems), problems)


def _open(path: str | Path) -> pdfium.PdfDocument:
    """Open the file with both libraries: the new one must not fail after the translation."""
    try:
        pikepdf.open(path).close()
        return pdfium.PdfDocument(path)
    except pikepdf.PasswordError:
        raise Unusable(f"{Path(path).name} is locked with a password") from None
    except (pikepdf.PdfError, pdfium.PdfiumError) as error:
        if "password" in str(error).lower():
            raise Unusable(f"{Path(path).name} is locked with a password") from None
        raise Unusable(f"{Path(path).name} cannot be opened as a PDF: {error}") from None


def _structure(
    read: list[Page],
    regions: dict[int, list[Region]],
    without: Collection[str],
    problems: Problems,
) -> list[PageLayout]:
    """Apply the rules; begin again without a document rule that fails."""
    left_out = set(without)
    while True:
        noted = Problems(problems.strict)
        found = [
            noted.attempt(
                f"page {page.index + 1}, left as it is",
                structure_page,
                page,
                regions[page.index],
                noted,
                without,
                default=None,
            )
            for page in read
        ]
        try:
            corrected = correct((layout for layout in found if layout is not None), left_out)
        except RuleFailed as failed:
            problems.add(f"rule {failed.rule}, left out", failed.__cause__ or failed)
            left_out.add(failed.rule)
            continue
        problems.found += noted.found
        return corrected
