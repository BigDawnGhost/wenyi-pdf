"""Decide what every piece of text on one page is.

Every rule here has an answer that does no harm, for when it fails on a page nobody thought of:
the text stays one paragraph, the number stays in it, the table stays as it is.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Any

from ..page.blocks import Block, PageLayout
from ..page.glyphs import Page
from ..page.problems import STRICT, Problems
from ..page.regions import Region
from ..page.text import Line, lines_of, words_of
from .assign import assign, gather, insert, share
from .contents import entries_of
from .data import is_data
from .formulas import mark_formulas
from .legends import cut_at_drawings
from .lists import name_bullets, without_marker
from .marks import find_bars, find_small_signs, mark_words
from .paragraphs import split_paragraphs
from .roles import FIGURES, ROLES
from .tables import cells_of
from .terms import split_term
from .wraps import find_icons

# What can be left out, by the name of its function. The conditions in ``PARAGRAPH_RULES`` have
# names of their own.
PAGE_RULES = {
    "small-signs": "find_small_signs",
    "drawn-bars": "find_bars",
    "icons": "find_icons",
    "bullets": "name_bullets",
    "terms": "split_term",
    "contents": "entries_of",
    "legends": "cut_at_drawings",
    "paragraphs": "split_paragraphs",
    "markers": "without_marker",
    "formulas": "mark_formulas",
    "tables": "cells_of",
    "data": "is_data",
}


def structure_page(
    page: Page,
    regions: Sequence[Region],
    problems: Problems = STRICT,
    without: Collection[str] = (),
) -> PageLayout:
    left_out = {PAGE_RULES[name] for name in without if name in PAGE_RULES}

    def attempt(rule: Callable[..., Any], *args: Any, default: Any = None) -> Any:
        if rule.__name__ in left_out:
            return default
        return problems.attempt(
            f"page {page.index + 1}, {rule.__name__.strip('_')}", rule, *args, default=default
        )

    words = words_of(page.glyphs)
    mark_words(words, page, regions)
    attempt(find_small_signs, words, page)
    words += attempt(find_bars, words, page, regions, default=[])
    tables = [region for region in regions if region.label == "table"]
    figures = [region for region in regions if region.label in FIGURES]
    texts = [
        region
        for region in regions
        if region.label in ROLES and not any(share(region.box, table.box) > 0.7 for table in tables)
    ]
    icons = attempt(find_icons, words, texts, page.drawings, default=[])
    members, loose = assign(words, texts, tables, figures, icons)
    ordered: list[tuple[float, Block]] = []
    lines_in = {id(region): lines_of(members[id(region)]) for region in texts}
    attempt(name_bullets, [line for lines in lines_in.values() for line in lines])
    for region in texts:
        role = ROLES[region.label]
        lines = lines_in[id(region)]
        if role == "body" and (terms := attempt(split_term, lines, page)):
            for index, part in enumerate(terms):
                block = _block("cell", part, page.index, region.label, attempt)
                block.reasons.append("body → cell: a term and its definition")
                ordered.append((region.order + index / 1000, block))
            continue
        if role == "toc" and (entries := attempt(entries_of, lines)) is not None:
            for index, (entry, part) in enumerate(entries):
                name = "toc" if entry else "page_number"
                block = _block(name, part, page.index, region.label, attempt)
                block.room = region.box if entry else None
                ordered.append((region.order + index / 1000, block))
            continue
        parts = [lines] if lines else []
        if role not in ("formula", "code", "figure_text"):
            prose = role not in ("title", "header", "footer")
            groups = attempt(cut_at_drawings, lines, page, default=parts) if prose else parts
            parts = [
                part
                for group in groups
                for part in attempt(split_paragraphs, group, prose, without, default=[group])
            ]
        for index, part in enumerate(parts):
            block = _block(role, part, page.index, region.label, attempt)
            if role == "body" and attempt(is_data, block.text, default=False):
                block.become("code", "digits and codes without words")
            ordered.append((region.order + index / 1000, block))
    for number, region in enumerate(tables):
        cells = attempt(cells_of, region.box, members[id(region)], page.long_strokes, default=[])
        for index, cell in enumerate(cells):
            text = " ".join(line.text for line in cell.lines)
            kept = cell.is_number or attempt(is_data, text, default=False)
            paragraphs = [cell.lines]
            if not kept:
                paragraphs = attempt(
                    split_paragraphs, cell.lines, True, without, default=paragraphs
                )
            for part, lines in enumerate(paragraphs):
                name = "number_cell" if kept else "cell"
                block = _block(name, lines, page.index, "table", attempt)
                block.room = cell.room
                block.table, block.row, block.column = number, cell.row, cell.column
                ordered.append((region.order + index / 1000 + part / 100000, block))
    for region in [*figures, *icons]:
        for index, lines in enumerate(attempt(gather, members[id(region)], default=[])):
            block = _block("figure_text", lines, page.index, region.label, attempt)
            ordered.append((region.order + index / 1000, block))
    ordered.sort(key=lambda item: item[0])
    blocks = [block for _, block in ordered]
    for lines in attempt(gather, loose, default=[]):
        block = _block("unknown", lines, page.index, "", attempt)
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
        short_strokes=page.short_strokes,
        drawings=page.drawings,
    )


def _block(
    role: str, lines: list[Line], page: int, label: str, attempt: Callable[..., Any]
) -> Block:
    marker = None
    if role in ("body", "footnote", "note", "cell", "unknown"):
        marker, lines = attempt(without_marker, lines, role == "footnote", default=(None, lines))
    if role not in ("formula", "code", "figure_text", "page_number"):
        lines = attempt(mark_formulas, lines, default=lines)
    return Block(role, lines, page, label, marker=marker)
