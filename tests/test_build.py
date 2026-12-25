"""From a page to a translated page, with a translation written by hand."""

from __future__ import annotations

from dataclasses import replace

import pikepdf
import pytest
import wenyi_core as wy
from pages import region, write_pdf

from wenyi_pdf.output.build import build
from wenyi_pdf.output.objects import bars_of
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page
from wenyi_pdf.translate.marks import from_marked, to_marked
from wenyi_pdf.typeset.fonts import font_folder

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


@pytest.mark.parametrize("translation", ["2.1 | 结果", "2.1｜结果", "2.1 结果"])
def test_the_bar_of_a_heading_moves_with_it(tmp_path, translation):
    """It is drawn, not printed, and the white beside it is wider than a space."""
    content = (
        "BT /F2 10 Tf 50 350 Td (Findings 2.1) Tj 80 0 Td (Results) Tj ET "
        "q .5 w 120 350 m 120 358 l S Q"
    )
    source = write_pdf(tmp_path / "a.pdf", content)
    read = list(read_pages(source))
    layouts = correct([structure_page(read[0], [region("paragraph_title", (48, 38, 180, 56))])])
    (paragraph,) = paragraphs_of(layouts)
    assert to_marked(paragraph.unit.text) == "Findings 2.1 | Results"
    target = from_marked(translation, paragraph.unit.text)
    paragraph.unit = replace(paragraph.unit, target=target)

    report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])

    assert not report.stray_pixels
    (page,) = read_pages(tmp_path / "b.pdf")
    assert page.strokes == []
    places = {glyph.text: glyph.box for glyph in page.glyphs}
    if "|" in places:
        white = 130 - 120 - 1  # The sign is taken to be two points wide.
        assert places["|"].x0 - places["1"].x1 == pytest.approx(white, abs=1.5)
        assert places["结"].x0 - places["|"].x1 == pytest.approx(white, abs=1.5)
    assert ("|" in places) is (translation != "2.1 结果")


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


@pytest.mark.parametrize(
    "bar",
    [
        "114 346.6 4 .4 re f",
        "q 4 0 0 -.4 114 346.6 cm BI /IM true /W 1 /H 1 /BPC 1 ID \x00\nEI Q",
    ],
)
@pytest.mark.parametrize(("above", "font"), [("d", "F3"), ("1", "F1")])
def test_the_bar_of_a_small_fraction_goes_with_it(tmp_path, bar, above, font):
    """BabelDOC leaves a bar that is an image where it was, across the new words (issue 646)."""
    source = write_pdf(
        tmp_path / "a.pdf",
        f"BT /F1 12 Tf 50 344 Td (Assume m + ) Tj ET BT /{font} 8 Tf 114 348 Td ({above}) Tj ET "
        f"{bar} BT /F1 8 Tf 114 339 Td (2) Tj ET BT /F1 12 Tf 121 344 Td (remains bounded.) Tj ET",
    )
    read = list(read_pages(source))
    layouts = correct([structure_page(read[0], [region("text", (48, 42, 230, 64))])])
    (paragraph,) = paragraphs_of(layouts)
    assert to_marked(paragraph.unit.text) == "Assume m {1} remains bounded."
    target = from_marked("假设以下 m {1}有界。", paragraph.unit.text)
    paragraph.unit = replace(paragraph.unit, target=target)

    report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])

    assert not report.not_printed and not report.stray_pixels
    (page,) = read_pages(tmp_path / "b.pdf")
    (over,), (under,) = ([g for g in page.glyphs if g.text == sign] for sign in (above, "2"))
    (moved,) = page.strokes
    assert over.x == pytest.approx(under.x, abs=0.1) and over.y < moved.box.cy < under.box.y0
    assert moved.box.x0 == pytest.approx(over.x, abs=0.1) and abs(over.x - 114) > 5


def test_a_formula_that_shows_nothing_is_reported(tmp_path, monkeypatch):
    content = (
        "BT /F1 10 Tf 50 350 Td (Many words use ) Tj /F4 10 Tf (abc) Tj "
        "/F1 10 Tf ( as a letter of theirs.) Tj ET"
    )
    source = write_pdf(tmp_path / "a.pdf", content)
    found = [region("text", (48, 38, 300, 56)), region("inline_formula", (112, 40, 131, 54), 1)]
    read = list(read_pages(source))

    def missing() -> int:
        layouts = correct([structure_page(read[0], found)])
        (paragraph,) = paragraphs_of(layouts)
        target = from_marked("许多词把{1}用作字母。", paragraph.unit.text)
        paragraph.unit = replace(paragraph.unit, target=target)
        report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])
        return len(report.not_printed)

    assert missing() == 0
    monkeypatch.setattr(
        "wenyi_pdf.output.objects.isolate",
        lambda pdf, page, read, groups: [(b"q Q", page.Resources) for _ in groups],
    )
    assert missing() == 1


def test_a_lone_minus_keeps_its_height(tmp_path):
    content = (
        "BT /F1 10 Tf 50 350 Td (Curves of the value ) Tj /F4 10 Tf (\\055) Tj "
        "/F1 10 Tf 87 0 Td (log of the error by size.) Tj ET"
    )
    source = write_pdf(tmp_path / "a.pdf", content)
    read = list(read_pages(source))
    (minus,) = [glyph for glyph in read[0].glyphs if glyph.font.math]
    layouts = correct([structure_page(read[0], [region("text", (48, 38, 300, 56))])])
    (paragraph,) = paragraphs_of(layouts)
    target = from_marked("误差的{1}对数随尺寸变化的曲线。", paragraph.unit.text)
    paragraph.unit = replace(paragraph.unit, target=target)

    report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])

    assert not report.not_printed
    (page,) = read_pages(tmp_path / "b.pdf")
    (moved,) = [glyph for glyph in page.glyphs if glyph.text == minus.text and glyph.font.math]
    digits = [glyph for glyph in page.glyphs if glyph.text == "误"]
    assert moved.y == pytest.approx(digits[0].y, abs=0.3)


def test_the_bar_over_the_next_line_stays_there(tmp_path):
    """A bar is close to the line above it, too, but only the letters it covers end where it does."""
    content = (
        "BT /F1 10 Tf 50 350 Td (Take all ) Tj /F4 10 Tf 43 0 Td (abc) Tj /F1 10 Tf 20 0 Td "
        "(of the first line of this one,) Tj -63 -12 Td (or half of ) Tj /F4 10 Tf 46 0 Td (ba) Tj "
        "/F1 10 Tf 14 0 Td (in the second one.) Tj ET 96 346.6 11 .4 re f"
    )
    (page,) = read_pages(write_pdf(tmp_path / "a.pdf", content))
    above, below = (
        [glyph for glyph in page.glyphs if glyph.font.math and abs(glyph.y - y) < 1]
        for y in (50, 62)
    )
    assert bars_of(page, below, 10) == page.strokes
    assert bars_of(page, above, 10) == []


def test_an_underscore_belongs_to_the_letters_beside_it(tmp_path):
    content = "BT /F3 10 Tf 50 350 Td (n) Tj 8 0 Td (pml) Tj ET 55 349 3 .4 re f"
    (page,) = read_pages(write_pdf(tmp_path / "a.pdf", content))
    assert bars_of(page, page.glyphs, 10) == page.strokes


def test_a_line_under_words_goes_with_all_its_pieces(tmp_path):
    """It is a little longer than the words, and drawn in three pieces."""
    content = "BT /F1 10 Tf 50 350 Td (A long line of words with a line below it) Tj ET 0.5 w "
    content += "".join(f"{a} 348.5 m {b} 348.5 l S " for a, b in ((50, 80), (80, 84), (84, 228)))
    source = write_pdf(tmp_path / "a.pdf", content)
    read = list(read_pages(source))
    layouts = correct([structure_page(read[0], [region("text", (45, 38, 240, 56))])])
    (paragraph,) = paragraphs_of(layouts)
    assert paragraph.whole == {"underline": True} and read[0].strokes[-1].box.x1 == 228
    paragraph.unit = replace(paragraph.unit, target=wy.RichText("一句话"))
    report = build(source, tmp_path / "b.pdf", read, layouts, [paragraph])
    assert not report.stray_pixels
    after = next(read_pages(tmp_path / "b.pdf"))
    assert max(stroke.box.x1 for stroke in after.strokes) < 90
