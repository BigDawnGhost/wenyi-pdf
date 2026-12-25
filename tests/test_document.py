"""The public way through the package, with engines from outside."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
import wenyi_core as wy
from pages import region, write_pdf

import wenyi_pdf
from wenyi_pdf import layout, typeset
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.typeset.fonts import font_folder

needs_fonts = pytest.mark.skipif(
    not any(font_folder("zh").glob("*.[to]tf")), reason="the fonts for Chinese are not installed"
)
LINE = "These are many words that fill a line of the page up to its end"


def letters(page) -> str:
    return "".join(glyph.text for glyph in page.glyphs)


@needs_fonts
def test_engines_from_outside_are_used(tmp_path):
    source = write_pdf(tmp_path / "a.pdf", "BT /F1 10 Tf 50 350 Td (Translate this.) Tj ET")
    jobs = []

    class Typesetter:
        """Any object with these two methods will do; this one hands the work on."""

        def measure(self, job):
            jobs.append(json.loads(json.dumps(job)))  # The job is plain data.
            return typeset.load("typst").measure(job)

        def render(self, job):
            return typeset.load("typst").render(job)

    document = wenyi_pdf.read(source, layout=lambda page: [region("text", (48, 38, 200, 56))])
    units = [replace(unit, target=wy.RichText("翻译这句。")) for unit in document.units]
    report = document.write(tmp_path / "b.pdf", units, typesetter=Typesetter())
    assert report.translated == 1 and len(jobs) == 1
    assert "翻译这句。" in letters(next(read_pages(tmp_path / "b.pdf")))


def test_unknown_names_are_refused_with_the_known_ones(tmp_path):
    source = write_pdf(tmp_path / "a.pdf", "BT /F1 10 Tf 50 350 Td (Some text.) Tj ET")
    with pytest.raises(ValueError, match="v3"):
        layout.load("v9")
    with pytest.raises(ValueError, match="typst"):
        typeset.load("tex")
    with pytest.raises(ValueError, match="footnotes"):
        wenyi_pdf.read(source, layout=lambda page: [], without=["footnote"])


def test_a_document_rule_can_be_left_out(tmp_path):
    first = f"BT /F1 10 Tf 50 60 Td ({LINE}) Tj 0 -12 Td ({LINE} and) Tj ET"
    second = "BT /F1 10 Tf 50 350 Td (here it goes on.) Tj ET"
    source = write_pdf(tmp_path / "a.pdf", first, second)

    def regions(page):
        return [
            region("text", (48, 38, 200, 56) if "goes on" in text(page) else (48, 328, 390, 366))
        ]

    def text(page):
        return page.get_textpage().get_text_range()

    assert len(wenyi_pdf.read(source, layout=regions).units) == 1
    assert len(wenyi_pdf.read(source, layout=regions, without=["flow"]).units) == 2


@needs_fonts
def test_a_paragraph_over_two_pages_leaves_a_line_on_the_second(tmp_path):
    """Its share there is so small that the first page could take all of the translation."""
    lines = f"({LINE}) Tj 0 -12 Td " * 5
    first = f"BT /F1 10 Tf 50 120 Td {lines}({LINE} and) Tj ET"
    second = "BT /F1 10 Tf 50 350 Td (on.) Tj ET"
    source = write_pdf(tmp_path / "a.pdf", first, second)
    found = iter([[region("text", (48, 268, 390, 346))], [region("text", (48, 38, 100, 56))]])
    document = wenyi_pdf.read(source, layout=lambda page: next(found))
    (unit,) = document.units
    document.write(tmp_path / "b.pdf", [replace(unit, target=wy.RichText("一些汉字，" * 20))])
    pages = list(read_pages(tmp_path / "b.pdf"))
    assert "汉字" in letters(pages[0]) and "汉字" in letters(pages[1])
