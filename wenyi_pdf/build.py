"""Print the translations into a copy of the document and check the result."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pikepdf
import pypdfium2 as pdfium
from fontTools.ttLib import TTFont
from pdfminer.utils import apply_matrix_pt, mult_matrix
from pikepdf import Array, Dictionary, Name

from .blocks import PageLayout
from .geometry import Box
from .read import Glyph, Matrix, Page, Rule
from .typeset import TRACER, Typeset, font_folder, typeset
from .units import Object, Paragraph
from .write import StreamMismatch, inverse, isolate, overlay, page_resources, remove


@dataclass
class Report:
    """What a reader should know about the new file."""

    translated: int = 0
    unchanged: list[str] = field(default_factory=list)  # Not translated, or the same words.
    no_room: list[str] = field(default_factory=list)  # Left as they were.
    smaller: dict[str, float] = field(default_factory=dict)  # Below 85 % of the original size.
    lost: dict[str, list[str]] = field(default_factory=dict)  # Styles, links, objects unplaced.
    missing: dict[str, str] = field(default_factory=dict)  # Characters no font has.
    not_printed: list[str] = field(default_factory=list)  # Formulas missing, or there twice.
    untouched_pages: dict[int, str] = field(default_factory=dict)
    stray_pixels: dict[int, int] = field(default_factory=dict)  # Changes where none belong.

    def lines(self) -> list[str]:
        out = [f"{self.translated} paragraphs translated, {len(self.unchanged)} left unchanged"]
        for title, value in (
            ("no room, original kept", self.no_room),
            ("set much smaller", self.smaller),
            ("styles or objects without a place", self.lost),
            ("characters missing in the fonts", self.missing),
            ("formulas not printed exactly once", self.not_printed),
            ("pages left alone", self.untouched_pages),
            ("changed pixels outside the text", self.stray_pixels),
        ):
            if value:
                out.append(f"{title}: {value}")
        return out


def build(
    source: str | Path,
    target: str | Path,
    read: list[Page],
    layouts: list[PageLayout],
    paragraphs: list[Paragraph],
    language: str = "zh",
) -> Report:
    report = Report()
    chosen: list[Paragraph] = []
    for paragraph in paragraphs:
        unit = paragraph.unit
        if unit.target is None or unit.target.text.strip() in ("", unit.text.text.strip()):
            report.unchanged.append(unit.id)
            continue
        chosen.append(paragraph)
        if unit.target.unresolved:
            report.lost[unit.id] = [str(item.data) for item in unit.target.unresolved]
        if gone := _not_in_fonts(unit.target.text, language):
            report.missing[unit.id] = gone
    result = typeset(layouts, chosen, language)
    while tight := {item.id.rsplit("#", 1)[0] for item in result.settings if not item.done}:
        report.no_room += sorted(tight)
        chosen = [paragraph for paragraph in chosen if paragraph.unit.id not in tight]
        result = typeset(layouts, chosen, language)
    report.translated = len(chosen)
    for item in result.settings:
        if item.size < 0.85 * item.wanted:
            report.smaller[item.id] = round(item.size / item.wanted, 2)
    with pikepdf.open(source) as pdf, pikepdf.open(_stream(result.pdf)) as layers:
        # Look at the pages as they are, before anything is cut: objects are printed from there.
        # A sentence that runs over two pages may take its formulas along to the other one.
        drawn = {page.index: page for page in read}
        objects = {
            item.id: Form(item, drawn[item.page])
            for paragraph in chosen
            for parts in paragraph.objects.values()
            for item in parts
        }
        annotations = {
            page.index: list(pdf.pages[page.index].obj.get("/Annots", [])) for page in read
        }
        for page in read:
            own = {name: form for name, form in objects.items() if form.page is page}
            try:
                _object_forms(pdf, pdf.pages[page.index], page, own)
            except StreamMismatch as error:
                report.untouched_pages[page.index + 1] = str(error)
        for page in read:
            if page.index + 1 in report.untouched_pages:
                continue
            layer = layers.pages[result.pages.index(page.index)]
            try:
                _page(pdf, page, chosen, objects, annotations, layer)
            except StreamMismatch as error:
                report.untouched_pages[page.index + 1] = str(error)
        pdf.save(target)
    report.not_printed = [
        name
        for paragraph in chosen
        for name in (item.id for parts in paragraph.objects.values() for item in parts)
        if objects[name].printed != len(paragraph.places)
    ]
    _compare(source, target, layouts, chosen, result, report)
    return report


def _stream(data: bytes) -> Any:
    from io import BytesIO

    return BytesIO(data)


def _page(
    pdf: pikepdf.Pdf,
    page: Page,
    paragraphs: list[Paragraph],
    objects: dict[str, Form],
    annotations: dict[int, list[Any]],
    layer: pikepdf.Page,
) -> None:
    target = pdf.pages[page.index]
    glyphs, rules = _to_remove(page, paragraphs)
    if not glyphs:
        return
    remove(pdf, target, page, glyphs, rules)
    overlay(pdf, target, page, layer)
    links: list[tuple[str, Box]] = []
    for tracer, box in _tracers(layer, page.height):
        kind, _, name = tracer.partition("/")
        if kind == "object":
            _print_object(target, page, objects[name], box)
        elif kind == "link":
            links.append((name, box))
    _relink(pdf, target, page, paragraphs, annotations, links)


def _to_remove(page: Page, paragraphs: list[Paragraph]) -> tuple[list[Glyph], list[Rule]]:
    spaces: dict[int, list[Glyph]] = defaultdict(list)
    for glyph in page.glyphs:
        if not glyph.text.strip() and not glyph.angle:
            spaces[round(glyph.y)].append(glyph)
    glyphs: dict[int, Glyph] = {}
    rules: dict[int, Rule] = {}
    for paragraph in paragraphs:
        for chain in paragraph.places:
            for block in chain:
                if block.page != page.index:
                    continue
                for line in block.lines:
                    for word in line.words:
                        glyphs.update((id(glyph), glyph) for glyph in word.glyphs)
                        if word.underline is not None:
                            rules[id(word.underline)] = word.underline
                        if word.formula:  # The bar of a root or fraction goes with it.
                            for rule in _bars(page, word.box, word.size):
                                rules[id(rule)] = rule
                    for row in (-1, 0, 1):
                        for glyph in spaces.get(round(line.y) + row, ()):
                            if line.box.x0 - 1 < glyph.x < line.box.x1 + line.size:
                                glyphs[id(glyph)] = glyph
    return list(glyphs.values()), list(rules.values())


def _bars(page: Page, box: Box, size: float) -> list[Rule]:
    """The bars of roots and fractions in a formula."""
    return [
        rule
        for rule in page.rules
        if rule.alone
        and rule.stream == ()
        and rule.horizontal
        and rule.box.width < max(8 * size, box.width + size)
        and box.y0 - 0.35 * size < rule.box.cy < box.y1 + 0.2 * size
        and rule.box.x_overlap(box.grow(0.3 * size)) > 0
    ]


# Objects and links -----------------------------------------------------------------------------


def _tracers(layer: pikepdf.Page, height: float) -> list[tuple[str, Box]]:
    found = []
    for annotation in layer.obj.get("/Annots", []):
        address = str(annotation.get("/A", {}).get("/URI", ""))
        if address.startswith(TRACER):
            x0, y0, x1, y1 = (float(value) for value in annotation.Rect)
            box = Box(min(x0, x1), height - max(y0, y1), max(x0, x1), height - min(y0, y1))
            found.append((address[len(TRACER) :], box))
    return found


@dataclass
class Form:
    """An object cut out of its page, ready to be printed anywhere."""

    item: Object
    page: Page
    drawing: Any = None
    printed: int = 0


def _object_forms(
    pdf: pikepdf.Pdf, target: pikepdf.Page, page: Page, objects: dict[str, Form]
) -> None:
    """Make a form of every object, whose place on the page is still that of the original."""
    plain = [form for form in objects.values() if all(g.stream == () for g in form.item.glyphs)]
    groups = [(form.item.glyphs, _bars(page, form.item.box, form.item.size)) for form in plain]
    resources = pdf.make_indirect(Dictionary(page_resources(target.obj)))
    contents = {
        id(form): (data, resources) for form, data in zip(plain, isolate(target, page, groups))
    }
    for form in objects.values():
        if id(form) not in contents:  # Its glyphs are in a form of the page: copy all of it.
            own = {id(glyph) for glyph in form.item.glyphs}
            copy = pikepdf.Page(pdf.make_indirect(Dictionary(target.obj)))
            remove(pdf, copy, page, [glyph for glyph in page.glyphs if id(glyph) not in own])
            whole = Dictionary(XObject=Dictionary(Page=copy.as_form_xobject()))
            contents[id(form)] = (b"/Page Do", whole)
    back = inverse(page.matrix)
    for form in objects.values():
        ink = _ink(form.item)
        corners = [
            apply_matrix_pt(back, (x, page.height - y))
            for x in (ink.x0, ink.x1)
            for y in (ink.y0, ink.y1)
        ]
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
        data, resources = contents[id(form)]
        form.drawing = pdf.make_stream(
            data,
            Type=Name.XObject,
            Subtype=Name.Form,
            BBox=Array([min(xs), min(ys), max(xs), max(ys)]),
            Resources=resources,
        )


def _ink(item: Object) -> Box:
    """Room for strokes that reach over the nominal height of the letters."""
    return Box(
        item.box.x0 - 0.5,
        item.box.y0 - 0.15 * item.size,
        item.box.x1 + 0.5,
        item.box.y1 + 0.1 * item.size,
    )


def _print_object(target: pikepdf.Page, page: Page, form: Form, box: Box) -> None:
    item = form.item
    scale = box.width / item.box.width if item.box.width else 1.0
    old = (item.box.x0, form.page.height - item.box.y1)
    new = (box.x0, page.height - box.y1)
    move: Matrix = (scale, 0, 0, scale, new[0] - scale * old[0], new[1] - scale * old[1])
    matrix = mult_matrix(mult_matrix(form.page.matrix, move), inverse(page.matrix))
    form.printed += 1
    name = target.add_resource(form.drawing, Name.XObject, prefix="WenyiObject")
    numbers = " ".join(f"{value:.6f}" for value in matrix)
    target.contents_add(f"\nq {numbers} cm {name} Do Q\n".encode())


def _relink(
    pdf: pikepdf.Pdf,
    target: pikepdf.Page,
    page: Page,
    paragraphs: list[Paragraph],
    annotations: dict[int, list[Any]],
    links: list[tuple[str, Box]],
) -> None:
    """Move link annotations from the old words to the new ones."""
    gone = {
        word.link
        for paragraph in paragraphs
        for chain in paragraph.places
        for block in chain
        if block.page == page.index
        for word in block.words
        if word.link is not None
    }
    if not gone and not links:
        return
    kept = [item for index, item in enumerate(annotations[page.index]) if index not in gone]
    back = inverse(page.matrix)
    for name, box in links:
        number, _, index = name.partition("/")
        old = annotations[int(number) - 1][int(index)]
        entries = {
            k: v
            for k, v in old.items()
            if k not in ("/Rect", "/QuadPoints", "/AP", "/StructParent", "/P")
        }
        a = apply_matrix_pt(back, (box.x0, page.height - box.y1))
        b = apply_matrix_pt(back, (box.x1, page.height - box.y0))
        entries["/Rect"] = Array(
            [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
        )
        kept.append(pdf.make_indirect(Dictionary(entries)))
    target.obj.Annots = Array(kept)


# Checks ------------------------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _characters(language: str) -> frozenset[int]:
    known: set[int] = set()
    for path in font_folder(language).glob("*.[to]tf"):
        with TTFont(path, lazy=True) as font:
            known.update(font.getBestCmap())
    return frozenset(known)


def _not_in_fonts(text: str, language: str) -> str:
    known = _characters(language)
    return "".join(
        sorted({char for char in text if ord(char) not in known and char not in "\ufffc\n\t"})
    )


def _compare(
    source: str | Path,
    target: str | Path,
    layouts: list[PageLayout],
    paragraphs: list[Paragraph],
    result: Typeset,
    report: Report,
    scale: float = 1.5,
) -> None:
    """Nothing may change outside the old words and the frames of the new ones."""
    before, after = pdfium.PdfDocument(source), pdfium.PdfDocument(target)
    old: dict[int, list[Box]] = defaultdict(list)
    for paragraph in paragraphs:
        for chain in paragraph.places:
            for block in chain:
                old[block.page] += [line.box.grow(2, 0.3 * line.size) for line in block.lines]
    for layout in layouts:
        a, b = (
            np.asarray(document[layout.index].render(scale=scale).to_pil().convert("L"), np.int16)
            for document in (before, after)
        )
        changed = np.abs(a - b) > 40
        for box in [*old[layout.index], *(f.grow(2) for f in result.frames.get(layout.index, []))]:
            x0, y0, x1, y1 = (int(max(0, value * scale)) for value in box)
            changed[y0 : y1 + 2, x0 : x1 + 2] = False
        if count := int(changed.sum()):
            report.stray_pixels[layout.index + 1] = count
    before.close()
    after.close()
