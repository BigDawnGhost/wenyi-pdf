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
from .text import Word
from .typeset import TRACER, Typeset, font_folder, typeset
from .units import Object, Paragraph
from .write import StreamMismatch, inverse, overlay, remove


@dataclass
class Report:
    """What a reader should know about the new file."""

    translated: int = 0
    unchanged: list[str] = field(default_factory=list)  # Not translated, or the same words.
    no_room: list[str] = field(default_factory=list)  # Left as they were.
    smaller: dict[str, float] = field(default_factory=dict)  # Below 85 % of the original size.
    lost: dict[str, list[str]] = field(default_factory=dict)  # Styles, links, objects unplaced.
    missing: dict[str, str] = field(default_factory=dict)  # Characters no font has.
    untouched_pages: dict[int, str] = field(default_factory=dict)
    stray_pixels: dict[int, int] = field(default_factory=dict)  # Changes where none belong.

    def lines(self) -> list[str]:
        out = [f"{self.translated} paragraphs translated, {len(self.unchanged)} left unchanged"]
        for title, value in (
            ("no room, original kept", self.no_room),
            ("set much smaller", self.smaller),
            ("styles or objects without a place", self.lost),
            ("characters missing in the fonts", self.missing),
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
        for page, layout in zip(read, layouts):
            layer = layers.pages[result.pages.index(page.index)]
            try:
                _page(pdf, page, layout, chosen, layer)
            except StreamMismatch as error:
                report.untouched_pages[page.index + 1] = str(error)
        pdf.save(target)
    _compare(source, target, layouts, chosen, result, report)
    return report


def _stream(data: bytes) -> Any:
    from io import BytesIO

    return BytesIO(data)


def _page(
    pdf: pikepdf.Pdf,
    page: Page,
    layout: PageLayout,
    paragraphs: list[Paragraph],
    layer: pikepdf.Page,
) -> None:
    target = pdf.pages[page.index]
    glyphs, rules = _to_remove(page, paragraphs)
    if not glyphs:
        return
    objects = {
        item.id: item
        for paragraph in paragraphs
        for item in paragraph.objects.values()
        if item.page == page.index
    }
    # Look at the page as it was, before anything is cut: objects are printed from there.
    sources = _object_forms(pdf, target, page, objects) if objects else {}
    remove(pdf, target, page, glyphs, rules)
    overlay(pdf, target, page, layer)
    links: list[tuple[str, Box]] = []
    for tracer, box in _tracers(layer, page.height):
        kind, _, name = tracer.partition("/")
        if kind == "object" and name in sources:
            _print_object(target, page, objects[name], sources[name], box)
        elif kind == "link":
            links.append((name, box))
    _relink(pdf, target, page, paragraphs, links)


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
                            for rule in page.rules:
                                if rule.alone and _bar_of(rule, word):
                                    rules[id(rule)] = rule
                    for row in (-1, 0, 1):
                        for glyph in spaces.get(round(line.y) + row, ()):
                            if line.box.x0 - 1 < glyph.x < line.box.x1 + line.size:
                                glyphs[id(glyph)] = glyph
    return list(glyphs.values()), list(rules.values())


def _bar_of(rule: Rule, word: Word) -> bool:
    box = word.box
    return (
        rule.horizontal
        and rule.box.width < 8 * word.size
        and box.y0 - 0.35 * word.size < rule.box.cy < box.y1 + 0.2 * word.size
        and rule.box.x_overlap(box.grow(0.3 * word.size)) > 0
    )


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


def _object_forms(
    pdf: pikepdf.Pdf, target: pikepdf.Page, page: Page, objects: dict[str, Object]
) -> dict[str, Any]:
    """Make a form of every object: the page without other text, clipped to that object.

    Formulas in neighbouring lines reach into each other, so they must not share a copy.
    """
    copies: list[list[Object]] = []
    copy_of: dict[str, int] = {}
    for name, item in objects.items():
        ink = _ink(item)
        for number, members in enumerate(copies):
            if all(ink.overlap(_ink(other)) == 0 for other in members):
                break
        else:
            number = len(copies)
            copies.append([])
        copies[number].append(item)
        copy_of[name] = number
    wholes = []
    for members in copies:
        wanted = {id(glyph) for item in members for glyph in item.glyphs}
        copy = pikepdf.Page(pdf.make_indirect(Dictionary(target.obj)))
        remove(pdf, copy, page, [glyph for glyph in page.glyphs if id(glyph) not in wanted])
        wholes.append(copy.as_form_xobject())
    back = inverse(page.matrix)
    forms = {}
    for name, item in objects.items():
        whole = wholes[copy_of[name]]
        ink = _ink(item)
        corners = [
            apply_matrix_pt(back, (x, page.height - y))
            for x in (ink.x0, ink.x1)
            for y in (ink.y0, ink.y1)
        ]
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
        forms[name] = pdf.make_stream(
            b"/Page Do",
            Type=Name.XObject,
            Subtype=Name.Form,
            BBox=Array([min(xs), min(ys), max(xs), max(ys)]),
            Resources=Dictionary(XObject=Dictionary(Page=whole)),
        )
    return forms


def _ink(item: Object) -> Box:
    """Room for strokes that reach over the nominal height of the letters."""
    return Box(
        item.box.x0 - 0.5,
        item.box.y0 - 0.15 * item.size,
        item.box.x1 + 0.5,
        item.box.y1 + 0.1 * item.size,
    )


def _print_object(target: pikepdf.Page, page: Page, item: Object, form: Any, box: Box) -> None:
    scale = box.width / item.box.width if item.box.width else 1.0
    old = (item.box.x0, page.height - item.box.y1)
    new = (box.x0, page.height - box.y1)
    move: Matrix = (scale, 0, 0, scale, new[0] - scale * old[0], new[1] - scale * old[1])
    matrix = mult_matrix(mult_matrix(page.matrix, move), inverse(page.matrix))
    name = target.add_resource(form, Name.XObject, prefix="WenyiObject")
    numbers = " ".join(f"{value:.6f}" for value in matrix)
    target.contents_add(f"\nq {numbers} cm {name} Do Q\n".encode())


def _relink(
    pdf: pikepdf.Pdf,
    target: pikepdf.Page,
    page: Page,
    paragraphs: list[Paragraph],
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
    annotations = list(target.obj.get("/Annots", []))
    kept = [item for index, item in enumerate(annotations) if index not in gone]
    back = inverse(page.matrix)
    for name, box in links:
        number, _, index = name.partition("/")
        if int(number) != page.index + 1 or int(index) >= len(annotations):
            continue
        old = annotations[int(index)]
        entries = {
            k: v
            for k, v in old.items()
            if k not in ("/Rect", "/QuadPoints", "/AP", "/StructParent")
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
