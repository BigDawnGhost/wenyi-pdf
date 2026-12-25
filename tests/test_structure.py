from __future__ import annotations

import pytest
from pages import region, write_pdf

from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page
from wenyi_pdf.typeset.frames import columns_of
from wenyi_pdf.typeset.job import make_job


def layout(path, *regions):
    pages = list(read_pages(path))
    return correct([structure_page(page, found) for page, found in zip(pages, regions)])


def texts(layouts) -> list[str]:
    return [paragraph.unit.text.text for paragraph in paragraphs_of(layouts)]


def test_a_sentence_goes_on_after_a_displayed_formula(tmp_path):
    content = (
        "BT /F1 10 Tf 50 350 Td (For every number we put) Tj "
        "/F4 10 Tf 100 -30 Td (a = b) Tj /F1 10 Tf -100 -30 Td (where the letter is fixed.) Tj ET"
    )
    page = layout(
        write_pdf(tmp_path / "a.pdf", content),
        [
            region("text", (48, 38, 300, 56), 0),
            region("display_formula", (140, 68, 260, 86), 1),
            region("text", (48, 98, 300, 116), 2),
        ],
    )
    (paragraph,) = paragraphs_of(page)
    assert paragraph.unit.text.text.replace("\ufffc", "|") == (
        "For every number we put|where the letter is fixed."
    )
    assert paragraph.unit.text.placeholders[0].data == {"shown": True}
    assert len(paragraph.places[0]) == 2


def test_a_new_statement_does_not_go_on(tmp_path):
    first = "BT /F1 10 Tf 50 60 Td (some tuple has index at most one and satisfies) Tj ET"
    second = (
        "BT /F2 10 Tf 50 350 Td (Proposition 3) Tj /F1 10 Tf 70 0 Td (For the same data.) Tj ET"
    )
    pages = layout(
        write_pdf(tmp_path / "a.pdf", first, second),
        [region("text", (48, 328, 300, 346))],
        [region("text", (48, 38, 300, 56))],
    )
    assert len(texts(pages)) == 2


def test_contents_entries_leave_dots_and_page_numbers(tmp_path):
    content = (
        "BT /F1 10 Tf 50 350 Td (1. Introduction ............ 4) Tj "
        "0 -14 Td (2. Methods .................. 12) Tj ET"
    )
    page = layout(write_pdf(tmp_path / "a.pdf", content), [region("content", (48, 36, 300, 74))])
    assert texts(page) == ["Introduction", "Methods"]
    kept = [block.text for block in page[0].blocks if block.role == "page_number"]
    assert [text.strip(" .") for text in kept] == ["4", "12"]


def test_a_rule_below_numbers_far_apart_is_no_underline(tmp_path):
    numbers = " ".join(f"1 0 0 1 {x} 350 Tm ({n}) Tj" for n, x in enumerate((60, 160, 260), 1))
    content = f"BT /F1 10 Tf {numbers} 1 0 0 1 60 300 Tm (Title) Tj ET 55 348 m 265 348 l S "
    content += "60 298.5 m 80 298.5 l S"
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    found = structure_page(page, [region("text", (50, 30, 300, 110))])
    words = {word.text: word.underline for block in found.blocks for word in block.words}
    assert words["1"] is None and words["3"] is None and words["Title"] is not None


def test_running_heads_share_one_translation_and_page_numbers_have_none(tmp_path):
    contents = [
        f"BT /F1 8 Tf 150 380 Td (A RUNNING HEAD) Tj ET "
        f"BT /F1 10 Tf 50 300 Td (Some words on this page, number {word}.) Tj ET "
        f"BT /F1 8 Tf 200 20 Td ({number}) Tj ET"
        for number, word in enumerate(("one", "two", "three"), 1)
    ]
    regions = [
        region("header", (148, 10, 260, 24), 0),
        region("text", (48, 88, 300, 106), 1),
        region("number", (198, 370, 210, 384), 2),
    ]
    pages = layout(write_pdf(tmp_path / "a.pdf", *contents), regions, regions, regions)
    paragraphs = paragraphs_of(pages)
    heads = [p for p in paragraphs if p.unit.text.text == "A RUNNING HEAD"]
    assert len(heads) == 1 and len(heads[0].places) == 3
    assert not any(p.unit.text.text.isdigit() for p in paragraphs)


def test_a_formula_at_the_end_of_a_page_stays_within_its_sentence(tmp_path):
    first = "BT /F1 10 Tf 50 60 Td (For every number we put) Tj /F4 10 Tf 100 -30 Td (a = b) Tj ET"
    second = "BT /F1 10 Tf 50 350 Td (where the letter is fixed.) Tj ET"
    pages = layout(
        write_pdf(tmp_path / "a.pdf", first, second),
        [
            region("text", (48, 328, 300, 346), 0),
            region("display_formula", (140, 358, 260, 376), 1),
        ],
        [region("text", (48, 38, 300, 56))],
    )
    (paragraph,) = paragraphs_of(pages)
    assert paragraph.unit.text.text == "For every number we put\ufffcwhere the letter is fixed."


@pytest.mark.parametrize(
    ("label", "align", "room"),
    [
        ("reference_content", "right", 250),  # As wide as the column it stands in.
        ("algorithm", "left", 63),  # Code says nothing: some of the margin is all there is.
    ],
)
def test_a_page_of_references_has_columns(tmp_path, label, align, room):
    """Every digit is five points wide, so both lines and the footer end at 300."""
    lines = f"({'1234567890' * 5}) Tj 0 -12 Td ({'1234567890' * 5}) Tj"
    content = f"BT /F1 10 Tf 50 350 Td {lines} 226.67 -298 Td (3 of 9) Tj ET"
    pages = layout(
        write_pdf(tmp_path / "a.pdf", content),
        [region(label, (48, 38, 302, 66), 0), region("footer", (270, 348, 302, 366), 1)],
    )
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    (footer,) = job["units"]
    assert footer["align"] == align
    assert footer["frames"][0]["width"] == pytest.approx(room, abs=2)


def test_references_do_not_widen_the_columns_of_the_text(tmp_path):
    text = "(The columns are as wide as the running text) Tj 0 -12 Td " * 2
    wider = "(1. A. Author, A title that is longer than any line of the text) Tj 0 -12 Td " * 2
    content = f"BT /F1 10 Tf 50 350 Td {text} 0 -20 Td {wider} ET"
    (page,) = layout(
        write_pdf(tmp_path / "a.pdf", content),
        [region("text", (48, 38, 240, 66), 0), region("reference_content", (48, 82, 320, 110), 1)],
    )
    body, reference = page.blocks
    assert (body.role, reference.role) == ("body", "reference")
    assert reference.box.x1 > body.box.x1 + 20
    assert columns_of(page) == [(body.box.x0, body.box.x1)]


@pytest.mark.parametrize("lines", [5, 3])
def test_full_lines_show_where_a_paragraph_ends(tmp_path, lines):
    """An abstract in a box is narrower than the text above it. Few lines may be so by chance."""
    wide = f"({'abcdefghij' * 6}k) Tj 0 -12 Td " * 3 + "(end.) Tj 0 -12 Td "
    narrow = f"({'abcdefghij' * 5}k) Tj 0 -12 Td " * lines
    content = f"BT /F1 10 Tf 50 350 Td {wide} 0 -20 Td {narrow} ET"
    pages = layout(
        write_pdf(tmp_path / "a.pdf", content),
        [region("text", (48, 38, 390, 92), 0), region("text", (48, 107, 390, 200), 1)],
    )
    above, below = pages[0].blocks
    assert len(below.lines) == lines and below.box.x1 < above.box.x1 - 40
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    (frame,) = job["units"][1]["frames"]
    assert job["units"][1]["align"] == "justify"
    edge = below.box.x1 if lines > 3 else above.box.x1
    assert frame["x"] + frame["width"] == pytest.approx(edge, abs=0.1)


@pytest.mark.parametrize(("gap", "white"), [(12, False), (30, True)])
def test_wider_lines_come_no_nearer_to_what_follows_at_once(tmp_path, gap, white):
    """The lower edge of the text is that of its longest letters, below the last baseline."""
    lines = "(Some words that go on) Tj 0 -12 Td (and more of them) Tj"
    content = f"BT /F1 10 Tf 50 350 Td {lines} 0 -{gap} Td (Something else) Tj ET"
    regions = [region("text", (48, 41, 200, 65)), region("text", (48, 53 + gap, 200, 66 + gap), 1)]
    pages = layout(write_pdf(tmp_path / "a.pdf", content), regions)
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    (place,) = job["units"][0]["frames"]
    box = pages[0].blocks[0].box
    lowest = place["baseline"] - 8.8 + place["own"]
    assert lowest == pytest.approx(box.y1 if white else 62 + 1.2, abs=0.01) and box.y1 > 63.5
