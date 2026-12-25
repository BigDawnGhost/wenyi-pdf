"""Read a page as glyphs, each tied to the show operation and the bytes that printed it.

pdfminer interprets the content stream and decodes the fonts. PDFium is the second opinion:
it resolves colours of any colour space, and characters pdfminer has no Unicode for.
"""

from __future__ import annotations

import io
import logging
import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as fpdf
from fontTools import agl
from fontTools.cffLib import CFFFontSet
from pdfminer.pdfdevice import PDFTextDevice
from pdfminer.pdffont import PDFUnicodeNotDefined
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdftypes import resolve1
from pdfminer.utils import apply_matrix_pt, mult_matrix

from .geometry import Box

logging.getLogger("pdfminer").setLevel(logging.ERROR)

UNREADABLE = "\ufffd"
Matrix = tuple[float, float, float, float, float, float]
# The forms an operation sits in, from the page inwards, each named by the position of the
# Do operation that draws it. A form drawn twice is two different places on the page.
StreamPath = tuple[int, ...]


@dataclass(frozen=True)
class Font:
    name: str
    bold: bool
    italic: bool
    serif: bool
    mono: bool
    math: bool


@dataclass
class Glyph:
    """One printed character. ``stream``, ``op``, ``piece`` and ``code`` say where it comes from."""

    text: str
    box: Box
    x: float  # Origin on the baseline.
    y: float
    size: float
    angle: int  # Degrees, counterclockwise, 0 for ordinary text.
    font: Font
    hidden: bool
    stream: StreamPath
    op: int  # Index among the show operations of its stream.
    piece: int  # Element of the TJ array.
    code: tuple[int, int] | None  # Byte range in that element; None if it cannot be cut.
    advance: float  # Displacement as a TJ number, so removing the glyph can keep the pen moving.
    color: str = "#000000"
    mark: int | str | None = None  # Marked content: its number, or "Artifact" and its subtype.


@dataclass(frozen=True)
class Rule:
    """A straight line or a filled bar thin enough to be one."""

    box: Box
    horizontal: bool
    stream: StreamPath
    paint: int  # Index among the painting operations of its stream.
    alone: bool  # Nothing else is drawn by that operation, so it can be removed.


@dataclass(frozen=True)
class Link:
    box: Box
    annotation: int  # Position in the page's /Annots.


@dataclass
class Page:
    index: int
    width: float
    height: float
    matrix: Matrix  # From PDF user space to displayed space, y still growing upwards.
    glyphs: list[Glyph]
    rules: list[Rule]
    links: list[Link]
    # How many operations of a kind each stream was read to hold; the writer checks them.
    shows: dict[StreamPath, int] = field(default_factory=dict)
    paints: dict[StreamPath, int] = field(default_factory=dict)


_SUBSET = re.compile(r"^[A-Z]{6}\+")
_BOLD = re.compile(r"bold|black|heavy|semibd|demi|-(?:bd|sb)\b|bdit|mediumcond", re.I)
_ITALIC = re.compile(r"ital|obli|slanted|-it\b|bdit|kursiv", re.I)
_SANS = re.compile(r"sans|arial|helvet|gothic|verdana|calibri|tahoma|univers|frutiger|gotham", re.I)
_SERIF = re.compile(r"serif|times|roman|garamond|georgia|minion|cmr|nimbusrom|palat|book", re.I)
_MONO = re.compile(r"mono|courier|consol|cmtt|typewriter", re.I)
_MATH = re.compile(r"^(cmmi|cmsy|cmex|msam|msbm|eufm|stix.*math|.*math)|symbol|mt-?extra", re.I)


def _describe(font: Any) -> Font:
    descriptor = getattr(font, "descriptor", None) or {}
    raw = getattr(font, "fontname", None) or getattr(font, "basefont", "") or ""
    raw = raw if isinstance(raw, str) else getattr(raw, "name", "") or str(raw)
    name = _SUBSET.sub("", raw)
    flags = descriptor.get("Flags", 0)
    flags = flags if isinstance(flags, int) else 0
    weight = descriptor.get("FontWeight", 0)
    weight = weight if isinstance(weight, (int, float)) else 0
    plain = name.replace("Sans", "")
    return Font(
        name=name,
        bold=bool(_BOLD.search(name) or flags & 1 << 18 or weight >= 600),
        italic=bool(_ITALIC.search(name) or flags & 1 << 6),
        serif=bool(not _SANS.search(name) and (flags & 1 << 1 or _SERIF.search(plain))),
        mono=bool(_MONO.search(name) or flags & 1),
        math=bool(_MATH.search(name)),
    )


class _Fonts(PDFResourceManager):
    """Reads what pdfminer leaves aside: the encoding inside a compact font program, and the
    widths a file states for a standard font such as Symbol."""

    def get_font(self, objid: object, spec: Any) -> Any:
        known = objid is not None and objid in self._cached_fonts
        font = super().get_font(objid, spec)
        encoding = resolve1(spec.get("Encoding"))
        base = resolve1(encoding.get("BaseEncoding")) if isinstance(encoding, dict) else encoding
        if not known and base is None and hasattr(font, "cid2unicode"):
            built_in = _built_in_encoding(font)
            if built_in:
                named = _named(encoding) if isinstance(encoding, dict) else set()
                kept = {code: text for code, text in font.cid2unicode.items() if code in named}
                font.cid2unicode = {**built_in, **kept}
        widths, first = resolve1(spec.get("Widths")), resolve1(spec.get("FirstChar"))
        if not known and widths and isinstance(first, int) and hasattr(font, "cid2unicode"):
            stated = {first + n: resolve1(width) for n, width in enumerate(widths)}
            font.widths = {**font.widths, **stated}
        return font


def _named(encoding: dict[str, Any]) -> set[int]:
    codes, code = set(), 0
    for item in resolve1(encoding.get("Differences")) or []:
        if isinstance(item, int):
            code = item
        else:
            codes.add(code)
            code += 1
    return codes


def _built_in_encoding(font: Any) -> dict[int, str]:
    stream = resolve1((getattr(font, "descriptor", None) or {}).get("FontFile3"))
    if stream is None:
        return {}
    try:
        program = CFFFontSet()
        program.decompile(io.BytesIO(stream.get_data()), None)
        encoding = program[0].Encoding
    except Exception:  # A broken font program: the usual encoding is as good a guess as any.
        return {}
    if isinstance(encoding, str):
        return {}
    names = {code: name for code, name in enumerate(encoding) if name and name != ".notdef"}
    return {code: text for code, name in names.items() if (text := agl.toUnicode(name))}


class _Device(PDFTextDevice):
    """Collects glyphs and rules in displayed space with y still growing upwards."""

    def __init__(self, resources: PDFResourceManager) -> None:
        super().__init__(resources)
        self.glyphs: list[Glyph] = []
        self.strokes: list[tuple[tuple[float, float, float, float], StreamPath, int, bool]] = []
        self.shows: dict[StreamPath, int] = {}
        self.paints: dict[StreamPath, int] = {}
        self.draws: dict[StreamPath, int] = {}
        self.path: list[int] = []
        self._fonts: dict[int, Font] = {}
        self._marks: list[int | str | None] = []

    # Tagged PDF -------------------------------------------------------------------------

    def begin_tag(self, tag: Any, props: Any = None) -> None:
        mark = self._marks[-1] if self._marks else None
        props = props if isinstance(props, dict) else {}
        if getattr(tag, "name", "") == "Artifact":
            subtype = getattr(resolve1(props.get("Subtype")), "name", "")
            mark = f"Artifact {subtype}".strip()
        elif "MCID" in props:
            mark = resolve1(props["MCID"])
        self._marks.append(mark)

    def end_tag(self) -> None:
        if self._marks:
            self._marks.pop()

    def font(self, font: Any) -> Font:
        key = id(font)
        if key not in self._fonts:
            self._fonts[key] = _describe(font)
        return self._fonts[key]

    # Text -------------------------------------------------------------------------------

    def next_show(self) -> int:
        stream = tuple(self.path)
        self.shows[stream] = self.shows.get(stream, 0) + 1
        return self.shows[stream] - 1

    def enter_form(self) -> None:
        stream = tuple(self.path)
        self.path.append(self.draws.get(stream, 0))
        self.draws[stream] = self.path[-1] + 1

    def render_string(self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any) -> None:
        op = self.shows[tuple(self.path)] - 1
        font, size = textstate.font, textstate.fontsize
        scale = textstate.scaling * 0.01
        matrix = mult_matrix(textstate.matrix, self.ctm)
        vertical = font.is_vertical()
        look = self.font(font)
        x, y = textstate.linematrix
        hidden = textstate.render in (3, 7)
        for piece, item in enumerate(seq):
            if isinstance(item, (int, float)):
                shift = -item * 0.001 * size
                x, y = (x, y + shift) if vertical else (x + shift * scale, y)
                continue
            if not isinstance(item, bytes):
                continue
            codes = list(font.decode(item))
            step = len(item) // len(codes) if codes and len(item) % len(codes) == 0 else 0
            if step not in (1, 2) or (step == 1 and font.is_multibyte()):
                step = 0
            for index, cid in enumerate(codes):
                width = font.char_width(cid)
                spacing = textstate.charspace
                if cid == 32 and not font.is_multibyte():
                    spacing += textstate.wordspace
                try:
                    text = font.to_unichr(cid)
                except PDFUnicodeNotDefined:
                    text = UNREADABLE
                if not text or text == "\x00" or "(cid:" in text:
                    text = UNREADABLE
                elif any("\ufb00" <= char <= "\ufb06" for char in text):
                    text = unicodedata.normalize("NFKC", text)  # "ﬁ" is two letters.
                self._glyph(
                    text,
                    (x, y + textstate.rise),
                    matrix,
                    size,
                    scale,
                    width,
                    look,
                    vertical,
                    hidden,
                    op,
                    piece,
                    (index * step, index * step + step) if step else None,
                    -(width + spacing / size) * 1000 if size else 0.0,
                )
                if vertical:
                    y += width * size + spacing
                else:
                    x += (width * size + spacing) * scale
        textstate.linematrix = (x, y)

    def _glyph(
        self,
        text: str,
        pen: tuple[float, float],
        matrix: Matrix,
        size: float,
        scale: float,
        width: float,
        look: Font,
        vertical: bool,
        hidden: bool,
        op: int,
        piece: int,
        code: tuple[int, int] | None,
        advance: float,
    ) -> None:
        x, y = pen
        if vertical:
            corners = [(x - size / 2, y), (x + size / 2, y + width * size)]
        else:
            corners = [(x, y - 0.2 * size), (x + width * size * scale, y + 0.75 * size)]
        (ax, ay), (bx, by) = corners
        points = [apply_matrix_pt(matrix, p) for p in ((ax, ay), (bx, ay), (ax, by), (bx, by))]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        a, b, c, d, _, _ = matrix
        origin = apply_matrix_pt(matrix, pen)
        # A negative font size turns text around; both signs together do nothing.
        angle = math.degrees(math.atan2(b * size, a * size)) if size else 0.0
        self.glyphs.append(
            Glyph(
                text=text,
                box=Box(min(xs), min(ys), max(xs), max(ys)),
                x=origin[0],
                y=origin[1],
                size=abs(size) * math.hypot(c, d),
                angle=-90 if vertical else round(angle) % 360,
                font=look,
                hidden=hidden,
                stream=tuple(self.path),
                op=op,
                piece=piece,
                code=code,
                advance=advance,
                mark=self._marks[-1] if self._marks else None,
            )
        )

    # Lines ------------------------------------------------------------------------------

    def paint_path(self, gstate: Any, stroke: bool, fill: bool, evenodd: bool, path: Any) -> None:
        stream = tuple(self.path)
        index = self.paints.get(stream, 0)
        self.paints[stream] = index + 1
        lines: list[tuple[float, float, float, float]] = []
        shapes: list[list[tuple[float, float]]] = []
        curved = False
        for step in path:
            op, points = step[0], step[1:]
            if op == "m":
                shapes.append([apply_matrix_pt(self.ctm, points[:2])])
            elif not shapes:
                continue
            elif op == "l":
                shapes[-1].append(apply_matrix_pt(self.ctm, points[:2]))
                lines.append((*shapes[-1][-2], *shapes[-1][-1]))
            elif op == "h":
                lines.append((*shapes[-1][-1], *shapes[-1][0]))
            else:
                curved = True
                shapes[-1].append(apply_matrix_pt(self.ctm, points[-2:]))
        found: list[tuple[float, float, float, float]] = []
        for shape in shapes:
            xs, ys = [p[0] for p in shape], [p[1] for p in shape]
            box = (min(xs), min(ys), max(xs), max(ys))
            if len(shape) >= 4 and min(box[2] - box[0], box[3] - box[1]) <= 2:
                found.append(box)  # A bar drawn as a thin rectangle, filled or outlined.
        alone = not curved and len(shapes) == 1
        if stroke and not found:
            found = lines
            alone = alone and len([line for line in lines if line[:2] != line[2:]]) == 1
        if stroke or fill:
            self.strokes.extend((box, stream, index, alone) for box in found)


class _Interpreter(PDFPageInterpreter):
    """Counts show operations exactly as the writer will find them in the stream."""

    device: _Device

    def subinterp(self) -> _Interpreter:
        child = type(self)(self.rsrcmgr, self.device)
        child.parent_stream_ids.update(self.parent_stream_ids)
        child.parent_stream_ids.update(self.stream_ids)
        return child

    def do_TJ(self, seq: Any) -> None:
        self.device.next_show()
        super().do_TJ(seq)

    def do_BDC(self, tag: Any, props: Any) -> None:
        if not isinstance(props, dict):
            named = resolve1((self.resources or {}).get("Properties")) or {}
            props = resolve1(named.get(getattr(props, "name", "")))
        self.device.begin_tag(tag, props)

    def do_Do(self, xobjid_arg: Any) -> None:
        self.device.enter_form()
        try:
            super().do_Do(xobjid_arg)
        finally:
            self.device.path.pop()
            self.device.set_ctm(self.ctm)


def read_pages(path: str | Path, pages: Iterable[int] | None = None) -> Iterator[Page]:
    """Yield the selected pages, counted from zero, or all of them."""
    wanted = None if pages is None else set(pages)
    renderer = pdfium.PdfDocument(path)
    resources = _Fonts()
    try:
        with open(path, "rb") as file:
            for index, page in enumerate(PDFPage.get_pages(file)):
                if wanted is None or index in wanted:
                    yield _read_page(index, page, resources, renderer[index])
    finally:
        renderer.close()


def _read_page(index: int, page: Any, resources: Any, shown: Any) -> Page:
    matrix, width, height = _page_matrix(page)
    device = _Device(resources)
    device.set_ctm(matrix)
    interpreter = _Interpreter(resources, device)
    interpreter.render_contents(page.resources, page.contents, ctm=matrix)
    for glyph in device.glyphs:
        glyph.box = Box(glyph.box.x0, height - glyph.box.y1, glyph.box.x1, height - glyph.box.y0)
        glyph.y = height - glyph.y
    _ask_pdfium(device.glyphs, shown, matrix, height)
    return Page(
        index=index,
        width=width,
        height=height,
        matrix=matrix,
        glyphs=device.glyphs,
        rules=list(_rules(device, height)),
        links=list(_links(page, matrix, height)),
        shows=device.shows,
        paints=device.paints,
    )


def _page_matrix(page: Any) -> tuple[Matrix, float, float]:
    """Map the visible part of the page, turned as displayed, to an origin at the lower left."""
    x0, y0, x1, y1 = page.cropbox or page.mediabox
    mx0, my0, mx1, my1 = page.mediabox
    x0, y0, x1, y1 = max(x0, mx0), max(y0, my0), min(x1, mx1), min(y1, my1)
    width, height = x1 - x0, y1 - y0
    rotation = page.rotate % 360
    if rotation == 90:
        return (0, -1, 1, 0, -y0, x1), height, width
    if rotation == 180:
        return (-1, 0, 0, -1, x1, y1), width, height
    if rotation == 270:
        return (0, 1, -1, 0, y1, -x0), height, width
    return (1, 0, 0, 1, -x0, -y0), width, height


def _ask_pdfium(glyphs: list[Glyph], shown: Any, matrix: Matrix, height: float) -> None:
    """Take colours, and characters the fonts do not name, from PDFium's glyph at that spot."""
    text = shown.get_textpage()
    found: dict[tuple[int, int], tuple[str, str, Box | None]] = {}
    x, y = fpdf.c_double(), fpdf.c_double()
    r, g, b, a = (fpdf.c_uint() for _ in range(4))
    edges = [fpdf.c_double() for _ in range(4)]  # Left, right, bottom, top.
    for index in range(text.count_chars()):
        if not fpdf.FPDFText_GetCharOrigin(text, index, x, y):
            continue
        code = fpdf.FPDFText_GetUnicode(text, index)
        color = "#000000"
        if fpdf.FPDFText_GetFillColor(text, index, r, g, b, a):
            color = f"#{r.value:02x}{g.value:02x}{b.value:02x}"
        px, py = apply_matrix_pt(matrix, (x.value, y.value))
        ink = None
        if fpdf.FPDFText_GetCharBox(text, index, *edges):
            corners = [
                apply_matrix_pt(matrix, (edges[i].value, edges[j].value))
                for i in (0, 1)
                for j in (2, 3)
            ]
            xs, ys = [c[0] for c in corners], [height - c[1] for c in corners]
            ink = Box(min(xs), min(ys), max(xs), max(ys))
        found.setdefault((round(px), round(height - py)), (chr(code) if code else "", color, ink))
    for glyph in glyphs:
        column, row = round(glyph.x), round(glyph.y)
        for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            match = found.get((column + dx, row + dy))
            if match:
                glyph.color = match[1]
                if glyph.text == UNREADABLE and match[0].isprintable() and match[0]:
                    glyph.text = match[0]
                if glyph.font.math and match[2] is not None and match[2].area:
                    # Large signs hang far from their baseline; only their ink says where they are.
                    ink = match[2]
                    glyph.box = Box(
                        min(glyph.box.x0, ink.x0), ink.y0, max(glyph.box.x1, ink.x1), ink.y1
                    )
                break


def _rules(device: _Device, height: float) -> Iterator[Rule]:
    seen: set[tuple[bool, int, int, int, int]] = set()
    for (x0, y0, x1, y1), stream, paint, alone in device.strokes:
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        box = Box(x0, height - y1, x1, height - y0)
        horizontal = box.height <= 2 and box.width > 4 * max(box.height, 1)
        if not horizontal and not (box.width <= 2 and box.height > 4 * max(box.width, 1)):
            continue
        key = (horizontal, *(round(value) for value in box))
        if key not in seen:
            seen.add(key)
            yield Rule(box, horizontal, stream, paint, alone)


def _links(page: Any, matrix: Matrix, height: float) -> Iterator[Link]:
    for index, item in enumerate(resolve1(page.annots) or []):
        annotation = resolve1(item)
        if not isinstance(annotation, dict):
            continue
        if getattr(annotation.get("Subtype"), "name", "") != "Link":
            continue
        rect = [resolve1(value) for value in resolve1(annotation.get("Rect")) or []]
        if len(rect) != 4:
            continue
        ax, ay = apply_matrix_pt(matrix, rect[:2])
        bx, by = apply_matrix_pt(matrix, rect[2:])
        ax, bx = sorted((ax, bx))
        ay, by = sorted((ay, by))
        yield Link(Box(ax, height - by, bx, height - ay), index)
