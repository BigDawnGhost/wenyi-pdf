"""Cells of tables without lines between the rows, where only the text shows what is a cell."""

from __future__ import annotations

import pytest
from pages import region, write_pdf
from pdfminer.fontmetrics import FONT_METRICS

from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page
from wenyi_pdf.typeset.job import make_job

WIDTHS = FONT_METRICS["Times-Roman"][1]


def at(x: float, y: float, text: str) -> str:
    return f"BT /F1 10 Tf {x:.2f} {y} Td ({text}) Tj ET "


def spread(y: float, text: str, left: float, right: float, uneven: float = 0) -> str:
    """The words from edge to edge, with every other gap wider by twice ``uneven``."""
    words = text.split()
    sizes = [sum(WIDTHS[char] for char in word) / 100 for word in words]
    gap = (right - left - sum(sizes)) / (len(words) - 1)
    shown, x = "", left
    for number, (word, size) in enumerate(zip(words, sizes)):
        shown += at(x, y, word)
        x += size + gap + (uneven if number % 2 else -uneven)
    assert x - gap == pytest.approx(right, abs=uneven + 0.1)
    return shown


def cells(tmp_path, content: str) -> dict[tuple[int, int], str]:
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    blocks = structure_page(page, [region("table", (40, 30, 360, 200))]).blocks
    return {(block.row, block.column): block.text for block in blocks}


@pytest.mark.parametrize(("right", "whole"), [(300, True), (270, False)])
def test_a_line_spread_to_its_edges_is_one_cell(tmp_path, right, whole):
    """The next line tells: it runs from the same edge to the same edge in one piece."""
    content = at(50, 350, "Alpha") + at(330, 350, "4")
    content += spread(350, "shell workflows, tools to try and more", 120, 300, 3)
    content += spread(338, "that go on in a line of words nobody spread", 120, right)
    content += at(50, 326, "Beta") + at(120, 326, "short") + at(330, 326, "5")
    found = cells(tmp_path, content)
    assert (found[0, 1].startswith("shell workflows, tools to try and more that go")) == whole
    assert (len({column for _, column in found}) == 3) == whole


@pytest.mark.parametrize(("figures", "rows"), [(("9", "6"), 4), (("", ""), 3)])
def test_figures_part_the_rows_between_two_lines(tmp_path, figures, rows):
    """Three lines alone make a table whose cells fill the space between them."""
    lines = "50 360 m 350 360 l S 50 342 m 350 342 l S 50 285 m 350 285 l S "
    content = lines + at(60, 348, "Domain") + at(140, 348, "Families") + at(320, 348, "Count")
    content += at(60, 330, "Coding") + at(140, 330, "Resolving issues in programs,")
    content += at(140, 318, "and moving them elsewhere")
    content += at(60, 306, "Finance") + at(140, 306, "Research and models of it,")
    content += at(140, 294, "and taxes")
    for y, figure in zip((330, 306), figures):
        content += at(320, y, figure) if figure else ""
    content += at(60, 272, "Total") + at(140, 272, "Two") + at(320, 272, "15")
    found = cells(tmp_path, content)
    assert len({row for row, _ in found}) == rows
    if rows == 4:
        assert found[1, 1] == "Resolving issues in programs, and moving them elsewhere"
        assert (found[1, 0], found[2, 0], found[2, 2]) == ("Coding", "Finance", "6")


@pytest.mark.parametrize(("letters", "width"), [(10, 50), (4, 46)])
def test_a_line_that_touches_the_next_cell_does_not_lead_the_translation_there(
    tmp_path, letters, width
):
    """Without white between them, "nnnnnnnnnn" and "more of" are read as one line."""
    rows = [(350, "Alpha", "One"), (320, "Beta", "Two and"), (308, "n" * letters, "more of")]
    content = "50 340 200 0.5 re f 50 285 200 0.5 re f "
    for y, left, right in [*rows, (296, "end", "it")]:
        content += at(50, y, left) + at(100, y, right)
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    pages = correct([structure_page(page, [region("table", (45, 35, 260, 120))])])
    units = make_job(pages, paragraphs_of(pages), "zh")[0]["units"]
    frames = [frame for unit in units for frame in unit["frames"]]
    assert {frame["width"] for frame in frames if frame["x"] == 50} == {46, width}
    assert min(frame["width"] for frame in frames if frame["x"] == 100) > 100
