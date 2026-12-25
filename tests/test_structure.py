from __future__ import annotations

from dataclasses import replace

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


@pytest.mark.parametrize(
    ("start", "label", "whole"),
    [(200, "text", True), (200, "paragraph_title", True), (50, "text", False)],
)
def test_an_address_goes_on_on_the_next_page(tmp_path, start, label, whole):
    """Only the link tells that "#results" is no beginning."""
    first = "BT /F1 10 Tf 50 350 Td (The numbers come from the site) Tj "
    first += "150 0 Td (example.org/) Tj ET"
    second = f"BT /F1 10 Tf {start} 350 Td (#results.) Tj ET"
    path = write_pdf(tmp_path / "a.pdf", first, second, link=(195, 345, 260, 360))
    place = (45, 38, 350, 56)
    found = texts(layout(path, [region("text", place)], [region(label, place)]))
    assert any("example.org/#results." in text for text in found) == whole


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
    content += "60 298.5 m 80 298.5 l S "
    # The lines may be drawn in pieces, which end anywhere below a word or between two.
    content += f"BT /F1 10 Tf {numbers.replace('350', '250')} 1 0 0 1 60 200 Tm (Two words) Tj ET "
    content += "".join(f"{x} 248 m {x + 70} 248 l S " for x in (55, 125, 195))
    # A row of a table that is almost full, with a line below it.
    content += (
        "BT /F1 10 Tf 60 150 Td (A total of all sources and sinks) Tj 160 0 Td (6,453.5) Tj ET "
    )
    content += "60 148 m 250 148 l S "
    content += "0.5 w 60 198.5 m 74 198.5 l S 74 198.5 m 77.3 198.5 l S 77.3 198.5 m 103 198.5 l S"
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    found = structure_page(page, [region("text", (50, 30, 300, 260))])
    words = [(word.text, len(word.underline)) for block in found.blocks for word in block.words]
    numbered = [("1", 0), ("2", 0), ("3", 0)]
    assert words[:9] == [*numbered, ("Title", 1), *numbered, ("Two", 3), ("words", 3)]
    assert len(words) == 17 and not any(lines for _, lines in words[9:])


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
    ("label", "room"),
    [
        ("reference_content", 250),  # As wide as the column it stands in.
        ("algorithm", 282),  # Code says nothing: up to the edge of the page.
    ],
)
def test_a_page_of_references_has_columns(tmp_path, label, room):
    """Every digit is five points wide, so both lines and the footer end at 300."""
    lines = f"({'1234567890' * 5}) Tj 0 -12 Td ({'1234567890' * 5}) Tj"
    content = f"BT /F1 10 Tf 50 350 Td {lines} 226.67 -298 Td (3 of 9) Tj ET"
    pages = layout(
        write_pdf(tmp_path / "a.pdf", content),
        [region(label, (48, 38, 302, 66), 0), region("footer", (270, 348, 302, 366), 1)],
    )
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    (footer,) = job["units"]
    assert footer["align"] == "right"
    assert footer["frames"][0]["width"] == pytest.approx(room, abs=2)


@pytest.mark.parametrize(
    ("x", "second", "aligns"),
    [
        (230, "", ["right"]),  # The margin is at 390, and the page number stands there.
        (60, "", ["left"]),
        (230, "BT /F1 10 Tf 230 370 Td (Main Street) Tj ET", ["left", "left"]),  # A letterhead.
        (230, "BT /F1 10 Tf 280 370 Td (Main Street) Tj ET", ["right", "right"]),
    ],
)
def test_a_running_head_on_the_right_stays_there(tmp_path, x, second, aligns):
    content = f"BT /F1 10 Tf {x} 383 Td (The history of the state) Tj ET {second} "
    content += "BT /F1 10 Tf 385 383 Td (7) Tj ET "
    content += "BT /F1 10 Tf 50 300 Td (This text reaches from the left of the page) Tj "
    content += "0 -12 Td (to somewhere behind its middle, but no farther than that.) Tj ET"
    regions = [region("header", (50, 5, 370, 20)), region("number", (380, 5, 395, 20), 1)]
    regions += [region("header", (200, 20, 370, 35), 2), region("text", (48, 88, 350, 116), 3)]
    pages = layout(write_pdf(tmp_path / "a.pdf", content), regions)
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    assert [unit["align"] for unit in job["units"][: len(aligns)]] == aligns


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
    """The lower edge of the text is that of its longest letters, below the last baseline.

    With white below it, wider lines may take half of that.
    """
    lines = "(Some words that go on) Tj 0 -12 Td (and more of them) Tj"
    content = f"BT /F1 10 Tf 50 350 Td {lines} 0 -{gap} Td (Something else) Tj ET"
    regions = [region("text", (48, 41, 200, 65)), region("text", (48, 53 + gap, 200, 66 + gap), 1)]
    pages = layout(write_pdf(tmp_path / "a.pdf", content), regions)
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    (place,) = job["units"][0]["frames"]
    box = pages[0].blocks[0].box
    lowest = place["baseline"] - 8.8 + place["own"]
    clear = place["baseline"] - 8.8 + place["reach"]
    wanted = (box.y1 + clear) / 2 if white else 62 + 1.2
    assert lowest == pytest.approx(wanted, abs=0.01) and box.y1 > 63.5


@pytest.mark.parametrize(("rise", "over"), [(5, True), (0, False)])
def test_what_reaches_above_the_first_line_may_do_so_again(tmp_path, rise, over):
    content = f"BT /F1 10 Tf 50 350 Td (Some words with x) Tj /F1 7 Tf {rise} Ts (2) Tj ET"
    pages = layout(write_pdf(tmp_path / "a.pdf", content), [region("text", (45, 35, 200, 56))])
    job, _ = make_job(pages, paragraphs_of(pages), "zh")
    (place,) = job["units"][0]["frames"]
    assert (place["over"] > 1) == over


@pytest.mark.parametrize("bold", [True, False])
def test_a_bold_italic_heading_is_set_in_the_bold_face(tmp_path, bold):
    path = write_pdf(tmp_path / "a.pdf", "BT /F3 10 Tf 50 350 Td (Some words) Tj ET")
    pages = layout(path, [region("text", (45, 35, 200, 56))])
    (paragraph,) = paragraphs_of(pages)
    face = replace(paragraph.look.font, bold=bold)
    paragraph.look = replace(paragraph.look, font=face)
    (unit,) = make_job(pages, [paragraph], "zh")[0]["units"]
    assert (unit["font"] == unit["upright-font"]) == bold
    assert (unit["font"] == unit["italic-font"]) == (not bold)
