from __future__ import annotations

import pikepdf
import pytest
from pages import write_pdf
from pikepdf import Dictionary, Name

from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.pdf.write import StreamMismatch, isolate, remove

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
        ((data, _),) = isolate(pdf, pdf.pages[0], page, [(x, [])])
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


def test_an_isolated_formula_leaves_the_settings_of_the_page_behind(tmp_path):
    """Some pages switch between two graphics states a thousand times, always at one level."""
    switch = "/GS3 gs /GS4 gs 0.5 g "
    words = "".join(
        f"{switch * 20}BT /F1 10 Tf 50 {y} Td (word) Tj ET " for y in range(350, 50, -20)
    )
    source = write_pdf(
        tmp_path / "a.pdf", f"{words}{switch} BT /F1 10 Tf 90 30 Td (x) Tj ET {words}"
    )
    page = next(read_pages(source))
    x = [glyph for glyph in page.glyphs if glyph.text == "x"]
    with pikepdf.open(source) as pdf:
        ((data, _),) = isolate(pdf, pdf.pages[0], page, [(x, [])])
    assert data.count(b" gs") == 2 and data.index(b"/GS3") < data.index(b"/GS4")
    assert len(data) < 150


def test_a_formula_in_a_form_does_not_take_the_form_along(tmp_path):
    """Programs that stamp a page put all of it into a form, often into one more."""
    source = write_pdf(tmp_path / "a.pdf", "")
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        form = {"/Type": Name.XObject, "/Subtype": Name.Form, "/BBox": [0, 0, 400, 400]}
        drawing = b"0 0 1 rg 10 10 300 5 re f BT /F1 10 Tf 50 300 Td (left x right) Tj ET"
        inner = pdf.make_stream(
            drawing, {**form, "/Resources": page.Resources, "/Matrix": [1, 0, 0, 1, 0, 20]}
        )
        fonts = Dictionary(XObject=Dictionary(In=inner))
        outer = pdf.make_stream(b"q 2 0 0 2 -100 -300 cm /In Do Q", {**form, "/Resources": fonts})
        page.Resources = Dictionary(XObject=Dictionary(Out=outer))
        page.Contents = pdf.make_stream(b"q /Out Do Q")
        pdf.save(source)
    page = next(read_pages(source))
    x = [glyph for glyph in page.glyphs if glyph.text == "x"]
    with pikepdf.open(source) as pdf:
        ((data, resources),) = isolate(pdf, pdf.pages[0], page, [(x, [])])
        pdf.pages[0].Contents = pdf.make_stream(data)
        pdf.pages[0].Resources = resources
        pdf.save(tmp_path / "b.pdf")
    alone = next(read_pages(tmp_path / "b.pdf"))
    assert letters(alone.glyphs) == "x" and not alone.strokes
    assert (alone.glyphs[0].x, alone.glyphs[0].y) == pytest.approx((x[0].x, x[0].y), abs=0.01)
    assert alone.glyphs[0].color == "#0000ff"


def bar(entries: str, data: str = "\x00", size: str = "8 0 0 -.4") -> str:
    return f"q {size} 60 346.6 cm BI {entries} ID {data}\nEI Q "


@pytest.mark.parametrize(
    ("image", "found"),
    [
        (bar("/IM true /W 1 /H 1 /BPC 1"), 1),
        (bar("/ImageMask true /Width 9 /Height 1 /D [1 0]", "\xff\x80"), 1),
        (bar("/IM true /W 1 /H 1 /BPC 1", size="2.5 0 0 -.3"), 1),
        (bar("/IM true /W 1 /H 1 /D [1 0]"), 0),  # Lets nothing through.
        (bar("/IM true /W 8 /H 1", "\x0f"), 0),  # Half of a line: part of a drawing.
        (bar("/CS /G /W 1 /H 1 /BPC 8"), 0),  # A picture with colours of its own.
        (bar("/IM true /W 1 /H 1", size="8 0 0 8"), 0),
    ],
)
def test_a_solid_stencil_is_a_stroke(tmp_path, image, found):
    text = "BT /F3 8 Tf 60 348 Td (d) Tj ET "
    source = write_pdf(tmp_path / "a.pdf", f"10 10 50 1 re f {image}{text}{image}{text}")
    page = next(read_pages(source))
    assert len(page.strokes) == 1 + found
    assert len(page.drawings) == 2 - found  # Every picture, or the line that covers its like.
    assert page.paints == {(): 3}
    with pikepdf.open(source) as pdf:
        ((alone, _),) = isolate(pdf, pdf.pages[0], page, [(page.glyphs[:1], page.strokes[1:])])
        remove(pdf, pdf.pages[0], page, page.glyphs[:1], page.strokes[1:])
        kept = pdf.pages[0].Contents.read_bytes()
    assert kept.count(b"BI") == 2 - found and b" re\nf" in kept
    assert alone.count(b"BI") == found and b" re" not in alone


@pytest.mark.parametrize(
    "before",
    [
        "BT /F1 10 Tf 50 300 Td (left ) Tj /F3 7 Tf",  # The letters before it are larger.
        "BT /F1 10 Tf 12 TL 50 300 Td (left) Tj T* 20 TL (left) ' 5 TL T* /F3 7 Tf",
        'BT /F1 10 Tf 80 Tz 50 300 Td [(left) -500 (left)] TJ 0 -12 TD 3 1 (left) " 120 Tz',
        "BT 9 TL /F1 10 Tf 2 0 0 1 50 300 Tm (left) Tj 5 -10 Td (left) Tj 5 -10 Td T* (left) Tj",
        "3 Tc BT /F1 10 Tf 50 300 Td (left) Tj ET q 15 TL Q 7 TL BT 60 200 Td T*",
    ],
)
@pytest.mark.parametrize("many", [0, 60])
def test_an_isolated_formula_stays_where_it_was(tmp_path, before, many):
    words = "(word) Tj 0 -3 Td " * many
    source = write_pdf(tmp_path / "a.pdf", f"{before} {words} (word x word) Tj {words} ET")
    page = next(read_pages(source))
    (x,) = [glyph for glyph in page.glyphs if glyph.text == "x"]
    with pikepdf.open(source) as pdf:
        ((data, _),) = isolate(pdf, pdf.pages[0], page, [([x], [])])
        pdf.pages[0].Contents = pdf.make_stream(data)
        pdf.save(tmp_path / "b.pdf")
    (alone,) = next(read_pages(tmp_path / "b.pdf")).glyphs
    assert (alone.x, alone.y, alone.size) == pytest.approx((x.x, x.y, x.size), abs=0.01)
    assert data.count(b"T") < 12  # Not the way there, only the place.


def test_letters_of_a_formula_keep_their_distance(tmp_path):
    content = "BT /F1 10 Tf 50 300 Td (so ) Tj /F3 10 Tf (x) Tj /F1 7 Tf 2 Ts (2) Tj 0 Ts"
    source = write_pdf(tmp_path / "a.pdf", f"{content} ( is ) Tj /F3 10 Tf (y) Tj ET")
    page = next(read_pages(source))
    wanted = [glyph for glyph in page.glyphs if glyph.text in "x2y"]
    with pikepdf.open(source) as pdf:
        ((data, _),) = isolate(pdf, pdf.pages[0], page, [(wanted, [])])
        pdf.pages[0].Contents = pdf.make_stream(data)
        pdf.save(tmp_path / "b.pdf")
    alone = next(read_pages(tmp_path / "b.pdf")).glyphs
    assert [glyph.text for glyph in alone] == ["x", "2", "y"]
    for new, old in zip(alone, wanted):
        assert (new.x, new.y) == pytest.approx((old.x, old.y), abs=0.01)


def test_pictures_are_drawings(tmp_path):
    """Whatever is moved must know what it would leave behind."""
    source = write_pdf(tmp_path / "a.pdf", "q 30 0 0 20 100 300 cm /Im Do Q")
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        entries = {"/Type": Name.XObject, "/Subtype": Name.Image, "/ColorSpace": Name.DeviceGray}
        entries |= {"/Width": 1, "/Height": 1, "/BitsPerComponent": 8}
        pdf.pages[0].Resources.XObject = Dictionary(Im=pdf.make_stream(b"\x80", entries))
        pdf.save(source)
    page = next(read_pages(source))
    assert not page.strokes
    ((x0, y0, x1, y1),) = page.drawings
    assert (x0, y0, x1, y1) == pytest.approx((100, 80, 130, 100))
