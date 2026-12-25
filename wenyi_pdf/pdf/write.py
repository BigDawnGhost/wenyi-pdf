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

from ..page.glyphs import Glyph, Matrix, Page, StreamPath, Stroke

SHOW = {"Tj", "TJ", "'", '"'}
_PATH = {"m", "l", "c", "v", "y", "h", "re", "W", "W*"}
_MARKED = {"BMC", "BDC", "EMC", "MP", "DP"}
_STATE = set("Tf Tc Tw Tz TL Ts Tr g G rg RG k K cs CS sc SC scn SCN w J j M d ri i gs".split())
_IMAGE = "INLINE IMAGE"
PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", _IMAGE}


class StreamMismatch(ValueError):
    """The stream does not hold the operations that were read; the page must stay as it is."""


def remove(
    pdf: pikepdf.Pdf,
    page: pikepdf.Page,
    read: Page,
    glyphs: Iterable[Glyph],
    strokes: Iterable[Stroke] = (),
) -> None:
    """Cut ``glyphs`` and ``strokes`` out of ``page``.

    A form is copied before it changes: other pages, or this one, may show it elsewhere.
    Nothing is written unless every stream holds exactly the operations that were read.
    """
    cuts: dict[StreamPath, dict[int, list[Glyph]]] = defaultdict(lambda: defaultdict(list))
    paints: dict[StreamPath, set[int]] = defaultdict(set)
    for glyph in glyphs:
        cuts[glyph.stream][glyph.op].append(glyph)
    for stroke in strokes:
        if stroke.alone:
            paints[stroke.stream].add(stroke.paint)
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
                    if name == _IMAGE:
                        continue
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
    pdf: pikepdf.Pdf,
    page: pikepdf.Page,
    read: Page,
    groups: list[tuple[list[Glyph], list[Stroke]]],
) -> list[tuple[bytes, Any]]:
    """For every group of glyphs and strokes, a content that prints it and nothing else.

    Copying the page and hiding the rest would look the same, but every copy would hold the
    hidden words too, and a reader would find them when searching or copying. It would also have
    to work through the whole page once for every formula; the same goes for settings that are
    copied without need, of which some pages have thousands.
    """
    inherited = page_resources(page.obj)
    contents = [b""] * len(groups)
    forms: list[dict[str, Any]] = [{} for _ in groups]
    streams = sorted({item.stream for group in groups for items in group for item in items})
    for path in streams:
        numbers, drawings = [], []
        for number, (glyphs, strokes) in enumerate(groups):
            drawing = _Drawing(
                [glyph for glyph in glyphs if glyph.stream == path],
                [stroke for stroke in strokes if stroke.stream == path],
            )
            if drawing.left:
                numbers.append(number)
                drawings.append(drawing)
        owners = _owners(page, path)
        _draw(owners[-1], read, path, drawings)
        data = [drawing.content() for drawing in drawings]
        inner: list[Any] = [None] * len(data)
        for depth in range(len(path), 0, -1):  # From the innermost form outwards.
            around = _Drawing(form=path[depth - 1])
            _draw(owners[depth - 1], read, path[: depth - 1], [around])
            for index in range(len(data)):
                entries = _form_entries(owners[depth])
                entries["/Resources"] = _with_form(
                    entries.get("/Resources", inherited), inner[index]
                )
                inner[index] = pdf.make_stream(data[index], entries)
                data[index] = around.content()
        for number, content, form in zip(numbers, data, inner):
            if form is not None:
                name = f"{_INNER}{len(forms[number])}"
                forms[number][name] = form
                content = content.replace(_INNER.encode() + b" Do", name.encode() + b" Do")
            contents[number] += b"q\n" + content + b"\nQ\n"
    plain = pdf.make_indirect(Dictionary(inherited))
    results = []
    for content, own in zip(contents, forms):
        resources = plain
        if own:
            resources = Dictionary(inherited)
            resources.XObject = Dictionary(own)
        results.append((content, resources))
    return results


_INNER = "/WenyiInner"


class _Pen:
    """Where the next letter goes, told in one step however long the way there was."""

    def __init__(self) -> None:
        self.size = self.scale = 1.0
        self.leading = Decimal(0)
        self.saved: list[tuple[float, float, Decimal]] = []
        self.begin()

    def begin(self) -> None:
        self.matrix: Any = None
        self.right = self.down = Decimal(0)  # Where the line begins.
        self.along = 0.0  # How far the letters of the line have come.

    def set(self, name: str, operands: Any) -> None:
        if name == "Tf":
            self.size = float(operands[1])
        elif name == "Tz":
            self.scale = float(operands[0]) / 100
        elif name == "TL":
            self.leading = Decimal(str(operands[0]))

    def step(self, right: Any, down: Any) -> None:
        self.right += Decimal(str(right))
        self.down += Decimal(str(down))
        self.along = 0.0

    def follow(self, name: str, operands: Any) -> None:
        if name == "q":
            self.saved.append((self.size, self.scale, self.leading))
        elif name == "Q" and self.saved:
            self.size, self.scale, self.leading = self.saved.pop()
        elif name == "Tm":
            self.begin()
            self.matrix = (list(operands), Operator("Tm"))
        elif name == "Td":
            self.step(*operands)
        elif name == "T*":
            self.step(0, -self.leading)

    def advance(self, pieces: list[Any], glyphs: list[Glyph]) -> None:
        numbers = sum(float(piece) for piece in pieces if not isinstance(piece, String))
        moved = numbers + sum(glyph.advance for glyph in glyphs)
        self.along += moved * self.size * self.scale

    def place(self) -> Iterable[Any]:
        if self.matrix is not None:
            yield self.matrix
        if self.right or self.down:
            yield ([self.right, self.down], Operator("Td"))

    @property
    def ahead(self) -> float:
        """The way from the beginning of the line, as a number for ``TJ``."""
        unit = self.size * self.scale
        return self.along / unit if unit else 0.0


class _Drawing:
    """The instructions of one stream that print some glyphs and strokes, or one of its forms."""

    def __init__(
        self,
        glyphs: Iterable[Glyph] = (),
        strokes: Iterable[Stroke] = (),
        form: int | None = None,
    ) -> None:
        self.shows: dict[int, set[int]] = defaultdict(set)
        for glyph in glyphs:
            self.shows[glyph.op].add(id(glyph))
        self.paints = {stroke.paint for stroke in strokes}
        self.form = form
        self.left = len(self.shows) + len(self.paints) + (form is not None)  # Not printed yet.
        self.output: list[Any] = []
        self.opened: list[int] = []  # Where each open q begins, or -1 once used.

    def content(self) -> bytes:
        return pikepdf.unparse_content_stream(self.output)

    def print(self, instructions: Iterable[Any]) -> None:
        """Add something wanted. After the last of it, nothing else of the stream matters."""
        self.output += instructions
        self.opened = [-1] * len(self.opened)
        self.left -= 1
        if not self.left:
            self.output += [([], Operator("Q"))] * len(self.opened)

    def show(self, number: int, pieces: list[Any], glyphs: list[Glyph], pen: _Pen) -> None:
        kept = self.shows.get(number)
        if kept:
            others = [glyph for glyph in glyphs if id(glyph) not in kept]
            printed = _cut("TJ", [pieces], others, pen.ahead)
            self.print([([], Operator("BT")), *pen.place(), *printed, ([], Operator("ET"))])

    def set(self, name: str, instruction: Any) -> None:
        """Add a setting, and drop the same one before it if nothing made use of that."""
        key = _setting(name, instruction)
        for index in range(len(self.output) - 1, -1, -1):
            other = _name(self.output[index])
            if other not in _STATE:
                break
            if _setting(other, self.output[index]) == key:
                del self.output[index]
                break
        self.output.append(instruction)

    def structure(self, name: str, instruction: Any) -> None:
        if name == "q":
            self.opened.append(len(self.output))
        elif name == "Q":
            if not self.opened:
                return  # One too many; readers ignore it, too.
            start = self.opened.pop()
            if start >= 0:
                del self.output[start:]  # Nothing was printed in between.
                return
        self.output.append(instruction)


def _draw(owner: Any, read: Page, path: StreamPath, drawings: list[_Drawing]) -> None:
    """Go through a stream once and let every drawing take what it needs."""
    of_op: dict[int, list[Glyph]] = defaultdict(list)
    for glyph in read.glyphs:
        if glyph.stream == path:
            of_op[glyph.op].append(glyph)
    shape: list[Any] = []
    clips = False
    pen = _Pen()
    shows = painted = draws = 0
    for name, instruction in _plain(pikepdf.parse_content_stream(owner)):
        waiting = [drawing for drawing in drawings if drawing.left]
        if name == "Do":
            for drawing in waiting:
                if drawing.form == draws:
                    drawing.print([([Name(_INNER)], instruction.operator)])
            draws += 1
        elif name in _MARKED or name == "sh":
            continue
        elif name in _PATH:
            shape.append(instruction)
            clips |= name in ("W", "W*")
        elif name in PAINT or name == "n":
            for drawing in waiting:
                if name in PAINT and painted in drawing.paints:
                    drawing.print([*shape, instruction])
                elif clips:
                    drawing.output += [*shape, ([], Operator("n"))]
            painted += name in PAINT
            shape, clips = [], False
        elif name == "TJ":
            pieces, glyphs = list(instruction[0][0]), of_op.get(shows, [])
            for drawing in waiting:
                drawing.show(shows, pieces, glyphs, pen)
            pen.advance(pieces, glyphs)
            shows += 1
        elif name == "BT":
            pen.begin()
        elif name in _STATE:
            pen.set(name, _operands(instruction))
            for drawing in waiting:
                drawing.set(name, instruction)
        elif name not in ("Td", "Tm", "T*", "ET"):
            pen.follow(name, ())
            for drawing in waiting:
                drawing.structure(name, instruction)
        else:
            pen.follow(name, _operands(instruction))
    for what, count, expected in (
        ("show", shows, read.shows.get(path, 0)),
        ("painting", painted, read.paints.get(path, 0)),
    ):
        if count != expected:
            raise StreamMismatch(f"{count} {what} operations in a stream, {expected} were read")


def _plain(instructions: Iterable[Any]) -> Iterable[tuple[str, Any]]:
    """Name the instructions, and take apart those that do several things at once."""
    for instruction in instructions:
        name, operands = str(instruction.operator), instruction.operands
        if name == '"':
            yield "Tw", ([operands[0]], Operator("Tw"))
            yield "Tc", ([operands[1]], Operator("Tc"))
        if name in ("'", '"'):
            yield "T*", ([], Operator("T*"))
        if name in SHOW:
            pieces = operands[-1] if name == "TJ" else Array([operands[-1]])
            yield "TJ", ([pieces], Operator("TJ"))
        elif name == "TD":
            yield "TL", ([-Decimal(str(operands[1]))], Operator("TL"))
            yield "Td", (list(operands), Operator("Td"))
        else:
            yield name, instruction


def _owners(page: pikepdf.Page, path: StreamPath) -> list[Any]:
    """The page and the forms on the way to a stream."""
    owners: list[Any] = [page]
    resources = page_resources(page.obj)
    for wanted in path:
        drawn = (i for i in pikepdf.parse_content_stream(owners[-1]) if str(i.operator) == "Do")
        name = next((i.operands[0] for number, i in enumerate(drawn) if number == wanted), None)
        if name is None or name not in resources.get("/XObject", {}):
            raise StreamMismatch(f"form {wanted} of a stream is not there")
        owners.append(resources.XObject[name])
        resources = owners[-1].get("/Resources", resources)
    return owners


def _with_form(resources: Any, form: Any) -> Any:
    """Resources whose only form is the given one, if there is one."""
    if form is None:
        return resources
    changed = Dictionary(resources)
    changed.XObject = Dictionary({_INNER: form})
    return changed


def _name(instruction: Any) -> str:
    return str(getattr(instruction, "operator", None) or instruction[1])


def _operands(instruction: Any) -> list[Any]:
    return list(instruction[0] if isinstance(instruction, tuple) else instruction.operands)


def _setting(name: str, instruction: Any) -> tuple[str, str]:
    """What a setting sets. Only the same graphics state surely sets the same things again."""
    return name, str(_operands(instruction)) if name == "gs" else ""


def _form_entries(form: Any) -> dict[str, Any]:
    skipped = ("/Length", "/Filter", "/DecodeParms")
    return {key: value for key, value in form.items() if key not in skipped}


def _changed_form(pdf: pikepdf.Pdf, form: Any, path: StreamPath, edit: Any) -> Any:
    entries = _form_entries(form)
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


def _cut(name: str, operands: list[Any], removed: list[Glyph], ahead: float = 0.0) -> Iterable[Any]:
    """Print without the removed glyphs, after moving ``ahead``."""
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
    pending = ahead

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
