"""Print the translations into a copy of the document and check the result."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import replace
from functools import partial
from io import BytesIO
from itertools import groupby
from pathlib import Path
from typing import Any

import pikepdf

from ..page.blocks import PageLayout
from ..page.geometry import Box
from ..page.glyphs import Glyph, Page, Stroke
from ..page.paragraph import Paragraph
from ..page.problems import STRICT, Problems
from ..pdf.write import StreamMismatch, overlay, remove
from ..typeset import DEFAULT, Typesetter
from ..typeset.fonts import missing_characters
from ..typeset.job import Typeset, typeset
from ..typeset.tokens import TRACER
from .check import compare, torn_formulas
from .links import relink
from .objects import Form, bars_of, cut_out, print_object, strokes_of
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
    problems: Problems = STRICT,
) -> Report:
    """Write the new file. What cannot be done is left out, and the page stays as it was there."""
    report = Report(problems=problems.found)
    chosen: list[Paragraph] = []
    for paragraph in paragraphs:
        unit = paragraph.unit
        if unit.target is None or unit.target.text.strip() in ("", unit.text.text.strip()):
            report.unchanged.append(unit.id)
            continue
        chosen.append(paragraph)
        if unit.target.unresolved:
            report.lost[unit.id] = [str(item.data) for item in unit.target.unresolved]
        gone = problems.attempt(
            f"characters of {unit.id}", missing_characters, unit.target.text, language, default=""
        )
        if gone:
            report.missing[unit.id] = gone
    while True:
        result, chosen = _set(layouts, chosen, language, typesetter, report, problems)
        failed, forms = _print(source, target, read, chosen, result, problems)
        if not failed:
            break
        # Begin again without these pages: a page half done would be worse than one left alone.
        report.untouched_pages |= failed
        chosen = [part for paragraph in chosen if (part := _apart_from(paragraph, failed))]
    report.translated = len(chosen)
    for item in result.settings:
        if item.size < 0.85 * item.wanted:
            report.smaller[item.id] = round(item.size / item.wanted, 2)
    copies = {
        item.id: len(p.places) for p in chosen for parts in p.objects.values() for item in parts
    }
    report.not_printed = [
        form.item.id
        for form in forms
        if form.item.id in copies and len(form.printed) != copies[form.item.id]
    ]
    report.torn = problems.attempt(
        "looking for torn formulas", torn_formulas, layouts, chosen, default=[]
    )
    problems.attempt(
        "comparing the pages",
        compare,
        source,
        target,
        layouts,
        chosen,
        forms,
        result,
        report,
        default=None,
    )
    return report


def _set(
    layouts: list[PageLayout],
    chosen: list[Paragraph],
    language: str,
    typesetter: str | Typesetter,
    report: Report,
    problems: Problems,
) -> tuple[Typeset, list[Paragraph]]:
    """Set all paragraphs but those without room and those that the typesetter fails at."""
    arranged = True
    while True:
        try:
            result = typeset(layouts, chosen, language, typesetter, arranged)
        except Exception as error:
            if arranged:
                problems.add("arranging the paragraphs, left where they were", error)
                arranged = False
                continue
            bad = _culprits(chosen, partial(typeset, layouts, language=language, engine=typesetter))
            if not bad:
                raise
            for paragraph, reason in bad:
                problems.add(f"setting {paragraph.unit.id}, left as it is", reason)
            chosen = [p for p in chosen if all(p is not paragraph for paragraph, _ in bad)]
            arranged = True
            continue
        tight = {item.id.rsplit("#", 1)[0] for item in result.settings if not item.done}
        if not tight:
            return result, chosen
        report.no_room += sorted(tight)
        chosen = [paragraph for paragraph in chosen if paragraph.unit.id not in tight]


def _culprits(
    paragraphs: list[Paragraph], work: Callable[..., Any]
) -> list[tuple[Paragraph, Exception]]:
    """The paragraphs that ``work`` fails at, found by halves."""
    try:
        work(paragraphs, arranged=False)
        return []
    except Exception as error:
        if len(paragraphs) == 1:
            return [(paragraphs[0], error)]
    half = len(paragraphs) // 2
    return [
        found
        for part in (paragraphs[:half], paragraphs[half:])
        if part
        for found in _culprits(part, work)
    ]


def _apart_from(paragraph: Paragraph, pages: Collection[int]) -> Paragraph | None:
    """The paragraph without its places on these pages, counted from one, if any are left."""
    if any(item.page + 1 in pages for parts in paragraph.objects.values() for item in parts):
        return None
    places = [
        chain for chain in paragraph.places if all(block.page + 1 not in pages for block in chain)
    ]
    return replace(paragraph, places=places) if places else None


def _print(
    source: str | Path,
    target: str | Path,
    read: list[Page],
    chosen: list[Paragraph],
    result: Typeset,
    problems: Problems,
) -> tuple[dict[int, str], list[Form]]:
    """Write the file, or name the pages, counted from one, that cannot be written and why."""
    failed: dict[int, str] = {}

    def on_page(page: Page, work: Callable[..., None], *args: Any) -> None:
        try:
            work(*args)
        except StreamMismatch as error:
            failed[page.index + 1] = str(error)
        except Exception as error:
            problems.add(f"page {page.index + 1}, writing", error)
            failed[page.index + 1] = "see below"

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
        moves = {
            index: [(Form(move.item, drawn[index]), move.box) for move in found]
            for index, found in result.moves.items()
        }
        annotations = {
            page.index: list(pdf.pages[page.index].obj.get("/Annots", [])) for page in read
        }
        for page in read:
            own = {name: form for name, form in objects.items() if form.page is page}
            own |= {form.item.id: form for form, _ in moves.get(page.index, ())}
            if own:
                on_page(page, cut_out, pdf, pdf.pages[page.index], page, own)
        for page in read if not failed else ():
            layer = layers.pages[result.pages.index(page.index)]
            found = moves.get(page.index, [])
            on_page(page, _page, pdf, page, chosen, objects, found, annotations, layer)
        if not failed:
            problems.attempt("bookmarks", translate_outline, pdf, chosen, default=None)
            pdf.save(target)
    moved = [form for found in moves.values() for form, _ in found]
    return failed, [*objects.values(), *moved]


def _page(
    pdf: pikepdf.Pdf,
    page: Page,
    paragraphs: list[Paragraph],
    objects: dict[str, Form],
    moves: list[tuple[Form, Box]],
    annotations: dict[int, list[Any]],
    layer: pikepdf.Page,
) -> None:
    target = pdf.pages[page.index]
    glyphs, strokes = _to_remove(page, paragraphs)
    if not glyphs:
        return
    for form, _ in moves:
        glyphs += form.item.glyphs
        strokes += strokes_of(page, form.item)
    remove(pdf, target, page, glyphs, strokes)
    overlay(pdf, target, page, layer)
    for form, box in moves:
        print_object(target, page, form, box)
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
                        strokes.update((id(stroke), stroke) for stroke in word.underline)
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
