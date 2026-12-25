"""Read the structure tags of a tagged PDF: what its author's program said every glyph is.

The tags are used to measure the rules, not to replace them: many files have none or wrong ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from wenyi_pdf.page.glyphs import Glyph, Page

BLOCKS = {
    "P": "body",
    "BlockQuote": "body",
    "LBody": "body",
    "LI": "body",
    "Lbl": "label",
    "Title": "title",
    "H": "title",
    **{f"H{level}": "title" for level in range(1, 10)},
    "TD": "cell",
    "TH": "cell",
    "Caption": "caption",
    "Note": "footnote",
    "FENote": "footnote",
    "TOCI": "toc",
    "Formula": "formula",
    "Figure": "figure",
    "Code": "code",
}
WHOLE = {"cell", "figure", "formula", "toc", "caption"}


@dataclass(eq=False)
class Tagged:
    """One element of the structure tree on one page."""

    kind: str
    page: int
    glyphs: list[Glyph] = field(default_factory=list)
    parts: dict[int, list[Glyph]] = field(default_factory=dict)  # Paragraphs within a cell.


def read_tags(path: str | Path, pages: list[Page]) -> dict[int, list[Tagged]]:
    """Group the glyphs of each page by the block element they belong to."""
    with pikepdf.open(path) as pdf:
        tree = pdf.Root.get("/StructTreeRoot")
        if tree is None:
            return {}
        roles = {str(key)[1:]: str(value)[1:] for key, value in tree.get("/RoleMap", {}).items()}
        numbers = {page.objgen: index for index, page in enumerate(pdf.pages)}
        owner: dict[tuple[int, int], tuple[int, str, int]] = {}
        _walk(tree, roles, numbers, owner)
    found: dict[int, list[Tagged]] = {}
    for page in pages:
        groups: dict[object, Tagged] = {}
        for glyph in page.glyphs:
            if glyph.hidden or not glyph.text.strip():
                continue
            if isinstance(glyph.mark, str):
                key, kind, part = glyph.mark, "artifact", 0
            elif glyph.mark is not None and (page.index, glyph.mark) in owner and not glyph.stream:
                key, kind, part = owner[page.index, glyph.mark]
            else:
                continue
            tag = groups.setdefault(key, Tagged(kind, page.index))
            tag.glyphs.append(glyph)
            tag.parts.setdefault(part, []).append(glyph)
        found[page.index] = list(groups.values())
    return found


def _walk(tree, roles, numbers, owner) -> None:
    """Note the innermost block element of every piece of marked content."""
    counter = 0
    # Element, page, block (identity, kind, and the paragraph inside a cell).
    stack = [(tree, None, None)]
    while stack:
        node, page, block = stack.pop()
        if "/Pg" in node:
            page = numbers.get(node.Pg.objgen, page)
        name = str(node.get("/S", "/"))[1:]
        for _ in range(4):
            if name in BLOCKS or name not in roles or roles[name] == name:
                break
            name = roles[name]
        # Nothing inside a cell, figure or contents entry counts as a block of its own.
        if name in BLOCKS:
            counter += 1
            if block and block[1] in WHOLE:
                block = (*block[:2], counter)
            else:
                block = (counter, BLOCKS[name], 0)
        kids = node.get("/K")
        if kids is None:
            continue
        for kid in kids if isinstance(kids, pikepdf.Array) else [kids]:
            if isinstance(kid, int):
                if block and page is not None:
                    owner[page, kid] = block
            elif isinstance(kid, pikepdf.Dictionary):
                kind = str(kid.get("/Type", ""))
                if kind == "/MCR":
                    place = numbers.get(kid.Pg.objgen, page) if "/Pg" in kid else page
                    if block and place is not None and "/Stm" not in kid:
                        owner[place, int(kid.MCID)] = block
                elif kind != "/OBJR":
                    stack.append((kid, page, block))
