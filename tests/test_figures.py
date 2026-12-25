"""What stands beside pictures: legends, titles of their parts, labels, and text around them."""

from __future__ import annotations

import pytest
from pages import region, write_pdf

from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page
from wenyi_pdf.typeset.job import WIDE, make_job

SQUARE = "0.9 0.3 0.3 rg {x} {y} 8 7 re f 0 g "


def at(x: float, y: float, text: str, font: str = "F1") -> str:
    return f"BT /{font} 10 Tf {x} {y} Td ({text}) Tj ET "


def layouts(tmp_path, content: str, *regions):
    pages = read_pages(write_pdf(tmp_path / "a.pdf", content))
    return correct([structure_page(page, regions) for page in pages])


def texts(pages) -> list[str]:
    return [paragraph.unit.text.text for paragraph in paragraphs_of(pages)]


@pytest.mark.parametrize(
    ("second", "drawing", "cut"),
    [
        (150, SQUARE.format(x=138, y=350), True),
        (150, "[3 2] 0 d 134 353 m 146 353 l S ", True),  # A dashed line.
        (150, "", False),
        (125, SQUARE.format(x=111, y=350), False),  # A small picture within a sentence.
    ],
)
def test_every_entry_of_a_legend_is_a_text_of_its_own(tmp_path, second, drawing, cut):
    content = SQUARE.format(x=48, y=350) + drawing
    content += at(60, 350, "Large ones") + at(second, 350, "and small ones")
    pages = layouts(tmp_path, content, region("vision_footnote", (45, 38, 240, 55)))
    assert len(texts(pages)) == 1 + cut
    if cut:  # The first may not run into the drawing of the second.
        job, _ = make_job(pages, paragraphs_of(pages), "zh")
        (place,) = job["units"][0]["frames"]
        assert place["x"] + place["width"] <= 134


@pytest.mark.parametrize(
    ("above", "inside", "roles"),
    [
        ("(a) Forward", ("(b) Backward",), ["caption", "caption"]),
        ("(a) No way", ("(b) It is so",), ["unknown", "figure_text"]),
        ("(a) Forward", ("(b) No gain",), ["caption", "caption"]),
        ("(a) Forward", ("(c) Backward",), ["unknown", "figure_text"]),
        ("(a) Forward", ("(b) Back", "(b) Back"), ["unknown", "figure_text", "figure_text"]),
        ("Forward", ("(a) Begin", "(b) End"), ["unknown", "figure_text", "figure_text"]),
    ],
)
def test_the_parts_of_a_figure_have_titles_of_one_kind(tmp_path, above, inside, roles):
    content = at(60, 362, above)
    content += "".join(at(60, 300 - 40 * n, text) for n, text in enumerate(inside))
    (page,) = layouts(tmp_path, content, region("image", (50, 45, 300, 200)))
    assert [block.role for block in page.blocks] == roles


@pytest.mark.parametrize(
    ("label", "font", "y", "role"),
    [
        ("Score", "F3", 362, "figure_text"),
        ("Score", "F1", 362, "unknown"),  # The font of the running text.
        ("Score", "F3", 392, "unknown"),  # Too far away.
        ("Source: us", "F3", 362, "unknown"),
        ("What it is that these lines tell", "F3", 362, "unknown"),
    ],
)
def test_a_label_outside_the_figure_stays_like_those_inside(tmp_path, label, font, y, role):
    content = at(60, y, label, font) + at(60, 300, "one", font) + at(120, 280, "two", font)
    content += at(60, 150, "The running text goes on here with more letters than all labels.")
    regions = region("chart", (50, 45, 300, 200)), region("text", (50, 240, 390, 255), 1)
    (page,) = layouts(tmp_path, content, *regions)
    assert next(block.role for block in page.blocks if block.text == label) == role


@pytest.mark.parametrize("drawn", [True, False])
def test_text_runs_around_a_picture(tmp_path, drawn):
    content = "0 0 1 rg 50 334 24 24 re f 0 g " if drawn else ""
    content += at(80, 350, "If you and your spouse each have a") + at(
        80, 338, "company, you may at the end of it"
    )
    content += at(50, 326, "want to figure out what it costs you both") + at(50, 314, "for the")
    path = write_pdf(tmp_path / "a.pdf", content, at(50, 350, "rest of the year."))
    found = region("text", (45, 38, 300, 92)), region("text", (45, 38, 300, 56))
    pages = correct([structure_page(p, [r]) for p, r in zip(read_pages(path), found)])
    (paragraph,) = paragraphs_of(pages)
    (unit,) = make_job(pages, [paragraph], "zh")[0]["units"]
    frames = unit["frames"]
    assert paragraph.unit.text.text.startswith("If you and your spouse each have a company, you")
    assert paragraph.unit.text.text.endswith("both for the rest of the year.")
    assert [frame["x"] for frame in frames] == ([80, 50, 50] if drawn else [50, 50])
    # Beside the picture the lines keep their distance, so that they are as many as before.
    assert unit["wide"] == (0 if drawn else WIDE)
    if drawn:
        assert frames[0]["baseline"] - 8.8 + frames[0]["height"] < frames[1]["baseline"] - 6


@pytest.mark.parametrize(
    ("drawing", "label", "inside"),
    [
        ("50 334 24 24", at(53, 344, "TIP"), True),
        ("50 334 24 24", "", False),  # Nothing is written on it.
        ("50 346 26 14", at(53, 350, "TIP"), False),  # A word with a coloured background.
        ("50 334 34 24", at(53, 344, "TIP"), False),  # It lies under the text as well.
        ("26 334 52 24", at(27, 348, "Read it now") + at(27, 338, "or not ever"), False),
        ("22 268 26 90", at(25, 344, "TIP"), False),  # As high as a column.
    ],
)
def test_letters_on_a_picture_are_no_part_of_the_text(tmp_path, drawing, label, inside):
    content = f"0.8 g {drawing} re f 0 g " + label
    content += at(80, 350, "If you and your spouse each have a")
    content += at(80, 338, "company, you may at the end of it")
    content += at(50, 326, "want to figure out what it costs you both.")
    (page,) = layouts(tmp_path, content, region("text", (20, 38, 300, 132)))
    labels = [block.text for block in page.blocks if block.role == "figure_text"]
    assert labels == (["TIP"] if inside else [])
