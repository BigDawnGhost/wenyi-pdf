"""Change a page in place: cut single glyphs out of it and lay new text over it.

Every operation that does not print a removed glyph is written back as it was read. A removed
glyph leaves a movement of the same length behind, so nothing after it shifts.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator, String

from .read import Glyph, Matrix, Page, Rule, StreamPath

SHOW = {"Tj", "TJ", "'", '"'}
_PATH = {"m", "l", "c", "v", "y", "h", "re", "W", "W*"}
_MARKED = {"BMC", "BDC", "EMC", "MP", "DP"}
_STATE = set("Tf Tc Tw Tz TL Ts Tr g G rg RG k K cs CS sc SC scn SCN w J j M d ri i".split())
PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*"}


class StreamMismatch(ValueError):
    """The stream does not hold the operations that were read; the page must stay as it is."""


def remove(
    pdf: pikepdf.Pdf,
    page: pikepdf.Page,
    read: Page,
    glyphs: Iterable[Glyph],
    rules: Iterable[Rule] = (),
) -> None:
    """Cut ``glyphs`` and ``rules`` out of ``page``.

    A form is copied before it changes: other pages, or this one, may show it elsewhere.
    Nothing is written unless every stream holds exactly the operations that were read.
    """
    cuts: dict[StreamPath, dict[int, list[Glyph]]] = defaultdict(lambda: defaultdict(list))
    paints: dict[StreamPath, set[int]] = defaultdict(set)
    for glyph in glyphs:
        cuts[glyph.stream][glyph.op].append(glyph)
    for rule in rules:
        if rule.alone:
            paints[rule.stream].add(rule.paint)
    changed = {path[:depth] for path in [*cuts, *paints] for depth in range(len(path) + 1)}
    if not changed:
        return
    forms = Dictionary(page_resources(page.obj).get("/XObject", {})) if len(changed) > 1 else None

    def edit(owner: Any, path: StreamPath, forms: Any) -> bytes:
        kept: list[Any] = []
        marks: list[int] = []  # Positions of the open marked-content operators.
        shows = draws = painted = 0
        for instruction in pikepdf.parse_content_stream(owner):
            name = str(instruction.operator)
            if name in ("BMC", "BDC"):
                marks.append(len(kept))
            elif name == "EMC" and marks:
                marks.pop()
            elif name in PAINT:
                painted += 1
                if painted - 1 in paints.get(path, ()):
                    instruction = ([], Operator("n"))
            elif name == "Do":
                child = (*path, draws)
                draws += 1
                if child in changed:
                    copy = _changed_form(pdf, forms[instruction.operands[0]], child, edit)
                    fresh = Name(f"/WenyiForm{len(forms)}")
                    forms[fresh] = copy
                    instruction = ([fresh], instruction.operator)
            elif name in SHOW:
                removed = cuts[path].get(shows) if path in cuts else None
                shows += 1
                if removed:
                    for mark in marks:
                        kept[mark] = _without_actual_text(kept[mark])
                    kept.extend(_cut(name, list(instruction.operands), removed))
                    continue
            kept.append(instruction)
        for kind, count, expected in (
            ("show", shows, read.shows.get(path, 0)),
            ("painting", painted, read.paints.get(path, 0)),
        ):
            if count != expected:
                raise StreamMismatch(f"{count} {kind} operations in a stream, {expected} were read")
        return pikepdf.unparse_content_stream(kept)

    data = edit(page, (), forms)
    if forms is not None:
        resources = Dictionary(page_resources(page.obj))
        resources.XObject = forms
        page.obj.Resources = resources
    page.obj.Contents = pdf.make_stream(data)


def isolate(
    page: pikepdf.Page, read: Page, groups: list[tuple[list[Glyph], list[Rule]]]
) -> list[bytes]:
    """For every group of glyphs and rules, the instructions that print it and nothing else.

    Copying the page and hiding the rest would look the same, but every copy would hold the
    hidden words too, and a reader would find them when searching or copying.
    """
    wanted: list[dict[int, set[int]]] = []
    bars: list[set[int]] = []
    of_op: dict[int, list[Glyph]] = defaultdict(list)
    for glyph in read.glyphs:
        if glyph.stream == ():
            of_op[glyph.op].append(glyph)
    for glyphs, rules in groups:
        ops: dict[int, set[int]] = defaultdict(set)
        for glyph in glyphs:
            ops[glyph.op].add(id(glyph))
        wanted.append(ops)
        bars.append({rule.paint for rule in rules})
    outputs: list[list[Any]] = [[] for _ in groups]
    opened: list[list[int]] = [[] for _ in groups]  # Where each open q begins, or -1 once used.
    texts = [-1] * len(groups)  # Where the open text object begins, if it is still empty.
    moves: list[list[Any]] = [[] for _ in groups]
    shape: list[Any] = []
    clips = False
    shows = painted = 0

    def used(number: int) -> None:
        opened[number] = [-1] * len(opened[number])

    for instruction in pikepdf.parse_content_stream(page):
        name = str(instruction.operator)
        if name in _MARKED or name in ("Do", "sh", "INLINE IMAGE", "BI"):
            continue
        if name in _PATH:
            shape.append(instruction)
            clips |= name in ("W", "W*")
            continue
        if name in PAINT or name == "n":
            for number, output in enumerate(outputs):
                if name in PAINT and painted in bars[number]:
                    output += [*shape, instruction]
                    used(number)
                elif clips:
                    output += [*shape, ([], Operator("n"))]
            painted += name in PAINT
            shape, clips = [], False
            continue
        if name in SHOW:
            glyphs = of_op.get(shows, [])
            for number, output in enumerate(outputs):
                kept = wanted[number].get(shows, ())
                if texts[number] >= 0 and not kept:
                    moves[number].append((name, instruction, glyphs))
                    continue
                if kept:
                    output += _moved(moves[number])
                    moves[number], texts[number] = [], -1
                    used(number)
                removed = [glyph for glyph in glyphs if id(glyph) not in kept]
                output += _cut(name, list(instruction.operands), removed)
            shows += 1
            continue
        for number, output in enumerate(outputs):
            if name == "q":
                opened[number].append(len(output))
                output.append(instruction)
            elif name == "Q" and opened[number]:
                start = opened[number].pop()
                if start >= 0:
                    del output[start:]  # Nothing was printed in between.
                else:
                    output.append(instruction)
            elif name == "BT":
                texts[number], moves[number] = len(output), []
                output.append(instruction)
            elif name == "ET" and texts[number] >= 0:
                del output[texts[number]]
                texts[number] = -1
            elif texts[number] >= 0 and name in ("Td", "TD", "Tm", "T*"):
                if name == "TD":
                    leading = -Decimal(str(instruction.operands[1]))
                    output.append(([leading], Operator("TL")))
                moves[number].append((name, instruction, None))
            elif name in _STATE:
                _set(output, name, instruction)
            else:
                output.append(instruction)
    for what, count, expected in (
        ("show", shows, read.shows.get((), 0)),
        ("painting", painted, read.paints.get((), 0)),
    ):
        if count != expected:
            raise StreamMismatch(f"{count} {what} operations in a stream, {expected} were read")
    return [pikepdf.unparse_content_stream(output) for output in outputs]


def _set(output: list[Any], name: str, instruction: Any) -> None:
    """Add a setting, and drop the same one before it if nothing made use of that."""
    for index in range(len(output) - 1, -1, -1):
        other = str(output[index].operator) if hasattr(output[index], "operator") else ""
        if other not in _STATE:
            break
        if other == name:
            del output[index]
            break
    output.append(instruction)


def _moved(steps: list[Any]) -> Iterable[Any]:
    """Only where the pen stands matters of what came before the first wanted glyph."""
    last = max((i for i, step in enumerate(steps) if step[0] == "Tm"), default=0)
    for name, instruction, glyphs in steps[last:]:
        if glyphs is None:
            yield instruction
        else:
            yield from _cut(name, list(instruction.operands), glyphs)


def _changed_form(pdf: pikepdf.Pdf, form: Any, path: StreamPath, edit: Any) -> Any:
    entries = {
        key: value
        for key, value in form.items()
        if key not in ("/Length", "/Filter", "/DecodeParms")
    }
    resources = Dictionary(form.get("/Resources", {}))
    forms = Dictionary(resources.get("/XObject", {}))
    data = edit(form, path, forms)
    if len(forms):
        resources.XObject = forms
    entries["/Resources"] = resources
    return pdf.make_stream(data, entries)


def page_resources(owner: Any) -> Any:
    """The resources of a page, which may be inherited from its parents."""
    node = owner
    while node is not None:
        if "/Resources" in node:
            return node.Resources
        node = node.get("/Parent")
    return Dictionary()


def _without_actual_text(instruction: Any) -> Any:
    """A replacement text for the old words must not outlive them."""
    operands = list(instruction.operands)
    if len(operands) == 2 and isinstance(operands[1], Dictionary) and "/ActualText" in operands[1]:
        entries = {key: value for key, value in operands[1].items() if key != "/ActualText"}
        return ([operands[0], Dictionary(entries)], instruction.operator)
    return instruction


def _cut(name: str, operands: list[Any], removed: list[Glyph]) -> Iterable[Any]:
    if name == '"':
        yield ([operands[0]], Operator("Tw"))
        yield ([operands[1]], Operator("Tc"))
    if name in ("'", '"'):
        yield ([], Operator("T*"))
    pieces = list(operands[-1]) if name == "TJ" else [operands[-1]]
    cuts: dict[int, list[Glyph]] = defaultdict(list)
    for glyph in removed:
        cuts[glyph.piece].append(glyph)
    result = Array()
    pending = 0.0

    def flush() -> None:
        nonlocal pending
        if pending:
            result.append(Decimal(f"{pending:.3f}"))
            pending = 0.0

    for index, piece in enumerate(pieces):
        if not isinstance(piece, String):
            pending += float(piece)
            continue
        data = bytes(piece)
        position = 0
        glyphs = cuts.get(index, ())
        if any(glyph.code is None for glyph in glyphs):
            # Codes of unknown length: the caller removes such a string whole or not at all.
            pending += sum(glyph.advance for glyph in glyphs)
            continue
        for glyph in sorted(glyphs, key=lambda item: item.code):
            start, end = glyph.code
            if data[position:start]:
                flush()
                result.append(String(data[position:start]))
            pending += glyph.advance
            position = end
        if data[position:]:
            flush()
            result.append(String(data[position:]))
    flush()
    if len(result):
        yield ([result], Operator("TJ"))


def overlay(pdf: pikepdf.Pdf, page: pikepdf.Page, read: Page, layer: pikepdf.Page) -> None:
    """Draw ``layer``, a page of the displayed size, over ``page``."""
    form = pdf.copy_foreign(layer.as_form_xobject())
    name = page.add_resource(form, Name.XObject, prefix="WenyiText")
    a, b, c, d, e, f = inverse(read.matrix)
    # The old content may leave its own transformation behind; close it off.
    page.contents_add(b"q\n", prepend=True)
    numbers = " ".join(f"{value:.6f}" for value in (a, b, c, d, e, f))
    page.contents_add(f"\nQ\nq {numbers} cm {name} Do Q\n".encode())


def inverse(matrix: Matrix) -> Matrix:
    a, b, c, d, e, f = matrix
    scale = a * d - b * c
    return (
        d / scale,
        -b / scale,
        -c / scale,
        a / scale,
        (c * f - d * e) / scale,
        (b * e - a * f) / scale,
    )
