"""From a page to a translated page, with a translation written by hand."""

from __future__ import annotations

from dataclasses import replace

import pikepdf
import pytest
from pages import region, write_pdf

from wenyi_pdf.build import build
from wenyi_pdf.marks import from_marked, to_marked
from wenyi_pdf.read import read_pages
from wenyi_pdf.structure import correct, structure_page
from wenyi_pdf.typeset import font_folder
from wenyi_pdf.units import paragraphs_of

pytestmark = pytest.mark.skipif(
    not any(font_folder("zh").glob("*.[to]tf")), reason="the fonts for Chinese are not installed"
)


def test_a_formula_goes_where_its_sentence_goes(tmp_path):
    """The sentence runs over two pages; its formula moves from the second to the first."""
    first = (
        "BT /F1 10 Tf 50 78 Td (These are many words that fill a line of the page up) Tj "
        "0 -12 Td (and here is a second line which goes on after that and) Tj ET"
    )
    second = (
        "BT /F1 10 Tf 50 350 Td (uses ) Tj /F4 10 Tf (abc) Tj /F1 10 Tf ( as a letter "
        "in this sentence of many words that) Tj 0 -12 Td (goes on for one more line.) Tj ET"
    )
    source = write_pdf(tmp_path / "a.pdf", first, second)
    regions = [
        [region("text", (48, 312, 300, 338))],
        [region("text", (48, 38, 300, 68)), region("inline_formula", (70, 40, 90, 54), 1)],
    ]
    read = list(read_pages(source))
    layouts = correct([structure_page(page, found) for page, found in zip(read, regions)])
    (paragraph,) = paragraphs_of(layouts)
    marked = to_marked(paragraph.unit.text)
    assert marked.count("{1}") == 1
    target = from_marked(
        "这里用字母{1}，" + "然后是一些只为了填满版面的汉字" * 4 + "。", paragraph.unit.text
    )
    paragraph.unit = replace(paragraph.unit, target=target)

    report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])

    assert report.translated == 1
    assert not report.not_printed and not report.no_room and not report.stray_pixels
    before, after = read_pages(tmp_path / "b.pdf")
    formula = "".join(glyph.text for glyph in read[1].glyphs if glyph.font.math)
    text = "".join(glyph.text for glyph in before.glyphs)
    assert text.count(formula) == 1
    assert formula not in "".join(glyph.text for glyph in after.glyphs)
    assert "words" not in text


def test_a_link_follows_its_word(tmp_path):
    content = "BT /F1 10 Tf 50 350 Td (Read all about it on this site today.) Tj ET"
    source = write_pdf(tmp_path / "a.pdf", content, link=(143, 347, 159, 360))
    read = list(read_pages(source))
    layouts = correct([structure_page(read[0], [region("text", (48, 38, 250, 56))])])
    (paragraph,) = paragraphs_of(layouts)
    text = paragraph.unit.text
    assert to_marked(text) == "Read all about it on this <1>site</1> today."
    target = from_marked("今天就看<1>网站</1>。", text)
    paragraph.unit = replace(paragraph.unit, target=target)
    report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])
    assert not report.lost
    with pikepdf.open(tmp_path / "b.pdf") as pdf:
        (link,) = pdf.pages[0].Annots
        x0, _, x1, _ = (float(value) for value in link.Rect)
        assert str(link.A.URI) == "https://example.org/"
    assert 88 < x0 < 95 and 18 < x1 - x0 < 22  # The fifth and sixth character of ten points.


def test_what_is_not_translated_stays(tmp_path):
    content = (
        "BT /F1 10 Tf 50 350 Td (Translate this.) Tj ET BT /F1 10 Tf 50 200 Td (Keep it.) Tj ET"
    )
    source = write_pdf(tmp_path / "a.pdf", content)
    read = list(read_pages(source))
    found = [region("text", (48, 38, 200, 56), 0), region("text", (48, 188, 200, 206), 1)]
    layouts = correct([structure_page(read[0], found)])
    paragraphs = paragraphs_of(layouts)
    unit = paragraphs[0].unit
    paragraphs[0].unit = replace(unit, target=from_marked("翻译这句。", unit.text))
    report = build(source, tmp_path / "b.pdf", read, layouts, paragraphs)
    assert report.translated == 1 and len(report.unchanged) == 1
    text = "".join(glyph.text for page in read_pages(tmp_path / "b.pdf") for glyph in page.glyphs)
    assert "Keepit." in text.replace(" ", "") and "Translate" not in text
    with pikepdf.open(tmp_path / "b.pdf") as pdf:
        assert len(pdf.pages) == 1
