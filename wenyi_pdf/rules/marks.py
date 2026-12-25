"""What single words carry: mathematics, links and underlines."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import replace

from ..page.geometry import Box, union
from ..page.glyphs import Page, Stroke
from ..page.regions import Region
from ..page.text import Word
from .roles import FIGURES

ACCENTS = "ˆ˜¯˙¨ˇ˘^~"
# Unicode has letters and digits for mathematics alone: "𝑥", "𝟙". Whole words of them are text.
_VARIABLE = re.compile("^[^\\w\\s]*[\U0001d400-\U0001d7ff]{1,2}(?!\\w)")


def find_accents(words: list[Word]) -> None:
    """A slanted letter with a sign printed over it is a variable such as "û"."""
    for word in words:
        if len(word.glyphs) == 2 and word.font.italic:
            letter, accent = word.glyphs
            if letter.text.isalpha() and accent.text in ACCENTS:
                word.formula |= accent.box.x0 < letter.box.x1 - 0.3 * accent.box.width
    # TeX prints a wide accent from a font of its own, where a tilde may be called "e".
    for pair in zip(words, words[1:]):
        for accent, letter in (pair, pair[::-1]):
            if (
                accent.font.math
                and len(accent.glyphs) == len(letter.glyphs) == 1
                and letter.text.isalpha()
                and accent.box.height < 0.4 * letter.size
                and letter.y - 1.4 * letter.size < accent.box.cy < letter.y - 0.6 * letter.size
                and letter.box.x0 - 0.3 * letter.size < accent.box.x0
                and accent.box.x1 < letter.box.x1 + 0.3 * letter.size
            ):
                accent.formula = letter.formula = True


def find_apostrophes(words: list[Word]) -> None:
    """Some journals print the apostrophe of "Maxwell's" in a font that does not name it."""
    for left, sign, right in zip(words, words[1:], words[2:]):
        if (
            len(sign.glyphs) == 1
            and (sign.unreadable or sign.text == "Æ")
            and right.text.rstrip(".,;:)") in ("s", "t", "d", "re", "ve", "ll")
            and re.search(r"[^\W\d_]{2}$", left.text)
            and not (left.formula or right.formula)
            and max(sign.box.x0 - left.box.x1, right.box.x0 - sign.box.x1) < 0.1 * left.size
            and abs(left.y - right.y) < 0.1 * left.size
        ):
            sign.text, sign.formula = "’", False


def find_fractions(words: list[Word], bars: Iterable[Stroke]) -> None:
    """What stands close above and below a bar in the middle of a line is one fraction.

    The bar of a sum has figures above and below, too, but no word beside it at that height.
    """
    for bar in (stroke.box for stroke in bars):
        near = [word for word in words if bar.width < 6 * word.size and word.box.x_overlap(bar) > 0]
        above = [word for word in near if 0 <= bar.cy - word.y < 0.5 * word.size]
        below = [word for word in near if 0.5 * word.size < word.y - bar.cy < 1.2 * word.size]
        parts = [*above, *below]
        if not above or not below:
            continue
        whole, reach = union(word.box for word in parts), 0.5 * parts[0].size
        fit = abs(whole.x0 - bar.x0) < reach and abs(whole.x1 - bar.x1) < reach
        beside = any(
            0.1 * word.size < word.y - bar.cy < 0.45 * word.size
            and max(bar.x0 - word.box.x1, word.box.x0 - bar.x1) < word.size
            for word in words
            if word not in parts
        )
        if fit and beside:
            for word in parts:
                word.formula = True


def find_bars(words: list[Word], page: Page, regions: Sequence[Region]) -> list[Word]:
    """Read an upright stroke between two words, as in "2 | Results", as the sign it stands for.

    It is about as high as a capital, stands on the baseline and keeps clear of both words, unlike
    the bars of |x|. The lines of tables and the ticks of charts touch other strokes.
    """
    drawn = [r.box for r in regions if r.label in ("table", "display_formula", *FIGURES)]
    found: list[Word] = []
    at_ends: list[Word] = []
    for stroke in page.strokes:
        box = stroke.box
        if stroke.horizontal or not stroke.alone or any(a.contains(box.cx, box.cy) for a in drawn):
            continue
        row = [word for word in words if abs(word.box.cy - box.cy) < 0.6 * word.size]
        left = [w for w in row if w.box.cx < box.cx and box.x0 - w.box.x1 < 4 * w.size]
        right = [w for w in row if w.box.cx > box.cx and w.box.x0 - box.x1 < 4 * w.size]
        if not left and not right:
            continue
        # The number of a note may stand beside it, smaller than the text.
        like = max([*left, *right], key=lambda word: (round(word.size, 1), not word.font.bold))
        size = like.size
        clear = Box(box.x0 - 0.3 * size, box.y0, box.x1 + 0.3 * size, box.y1)
        if (
            0.5 * size < box.height < 1.1 * size
            and abs(like.y - box.y1) < 0.25 * size
            and not any(word.box.overlap(clear) > 0 for word in row)
            and not any(
                other is not stroke and other.box.grow(0.2).overlap(clear.grow(0, 0.3 * size)) > 0
                for other in page.strokes
            )
        ):
            place = Box(box.cx - 0.1 * size, box.y0, box.cx + 0.1 * size, box.y1)
            sign = replace(like.glyphs[0], text="|", box=place, x=place.x0, y=like.y, code=None)
            (found if left and right else at_ends).append(Word([sign], bar=stroke))
    # Where a line ends behind it, another one on the page has to look the same.
    heights = {round(word.box.height, 1) for word in found}
    return found + [word for word in at_ends if round(word.box.height, 1) in heights]


def find_small_signs(words: list[Word], page: Page) -> None:
    find_fractions(words, _bars(page))
    find_accents(words)
    find_apostrophes(words)


def _bars(page: Page) -> list[Stroke]:
    return [stroke for stroke in page.strokes if stroke.horizontal and stroke.alone]


def _underlines(page: Page) -> list[tuple[Stroke, ...]]:
    """The level lines, each with the pieces it is drawn in, which may end within a word."""
    found: dict[int, list[list[Stroke]]] = defaultdict(list)  # By their height, in points.
    for stroke in sorted(_bars(page), key=lambda stroke: stroke.box.x0):
        height = round(stroke.box.cy)
        for line in (line for level in (0, -1, 1) for line in found[height + level]):
            last = line[-1].box
            if abs(last.cy - stroke.box.cy) < 0.3 and abs(last.x1 - stroke.box.x0) < 0.5:
                line.append(stroke)
                break
        else:
            found[height].append([stroke])
    return [
        tuple(line)
        for lines in found.values()
        for line in lines
        if line[-1].box.x1 - line[0].box.x0 > 4
    ]


def mark_words(words: list[Word], page: Page, regions: Sequence[Region]) -> None:
    formulas = [region.box for region in regions if region.label == "inline_formula"]
    lines = _underlines(page)
    for before, word in zip([None, *words], words):
        x, y = word.box.cx, word.box.cy
        word.formula = (
            word.unreadable
            or word.font.math
            or word.is_large
            or bool(_VARIABLE.search(word.text))
            or any(box.contains(x, y) for box in formulas)
        )
        if re.fullmatch(r"st|nd|rd|th", word.text) and before is not None:
            if word.box.x0 - before.box.x1 < 0.2 * word.size and re.search(r"[\w)-]$", before.text):
                word.formula = False  # "i-th" is to be translated; only the variable is an object.
        for link in page.links:
            if link.box.contains(x, y):
                word.link = link.annotation
        for pieces in lines:
            if (
                -0.02 * word.size < pieces[0].box.cy - word.y < 0.25 * word.size
                and pieces[0].box.x0 - 1.5 < x < pieces[-1].box.x1 + 1.5
            ):
                word.underline = pieces
    # A stroke much longer than the words above it separates, and so does one below words that
    # stand far apart, such as the numbers of columns; neither underlines.
    covered: dict[int, list[Word]] = defaultdict(list)
    for word in words:
        if word.underline:
            covered[id(word.underline)].append(word)
    for group in covered.values():
        pieces = group[0].underline
        width = pieces[-1].box.x1 - pieces[0].box.x0
        printed = sum(word.box.width + 0.3 * word.size for word in group)
        group.sort(key=lambda word: word.box.x0)
        if (
            width > 1.15 * union(word.box for word in group).width + 2
            or width > 1.6 * printed
            or any(b.box.x0 - a.box.x1 > 2 * a.size for a, b in zip(group, group[1:]))
        ):
            for word in group:
                word.underline = ()
