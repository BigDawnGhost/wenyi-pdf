from __future__ import annotations

from pages import region, write_pdf

from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page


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
