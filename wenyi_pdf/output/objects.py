"""Formulas: cut out of their page as drawings, and printed again where the sentence went."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pikepdf
from pdfminer.utils import apply_matrix_pt, mult_matrix
from pikepdf import Array, Name

from ..page.geometry import Box, union
from ..page.glyphs import Glyph, Matrix, Page, Stroke
from ..page.paragraph import Object
from ..pdf.write import inverse, isolate


def bars_of(page: Page, glyphs: list[Glyph], size: float) -> list[Stroke]:
    """The bars of roots and fractions in a formula."""
    box = union(glyph.box for glyph in glyphs)

    def is_own(bar: Box) -> bool:
        if any(glyph.y > bar.cy and glyph.box.x_overlap(bar) > 0 for glyph in glyphs):
            return True
        # Below all letters: a line under some of them, an underscore between two of them, or
        # the bar over a letter of the next line.
        left, right = [glyph.box.x0 for glyph in glyphs], [glyph.box.x1 for glyph in glyphs]
        return any(
            min(abs(x - bar.x0) for x in begins) < 0.2 * size
            and min(abs(x - bar.x1) for x in ends) < 0.2 * size
            for begins, ends in ((left, right), (right, left))
        )

    return [
        stroke
        for stroke in page.strokes
        if stroke.alone
        and stroke.horizontal
        and stroke.box.width < max(8 * size, box.width + size)
        and box.y0 - 0.35 * size < stroke.box.cy < box.y1 + 0.2 * size
        and stroke.box.x_overlap(box.grow(0.3 * size)) > 0
        and is_own(stroke.box)
    ]


def strokes_of(page: Page, item: Object) -> list[Stroke]:
    return bars_of(page, item.glyphs, item.size) if item.strokes is None else item.strokes


@dataclass
class Form:
    """An object cut out of its page, ready to be printed anywhere."""

    item: Object
    page: Page
    drawing: Any = None
    printed: list[tuple[int, Box]] = field(default_factory=list)  # Page and place.


def cut_out(pdf: pikepdf.Pdf, target: pikepdf.Page, page: Page, objects: dict[str, Form]) -> None:
    """Make a form of every object, whose place on the page is still that of the original."""
    forms = list(objects.values())
    groups = [(form.item.glyphs, strokes_of(page, form.item)) for form in forms]
    back = inverse(page.matrix)
    for form, (data, resources) in zip(forms, isolate(pdf, target, page, groups)):
        ink = _ink(form.item)
        corners = [
            apply_matrix_pt(back, (x, page.height - y))
            for x in (ink.x0, ink.x1)
            for y in (ink.y0, ink.y1)
        ]
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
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


def print_object(target: pikepdf.Page, page: Page, form: Form, box: Box) -> None:
    item = form.item
    scale = box.width / item.box.width if item.box.width else 1.0
    old = (item.box.x0, form.page.height - item.box.y1)
    new = (box.x0, page.height - box.y1)
    move: Matrix = (scale, 0, 0, scale, new[0] - scale * old[0], new[1] - scale * old[1])
    matrix = mult_matrix(mult_matrix(form.page.matrix, move), inverse(page.matrix))
    form.printed.append((page.index, box))
    name = target.add_resource(form.drawing, Name.XObject, prefix="WenyiObject")
    numbers = " ".join(f"{value:.6f}" for value in matrix)
    target.contents_add(f"\nq {numbers} cm {name} Do Q\n".encode())
