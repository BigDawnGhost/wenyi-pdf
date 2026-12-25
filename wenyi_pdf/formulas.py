"""Find out where a formula in running text begins and ends.

The layout model sees most inline formulas, and mathematical fonts give nearly all of them away.
Neither knows that the "= 1" set in the text font belongs to the "q" before it, or that the comma
after it belongs to the sentence.
"""

from __future__ import annotations

import re

from .text import Line, Word

_STOP = re.compile(r"^[,.;:!?，。；：、]$")
OPERATOR = re.compile(r"[=<>≤≥≠≈≃≅∼≡∝∈∉∋⊂⊃⊆⊇∪∩∖+−±∓×·∘∗⊗⊕∧∨¬→←↔↦⇒⇔↪↓↑∣|/∂∇√∞∑∏∫⌊⌋⌈⌉⟨⟩{}]")
_PLAIN = re.compile(r"^[\d.,()\[\]{}|/=+\-−–×·<>≤≥≡∈∼'′!*:]+$")
_NAME = re.compile(
    r"^[(\[]*(?:arccos|arcsin|arctan|arg|cos|cosh|cot|deg|det|dim|div|exp|gcd|hom|im|inf|ker|lcm|lim|"
    r"liminf|limsup|ln|log|max|min|mod|ord|Pr|rank|rk|sgn|sin|sinh|sup|tan|tanh|tr|vol|"
    r"Aut|End|Ext|Gal|GL|Hom|Im|Ind|Re|Res|SL|SO|Sp|Spec|SU|Sym|Tr)[\d()\[\]|]*$"
)
_NOTE = re.compile(r"^(?:\d{1,3}(?:[,–-]\d{1,3})*|[*†‡§¶]+)$")


def mark_formulas(lines: list[Line]) -> list[Line]:
    """Settle for every word whether it is part of a formula."""
    if not any(word.formula for line in lines for word in line.words):
        return lines
    return [_mark(line) for line in lines]


def _mark(line: Line) -> Line:
    if not any(word.formula for word in line.words):
        return line
    words = [part for word in line.words for part in _without_stop(word)]
    changed = True
    while changed:
        changed = False
        for index, word in enumerate(words):
            if word.formula or _STOP.match(word.text):
                continue
            left = words[index - 1] if index else None
            right = words[index + 1] if index + 1 < len(words) else None
            if _joins(word, left, right, line):
                word.formula = changed = True
    _bind_stops(words, line)
    _free_words(words, line)
    return Line(words)


def _bind_stops(words: list[Word], line: Line) -> None:
    """A comma belongs to the formula inside brackets, and where no word space follows it."""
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
            text = "".join(before)
            inside = sum(map(text.count, "([{⟨")) > sum(map(text.count, ")]}⟩"))
            tight = all(
                right.box.x0 - left.box.x1 < 0.22 * line.size
                for left, right in zip(words[start:end], words[start + 1 : end + 1])
            )
            if inside or tight:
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
    if not level or word.font.math or not word.text.isalpha() or word.text == "mod":
        return False
    return len(word.text) > 1 or word.text in "aAI"


def _joins(word: Word, left: Word | None, right: Word | None, line: Line) -> bool:
    before = left is not None and left.formula and word.box.x0 - left.box.x1 < 0.8 * line.size
    after = right is not None and right.formula and right.box.x0 - word.box.x1 < 0.8 * line.size
    if not before and not after:
        return False
    touches = (before and word.box.x0 - left.box.x1 < 0.12 * line.size) or (
        after and right.box.x0 - word.box.x1 < 0.12 * line.size
    )
    raised = word.size < 0.85 * line.size and abs(word.y - line.y) > 0.05 * line.size
    if after and word.text.isalpha() and _lowered(right, word):
        return True  # What a lowered formula hangs on is its other half: "rd" with an E.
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
    stop = Word(word.glyphs[-1:], False, word.underline, word.link)
    if len(word.glyphs) == 1:
        return [stop]
    return [Word(word.glyphs[:-1], True, word.underline, word.link), stop]
