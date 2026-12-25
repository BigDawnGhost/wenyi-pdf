"""Where a paragraph ends within one region: every condition with a case it must leave alone."""

from __future__ import annotations

import pytest
from pages import region, write_pdf

import wenyi_pdf
from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.glyphs import Font, Glyph
from wenyi_pdf.page.text import Line, Word
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import RULES, structure_page
from wenyi_pdf.rules.lists import marker_of
from wenyi_pdf.rules.paragraphs import PARAGRAPH_RULES, split_paragraphs

TEXT = Font("Times", False, False, True, False, False)
BOLD = Font("Times-Bold", True, False, True, False, False)
COURIER = Font("CourierNew", False, False, True, True, False)
FULL = "These are many words that fill"  # 150 points: the width of the region.


def line(*parts: tuple[str, Font, float], y: float = 100, x: float = 0) -> Line:
    """Text, font and size of the parts of a line; every letter is half as wide as high."""
    words = []
    for text, font, size in parts:
        for part in text.split():
            glyphs = []
            for char in part:
                box = Box(x, y - 0.75 * size, x + 0.5 * size, y + 0.2 * size)
                glyphs.append(Glyph(char, box, x, y, size, 0, font, False, (), 0, 0, None, 0))
                x += 0.5 * size
            words.append(Word(glyphs))
            x += 0.5 * size
    return Line(words)


def rules_between(*lines: Line) -> list[str]:
    """The conditions that part the last two lines."""
    alone = [
        name
        for name in PARAGRAPH_RULES
        if len(split_paragraphs(list(lines), without=set(PARAGRAPH_RULES) - {name})[-1]) == 1
    ]
    assert bool(alone) == (len(split_paragraphs(list(lines))[-1]) == 1)
    return alone


def lines(*texts: str | tuple[tuple[str, Font, float], ...], pitch: float = 12) -> list[Line]:
    parts = [((text, TEXT, 10),) if isinstance(text, str) else text for text in texts]
    return [line(*part, y=100 + pitch * n) for n, part in enumerate(parts)]


def test_lines_that_fill_the_width_go_on():
    assert rules_between(*lines(FULL, FULL, "and more")) == []


@pytest.mark.parametrize(
    ("above", "below", "found"),
    [
        ("They end here.", "Another one", ["line-ended"]),
        ("They end", "Another one", ["line-ended"]),  # Far too early to be a wrapped line.
        ("They end", "within a sentence", []),
        ("They end,", "Within a list", []),
        ("They end", "(in brackets)", []),
        ("They end", "[1] A reference", ["line-ended"]),
    ],
)
def test_a_line_that_ends_early(above, below, found):
    assert rules_between(*lines(FULL, above, below)) == found


@pytest.mark.parametrize(
    ("below", "found"),
    [("Another", True), ("and more", False), ("(more of it)", False)],
)
def test_an_index_has_an_entry_on_every_line(below, found):
    assert ("one-per-line" in rules_between(*lines(FULL, "An entry", "Its next", below))) == found


@pytest.mark.parametrize(("end", "found"), [(".", True), (",", False)])
def test_what_stands_left_of_an_item_may_be_the_rest_of_it(end, found):
    """The second line of a note begins below its number."""
    note = lines("* " + FULL, "and more words" + end, "Then")
    assert ("left-of-item" in rules_between(*note)) == found


def bold(text: str) -> tuple[tuple[str, Font, float], ...]:
    return ((text, BOLD, 10),)


@pytest.mark.parametrize(
    ("above", "below", "found"),
    [
        ([bold("A Heading of This Region Alone")], FULL, True),
        ([bold("A run-in heading, with a stop.")], FULL, False),
        ([bold("A Heading that goes on in the")], "text below it, as one does not", False),
        ([FULL, bold("example.org/a-long-address-of-")], FULL, False),
        ([FULL, bold("The Title of Some Longer Book")], FULL, False),
        (["as is shown at the address of"], bold("Example.org/a-long-address"), False),
        ([(("SMALL LETTERS OF ONE SIZE ABOVE", TEXT, 9.3),)], bold("Larger ones below it"), True),
    ],
)
def test_a_heading_ends_where_its_letters_do(above, below, found):
    assert ("new-style" in rules_between(*lines(*above, below))) == found


@pytest.mark.parametrize(
    ("above", "below", "found"),
    [
        ((("Small letters in all of this line", TEXT, 8),), FULL, True),
        # A small run-in heading: the text begins on its line, and goes on in the same size.
        ((("Run-in heading, small", BOLD, 8), ("then", TEXT, 10)), FULL, False),
        ((("Run-in heading that ends in pro-", BOLD, 8),), FULL, False),
    ],
)
def test_the_size_changes_between_the_lines(above, below, found):
    assert ("new-size" in rules_between(*lines(above, below))) == found


@pytest.mark.parametrize(
    ("ends", "margins", "found"),
    [
        (".", (0, 15, 0), True),  # The first line of a paragraph.
        (" ", (0, 15, 0), False),
        (".", (0, 15, 15), False),  # An entry of a list of references.
        (".", (0, 15), False),  # Perhaps one, too.
    ],
)
def test_only_the_first_line_of_a_paragraph_is_indented(ends, margins, found):
    text = "These are many words that fil" + ends
    rows = [line((text, TEXT, 10), y=100 + 12 * n, x=x) for n, x in enumerate(margins)]
    assert (len(split_paragraphs(rows)) == 2) == found


@pytest.mark.parametrize(("font", "found"), [(COURIER, True), (TEXT, False)])
def test_an_o_is_a_bullet_only_in_a_font_of_its_own(font, found):
    """Word prints it in Courier New; in Spanish, it means "or"."""
    item = line(("o", font, 10), ("un texto que sigue", TEXT, 10))
    assert (marker_of(item) is not None) == found


# Rules left out --------------------------------------------------------------------------------


def test_every_rule_can_be_left_out(tmp_path):
    def read(*without: str, first: str = "One.") -> list[str]:
        content = f"BT /F1 10 Tf 50 350 Td ({first}) Tj 0 -30 Td (Two) Tj ET"
        regions = [region("text", (48, 38, 200, 90)), region("image", (48, 150, 300, 300), 1)]
        source = write_pdf(tmp_path / "a.pdf", content)
        found = wenyi_pdf.read(source, layout=lambda page: regions, without=without)
        assert not found.problems.found
        return [unit.text.text for unit in found.units]

    assert read() == ["One.", "Two"]
    assert read("paragraphs") == read("wide-gap") == ["One. Two"]
    assert read(first="- One") == ["One", "Two"]
    assert read("markers", first="- One") == ["- One", "Two"]
    for name in RULES:
        read(name)
    with pytest.raises(ValueError, match="No rule"):
        read("line-end")


# The borders of a table ------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "columns"), [(0.5, 2), (2.4, 2), (8, 1)])
def test_a_thick_border_parts_two_cells_and_a_coloured_bar_does_not(tmp_path, width, columns):
    content = f"150 330 {width} 30 re f "
    for x, text in ((132.8, "One"), (150.5 + width, "Two")):  # Close to the bar on both sides.
        content += f"BT /F1 10 Tf {x} 345 Td ({text}) Tj ET "
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    blocks = structure_page(page, [region("table", (45, 35, 350, 75))]).blocks
    assert len({block.column for block in blocks}) == columns
