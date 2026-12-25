"""Paragraphs that touch and displayed formulas make room for each other; all else stays."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
import wenyi_core as wy
from pages import region, write_pdf

import wenyi_pdf
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.typeset.arrange import _Part, _share
from wenyi_pdf.typeset.fonts import font_folder

pytestmark = pytest.mark.skipif(
    not any(font_folder("zh").glob("*.[to]tf")), reason="the fonts for Chinese are not installed"
)

FULL = "These are many words that fill a line of the page up to its end"  # 262 points of 270.
LONG = "一些汉字" * 9  # Two lines.
SHORT = "一句话"
BULLETS = [f"BT /F1 10 Tf 50 {y} Td (\xb7) Tj ET " for y in (350, 326)]


def text(y: float, *lines: str, x: float = 62, pitch: float = 12) -> str:
    shown = f" 0 -{pitch} Td ".join(f"({line}) Tj" for line in lines)
    return f"BT /F1 10 Tf {x} {y} Td {shown} ET "


def written(tmp_path, content: str, regions: list, *targets: str):
    """The glyphs and strokes of the page before and after its texts were replaced."""
    source = write_pdf(tmp_path / "a.pdf", content)
    document = wenyi_pdf.read(source, layout=lambda page: regions)
    assert len(document.units) == len(targets)
    units = [
        replace(unit, target=wy.RichText(target)) for unit, target in zip(document.units, targets)
    ]
    report = document.write(tmp_path / "b.pdf", units)
    assert report.translated == len(targets) and not report.no_room and not report.not_printed
    assert not report.stray_pixels
    (page,) = read_pages(tmp_path / "b.pdf")
    return document.pages[0], page


def baselines(page) -> list[float]:
    return sorted(
        {round(glyph.y, 1) for glyph in page.glyphs if "\u4e00" <= glyph.text <= "\u9fff"}
    )


def items(tmp_path, bullets: str, gap: float = 12, targets: tuple[str, str] = (LONG, SHORT)):
    """Two items of a list, each of two lines, with white below them."""
    second = 350 - 12 - gap
    content = bullets + text(350, FULL, FULL) + text(second, FULL, "and more")
    top = 400 - second
    regions = [region("text", (48, 41, 332, 65)), region("text", (48, top - 9, 332, top + 15), 1)]
    return written(tmp_path, content, regions, *targets)


def test_items_without_white_between_them_share_their_place(tmp_path):
    before, after = items(tmp_path, "".join(BULLETS))
    first, second, third = baselines(after)
    assert first == 50 and second - first == pytest.approx(15, abs=0.1)
    assert third - second == pytest.approx(15, abs=0.1)  # It stood at 74, twelve below.
    old, new = ([glyph for glyph in page.glyphs if glyph.text == "•"] for page in (before, after))
    assert [glyph.y for glyph in old] == [50, 74]
    assert [glyph.y for glyph in new] == pytest.approx([50, third], abs=0.1)
    assert [glyph.x for glyph in new] == pytest.approx([50, 50], abs=0.1)


def test_items_with_white_between_them_stay(tmp_path):
    bullets = BULLETS[0] + BULLETS[1].replace("326", "320")
    _, after = items(tmp_path, bullets, gap=18)
    # The first takes half of the white at most, although wider lines would fit into all of it.
    first, second, last = baselines(after)
    assert last == 80 and 12.5 < second - first < 14.9


@pytest.mark.parametrize(
    ("bullets", "place"),
    [
        ("".join(BULLETS), 65),
        ("".join(BULLETS).replace("\xb7", "o").replace("/F1", "/F3"), 65),
        (BULLETS[0], 74),  # Paragraphs without a bullet stay beside those of the original.
        ("".join(BULLETS).replace("\xb7", "1.").replace("Tf 50", "Tf 48"), 74),
    ],
)
def test_items_with_bullets_stay_together(tmp_path, bullets, place):
    """The first one has one line instead of two."""
    before, after = items(tmp_path, bullets, targets=(SHORT, LONG))
    first, second, third = baselines(after)
    assert (first, second) == (50, place) and third - second > 11
    old, new = ([glyph for glyph in page.glyphs if glyph.x < 53] for page in (before, after))
    assert len(old) == len(new)
    assert all(b.y - a.y == pytest.approx(place - 74 if a.y > 60 else 0) for a, b in zip(old, new))


@pytest.mark.parametrize(
    ("drawn", "stays"),
    [
        ("52 326 4 4 re f ", True),  # A bullet that is a picture cannot come along,
        ("30 260 340 130 re S ", False),  # but a frame around everything is no obstacle,
        ("1 g 45 320 300 15 re f 0 g ", False),  # and neither is what nobody sees.
        (".9 g 45 322 300 15 re f 0 g ", True),
    ],
)
def test_an_item_with_a_drawing_stays(tmp_path, drawn, stays):
    _, after = items(tmp_path, drawn + BULLETS[0])
    assert (baselines(after)[-1] == 74) is stays


def test_a_stack_takes_no_more_than_half_of_the_white_below_it(tmp_path):
    """Three lines of translation for three of the original, and a line of text that stays."""
    content = (
        text(350, FULL, "and more") + text(326, "This is one more line.") + text(306, "3.14159")
    )
    regions = [
        region("text", (60, 41, 332, 65)),
        region("text", (60, 66, 332, 78), 1),
        region("text", (60, 85, 332, 97), 2),
    ]
    _, after = written(tmp_path, content, regions, LONG, SHORT)
    first, second, third = baselines(after)
    assert first == 50 and 74 < third < 78  # The next line begins at 86.5.
    assert second - first == pytest.approx(third - second, abs=0.1)


FORMULA = (
    "BT /F4 10 Tf 150 {0} Td (a = b) Tj ET BT /F4 10 Tf 160 {1} Td (c) Tj ET "
    "148 {2} 26 .5 re f BT /F1 10 Tf 320 {2} Td (\\(7\\)) Tj ET "
)
SHOWN = [
    region("display_formula", (145, 82, 200, 112), 1),
    region("formula_number", (318, 88, 340, 102), 2),
]


def letters(page) -> list:
    return [glyph for glyph in page.glyphs if glyph.font.math and glyph.text.strip()]


def test_a_single_line_at_the_end_is_not_made_higher():
    # A closer pitch leaves less white for the root in it, so that the line would need more room.
    def part(baseline: float, lines: int, pitch: float, heights: list[float]) -> _Part:
        ys = [baseline + 12 * number for number in range(lines)]
        block = SimpleNamespace(lines=[SimpleNamespace(y=y) for y in ys])
        frame = {"baseline": baseline, "reach": 12.0}
        return _Part({"frames": [frame], "wide": 1.5}, 0, block, pitch, tuple(heights), 10)

    pitches = [15 - 0.5 * number for number in range(8)]
    above = part(100, 3, 12, [34.8, *(10 + 2 * pitch for pitch in pitches)])
    last = part(135, 1, 16, [10.5, *(10.5 + 0.2 * (15 - pitch) for pitch in pitches)])
    _share([above, last])
    assert above.pitch == pytest.approx(11.5)
    assert (last.place, last.pitch, last.heights[0]) == (135, 16, 10.5)


def shown(
    tmp_path, target: str, below: str = "", drawn: str = "", lines: int = 3, pitch: float = 12
):
    """Lines of text, then a fraction with a number beside it, at heights of 90 to 105."""
    content = text(350, *[FULL] * (lines - 1), "and more words", x=50, pitch=pitch)
    content += FORMULA.format(310, 295, 305) + drawn
    regions = [region("text", (48, 41, 332, 53 + 12 * (lines - 1))), *SHOWN]
    targets = [target]
    if below:
        content += text(270, below, x=50)
        regions.append(region("text", (48, 121, 332, 134), 3))
        targets.append(SHORT)
    before, after = written(tmp_path, content, regions, *targets)
    marks = {"(": 0.0, "7": 0.0, ")": 0.0}
    for page, sign in ((before, -1), (after, 1)):
        for mark in marks:
            (glyph,) = [glyph for glyph in page.glyphs if glyph.text == mark]
            marks[mark] += sign * glyph.y
    (bar,), (moved,) = before.strokes, after.strokes
    moves = [*marks.values(), moved.box.y0 - bar.box.y0]
    moves += [b.y - a.y for a, b in zip(*(letters(page) for page in (before, after)))]
    assert moves == pytest.approx([moves[0]] * len(moves), abs=0.05)  # All of it, or nothing.
    return moves[0]


def test_a_formula_follows_the_text_above_it(tmp_path):
    """The text ends two lines earlier; nothing stands below the formula."""
    assert shown(tmp_path, SHORT) == pytest.approx(-24, abs=0.1)


def test_a_formula_between_two_texts_keeps_the_middle(tmp_path):
    assert shown(tmp_path, SHORT, below="Here it goes on.") == pytest.approx(-12, abs=0.1)


@pytest.mark.parametrize(
    ("drawn", "more"),
    [
        ("150 290 m 160 280 170 280 180 290 c S ", ()),  # A brace that is a curve.
        ("60 305 m 300 305 l S ", ()),  # A line that goes on beyond it.
        # A line that was drawn in one go with the frame around everything.
        ("30 255 340 140 re 150 308 m 170 308 l S ", ()),
        # Words beside it that are translated and stay at their height.
        (text(305, "All of them.", x=210), [region("text", (205, 86, 290, 100), 3)]),
        (text(305, "All of them.", x=60), [region("text", (55, 86, 140, 100), 3)]),
    ],
)
def test_a_formula_with_something_foreign_beside_it_stays(tmp_path, drawn, more):
    content = text(350, FULL, FULL, "and more words", x=50) + FORMULA.format(310, 295, 305) + drawn
    regions = [region("text", (48, 41, 332, 77)), *SHOWN, *more]
    before, after = written(tmp_path, content, regions, SHORT, *[SHORT for _ in more])
    assert [g.y for g in letters(after)] == pytest.approx([g.y for g in letters(before)], abs=0.05)


def test_a_formula_follows_the_text_of_its_own_column(tmp_path):
    """The text beside it ends lower, and above both of them stands a wider one."""
    line = "Many words fill this line"
    content = text(380, FULL, FULL, x=50) + text(350, line, line, "and more", x=50)
    content += text(350, *[line] * 4, x=190) + "BT /F4 10 Tf 90 300 Td (abc) Tj ET "
    regions = [
        region("text", (48, 11, 332, 35)),
        region("text", (48, 41, 160, 77), 1),
        region("display_formula", (85, 90, 120, 104), 2),
        region("text", (188, 41, 300, 89), 3),
    ]
    before, after = written(tmp_path, content, regions, LONG, SHORT, "一些汉字" * 9)
    moves = {round(b.y - a.y, 1) for a, b in zip(letters(before), letters(after))}
    assert moves == {-24}


def test_a_formula_below_a_text_about_as_long_as_before_stays(tmp_path):
    assert shown(tmp_path, "字" * 60) == 0  # Three lines again.
    # Three lines at a pitch of 15 end 4.5 points above the four lines of the original.
    assert shown(tmp_path, "字" * 70, lines=4, pitch=11.5) == 0


def test_text_beside_the_number_in_front_of_it_begins_behind_it(tmp_path):
    """The other lines begin below the number, which is narrow."""
    content = (
        "BT /F1 6 Tf 4 Ts 50 350 Td (1) Tj 0 Ts ET "
        + text(350, FULL, x=53.5)
        + text(338, "and more", x=50)
    )
    _, after = written(tmp_path, content, [region("text", (48, 41, 332, 65))], LONG)
    (number,) = [glyph for glyph in after.glyphs if glyph.text == "1"]
    lines = {}
    for glyph in after.glyphs:
        if glyph.text != "1":
            lines.setdefault(round(glyph.y), []).append(glyph.x)
    first, second = (min(lines[y]) for y in sorted(lines))
    assert first == pytest.approx(53.5, abs=0.1) and first >= number.box.x1
    assert second == pytest.approx(50, abs=0.1)
