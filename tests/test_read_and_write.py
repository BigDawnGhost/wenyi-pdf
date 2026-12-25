from __future__ import annotations

import pikepdf
import pytest
from pages import write_pdf

from wenyi_pdf.read import read_pages
from wenyi_pdf.write import StreamMismatch, isolate, remove

TEXT = "BT /F1 10 Tf 50 350 Td [(Hello) -300 (world)] TJ 0 -20 Td (again) Tj ET"


def letters(glyphs) -> str:
    return "".join(glyph.text for glyph in glyphs)


def test_glyphs_know_the_bytes_that_printed_them(tmp_path):
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", TEXT)))
    assert letters(page.glyphs) == "Helloworldagain"
    world = page.glyphs[5:10]
    assert {(g.op, g.piece) for g in world} == {(0, 2)}
    assert [g.code for g in world] == [(i, i + 1) for i in range(5)]
    assert page.glyphs[0].y == 50 and page.glyphs[10].y == 70


def test_cutting_a_word_moves_nothing_else(tmp_path):
    source = write_pdf(tmp_path / "a.pdf", TEXT)
    page = next(read_pages(source))
    before = {(g.text, round(g.x, 2), g.y) for g in page.glyphs[5:]}
    with pikepdf.open(source) as pdf:
        remove(pdf, pdf.pages[0], page, page.glyphs[:5])
        pdf.save(tmp_path / "b.pdf")
    after = next(read_pages(tmp_path / "b.pdf"))
    assert {(g.text, round(g.x, 2), g.y) for g in after.glyphs} == before


def test_a_stream_that_reads_differently_is_left_alone(tmp_path):
    source = write_pdf(tmp_path / "a.pdf", TEXT)
    page = next(read_pages(source))
    page.shows[()] += 1
    with pikepdf.open(source) as pdf, pytest.raises(StreamMismatch):
        remove(pdf, pdf.pages[0], page, page.glyphs[:1])


def test_an_isolated_formula_brings_no_other_words_along(tmp_path):
    content = "q 1 0 0 rg BT /F1 10 Tf 50 350 Td (left x right) Tj 0 -20 Td (below) Tj ET Q"
    source = write_pdf(tmp_path / "a.pdf", content)
    page = next(read_pages(source))
    x = [glyph for glyph in page.glyphs if glyph.text == "x"]
    with pikepdf.open(source) as pdf:
        (data,) = isolate(pdf.pages[0], page, [(x, [])])
        pdf.pages[0].Contents = pdf.make_stream(data)
        pdf.save(tmp_path / "b.pdf")
    alone = next(read_pages(tmp_path / "b.pdf")).glyphs
    assert letters(alone) == "x"
    assert (alone[0].x, alone[0].y) == pytest.approx((x[0].x, x[0].y), abs=0.01)
    assert alone[0].color == "#ff0000"


def test_marked_content_is_read(tmp_path):
    content = (
        "/P <</MCID 3>> BDC BT /F1 10 Tf 50 350 Td (body) Tj ET EMC "
        "/Artifact BMC BT /F1 10 Tf 50 20 Td (7) Tj ET EMC"
    )
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    assert page.glyphs[0].mark == 3
    assert str(page.glyphs[-1].mark).startswith("Artifact")
