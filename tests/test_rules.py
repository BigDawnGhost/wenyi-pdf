"""Rules that rest on evidence: each is shown a case it is for, and one that only looks like it."""

from __future__ import annotations

from dataclasses import replace

import pikepdf
import pytest
import wenyi_core as wy
from pages import region, write_pdf

from wenyi_pdf.output.outline import translate_outline
from wenyi_pdf.page.blocks import Block
from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.glyphs import UNREADABLE, Font, Glyph, Page, Stroke
from wenyi_pdf.page.text import Line, Word, lines_of, words_of
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page
from wenyi_pdf.rules.fonts import describe, spelled
from wenyi_pdf.rules.formulas import mark_formulas
from wenyi_pdf.rules.lists import marker_of, name_bullets
from wenyi_pdf.rules.marks import (
    find_accents,
    find_apostrophes,
    find_bars,
    find_fractions,
    mark_words,
)

TEXT = Font("AdvPSTim", False, False, True, False, False)
SLANTED = Font("AdvPSTim-I", False, True, True, False, False)
MATH = Font("AdvP4C4E74", False, False, False, False, True)
OTHER = Font("AdvP4C4E46", False, False, False, False, True)


def glyphs(text: str, x: float, y: float, font: Font = TEXT, size: float = 10) -> list[Glyph]:
    found = []
    for char in [text] if text == "ffi" else text:
        box = Box(x, y - 0.75 * size, x + 0.5 * size, y + 0.2 * size)
        found.append(Glyph(char, box, x, y, size, 0, font, False, (), 0, 0, None, 0))
        x += 0.5 * size
    return found


def word(text: str, x: float, y: float = 100, font: Font = TEXT, size: float = 10) -> Word:
    return Word(glyphs(text, x, y, font, size), font.math)


class Named:
    def __init__(self, name: str) -> None:
        self.fontname, self.descriptor = name, {}


@pytest.mark.parametrize(
    ("name", "math", "bold", "italic"),
    [
        ("ABCDEF+AdvP4C4E74", True, False, False),
        ("AdvPSMPi3", True, False, False),
        ("AdvSPSMI", True, False, False),
        ("AdvPSTim", False, False, False),
        ("AdvPSTim-B", False, True, False),
        ("AdvPSTim-I", False, False, True),
        ("AdvPSHN-BI", False, True, True),
        ("AdvPalatino", False, False, False),
        ("Vitamin-C", False, False, False),
    ],
)
def test_what_a_font_name_says(name, math, bold, italic):
    font = describe(Named(name))
    assert (font.math, font.bold, font.italic) == (math, bold, italic)


@pytest.mark.parametrize(
    ("name", "serif", "mono"),
    [
        ("XCharter-Bold", True, False),
        ("CMBX12", True, False),
        ("SFTI1000", True, False),
        ("NewCenturySchlbk-Roman", True, False),
        ("CenturyGothic", False, False),
        ("CMSS10", False, False),
        ("Calibri", False, False),
        ("t1xtt", False, True),
        ("CMTT10", False, True),
        ("NimbusMonL-Regu", False, True),
    ],
)
def test_which_fonts_have_serifs_or_one_width(name, serif, mono):
    font = describe(Named(name))
    assert (font.serif, font.mono) == (serif, mono)


def test_a_long_address_does_not_tell_the_look_of_its_paragraph():
    typed = replace(TEXT, name="t1xtt", serif=False, mono=True)
    address = word("https://example.org/a/very/long/one", 40, font=typed)
    see = [word("Source", 0), word("is", 32)]
    assert Block("body", [Line([*see, address])], 0).look.font == TEXT
    assert Block("body", [Line([address])], 0).look.font == typed
    assert Block("body", [Line([word("$", 0), address])], 0).look.font == typed


def test_wrong_names_of_signs_are_put_right_only_in_the_fonts_known_for_them():
    assert spelled(MATH, "¼") == "=" and spelled(MATH, "x") == "x"
    assert spelled(TEXT, "¼") == "¼"
    symbol = replace(MATH, name="SymbolMT")
    assert spelled(symbol, "\uf02d") == "−" and spelled(symbol, "\uf0b7") == "•"
    assert spelled(TEXT, "\uf02d") == "\uf02d"


@pytest.mark.parametrize("sign_font", [MATH, OTHER])
def test_a_root_drawn_in_pieces_belongs_to_the_line_below_its_bar(sign_font):
    bar = [piece for n in range(4) for piece in glyphs("ffi", 25 + 4 * n, 92, MATH)]
    for piece in bar:  # Letters by name, a line by what is printed.
        piece.ink = Box(piece.x, 91.6, piece.x + 5, 92)
    sign = glyphs("p", 20, 92, sign_font)
    row = [*glyphs("of", 0, 100), *sign, *bar, *glyphs("xy", 25, 100, SLANTED)]
    (line,) = lines_of(words_of(row))
    assert [part.text for part in line.words] == ["of", "√", "xy"]
    assert line.y == 100 and len(line.words[1].glyphs) == 5


@pytest.mark.parametrize("font", [TEXT, MATH])
def test_ordinary_ligatures_are_no_root(font):
    row = [*glyphs("ffi", 0, 100, font), *glyphs("ffi", 5, 100, font)]
    for letter in row:
        letter.ink = Box(letter.x, 93, letter.x + 5, 100)
    (line,) = lines_of(words_of(row))
    assert line.text == "ffiffi"


@pytest.mark.parametrize(
    ("text", "ink", "large"),
    [
        ("\x10", (100, 124), True),  # A bracket whose name nobody knows.
        ("(", (99, 111), True),
        ("X", (100, 114), True),  # What TeX calls its sum.
        ("|", (88, 103), True),
        ("(", (92, 102), False),
        ("g", (95.5, 102.2), False),
        (",", (98.6, 101.6), False),
        ("ع", (96.5, 105.5), False),
        ("Ǻ", (86, 100.5), False),
    ],
)
def test_what_is_printed_tells_a_large_sign(text, ink, large):
    (glyph,) = glyphs(text, 0, 100)
    glyph.ink = Box(0, ink[0], 4, ink[1])
    assert glyph.is_large is large


def test_a_large_sign_is_a_word_of_its_own():
    """Else the letter behind it in the same font would seem to hang from the line, too."""
    row = glyphs("Xab", 0, 100)
    row[0].ink = Box(0, 100, 5, 114)
    assert [part.text for part in words_of(row)] == ["X", "ab"]


def test_large_signs_of_an_unknown_font_belong_to_their_formula(tmp_path):
    """The brackets of a displayed formula are printed far below the baseline they start from."""
    content = (
        "BT /F1 10 Tf 50 350 Td (We choose the smaller part, so that) Tj "
        "/F5 10 Tf 70 -24 Td ({0}) Tj /F1 10 Tf 8 -9 Td (max x) Tj /F5 10 Tf 26 9 Td ({0}) Tj "
        "/F1 10 Tf -104 -40 Td (holds for all of them.) Tj ET"
    )
    regions = [
        region("text", (48, 38, 300, 56), 0),
        region("display_formula", (118, 73, 165, 90), 1),
        region("text", (48, 108, 300, 126), 2),
    ]

    def formula(sign: str) -> list[str]:
        (page,) = read_pages(write_pdf(tmp_path / "a.pdf", content.format(sign)))
        blocks = structure_page(page, regions).blocks
        return [block.text.replace(" ", "") for block in blocks if block.role == "formula"]

    assert formula("b") == ["bmaxxb"]
    assert formula("a") == ["maxx"]


def test_a_large_sign_in_a_sentence_is_an_object_of_its_line(tmp_path):
    content = (
        "BT /F1 10 Tf 50 350 Td (When the ) Tj /F5 10 Tf 45 8 Td (b) Tj /F1 10 Tf 8 -8 Td "
        "(is small we stop here) Tj ET"
    )
    (page,) = read_pages(write_pdf(tmp_path / "a.pdf", content))
    layouts = correct([structure_page(page, [region("text", (45, 38, 300, 58))])])
    (paragraph,) = paragraphs_of(layouts)
    assert paragraph.unit.text.text == "When the \ufffc is small we stop here"


@pytest.mark.parametrize(
    ("text", "formula"), [("𝟙", True), ("(𝑥", True), ("𝐓𝐡𝐞", False), ("1", False)]
)
def test_letters_that_unicode_keeps_for_mathematics_are_formulas(text, formula):
    words = [Word(glyphs(text, 0, 100))]
    mark_words(words, Page(0, 400, 400, (1, 0, 0, 1, 0, 0), [], [], []), [])
    assert words[0].formula is formula


def test_a_long_exponent_stays_with_its_base():
    exponent = [word(letter, 6 + 3.2 * n, 96, SLANTED, 6) for n, letter in enumerate("abcdefgh")]
    # The letters are found in any order; each is lower or higher by a trifle.
    for n, part in enumerate(exponent):
        part.y += 0.01 * (n * 5 % 7)
    (line,) = lines_of([word("e", 0), *exponent, word("and_the_words_after_it", 40)])
    assert len(line.words) == 10


def items(*starts: tuple[float, float]) -> list[Line]:
    return [
        Line([word(UNREADABLE, x, 100 + 20 * n, MATH), word("Text", body, 100 + 20 * n)])
        for n, (x, body) in enumerate(starts)
    ]


def test_an_unknown_sign_before_aligned_lines_is_a_bullet():
    lines = items((0, 12), (0, 12), (0, 12))
    name_bullets(lines)
    assert all(marker_of(line) is line.words[0] for line in lines)
    assert not any(line.words[0].formula for line in lines)


@pytest.mark.parametrize("starts", [[(0, 12)], [(0, 12), (0, 19)], [(0, 12), (30, 42)]])
def test_an_unknown_sign_without_a_twin_stays_a_formula(starts):
    lines = items(*starts)
    name_bullets(lines)
    assert all(marker_of(line) is None and line.words[0].formula for line in lines)


def test_a_slanted_letter_before_a_relation_is_a_variable():
    line = Line([word("with", 0), word("m", 24, font=SLANTED), word("=2,", 31), word("k", 50)])
    (marked,) = mark_formulas([line])
    assert [(part.text, part.formula) for part in marked.words] == [
        ("with", False),
        ("m", True),
        ("=2", True),
        (",", False),
        ("k", False),
    ]


def test_the_variable_after_a_relation_belongs_to_it():
    line = Line([word("m", 0, font=SLANTED), word(">", 7, font=MATH), word("k", 14, font=SLANTED)])
    (marked,) = mark_formulas([line])
    assert all(part.formula for part in marked.words)


def test_a_long_exponent_does_not_change_the_size_of_its_line():
    exponent = Word(glyphs("abcdefghijkl", 20, 96, MATH, 6), True)
    assert Line([word("by", 0), word("e", 12, font=MATH), exponent]).size == 10


def test_upright_words_around_a_relation_stay_text():
    lines = [Line([word("cost", 0), word("=", 24), word("price", 33)])]
    assert mark_formulas(lines) is lines
    assert not any(part.formula for part in lines[0].words)


def test_a_formula_goes_on_to_its_closing_bracket():
    line = Line([word("r(", 0, font=MATH), word("L", 12), word(")=1", 19), word("or", 45)])
    (marked,) = mark_formulas([line])
    assert [part.formula for part in marked.words] == [True, True, True, False]


def test_a_bracket_with_words_in_it_is_not_swallowed():
    line = Line([word("f(", 0, font=MATH), word("where", 13), word("x)", 41)])
    (marked,) = mark_formulas([line])
    assert not marked.words[1].formula


def test_text_nobody_sees_is_not_translated(tmp_path):
    content = (
        "BT /F1 10 Tf 50 350 Td (Seen by all.) Tj ET 1 g BT /F1 10 Tf 50 300 Td (White.) Tj ET "
        "0 g BT /F1 10 Tf 50 250 Td (Covered.) Tj ET 0 0 1 rg 40 240 100 30 re f "
        "1 g BT /F1 10 Tf 50 200 Td (Below nothing.) Tj ET"
    )
    page = next(read_pages(write_pdf(tmp_path / "a.pdf", content)))
    found = structure_page(page, [region("text", (40, 30, 300, 210))])
    assert [paragraph.unit.text.text for paragraph in paragraphs_of([found])] == ["Seen by all."]


def test_bookmarks_take_the_words_of_their_headings(tmp_path):
    source = write_pdf(tmp_path / "a.pdf", "BT /F1 10 Tf 50 350 Td (1. A Method) Tj ET")
    page = next(read_pages(source))
    layout = structure_page(page, [region("paragraph_title", (48, 38, 200, 56))])
    (paragraph,) = paragraphs_of([layout])
    paragraph.unit = replace(paragraph.unit, target=wy.RichText("1. 一种方法"))
    with pikepdf.open(source) as pdf:
        with pdf.open_outline() as outline:
            outline.root += [
                pikepdf.OutlineItem("1 A method", 0),
                pikepdf.OutlineItem("Another method", 0),
            ]
        translate_outline(pdf, [paragraph])
        first = pdf.Root.Outlines.First
        assert str(first.Title) == "1 一种方法"
        assert str(first.Next.Title) == "Another method"


def test_a_whole_equation_in_fonts_for_text_is_one_formula():
    parts = [("f", 30, SLANTED), ("(", 35, TEXT), ("y", 40, SLANTED), (")=sin(", 45, TEXT)]
    parts += [("my", 75, SLANTED), ("),", 85, TEXT)]
    line = Line([word("choice", 0), *(word(text, x, font=font) for text, x, font in parts)])
    (marked,) = mark_formulas([line])
    assert [part.text for part in marked.words if part.formula] == [
        "f",
        "(",
        "y",
        ")=sin(",
        "my",
        ")",
    ]


def test_the_sentence_keeps_its_own_bracket_and_stop():
    line = Line(
        [word("(by", 0), word("2/", 18, font=MATH), word("n", 28, font=MATH), word(").", 33)]
    )
    (marked,) = mark_formulas([line])
    assert [(part.text, part.formula) for part in marked.words][1:] == [
        ("2/", True),
        ("n", True),
        (").", False),
    ]


def with_accent(font: Font, shift: float) -> Word:
    letter, accent = glyphs("u", 0, 100, font), glyphs("ˆ", shift, 100, font)
    return Word([*letter, *accent])


@pytest.mark.parametrize(
    ("font", "shift", "variable"), [(SLANTED, 1, True), (SLANTED, 5, False), (TEXT, 1, False)]
)
def test_a_slanted_letter_under_an_accent_is_a_variable(font, shift, variable):
    found = with_accent(font, shift)
    find_accents([found])
    assert found.formula is variable


@pytest.mark.parametrize(("after", "text"), [("s", "Maxwell’s"), ("x", f"Maxwell{UNREADABLE}x")])
def test_an_unreadable_sign_before_a_lone_s_is_an_apostrophe(after, text):
    words = [word("Maxwell", 0), word(UNREADABLE, 35, font=MATH), word(after, 40)]
    find_apostrophes(words)
    assert "".join(part.text for part in words) == text


def test_a_number_with_a_link_begins_no_item():
    line = Line([word("(6)", 0), word("with", 25)])
    assert marker_of(line) is line.words[0]
    line.words[0].link = 3
    assert marker_of(line) is None


def stacked(above: str, below: str, bar: tuple[float, float], line: float) -> list[bool]:
    """Small words close above and below a bar at 100, and a larger one beside it."""
    small = [word(above, 50, 98, size=7), word(below, 50, 107, size=7)]
    x0, x1 = bar
    stroke = Stroke(Box(x0, 99.8, x1, 100.2), True, (), 0, True)
    find_fractions([word("order", 20, line), *small], [stroke])
    return [part.formula for part in small]


def test_a_bar_in_the_middle_of_a_line_makes_a_fraction():
    assert stacked("d", "2", (50, 53.5), 102.5) == [True, True]
    assert stacked("12", "35", (49, 58), 102.5) == [True, True]


@pytest.mark.parametrize(
    ("above", "bar", "line"),
    [
        ("12", (49, 58), 98),  # The line under the figures of a sum, whose label stands above.
        ("12", (49, 58), 109),
        ("d", (20, 53.5), 102.5),  # Much wider than both: it strikes out the word beside.
        ("defined", (50, 53.5), 102.5),  # The word is wider than the bar.
    ],
)
def test_other_lines_between_words_are_no_bars_of_fractions(above, bar, line):
    assert stacked(above, "2", bar, line) == [False, False]


def bars(*places: tuple[float, float, float], label: str = "text", more: tuple = ()) -> list[Word]:
    """Upright strokes at (x, top, bottom), one line with a wide gap from 65 to 90."""
    strokes = [Stroke(Box(x, y0, x, y1), False, (), 0, True) for x, y0, y1 in places]
    page = Page(0, 400, 400, (1, 0, 0, 1, 0, 0), [], [*strokes, *more], [])
    words = [word("2.1", 50), word("Results", 90)]
    return find_bars(words, page, [region(label, (40, 80, 200, 110))])


def test_an_upright_stroke_between_two_words_is_a_sign():
    (bar,) = bars((77, 92, 100))
    assert bar.text == "|" and bar.bar is not None and not bar.formula
    line = Line([word("2.1", 50), word("Results", 90), bar])
    assert line.text == "2.1 | Results"


@pytest.mark.parametrize(
    "stroke",
    [
        (88, 92, 100),  # The bar of |x| is close to what it encloses.
        (77, 86, 104),  # As high as the row of a table.
        (77, 98, 101),  # The tick of a scale,
        (77, 95.5, 103.5),  # and one that hangs down from the line.
        (300, 92, 100),  # Far from all words.
    ],
)
def test_other_upright_strokes_are_no_signs(stroke):
    assert bars(stroke) == []


def test_the_lines_of_tables_and_charts_are_no_signs():
    assert bars((77, 92, 100), label="table") == [] == bars((77, 92, 100), label="chart")
    crossing = Stroke(Box(40, 100, 200, 100), True, (), 1, True)
    assert bars((77, 92, 100), more=(crossing,)) == []


def test_a_stroke_at_the_end_of_a_line_must_look_like_the_others():
    alike, other = (140, 92, 100), (140, 93, 100)
    assert len(bars((77, 92, 100), alike)) == 2
    assert len(bars((77, 92, 100), other)) == 1 and bars(alike) == []


@pytest.mark.parametrize(
    ("left", "above", "variable"),
    [(52, 11, True), (52, 1, False), (60, 11, False), (40, 11, False)],
)
def test_a_flat_sign_over_a_letter_makes_it_a_variable(left, above, variable):
    sign, letter = word("e", left, 100, MATH), word("M", 50, 100, SLANTED)
    sign.box = Box(left, 99 - above, left + 4, 100 - above)
    find_accents([sign, letter])
    assert letter.formula is variable
    letter.formula = False
    find_accents([letter, sign])
    assert letter.formula is variable


@pytest.mark.parametrize(
    ("before", "gap", "formula"),
    [("i-", 0, False), ("n", 0, False), ("=", 3, True), ("the", 3, True)],
)
def test_an_ending_such_as_rd_is_text_only_after_a_number_or_letter(before, gap, formula):
    first = word(before, 50)
    words = [first, word("rd", first.box.x1 + gap)]
    page = Page(0, 400, 400, (1, 0, 0, 1, 0, 0), [], [], [])
    mark_words(words, page, [region("inline_formula", (40, 80, 90, 110))])
    assert words[1].formula is formula


@pytest.mark.parametrize(("opened", "taken"), [("a(1+", ["w+G", ")"]), ("a+1+", ["w+G"])])
def test_a_bracket_closes_what_the_line_above_opened(opened, taken):
    first = Line([word("gives", 50), word(opened, 80, font=MATH)])
    second = Line([word("w+G", 50, 112, MATH), word(")", 65, 112, MATH), word("and", 80, 112)])
    marked = mark_formulas([first, second])
    assert [part.text for part in marked[1].words if part.formula] == taken


@pytest.mark.parametrize(
    ("formula", "pieces"),
    [
        ("abcd = efgh + ijkl", ["abcd=", "efgh+", "ijkl"]),
        ("abcd = − efgh ijkl", ["abcd=", "−efghijkl"]),  # The sign of a number, not of a sum.
        ("abcd ( efgh + ijkl )", ["abcd(efgh+ijkl)"]),
        ("a = b", ["a=b"]),  # Short enough to stay whole.
    ],
)
def test_a_long_formula_breaks_after_its_signs(formula, pieces):
    x, parts = 100.0, [*glyphs("where", 50, 100)]
    for part in formula.split():
        parts += glyphs(part, x, 100, MATH)
        x = parts[-1].box.x1 + 3
    page = Page(0, 400, 400, (1, 0, 0, 1, 0, 0), parts, [], [])
    layouts = correct([structure_page(page, [region("text", (45, 85, 300, 105))])])
    (paragraph,) = paragraphs_of(layouts)
    (objects,) = paragraph.objects.values()
    assert ["".join(glyph.text for glyph in item.glyphs) for item in objects] == pieces


def test_a_mathematical_font_of_tex_prints_no_spaces():
    bracket = replace(MATH, name="CMSY10")
    assert spelled(bracket, " ") == UNREADABLE
    assert spelled(replace(MATH, name="CambriaMath"), " ") == " "
    assert spelled(replace(TEXT, name="CMR10"), " ") == " "


def test_a_variable_with_an_accent_is_no_word_of_the_sentence():
    accented = with_accent(SLANTED, 1)
    find_accents([accented])
    (line,) = mark_formulas([Line([word("represents", -60), accented, word("in", 20)])])
    assert [part.formula for part in line.words] == [False, True, False]


@pytest.mark.parametrize(
    ("letter", "font", "drop", "gap", "variable"),
    [
        ("u", SLANTED, 2, 3, True),
        ("u", TEXT, 2, 3, False),  # Upright: a name such as "C60".
        ("u", SLANTED, -4, 3, False),  # Raised: perhaps the number of a note.
        ("H", SLANTED, 2, 0, False),  # "H2O" in a slanted sentence.
        ("so", SLANTED, 2, 3, False),
    ],
)
def test_a_letter_with_a_word_hanging_below_it_is_a_variable(letter, font, drop, gap, variable):
    base = word(letter, 50, font=font)
    index = word("pml", base.box.x1, 100 + drop, size=7)
    after = word("Often", index.box.x1 + gap, font=font)
    (line,) = mark_formulas([Line([word("the", 20), base, index, after])])
    assert [part.formula for part in line.words] == [False, variable, variable, False]
