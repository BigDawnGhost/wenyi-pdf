"""Find out where a formula in running text begins and ends.

The layout model sees most inline formulas, and mathematical fonts give nearly all of them away.
Neither knows that the "= 1" set in the text font belongs to the "q" before it, or that the comma
after it belongs to the sentence.
"""

from __future__ import annotations

import re
from dataclasses import replace
from itertools import takewhile

from ..page.text import Line, Word, framed
from .marks import ACCENTS

_STOP = re.compile(r"^[,.;:!?，。；：、]$")
_RELATION = re.compile(r"^[)\]|]*[=<>≤≥≠≈≃≅∼≡∈]")
_CLOSING = re.compile(r"^[)\]}.,;]+$")  # A sentence has no "⟩" to close.
OPERATOR = re.compile(r"[=<>≤≥≠≈≃≅∼≡∝∈∉∋⊂⊃⊆⊇∪∩∖+−±∓×·∘∗⊗⊕∧∨¬→←↔↦⇒⇔↪↓↑∣|/∂∇√∞∑∏∫⌊⌋⌈⌉⟨⟩{}]")
_QUOTE = re.compile(r"^[“”„\"‘«»]+$")
_PLAIN = re.compile(r"^[\d.,()\[\]{}|/=+\-−–×·<>≤≥≡∈∼'′!*:]+$")
_NAME = re.compile(
    r"^[(\[]*(?:arccos|arcsin|arctan|arg|cos|cosh|cot|deg|det|dim|div|exp|gcd|hom|im|inf|ker|lcm|lim|"
    r"liminf|limsup|ln|log|max|min|mod|ord|Pr|rank|rk|sgn|sin|sinh|sup|tan|tanh|tr|vol|"
    r"Aut|End|Ext|Gal|GL|Hom|Im|Ind|Re|Res|SL|SO|Sp|Spec|SU|Sym|Tr)[\d()\[\]|]*$"
)
_CITED = re.compile(r"^\[\d+(?:[,–-]\d+)*\][.,;]?$")
_NOTE = re.compile(r"^(?:\d{1,3}(?:[,–-]\d{1,3})*|[*†‡§¶]+)$")


def mark_formulas(lines: list[Line]) -> list[Line]:
    """Settle for every word whether it is part of a formula."""
    for line in lines:
        _find_equations(line)
        _find_indices(line)
    if not any(word.formula for line in lines for word in line.words):
        return lines
    marked, depth = [], 0
    for line in lines:
        marked.append(_mark(line, depth))
        depth = _left_open(marked[-1].words, depth)
    return marked


def _left_open(words: list[Word], depth: int) -> int:
    """How many brackets of a formula at the end of the line are closed on the next one."""
    run = list(takewhile(lambda word: word.formula, reversed(words)))
    text = "".join(word.text for word in reversed(run))
    return max(0, _depth(text) + (depth if len(run) == len(words) else 0))


def _mark(line: Line, depth: int = 0) -> Line:
    if not any(word.formula for word in line.words):
        return line
    words = [part for word in line.words for part in _without_stop(word)]
    changed = True
    while changed:
        changed = False
        for index, word in enumerate(words):
            left = words[index - 1] if index else None
            right = words[index + 1] if index + 1 < len(words) else None
            if word.formula or (_STOP.match(word.text) and not _is_point(word, left, right)):
                continue
            if _joins(word, left, right, line):
                word.formula = changed = True
        changed |= _close_brackets(words)
    words = _without_ends(words, depth)
    _free_words(words, line)
    _bind_stops(words, line)
    return Line(words)


def _without_ends(words: list[Word], depth: int) -> list[Word]:
    """Give the sentence back its full stop and the bracket it opened before the formula.

    ``depth`` brackets were opened by a formula that goes on from the line above.
    """
    result: list[Word] = []
    run: list[Word] = []
    for word in [*words, None]:
        if word is not None and word.formula:
            run.append(word)
            continue
        if run:
            if len(run) > 1 and _CLOSING.match(run[-1].text):
                begun = depth if run[0] is words[0] else 0
                if begun + _depth("".join(part.text for part in run)) < 0:
                    run[-1].formula = False
            result += [*run[:-1], *_without_stop(run[-1])]
            run = []
        if word is not None:
            result.append(word)
    return result


def _find_equations(line: Line) -> None:
    """A slanted letter before "=" is a variable, though both are set in fonts for text."""
    for index, word in enumerate(line.words):
        if word.formula or not _RELATION.match(word.text) or not index:
            continue
        start = index - 1
        if start and _lowered(line.words[start], line.words[start - 1]):
            start -= 1  # The index of the variable.
        left = line.words[start]
        if (
            len(left.text) == 1
            and left.text.isalpha()
            and (left.formula or (left.font.italic and not line.words[index].font.italic))
            and word.box.x0 - line.words[index - 1].box.x1 < 0.4 * line.size
        ):
            for part in line.words[start : index + 1]:
                part.formula = True


def _find_indices(line: Line) -> None:
    """A slanted letter with a word hanging below it is a variable, whatever the word says."""
    for index, (letter, below) in enumerate(zip(line.words, line.words[1:])):
        if not (len(letter.text) == 1 and letter.text.isalpha() and letter.font.italic):
            continue
        after = line.words[index + 2] if index + 2 < len(line.words) else None
        goes_on = (  # "H2O" in a slanted sentence.
            after is not None
            and after.text[0].isalpha()
            and after.size > 0.85 * letter.size
            and after.box.x0 - below.box.x1 < 0.12 * letter.size
        )
        if _lowered(below, letter) and below.link is None and not goes_on:
            letter.formula = below.formula = True


def _close_brackets(words: list[Word]) -> bool:
    """A formula that opens a bracket goes on until it is closed, if no real word comes between.

    Return whether that made any formula longer.
    """
    before = sum(word.formula for word in words)
    for start, word in enumerate(words):
        if not word.formula or not (depth := _open(word.text)):
            continue
        for end in range(start + 1, len(words)):
            text = words[end].text
            if not words[end].formula and re.search(r"[^\W\d_]{3}", text) and not _NAME.match(text):
                break
            depth += _depth(text)
            if depth <= 0:
                for inner in words[start : end + 1]:
                    inner.formula = True
                break
    return sum(word.formula for word in words) > before


def _depth(text: str) -> int:
    return sum(map(text.count, "([{⟨")) - sum(map(text.count, ")]}⟩"))


def _open(text: str) -> int:
    """How many brackets are still open at the end: one in ")=sin("."""
    depth = 0
    for char in text:
        depth = max(0, depth + _depth(char))
    return depth


def _bind_stops(words: list[Word], line: Line) -> None:
    """A comma belongs to the formula inside brackets, and where no word space follows it.

    So does one between two parts of what the layout model takes for one formula.
    """
    start = 0
    while start < len(words):
        end = start
        while end < len(words) and not words[end].formula and _STOP.match(words[end].text):
            end += 1
        if 0 < start < end < len(words) and words[start - 1].formula and words[end].formula:
            before = []
            for word in reversed(words[:start]):
                if not word.formula:
                    break
                before.append(word.text)
            inside = _depth("".join(before)) > 0
            tight = all(
                right.box.x0 - left.box.x1 < 0.22 * line.size
                for left, right in zip(words[start:end], words[start + 1 : end + 1])
            )
            listed = framed(words[start - 1], words[end]) and all(
                word.text in ",:;" for word in words[start:end]
            )
            if inside or tight or listed:
                for word in words[start:end]:
                    word.formula = True
        start = max(end, start + 1)


def _free_words(words: list[Word], line: Line) -> None:
    """The layout model's box around a formula may take in an "if" that is part of the sentence."""
    for left, word, right in zip([None, *words], words, [*words[1:], None]):
        if word.formula and _is_prose(word, line):
            gaps = [
                word.box.x0 - left.box.x1 if left is not None else line.size,
                right.box.x0 - word.box.x1
                if right is not None and not _STOP.match(right.text)
                else line.size,
            ]
            if min(gaps) > 0.2 * line.size:
                word.formula = False


def _is_prose(word: Word, line: Line) -> bool:
    level = word.size > 0.85 * line.size and abs(word.y - line.y) < 0.05 * line.size
    if not level or word.font.math or not word.text.isalpha():
        return False
    if _NAME.match(word.text):
        return False
    if word.text[-1] in ACCENTS:  # Python counts the sign over "û" among the letters.
        return False
    return len(word.text) > 1 or word.text in "aAI"


def _is_variable(word: Word, line: Line) -> bool:
    """A single letter that is slanted, or in a font no word of the line is set in."""
    if len(word.text) != 1 or not word.text.isalpha():
        return False
    return word.font.italic or not any(
        other.font == word.font and re.search(r"[^\W\d_]{3}", other.text) for other in line.words
    )


def _is_point(word: Word, left: Word | None, right: Word | None) -> bool:
    """Whether this is the point in "0.5" or the comma in "x,y": no stop of a sentence is so tight."""
    if left is None or right is None or not (left.formula and right.text[0].isalnum()):
        return False
    return max(word.box.x0 - left.box.x1, right.box.x0 - word.box.x1) < 0.12 * word.size


def _joins(word: Word, left: Word | None, right: Word | None, line: Line) -> bool:
    before = left is not None and left.formula and word.box.x0 - left.box.x1 < 0.8 * line.size
    after = right is not None and right.formula and right.box.x0 - word.box.x1 < 0.8 * line.size
    if not before and not after:
        return False
    if before and _CITED.match(word.text):
        return False
    if word.bar is not None:
        return False  # It keeps clear of both sides: no "|x|".
    if _STOP.match(word.text):
        return True
    touches = (before and word.box.x0 - left.box.x1 < 0.12 * line.size) or (
        after and right.box.x0 - word.box.x1 < 0.12 * line.size
    )
    raised = word.size < 0.85 * line.size and abs(word.y - line.y) > 0.05 * line.size
    if after and word.text.isalpha() and _lowered(right, word):
        return True  # What a lowered formula hangs on is its other half: "rd" with an E.
    if _is_variable(word, line):
        if touches:
            return True
        if (before and OPERATOR.search(left.text[-1:])) or (after and OPERATOR.match(right.text)):
            return True  # The other side of "m >".
    if raised and word.y > line.y and (before or after):
        return True  # An index; the numbers of notes are never below the line.
    if raised and touches and len(word.text) <= 6:
        # A small number after a whole word is the number of a note.
        return before or not _NOTE.match(word.text)
    if _PLAIN.match(word.text):
        if touches or (before and after) or (before and left.text.endswith("mod")):
            return True
        if after and right.text.startswith("mod"):
            return True
        return bool(OPERATOR.search(word.text)) or bool(
            (before and OPERATOR.search(left.text[-1:])) or (after and OPERATOR.match(right.text))
        )
    if _NAME.match(word.text):
        if "mod" in word.text:
            return before or (after and left is not None and left.text.isdigit())
        # "log b" is set with a thin space, "of rank k" with that of the sentence.
        thin = after and right.box.x0 - word.box.x1 < 0.25 * line.size
        return thin or (before and OPERATOR.search(left.text[-1:]) is not None)
    if _QUOTE.match(word.text):
        return False
    return bool(touches and len(word.text) <= 2 and not word.text.isalpha())


def _lowered(word: Word, base: Word) -> bool:
    return (
        word.size < 0.85 * base.size
        and word.y > base.y + 0.05 * base.size
        and word.box.x0 - base.box.x1 < 0.12 * base.size
    )


def _without_stop(word: Word) -> list[Word]:
    """The comma or full stop after a formula belongs to the sentence, whatever its font."""
    if not word.formula or word.unreadable or not _STOP.match(word.text[-1:]):
        return [word]
    if word.glyphs[-1].font.math and word.text[-1] not in ",.;":
        return [word]  # In a mathematical font "!" is a factorial, if not an arrow.
    stop = replace(word, glyphs=word.glyphs[-1:], formula=False)
    if len(word.glyphs) == 1:
        return [stop]
    return [replace(word, glyphs=word.glyphs[:-1]), stop]
