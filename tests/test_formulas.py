"""Where a formula in running text begins and ends."""

from __future__ import annotations

import pytest

from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.glyphs import Font, Glyph
from wenyi_pdf.page.text import Line, Word
from wenyi_pdf.rules.formulas import mark_formulas

TEXT = Font("CMR10", False, False, True, False, False)
MATH = Font("CMMI10", False, True, True, False, True)
WORD, THIN = 3.3, 1.67  # A word space and a thin space at 10 points.


def line(*parts: tuple[str, Font, bool, float]) -> Line:
    """Words given as text, font, whether the layout model saw a formula, and the gap before."""
    words, x = [], 0.0
    for text, font, formula, gap in parts:
        x += gap
        glyphs = []
        for char in text:
            box = Box(x, 2.5, x + 5, 12)
            glyphs.append(Glyph(char, box, x, 10, 10, 0, font, False, (), 0, 0, None, 0))
            x += 5
        words.append(Word(glyphs, formula))
    return Line(words)


def marked(*parts: tuple[str, Font, bool, float]) -> list[str]:
    """The formulas found, neighbours joined."""
    runs, last = [], False
    for word in mark_formulas([line(*parts)])[0].words:
        if word.formula:
            runs = [*runs[:-1], runs[-1] + word.text] if last else [*runs, word.text]
        last = word.formula
    return runs


@pytest.mark.parametrize(
    ("parts", "found"),
    [
        # The comma inside brackets is mathematics, whatever its font.
        ([("L(s,", MATH, True, 0), ("χ)", MATH, True, WORD)], ["L(s,χ)"]),
        # So is one that no word space follows; one with a word space parts two formulas.
        ([("q", MATH, True, 0), (",", MATH, True, 0), ("d", MATH, True, THIN)], ["q,d"]),
        ([("q", MATH, True, 0), (",", MATH, True, 0), ("d", MATH, True, WORD)], ["q", "d"]),
        # The full stop belongs to the sentence.
        ([("of", TEXT, False, 0), ("x.", MATH, True, WORD)], ["x"]),
        # The model's box may take in words around the formula.
        ([("if", TEXT, True, 0), ("n", MATH, True, WORD)], ["n"]),
        ([("d", MATH, True, 0), ("fixed", TEXT, True, WORD), (".", TEXT, False, 0)], ["d"]),
        # "log b" is set with a thin space, "rank k" with that of the sentence.
        ([("log", TEXT, False, 0), ("b", MATH, True, THIN)], ["logb"]),
        ([("rank", TEXT, False, 0), ("k", MATH, True, WORD)], ["k"]),
        # Digits and signs of the text font join the formula they continue.
        ([("q", MATH, True, 0), ("=", TEXT, False, 2.8), ("1", TEXT, False, 2.8)], ["q=1"]),
        # The bracket after "x" is the sentence's, the one that closes a ket cannot be.
        ([("(for", TEXT, False, 0), ("x", MATH, True, WORD), (")", MATH, True, 0)], ["x"]),
        ([("|", MATH, True, 0), ("10", TEXT, True, 0), ("⟩", MATH, True, 0)], ["|10⟩"]),
        ([("a", MATH, True, 0), ("mod", TEXT, False, WORD), ("8", TEXT, False, WORD)], ["amod8"]),
    ],
)
def test_extent(parts, found):
    assert marked(*parts) == found


def test_a_line_without_formulas_stays_as_it_is():
    plain = [line(("a", TEXT, False, 0), ("=", TEXT, False, WORD))]
    assert mark_formulas(plain) is plain
