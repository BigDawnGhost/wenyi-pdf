"""Decide what every piece of text on one page is."""

from __future__ import annotations

from collections.abc import Sequence

from ..page.blocks import Block, PageLayout
from ..page.glyphs import Page
from ..page.regions import Region
from ..page.text import Line, lines_of, words_of
from .assign import assign, gather, insert, share
from .contents import entries_of
from .data import is_data
from .formulas import mark_formulas
from .lists import name_bullets, without_marker
from .marks import find_bars, mark_words
from .paragraphs import split_paragraphs
from .roles import FIGURES, ROLES
from .tables import cells_of
from .terms import split_term


def structure_page(page: Page, regions: Sequence[Region]) -> PageLayout:
    words = words_of(page.glyphs)
    mark_words(words, page, regions)
    words += find_bars(words, page, regions)
    tables = [region for region in regions if region.label == "table"]
    figures = [region for region in regions if region.label in FIGURES]
    texts = [
        region
        for region in regions
        if region.label in ROLES and not any(share(region.box, table.box) > 0.7 for table in tables)
    ]
    members, loose = assign(words, texts, tables, figures)
    ordered: list[tuple[float, Block]] = []
    lines_in = {id(region): lines_of(members[id(region)]) for region in texts}
    name_bullets([line for lines in lines_in.values() for line in lines])
    for region in texts:
        role = ROLES[region.label]
        lines = lines_in[id(region)]
        if role == "body" and (terms := split_term(lines, page)):
            for index, part in enumerate(terms):
                block = _block("cell", part, page.index, region.label)
                block.reasons.append("body → cell: a term and its definition")
                ordered.append((region.order + index / 1000, block))
            continue
        if role == "toc":
            for index, (entry, part) in enumerate(entries_of(lines)):
                block = _block("toc" if entry else "page_number", part, page.index, region.label)
                block.room = region.box if entry else None
                ordered.append((region.order + index / 1000, block))
            continue
        parts = split_paragraphs(lines, prose=role not in ("title", "header", "footer"))
        if role in ("formula", "code", "figure_text"):
            parts = [lines] if lines else []
        for index, part in enumerate(parts):
            block = _block(role, part, page.index, region.label)
            if role == "body" and is_data(block.text):
                block.become("code", "digits and codes without words")
            ordered.append((region.order + index / 1000, block))
    for number, region in enumerate(tables):
        for index, cell in enumerate(cells_of(region.box, members[id(region)], page.long_strokes)):
            kept = cell.is_number or is_data(" ".join(line.text for line in cell.lines))
            paragraphs = [cell.lines] if kept else split_paragraphs(cell.lines)
            for part, lines in enumerate(paragraphs):
                block = _block("number_cell" if kept else "cell", lines, page.index, "table")
                block.room = cell.room
                block.table, block.row, block.column = number, cell.row, cell.column
                ordered.append((region.order + index / 1000 + part / 100000, block))
    for region in figures:
        for index, lines in enumerate(gather(members[id(region)])):
            block = _block("figure_text", lines, page.index, region.label)
            ordered.append((region.order + index / 1000, block))
    ordered.sort(key=lambda item: item[0])
    blocks = [block for _, block in ordered]
    for lines in gather(loose):
        block = _block("unknown", lines, page.index, "")
        if sum(len(w.glyphs) for w in block.words if w.formula) > 0.5 * len(block.text):
            block.become("formula", "mostly mathematics, outside every region")
        insert(blocks, block)
    return PageLayout(
        index=page.index,
        width=page.width,
        height=page.height,
        blocks=blocks,
        tables=[region.box for region in tables],
        figures=[region.box for region in figures],
        strokes=page.long_strokes,
        links=page.links,
        glyphs=page.glyphs,
    )


def _block(role: str, lines: list[Line], page: int, label: str) -> Block:
    marker = None
    if role in ("body", "footnote", "note", "cell", "unknown"):
        marker, lines = without_marker(lines, note=role == "footnote")
    if role not in ("formula", "code", "figure_text", "page_number"):
        lines = mark_formulas(lines)
    return Block(role, lines, page, label, marker=marker)
