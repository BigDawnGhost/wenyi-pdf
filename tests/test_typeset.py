"""The typesetter prints all it is given, and formulas neither shrink nor stretch the text."""

from __future__ import annotations

import io

import pikepdf
import pypdfium2 as pdfium
import pytest
from pdfminer.pdfpage import PDFPage
from pdfminer.pdftypes import resolve1

from wenyi_pdf.typeset import load
from wenyi_pdf.typeset.fonts import FONTS, font_folder
from wenyi_pdf.typeset.job import _harmonize
from wenyi_pdf.typeset.tokens import join

pytestmark = pytest.mark.skipif(
    not any(font_folder("zh").glob("*.[to]tf")), reason="the fonts for Chinese are not installed"
)

LETTER = {"text": "字"}
FORMULA = {"object": True, "tracer": "f", "width": 20, "height": 16, "depth": 5, "size": 10}


def frame(height: float, page: int = 0) -> dict:
    """Room for twenty letters in a line; the first one stands at a height of 60."""
    place = {"x": 20, "baseline": 60, "width": 200}
    return {**place, "height": height, "printed": height, "own": height, "page": page}


def unit(tokens: list[dict], frames: list[dict], pitch: float, **more) -> dict:
    fonts = FONTS["zh"]["serif"]
    return {
        "id": f"{frames[0]['page']}#0",
        "groups": [{"start": 0, "count": len(frames), "tokens": tokens}],
        "frames": frames,
        "size": 10,
        "pitch": pitch,
        "wide": 0,
        "least": 5.5,
        "indent": 0,
        "align": "justify",
        "font": fonts,
        "italic-font": fonts,
        "upright-font": fonts,
        "even": True,
        "weight": "regular",
        "style": "normal",
        "color": "#000000",
        **more,
    }


def job(units: list[dict], pages: int = 1) -> dict:
    return {
        "language": "zh",
        "lang": "zh",
        "region": "cn",
        "tight": 1.28,
        "pages": [{"width": 240, "height": 200}] * pages,
        "units": units,
    }


def printed(tokens: list[dict], frames: list[dict]) -> tuple[dict[int, list], list[list[float]]]:
    """The letters of the first page by line, with their left edges, and the formulas' places."""
    data = load("typst").render(job([unit(tokens, frames, 15)], len(frames)))
    lines: dict[int, list[tuple[str, float]]] = {}
    text = pdfium.PdfDocument(data)[0].get_textpage()
    for index in range(text.count_chars()):
        if (letter := text.get_text_range(index, 1)).strip():
            x, y = pdfium.raw.c_double(), pdfium.raw.c_double()
            pdfium.raw.FPDFText_GetCharOrigin(text, index, x, y)
            lines.setdefault(round(200 - y.value), []).append((letter, x.value))
    with pikepdf.open(io.BytesIO(data)) as pdf:
        links = [[float(value) for value in link.Rect] for link in pdf.pages[0].get("/Annots", [])]
    return lines, [[x0, 200 - y1, x1, 200 - y0] for x0, y0, x1, y1 in links]


@pytest.mark.parametrize("fixed", [10, 9.6, 9.1, 8.7])
def test_a_paragraph_over_two_pages_is_printed_whole(fixed):
    """Paragraphs of one kind share a size, found for each of them alone."""
    counts = range(4, 96, 2)
    units = []
    for number, letters in enumerate(counts):
        tokens = [LETTER] * letters
        for place in range(letters // 25 * 25, 0, -25):
            tokens.insert(place, FORMULA)
        frames = [frame(48, 2 * number), frame(25, 2 * number + 1)]
        units.append(unit(tokens, frames, 12, fixed={"size": fixed, "pitch": 12, "within": False}))
    document = pdfium.PdfDocument(load("typst").render(job(units, 2 * len(units))))
    found = [page.get_textpage().get_text_range().count("字") for page in document]
    assert [a + b for a, b in zip(found[::2], found[1::2])] == list(counts)


@pytest.mark.parametrize(("height", "fits"), [(14, True), (40, False)])
def test_a_high_formula_uses_the_white_between_the_lines(height, fits):
    """Three lines of ten points at a pitch of fifteen fill a frame of forty."""
    formula = {**FORMULA, "height": height, "depth": 2.5}
    tokens = [*[LETTER] * 25, formula, *[LETTER] * 25]
    (found,) = load("typst").measure(job([unit(tokens, [frame(40)], 15)]))
    assert (found["size"] == 10 and found["pitch"] == 15) is fits

    lines, ((_, top, _, bottom),) = printed(tokens, [frame(80)])
    first, second, third = lines
    assert (second - first == third - second == 15) is fits
    # The writer needs the true rectangle: a part of it hangs below the line.
    assert bottom - top == pytest.approx(height, abs=0.1)
    assert bottom == pytest.approx(second + 2.5, abs=1)


@pytest.mark.parametrize(
    ("before", "width", "right"),
    [
        (12, 100, 140),  # Eight letters short: the line ends with its words.
        (19, 100, 220),  # One letter short: the line is stretched to the edge.
        (12, 50, 220),  # The formula has room.
    ],
)
def test_no_line_is_stretched_over_the_place_of_a_long_formula(before, width, right):
    tokens = [*[LETTER] * before, {**FORMULA, "width": width}, *[LETTER] * 19]
    lines, _ = printed(tokens, [frame(80)])
    assert max(x for _, x in lines[60]) + 10 == pytest.approx(right, abs=1.5)


def test_a_bracket_moves_to_the_next_line_with_its_formula():
    closing = {"text": "）", "sticks": True}
    tokens = [*[LETTER] * 12, {"text": "（"}, {**FORMULA, "width": 100}, closing, LETTER]
    lines, _ = printed(tokens, [frame(80)])
    first, second = ("".join(letter for letter, _ in line) for line in lines.values())
    assert first == "字" * 12 and second == "（）字"
    assert lines[60][-1][1] == pytest.approx(130, abs=1.5)


@pytest.mark.parametrize(("width", "right"), [(100, 140), (10, 220)])
def test_the_last_line_of_a_page_is_not_stretched_either(width, right):
    """What follows on the next page is a long formula, or a short one and its line is full."""
    tokens = [*[LETTER] * (12 if width == 100 else 19), {**FORMULA, "width": width}]
    lines, _ = printed([*tokens, *[LETTER] * 19], [frame(11), frame(80, 1)])
    assert max(x for _, x in lines[60]) + 10 <= right + 1
    assert max(x for _, x in lines[60]) + 10 >= right - 12


@pytest.mark.parametrize(("letters", "widest"), [(75, 12.6), (55, 15), (20, 15)])
def test_a_shorter_translation_takes_the_place_with_wider_lines(letters, widest):
    """The original had four lines of ten points at a pitch of twelve, and white below them."""
    place = {**frame(90), "own": 46}
    tokens = [LETTER] * letters
    text = unit(tokens, [place], 12, wide=1.5)
    # Four lines have no room to move apart, three and one do.
    (found,) = load("typst").measure(job([text]))
    assert found["pitch"] == 12
    assert found["widest"] == pytest.approx(widest if letters < 75 else 12, abs=0.3)


@pytest.mark.parametrize(("small", "size"), [(1, 10), (2, 9)])
def test_few_paragraphs_do_not_make_all_the_others_small(small, size):
    """The second of twenty is no exception any more."""
    units = [
        {"id": str(number), "alike": [], "size": 10, "pitch": 12, "wide": 1.5}
        for number in range(20)
    ]
    found = {
        item["id"]: {"size": 9 if index < small else 10, "pitch": 12, "widest": 15, "done": True}
        for index, item in enumerate(units)
    }
    settings = _harmonize(units, found)
    assert settings[0].size == 9 and settings[-1].size == size


def test_paragraphs_of_a_kind_have_the_pitch_most_of_them_can_take():
    units = [
        {"id": str(number), "alike": [], "size": 10, "pitch": 12, "wide": 1.5}
        for number in range(5)
    ]
    widest = [12, 13.5, 14, 15, 15]
    found = {
        item["id"]: {"size": 10, "pitch": 12, "widest": most, "done": True}
        for item, most in zip(units, widest)
    }
    assert [item.pitch for item in _harmonize(units, found)] == [12, 13.5, 14, 14, 14]
    assert [item["fixed"]["within"] for item in units] == [False, True, True, True, True]


def test_no_page_ends_with_an_opening_bracket():
    tokens = [*[LETTER] * 19, {"text": "（"}, *[LETTER] * 19]
    lines, _ = printed(tokens, [frame(11), frame(80, 1)])
    assert "".join(letter for letter, _ in lines[60]) == "字" * 19


def test_words_before_a_long_address_do_not_fall_apart():
    address = {"text": "https://www.example.org/leader?board="}
    tokens = [{"text": letter} for letter in "来源："] + [address, {"text": "code&section "}]
    lines, _ = printed([*tokens, *[LETTER] * 5], [frame(40)])
    first, second = (place for letter, place in lines[60] if letter in "来源")
    assert 10 < second - first < 11.5 and max(place for _, place in lines[60]) > 190


def test_a_line_that_is_full_with_narrow_commas_stays_one_line():
    """The first frame has room for one line, which its commas fill only if they shrink."""
    comma = {"text": "字，"}
    units = []
    for letters in range(4, 17):
        tokens = [*[comma] * ((21 - letters) // 2), *[LETTER] * (letters + 40)]
        number = 2 * len(units)
        units.append(unit(tokens, [frame(11, number), frame(80, number + 1)], 15))
    document = pdfium.PdfDocument(load("typst").render(job(units, 2 * len(units))))
    for number in range(0, len(document), 2):
        text = document[number].get_textpage()
        bottoms = [text.get_charbox(index)[1] for index in range(text.count_chars())]
        assert max(bottoms) - min(bottoms) < 10


@pytest.mark.parametrize(
    ("before", "after", "where"),
    [
        ("l", "字", ("l", 75)),  # A unit takes its exponent along,
        ("l ", "字", ("l", 60)),  # but not over a space.
        ("", "；", ("；", 75)),  # No line begins with what closes a clause.
        ("", "，", ("，", 75)),
        ("", "）。", ("）", 75)),
        ("", "？", ("？", 75)),
    ],
)
def test_no_line_ends_between_a_formula_and_what_belongs_to_it(before, after, where):
    """The formula has no room behind nineteen letters, or its neighbour has none behind it."""
    tokens = [
        *([{"text": before}] if before else []),
        {**FORMULA, "width": 8},
        {"text": after},
    ]
    join(tokens)
    lines, ((_, _, _, bottom),) = printed([*[LETTER] * 19, *tokens, LETTER], [frame(80)])
    letter, height = where
    assert [y for y, line in lines.items() if letter in [text for text, _ in line]] == [height]
    assert bottom == pytest.approx(75 + 5, abs=1)


def test_two_closing_signs_behind_a_formula_stand_close():
    tokens = [{**FORMULA, "width": 10}, {"text": "）。"}, LETTER]
    join(tokens)
    lines, _ = printed(tokens, [frame(80)])
    places = dict(lines[60])
    assert places["字"] - 20 == pytest.approx(25, abs=0.5)  # Ten points and one and a half signs.


@pytest.mark.parametrize(("over", "done", "top"), [(0, False, None), (6, True, 6)])
def test_a_high_formula_reaches_above_the_first_line_as_in_the_original(over, done, top):
    """The last line of a page has no white below it, and none is counted above it."""
    high = {**FORMULA, "height": 18, "depth": 5}
    place = {**frame(10), "over": over}
    data = job([unit([LETTER, high, LETTER], [place], 12)])
    (found,) = load("typst").measure(data)
    assert (found["done"] and found["size"] > 9.9) == done
    if done:
        lines, links = printed([LETTER, high, LETTER], [place])
        (baseline,) = lines
        assert 60 - top <= baseline <= 60


@pytest.mark.parametrize(
    ("whole", "token", "stands_in"),
    [
        ({"style": "italic"}, {}, True),
        ({"style": "italic"}, {"bold": True}, False),
        ({"weight": "bold"}, {"italic": True}, False),
        ({}, {"italic": True}, True),
        ({}, {"italic": True, "bold": True}, False),
    ],
)
def test_bold_letters_keep_their_weight_where_no_italic_has_it(whole, token, stands_in):
    families = FONTS["zh"]
    upright = families["serif"]
    slanted = [upright[0], families["italic"], *upright[1:]]
    fonts = {"italic-font": slanted, "font": slanted if "style" in whole else upright}
    item = unit([{**LETTER, **token}], [frame(20)], 15, **fonts, **whole)
    data = load("typst").render(job([item]))
    page = next(PDFPage.get_pages(io.BytesIO(data)))
    names = [str(resolve1(font)["BaseFont"].name) for font in page.resources["Font"].values()]
    assert [("WenKai" in name, "Bold" in name) for name in names] == [(stands_in, not stands_in)]
