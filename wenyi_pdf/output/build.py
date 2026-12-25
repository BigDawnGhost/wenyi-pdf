"""Print the translations into a copy of the document and check the result."""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from itertools import groupby
from pathlib import Path
from typing import Any

import pikepdf

from ..page.blocks import PageLayout
from ..page.geometry import Box
from ..page.glyphs import Glyph, Page, Stroke
from ..page.paragraph import Paragraph
from ..pdf.write import StreamMismatch, overlay, remove
from ..typeset import DEFAULT, Typesetter
from ..typeset.fonts import missing_characters
from ..typeset.job import typeset
from ..typeset.tokens import TRACER
from .check import compare
from .links import relink
from .objects import Form, bars_of, cut_out, print_object
from .outline import translate_outline
from .report import Report


def build(
    source: str | Path,
    target: str | Path,
    read: list[Page],
    layouts: list[PageLayout],
    paragraphs: list[Paragraph],
    language: str = "zh",
    typesetter: str | Typesetter = DEFAULT,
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
        if gone := missing_characters(unit.target.text, language):
            report.missing[unit.id] = gone
    result = typeset(layouts, chosen, language, typesetter)
    while tight := {item.id.rsplit("#", 1)[0] for item in result.settings if not item.done}:
        report.no_room += sorted(tight)
        chosen = [paragraph for paragraph in chosen if paragraph.unit.id not in tight]
        result = typeset(layouts, chosen, language, typesetter)
    report.translated = len(chosen)
    for item in result.settings:
        if item.size < 0.85 * item.wanted:
            report.smaller[item.id] = round(item.size / item.wanted, 2)
    with pikepdf.open(source) as pdf, pikepdf.open(BytesIO(result.pdf)) as layers:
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
                cut_out(pdf, pdf.pages[page.index], page, own)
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
        translate_outline(pdf, chosen)
        pdf.save(target)
    report.not_printed = [
        name
        for paragraph in chosen
        for name in (item.id for parts in paragraph.objects.values() for item in parts)
        if len(objects[name].printed) != len(paragraph.places)
    ]
    compare(source, target, layouts, chosen, list(objects.values()), result, report)
    return report


def _page(
    pdf: pikepdf.Pdf,
    page: Page,
    paragraphs: list[Paragraph],
    objects: dict[str, Form],
    annotations: dict[int, list[Any]],
    layer: pikepdf.Page,
) -> None:
    target = pdf.pages[page.index]
    glyphs, strokes = _to_remove(page, paragraphs)
    if not glyphs:
        return
    remove(pdf, target, page, glyphs, strokes)
    overlay(pdf, target, page, layer)
    links: list[tuple[str, Box]] = []
    for tracer, box in _tracers(layer, page.height):
        kind, _, name = tracer.partition("/")
        if kind == "object":
            print_object(target, page, objects[name], box)
        elif kind == "link":
            links.append((name, box))
    relink(pdf, target, page, paragraphs, annotations, links)


def _to_remove(page: Page, paragraphs: list[Paragraph]) -> tuple[list[Glyph], list[Stroke]]:
    spaces: dict[int, list[Glyph]] = defaultdict(list)
    for glyph in page.glyphs:
        if not glyph.text.strip() and not glyph.angle:
            spaces[round(glyph.y)].append(glyph)
    glyphs: dict[int, Glyph] = {}
    strokes: dict[int, Stroke] = {}
    for paragraph in paragraphs:
        for chain in paragraph.places:
            for block in chain:
                if block.page != page.index:
                    continue
                for line in block.lines:
                    for word in line.words:
                        if word.bar is None:
                            glyphs.update((id(glyph), glyph) for glyph in word.glyphs)
                        else:
                            strokes[id(word.bar)] = word.bar
                        if word.underline is not None:
                            strokes[id(word.underline)] = word.underline
                    for formula, words in groupby(line.words, key=lambda word: word.formula):
                        if formula:  # The bar of a root or fraction goes with it.
                            run = [glyph for word in words for glyph in word.glyphs]
                            for stroke in bars_of(page, run, line.size):
                                strokes[id(stroke)] = stroke
                    for row in (-1, 0, 1):
                        for glyph in spaces.get(round(line.y) + row, ()):
                            if line.box.x0 - 1 < glyph.x < line.box.x1 + line.size:
                                glyphs[id(glyph)] = glyph
    return list(glyphs.values()), list(strokes.values())


def _tracers(layer: pikepdf.Page, height: float) -> list[tuple[str, Box]]:
    found = []
    for annotation in layer.obj.get("/Annots", []):
        address = str(annotation.get("/A", {}).get("/URI", ""))
        if address.startswith(TRACER):
            x0, y0, x1, y1 = (float(value) for value in annotation.Rect)
            box = Box(min(x0, x1), height - max(y0, y1), max(x0, x1), height - min(y0, y1))
            found.append((address[len(TRACER) :], box))
    return found
