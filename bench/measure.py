"""Measure the rules against the tags of tagged PDFs."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from tags import Tagged

from wenyi_pdf.page.blocks import PageLayout
from wenyi_pdf.rules.roles import TRANSLATED

_CONSTANTS = re.compile(r"^[0-9a-fA-F]{32,}$")
MATCH = 0.9  # Shared glyphs over all glyphs of the two pieces.
PROSE = {"body", "title", "caption", "footnote", "toc"}


@dataclass
class Score:
    pieces: Counter[str] = field(default_factory=Counter)  # Tagged pieces of text, by kind.
    whole: Counter[str] = field(default_factory=Counter)  # Those found with the same extent.
    split: Counter[str] = field(default_factory=Counter)  # Spread over several blocks.
    merged: Counter[str] = field(default_factory=Counter)  # In a block with other pieces.
    roles: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    misses: list[tuple[int, str, str, str]] = field(default_factory=list)

    def add(self, other: Score) -> None:
        for name in ("pieces", "whole", "split", "merged"):
            getattr(self, name).update(getattr(other, name))
        for kind, roles in other.roles.items():
            self.roles[kind].update(roles)
        self.misses += other.misses

    def share(self, *kinds: str) -> float:
        chosen = kinds or tuple(self.pieces)
        return sum(self.whole[k] for k in chosen) / max(1, sum(self.pieces[k] for k in chosen))

    def right_role(self) -> float:
        """Share of glyphs that are rightly translated or kept."""
        good = total = 0
        for kind, roles in self.roles.items():
            for role, count in roles.items():
                total += count
                good += count * _agrees(kind, role)
        return good / max(1, total)


def _agrees(kind: str, role: str) -> bool:
    if kind == "artifact":
        return role in ("header", "footer", "page_number")
    if kind == "figure":
        return role == "figure_text"
    if kind == "cell":
        return role in ("cell", "number_cell")
    if kind in ("body", "footnote", "caption", "toc", "title"):
        return role in TRANSLATED - {"header", "footer"} | {"reference", "number_cell", "authors"}
    return True


def score_page(page: PageLayout, tags: list[Tagged]) -> Score:
    """Compare one page. Some differences are conventions, not faults, and do not count:

    a paragraph may run through several columns; the dots and page number of a contents entry,
    and its own number, are pieces of their own; so are words that a tab sets apart on one line;
    a cell may be found as its tagged paragraphs; lines of constants are nobody's text.
    """
    score = Score()
    owner: dict[int, int] = {}
    block_of: dict[int, int] = {}
    roles: dict[int, str] = {}
    sizes: Counter[int] = Counter()
    pieces: dict[object, int] = {}
    head: dict[int, object] = {}
    place = {id(block): index for index, block in enumerate(page.blocks)}
    entry = -1
    for index, block in enumerate(page.blocks):
        # The tags know cells; the paragraphs inside one cell are the rules' own work.
        key = index if block.table is None else (block.table, block.row, block.column)
        if block.before is not None and id(block.before) in place:
            key = head[place[id(block.before)]]
        if block.role == "toc" and entry >= 0:
            key = entry  # "Chapter 1" and its title.
        head[index] = key
        entry = key if block.role == "toc" else -1
        number = pieces.setdefault(key, index)
        marker = block.marker.glyphs if block.marker is not None else []
        for glyph in marker:
            roles[id(glyph)] = block.role
        for word in block.words:
            for glyph in word.glyphs:
                owner[id(glyph)] = number
                block_of[id(glyph)] = index
                roles[id(glyph)] = block.role
                sizes[number] += 1
    in_block = Counter(block_of.values())
    known: Counter[int] = Counter()
    parts: list[tuple[Tagged, Counter[int]]] = []
    for tag in tags:
        for glyph in tag.glyphs:
            if id(glyph) in roles:
                score.roles[tag.kind][roles[id(glyph)]] += 1
        glyphs = [glyph for glyph in tag.glyphs if id(glyph) in owner]
        if any(roles[id(glyph)] == "toc" for glyph in glyphs):
            glyphs = [glyph for glyph in glyphs if roles[id(glyph)] != "page_number"]
        found = Counter(owner[id(glyph)] for glyph in glyphs)
        parts.append((tag, found))
        known.update(found)
    for tag, found in parts:
        text = "".join(glyph.text for glyph in tag.glyphs)
        total = sum(found.values())
        if tag.kind not in PROSE | {"cell"} or total < 2 or not any(map(str.isalpha, text)):
            continue
        if _CONSTANTS.match(text):
            continue
        score.pieces[tag.kind] += 1
        best, shared = found.most_common(1)[0]
        if shared / (total + known[best] - shared) >= MATCH:
            score.whole[tag.kind] += 1
            continue
        if _parted_by_tabs(tag, owner, known) or _in_paragraphs(tag, block_of, in_block):
            score.whole[tag.kind] += 1
            continue
        broken, joined = shared < MATCH * total, known[best] > shared / MATCH
        score.split[tag.kind] += broken
        score.merged[tag.kind] += joined
        what = "split" if broken else "merged"
        score.misses.append((page.index + 1, tag.kind, what, text[:90]))
    return score


def _parted_by_tabs(tag: Tagged, owner: dict[int, int], known: Counter[int]) -> bool:
    """Whether a tagged line was only cut where a wide gap parts it, into pieces of its own."""
    glyphs = sorted((g for g in tag.glyphs if id(g) in owner), key=lambda g: g.box.x0)
    size = max(glyph.size for glyph in glyphs)
    if max(g.y for g in glyphs) - min(g.y for g in glyphs) > 0.5 * size:
        return False
    parts = Counter(owner[id(glyph)] for glyph in glyphs)
    cuts = 0
    for left, right in zip(glyphs, glyphs[1:]):
        if owner[id(left)] != owner[id(right)]:
            cuts += 1
            if right.box.x0 - left.box.x1 < 1.2 * size:
                return False
    return cuts == len(parts) - 1 and all(known[k] <= n / MATCH for k, n in parts.items())


def _in_paragraphs(tag: Tagged, block_of: dict[int, int], sizes: Counter[int]) -> bool:
    """Whether the paragraphs tagged inside a cell were each found whole."""
    if len(tag.parts) < 2:
        return False
    for part in tag.parts.values():
        found = Counter(block_of[id(glyph)] for glyph in part if id(glyph) in block_of)
        if not found:
            continue
        best, shared = found.most_common(1)[0]
        if shared / (sum(found.values()) + sizes[best] - shared) < MATCH:
            return False
    return True
