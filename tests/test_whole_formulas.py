"""What the layout model puts one box around is one formula, and moves as one."""

from __future__ import annotations

import pytest
from pages import region, write_pdf

from wenyi_pdf.output.check import torn_formulas
from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.glyphs import Font, Glyph
from wenyi_pdf.page.text import Line, Word, lines_of
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page
from wenyi_pdf.rules.formulas import mark_formulas

TEXT = Font("CMR10", False, False, True, False, False)
BOLD = Font("CMBX10", True, False, True, False, False)
MATH = Font("CMMI10", False, True, True, False, True)


def word(
    text: str, x: float, y: float = 100, frame: int | None = None, size: float = 10, font=TEXT
) -> Word:
    glyphs = []
    for char in text:
        box = Box(x, y - 0.75 * size, x + 0.5 * size, y + 0.2 * size)
        glyphs.append(Glyph(char, box, x, y, size, 0, font, False, (), 0, 0, None, 0))
        x += 0.5 * size
    return Word(glyphs, frame is not None or font.math, frame=frame)


def fraction(frame: int | None, above: float = 93.2, below: float = 106.9) -> list[Word]:
    """ "so f = (numerator / denominator) holds", with a line of text above and below."""
    return [
        word("the line above it", 0, 80),
        word("so", 0),
        word("f=", 13, frame=frame),
        word("x(s+1)-x(s)", 26, above, frame),
        word("s(x+1)-s(x)", 26, below, frame),
        word("holds", 84),
        word("the line below it", 0, 120),
    ]


def shown(lines: list[Line]) -> list[str]:
    return [line.text for line in lines]


def test_a_fraction_in_a_box_stays_in_its_line():
    lines = lines_of(fraction(0))
    assert len(lines) == 3 and len(lines[1].words) == 5
    assert (lines[1].y, lines[1].size) == (100, 10)
    assert len(lines_of(fraction(None))) == 5  # What the box is needed for.


def test_a_mere_fraction_goes_into_the_line_that_passes_through_it():
    def halves(frame: int, x: float) -> list[Word]:
        return [word("x+y", x, 95, frame, 8.2), word("s-t", x, 106, frame, 8.2)]

    text = [word("the line above it", 0, 88), word("so", 0), word("and", 26), word("hold", 58)]
    lines = lines_of([*text, *halves(0, 13), *halves(1, 44), word("below it", 0, 112)])
    assert [len(line.words) for line in lines] == [1, 7, 1]


def test_a_box_around_two_lines_leaves_them_two():
    words = [word("so", 0), word("a=b", 60, frame=0), word("+c", 0, 112, 0), word("holds", 13, 112)]
    assert shown(lines_of(words)) == ["so a=b", "+c holds"]


def test_the_indices_of_a_second_line_stay_there():
    first = [word("so", 0), word("a=b", 60, frame=0)]
    second = [word("+c", 0, 112, 0), word("i", 10, 114, 0, 7), word("holds", 20, 112)]
    assert [len(line.words) for line in lines_of([*first, *second])] == [2, 3]


def test_a_large_part_below_its_line_comes_along_only_from_close_by():
    def rows(y: float, size: float) -> int:
        return len(
            lines_of([word("so", 0), word("a=b", 60, 100, 0), word("c+d+e+f", 60, y, 0, size)])
        )

    assert rows(114, 8) == 1  # A denominator.
    assert rows(114, 10) == 2


def test_a_line_of_its_own_is_too_far_away_to_be_a_part():
    words = [word("so", 0), word("a=b", 60, frame=0), word("+c", 0, 112, 0)]
    assert shown(lines_of(words)) == ["so a=b", "+c"]


def test_a_formula_without_text_beside_it_is_one_line():
    words = [w for w in fraction(0) if w.frame == 0]
    assert len(lines_of(words)) == 1


@pytest.mark.parametrize(
    ("frames", "found"),
    [
        ((0, 0), [True, True, True]),
        ((0, 1), [True, False, True]),
        ((None,) * 2, [True, False, True]),
    ],
)
def test_a_comma_within_a_box_belongs_to_the_formula(frames, found):
    line = Line(
        [
            word("a", 0, frame=frames[0], font=MATH),
            word(",", 5, frame=frames[0]),
            word("b", 13, frame=frames[1], font=MATH),
        ]
    )
    (marked,) = mark_formulas([line])
    assert [part.formula for part in marked.words] == found


def test_the_full_stop_within_a_box_does_not():
    line = Line([word("a.", 0, frame=0, font=MATH), word("b", 13, frame=0, font=MATH)])
    (marked,) = mark_formulas([line])
    assert [part.formula for part in marked.words] == [True, False, True]


def test_a_point_or_comma_without_white_is_no_stop():
    def marks(gap: float) -> list[bool]:
        parts = [word("0", 0, font=MATH), word(".", 5), word("0005", 10 + gap)]
        (line,) = mark_formulas([Line(parts)])
        return [part.formula for part in line.words]

    assert marks(0) == [True, True, True]
    assert marks(3.3) == [True, False, False]


@pytest.mark.parametrize(
    ("font", "found"),
    [(BOLD, [False, True, True, True, False]), (TEXT, [False, True, True, False, False])],
)
def test_a_letter_in_a_font_of_its_own_is_a_variable(font, found):
    """The x in "F + x" is bold; an "a" in the font of the text may be the article."""
    parts = [word("that", 0), word("F", 23, font=MATH), word("+", 31), word("x", 39, font=font)]
    (line,) = mark_formulas([Line([*parts, word("holds", 47)])])
    assert [part.formula for part in line.words] == found


def test_a_formula_goes_on_behind_the_bracket_it_closes():
    parts = [word("F(", 0, font=MATH), word("x", 10, font=BOLD), word(")", 15), word("+1", 23)]
    (line,) = mark_formulas([Line([*parts, word("holds", 36)])])
    assert [part.formula for part in line.words] == [True, True, True, True, False]


def test_a_reference_behind_a_formula_is_none():
    parts = [word("[1,2]", 0, font=MATH), word("[17]", 25), word("holds", 50)]
    (line,) = mark_formulas([Line(parts)])
    assert [part.formula for part in line.words] == [True, False, False]


def test_a_function_name_in_a_box_stays_and_a_word_goes_back():
    parts = [word("a=", 0, frame=0, font=MATH), word("inf", 14, frame=0), word("b", 33, frame=0)]
    assert all(part.formula for part in mark_formulas([Line(parts)])[0].words)
    parts = [word("a", 0, frame=0, font=MATH), word("and", 9, frame=0), word("b", 28, frame=0)]
    assert not mark_formulas([Line(parts)])[0].words[1].formula


# From the page to the report -----------------------------------------------------------------


def at(x: float, y: float, text: str, size: float = 10) -> str:
    return f"BT /F1 {size} Tf {x} {y} Td ({text}) Tj ET "


FRAME = region("inline_formula", (72, 32, 140, 67))
SENTENCE = at(50, 350, "Here") + at(75, 350, "f =") + at(90, 356.8, "x + 1 - y - z")
SENTENCE += at(90, 343.2, "s + t - 1 - u") + at(145, 350, "holds for all.")


def test_all_of_a_framed_formula_is_one_object(tmp_path):
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", SENTENCE)))
    layouts = correct([structure_page(page, [region("text", (48, 30, 250, 68)), FRAME])])
    (paragraph,) = paragraphs_of(layouts)
    assert paragraph.unit.text.text.replace("\ufffc", "|") == "Here | holds for all."
    glyphs = [g.text for parts in paragraph.objects.values() for p in parts for g in p.glyphs]
    assert len([char for char in glyphs if char.strip()]) == 16
    assert torn_formulas(layouts, [paragraph]) == []


def test_a_part_outside_of_the_region_comes_along(tmp_path):
    """The region of the text ends above the denominator."""
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", SENTENCE)))
    layouts = correct([structure_page(page, [region("text", (48, 30, 250, 53)), FRAME])])
    assert [len(block.lines) for block in layouts[0].blocks] == [1]


def test_a_torn_formula_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr("wenyi_pdf.page.text._join_framed", lambda rows: rows)
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", SENTENCE)))
    layouts = correct([structure_page(page, [region("text", (48, 30, 250, 68)), FRAME])])
    paragraphs = paragraphs_of(layouts)
    assert torn_formulas(layouts, paragraphs)[0] == paragraphs[0].unit.id


def test_a_box_around_two_lines_is_not_torn(tmp_path):
    content = (
        at(50, 350, "Here") + at(75, 350, "a + b") + at(50, 338, "c + d") + at(80, 338, "holds.")
    )
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    frame = region("inline_formula", (45, 38, 110, 68))
    layouts = correct([structure_page(page, [region("text", (45, 35, 250, 70)), frame])])
    assert [len(block.lines) for block in layouts[0].blocks] == [2]
    assert torn_formulas(layouts, paragraphs_of(layouts)) == []


def test_a_wide_space_within_a_box_parts_nothing(tmp_path):
    """Neither the formula nor, at a tab stop of other lines, a term from its meaning."""

    def texts(framed: bool) -> list[str]:
        content = "".join(at(50, y, "Then") + at(120, y, "a word") for y in (330, 310, 290))
        content += (
            at(50, 350, "Then") + at(75, 350, "x <") + at(120, 350, "y") + at(130, 350, "holds")
        )
        page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
        regions = [region("text", (45, 38, 300, 56))]
        regions += [region("inline_formula", (73, 38, 127, 56))] if framed else []
        found = paragraphs_of(correct([structure_page(page, regions)]))
        return [paragraph.unit.text.text.replace("\ufffc", "|") for paragraph in found]

    assert "Then | holds" in texts(True)
    assert "Then | holds" not in texts(False)


def test_a_box_across_two_columns_is_not_torn(tmp_path):
    """Two cells side by side: the model may put one box around both."""
    content = "".join(
        at(50, y, f"Alpha {n}") + at(150, y, "x > 0") + at(250, y, f"Beta {n}")
        for n, y in enumerate((350, 330, 310))
    )
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    frame = region("inline_formula", (148, 38, 300, 56))
    layouts = correct([structure_page(page, [region("table", (45, 35, 350, 100)), frame])])
    assert {block.column for block in layouts[0].blocks} == {0, 1, 2}
    assert torn_formulas(layouts, paragraphs_of(layouts)) == []


@pytest.mark.parametrize(("framed", "cells"), [(True, 1), (False, 2)])
def test_a_dot_within_a_formula_is_no_bullet_of_a_cell(tmp_path, framed, cells):
    """The "\xb7" of "n \xb7 d" stands with white around it, as a bullet does."""
    content = at(150, 350, "O\\(n") + at(168, 350, "\\267") + at(173, 350, "d\\)")
    content += at(50, 350, "Alpha") + at(50, 330, "Beta") + at(150, 330, "O\\(n\\)")
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    regions = [region("table", (45, 35, 350, 80))]
    regions += [region("inline_formula", (148, 38, 182, 56))] if framed else []
    blocks = structure_page(page, regions).blocks
    assert sum(block.row == 0 and block.column > 0 for block in blocks) == cells


@pytest.mark.parametrize(
    ("formula", "pieces"),
    [
        ("p = 1, q = 2, r = 3, s = 4", ["p=1,", "q=2,", "r=3,", "s=4"]),
        ("p = q + r + s + t + u + v + w", ["p=", "q+", "r+", "s+", "t+", "u+", "v+", "w"]),
        ("p = 1, q = 2", ["p=1,q=2"]),  # A short one stays whole.
    ],
)
def test_where_a_long_formula_may_break(tmp_path, formula, pieces):
    content = at(50, 350, "Here") + at(75, 350, formula) + at(215, 350, "holds.")
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    frame = region("inline_formula", (72, 38, 213, 56))
    regions = [region("text", (48, 36, 300, 58)), frame]
    (paragraph,) = paragraphs_of(correct([structure_page(page, regions)]))
    (parts,) = paragraph.objects.values()
    assert ["".join(g.text for g in part.glyphs).replace(" ", "") for part in parts] == pieces
