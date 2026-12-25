"""The typesetter prints all it is given, and formulas neither shrink nor stretch the text."""

from __future__ import annotations

import io

import pikepdf
import pypdfium2 as pdfium
import pytest

from wenyi_pdf.typeset import load
from wenyi_pdf.typeset.fonts import FONTS, font_folder

pytestmark = pytest.mark.skipif(
    not any(font_folder("zh").glob("*.[to]tf")), reason="the fonts for Chinese are not installed"
)

LETTER = {"text": "字"}
FORMULA = {"object": True, "tracer": "f", "width": 20, "height": 16, "depth": 5, "size": 10}


def frame(height: float, page: int = 0) -> dict:
    """Room for twenty letters in a line; the first one stands at a height of 60."""
    place = {"x": 20, "baseline": 60, "width": 200}
    return {**place, "height": height, "printed": height, "page": page}


def unit(tokens: list[dict], frames: list[dict], pitch: float, **more) -> dict:
    fonts = FONTS["zh"]["serif"]
    return {
        "id": f"{frames[0]['page']}#0",
        "groups": [{"start": 0, "count": len(frames), "tokens": tokens}],
        "frames": frames,
        "size": 10,
        "pitch": pitch,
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
        units.append(unit(tokens, frames, 12, fixed={"size": fixed, "pitch": 12}))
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
