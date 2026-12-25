"""Turn blocks into Wenyi units: plain text, spans for styles and links, objects for formulas."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

import wenyi_core as wy

from ..page.blocks import Block, Look, PageLayout
from ..page.geometry import Box, union
from ..page.paragraph import Object, Paragraph
from ..page.problems import STRICT, Problems
from ..page.text import Line, Word, framed, has_space, is_wide, raised
from .data import CODE
from .formulas import OPERATOR
from .roles import TRANSLATED

_NOTE = re.compile(r"^(?:\d{1,3}(?:[,–-]\d{1,3})*|[*†‡§¶]+|[a-z])$")
_RAISED = str.maketrans("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ")
_LOWERED = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
_LETTER = re.compile(r"[^\W\d_]")
_RELATION = re.compile(r"[=<>≤≥≡≍≈≃≅∼∝∈⊂⊆→↦⇒⇔↪]$")
_SUM = re.compile(r"[+\-−±∓]$")


def paragraphs_of(pages: Iterable[PageLayout], problems: Problems = STRICT) -> list[Paragraph]:
    pages = list(pages)
    vocabulary = problems.attempt("words of the document", _vocabulary, pages, default=Counter())
    found: list[Paragraph] = []
    heads: dict[tuple[str, str], Paragraph] = {}
    for page in pages:
        for index, block in enumerate(page.blocks):
            if block.role not in TRANSLATED or block.before is not None:
                continue
            chain = [block]
            while chain[-1].after is not None:
                chain.append(chain[-1].after)
            name = f"{page.index + 1}.{index}"
            rich = problems.attempt(
                f"text {name}, left as it is", _rich, chain, name, vocabulary, default=None
            )
            if rich is None:
                continue
            text, objects, look, whole = rich
            if not _LETTER.search(text.text) or CODE.match(text.text):
                continue
            if block.role in ("header", "footer"):
                key = (block.role, text.text)
                if key in heads:
                    heads[key].places.append(chain)
                    continue
            group = "text" if block.table is None else f"table {page.index + 1}.{block.table}"
            unit = wy.Unit(text, {"page": page.index + 1}, id=name, group=group, role=block.role)
            apart = problems.attempt(f"bars of text {name}", _apart, chain, default=0.0)
            paragraph = Paragraph(unit, look, block.role, [chain], whole, objects, apart)
            found.append(paragraph)
            if block.role in ("header", "footer"):
                heads[block.role, text.text] = paragraph
    return found


def _apart(chain: list[Block]) -> float:
    """How far words keep from the bars drawn between them. Behind it may stand an icon."""
    gaps = [
        (right.box.x0 - bar.box.x1) / line.size
        for block in chain
        for line in block.lines
        for bar, right in zip(line.words, line.words[1:])
        if bar.bar is not None
    ]
    return round(min(gaps, default=0.0), 2)


def _vocabulary(pages: list[PageLayout]) -> Counter[str]:
    """Count the words that are written whole somewhere, to judge hyphens at line ends."""
    words: Counter[str] = Counter()
    for page in pages:
        for block in page.blocks:
            for line in block.lines:
                tokens = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*-?", line.text.casefold())
                words.update(token for token in tokens if not token.endswith("-"))
                for token in tokens:
                    if "-" in token.strip("-"):
                        words.update(token.strip("-").split("-"))
    return words


def _rich(
    chain: list[Block], name: str, vocabulary: Counter[str]
) -> tuple[wy.RichText, dict[str, list[Object]], Look, dict[str, Any]]:
    base = Block(chain[0].role, [line for block in chain for line in block.lines], 0).look
    words = [word for block in chain for word in block.words if not word.formula]
    # A contents entry is one link from end to end; that is no style of single words.
    whole: dict[str, Any] = {}
    if len({block.page for block in chain}) == 1 and words and words[0].link is not None:
        if all(word.link == words[0].link for word in words):
            whole["link"] = f"{chain[0].page + 1}/{words[0].link}"
    if words and all(word.underline for word in words):
        whole["underline"] = True
    objects: dict[str, list[Object]] = {}
    pieces: list[tuple[str, dict[str, Any], Any]] = []  # Text, style, object.

    def add(text: str, style: dict[str, Any]) -> None:
        if pieces and pieces[-1][2] is None and pieces[-1][1] == style:
            pieces[-1] = (pieces[-1][0] + text, style, None)
        elif text:
            pieces.append((text, style, None))

    previous: Word | None = None
    for block in chain:
        if block.shown:
            hint = " ".join(formula.text for formula in block.shown).replace("\ufffd", "?")
            pieces.append(("", {}, ({"shown": True}, hint[:60], False)))
            previous = None
        for line in block.lines:
            for words, formula in _formula_runs(line):
                first = words[0]
                style = {} if formula else _style(first, base, block.page)
                style = {key: value for key, value in style.items() if whole.get(key) != value}
                if formula and previous is not None and _continues(pieces, previous, line, words):
                    parts = objects[pieces[-1][2][0]["object"]]
                    parts += _parts(words, line, f"{parts[0].id}.{len(parts)}", block.page, 0.28)
                    previous = words[-1]
                    continue
                if previous is not None:
                    _separate(pieces, add, previous, first, line, style, vocabulary)
                if formula:
                    key = f"{name}/{len(objects)}"
                    objects[key] = _parts(words, line, key, block.page)
                    hint = "".join(word.text for word in words).replace("\ufffd", "?")
                    pieces.append(("", {}, ({"object": key}, hint, False)))
                else:
                    _add_word(pieces, add, first, line, style)
                previous = words[-1]
    builder = wy.RichTextBuilder()
    for text, style, item in pieces:
        if style:
            builder.open(style)
        if item is not None:
            data, hint, note = item
            builder.placeholder(data, hint=hint, note=note)
        else:
            builder.text(text)
        if style:
            builder.close()
    return builder.build(), objects, base, whole


def _continues(pieces: list[Any], previous: Word, line: Line, words: list[Word]) -> bool:
    """Whether a formula goes on from the line above: it broke off next to an operator."""
    item = pieces[-1][2] if pieces else None
    return (
        words[0] is line.words[0]
        and item is not None
        and "object" in item[0]
        and bool(OPERATOR.search(previous.text[-1:]) or OPERATOR.match(words[0].text))
    )


def _parts(words: list[Word], line: Line, name: str, page: int, gap: float = 0.0) -> list[Object]:
    """A long formula in pieces, which may stand on two lines: a list breaks behind its commas,
    and what is still long behind "=" or "+" outside of brackets.
    """
    runs = [
        piece
        for item in _pieces(words, line, lambda run, after: run[-1].text[-1] in ",;" and after)
        for piece in _pieces(
            item,
            line,
            lambda run, after: (
                _RELATION.search(run[-1].text) or (_SUM.search(run[-1].text) and len(run) > 1)
            ),
        )
    ]
    parts = []
    for number, run in enumerate(runs):
        glyphs = [glyph for word in run for glyph in word.glyphs]
        box = union(word.box for word in run)
        space = (box.x0 - parts[-1].box.x1) / line.size if parts else gap
        # A minus or an exponent alone keeps its height over the baseline.
        box = Box(box.x0, box.y0, box.x1, max(box.y1, line.y))
        key = f"{name}/{number}" if number else name
        parts.append(Object(key, page, glyphs, box, line.y, line.size, space))
    return parts


def _pieces(
    words: list[Word], line: Line, may_break: Callable[[list[Word], bool], Any]
) -> list[list[Word]]:
    """Cut a long formula where ``may_break`` says so of the words before and a space after.

    A sign at the beginning of a piece belongs to what follows it.
    """
    if words[-1].box.x1 - words[0].box.x0 <= 7 * line.size:
        return [words]
    runs: list[list[Word]] = [[]]
    depth = 0
    for word, following in zip(words, [*words[1:], None]):
        runs[-1].append(word)
        depth += sum(map(word.text.count, "([{⟨")) - sum(map(word.text.count, ")]}⟩"))
        level = word.size > 0.85 * line.size and abs(word.y - line.y) < 0.1 * line.size
        if depth or not level or following is None:  # Not within an exponent.
            continue
        if may_break(runs[-1], has_space(word, following)):
            runs.append([])
    return runs


def _formula_runs(line: Line) -> Iterable[tuple[list[Word], bool]]:
    run: list[Word] = []
    for word in line.words:
        if word.formula:
            wide = run and word.box.x0 - run[-1].box.x1 > 1.2 * line.size
            if wide and not framed(run[-1], word):
                yield run, True
                run = []
            run.append(word)
            continue
        if run:
            yield run, True
            run = []
        yield [word], False
    if run:
        yield run, True


def _style(word: Word, base: Look, page: int) -> dict[str, Any]:
    """How the word differs from its paragraph, as plain data."""
    style: dict[str, Any] = {}
    if len(word.text) == 1 and word.text in ",.;:" and word.link is None:
        return style  # Too small to look like anything; formulas lend it their font.
    if word.font.bold != base.font.bold:
        style["bold"] = word.font.bold
    if word.font.italic != base.font.italic:
        style["italic"] = word.font.italic
    if word.color != base.color:
        style["color"] = word.color
    if word.underline:
        style["underline"] = True
    if word.link is not None:
        style["link"] = f"{page + 1}/{word.link}"  # The annotation's place in the document.
    return style


def _add_word(pieces: list[Any], add: Any, word: Word, line: Line, style: dict[str, Any]) -> None:
    lift = raised(word, line)
    before = pieces[-1][0] if pieces and pieces[-1][2] is None else ""
    if lift == 1 and _NOTE.match(word.text) and _marks_note(before, word.text):
        if before.endswith(" "):
            pieces[-1] = (before[:-1], *pieces[-1][1:])
        pieces.append(("", {}, ({"note": word.text}, word.text, True)))
    elif lift and all(char in (_RAISED if lift > 0 else _LOWERED) for char in map(ord, word.text)):
        add(word.text.translate(_RAISED if lift > 0 else _LOWERED), style)
    elif lift and not re.fullmatch(r"st|nd|rd|th", word.text):
        add(word.text, {**style, "raised": lift})
    else:
        add(word.text, style)


def _marks_note(before: str, mark: str) -> bool:
    """A raised number after a word or a stop is a note; after a digit or unit it is a power."""
    last = re.search(r"(\S+)\s?$", before)
    if last is None:
        return False
    word = last.group(1)
    if not mark[0].isdigit():
        return not mark.isalpha() or len(word) > 2
    return not (word[-1].isdigit() or re.search(r"(?:^|[^\w])[a-zA-Zµ]{1,2}$", word))


def _separate(
    pieces: list[Any],
    add: Any,
    left: Word,
    right: Word,
    line: Line,
    style: dict[str, Any],
    vocabulary: Counter[str],
) -> None:
    """Write what stands between two words: a space, nothing, or the end of a hyphen."""
    text, own, item = pieces[-1] if pieces else ("", {}, None)
    if right is not line.words[0]:
        if has_space(left, right):
            add(" ", own if item is None and own == style else {})
        return
    if is_wide(left.text[-1:]) or is_wide(right.text[:1]):
        return
    if item is None and re.search(r"[^\W\d_][-\u2010\u00ad]$", text) and right.text[:1].islower():
        head = re.search(r"([^\W\d_]+)[-\u2010\u00ad]$", text).group(1).casefold()
        tail = re.match(r"[^\W\d_]*", right.text).group().casefold()
        if text[-1] == "\u00ad" or not _keeps_hyphen(head, tail, vocabulary):
            pieces[-1] = (text[:-1], own, None)
        return
    if text.endswith(("\u2014", "/")) or (text.endswith("-") and item is None):
        return
    add(" ", own if item is None and own == style else {})


def _keeps_hyphen(head: str, tail: str, vocabulary: Counter[str]) -> bool:
    whole, hyphened = vocabulary[head + tail], vocabulary[f"{head}-{tail}"]
    if whole or hyphened:
        return hyphened > whole
    # Neither form is in the document: two whole words are more likely a compound.
    return bool(vocabulary[head] and vocabulary[tail] and len(head) > 1 and len(tail) > 2)
