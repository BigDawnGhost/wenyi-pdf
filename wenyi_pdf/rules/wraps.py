"""Paragraphs whose lines run around a picture, and the letters printed on it."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from itertools import groupby

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box
from ..page.regions import Region
from ..page.text import Word


def find_icons(words: list[Word], texts: Sequence[Region], drawings: list[Box]) -> list[Region]:
    """Small drawings with a few letters on them, such as "TIP", within a region of text.

    At least two lines run beside one, so it is no word with a coloured background.
    """
    found: list[Region] = []
    for drawing in drawings:
        if not 10 < min(drawing.width, drawing.height) <= max(drawing.width, drawing.height) < 100:
            continue
        region = next((r for r in texts if r.box.overlap(drawing) > 0.5 * drawing.area), None)
        if region is None:
            continue
        near = [word for word in words if region.box.contains(word.box.cx, word.box.cy)]
        inside = [word for word in near if drawing.contains(word.box.cx, word.box.cy)]
        others = [word for word in near if not drawing.contains(word.box.cx, word.box.cy)]
        if not inside or not others or sum(len(word.text) for word in inside) > 12:
            continue
        size = statistics.median(word.size for word in others)
        beside = [word for word in others if word.box.y_overlap(drawing) > 0.5 * word.box.height]
        if (
            max(drawing.width, drawing.height) < 8 * size
            and len({round(word.y) for word in beside}) > 1
            and all(word.box.x_overlap(drawing) < 0.1 * size for word in beside)
        ):
            found.append(Region("image", region.score, drawing, region.order))
    return found


def part_beside_pictures(pages: list[PageLayout]) -> None:
    """Cut a paragraph where its lines get shorter for a picture, or longer again below it.

    The parts stay one text, which flows through them as it does through columns.
    """
    for page in pages:
        for block in list(page.blocks):
            if block.role not in ("body", "footnote", "note", "unknown") or len(block.lines) < 3:
                continue
            beside = _beside(block, [*page.drawings, *page.figures])
            runs = [list(run) for _, run in groupby(range(len(beside)), beside.__getitem__)]
            if len(runs) < 2:
                continue
            lines, last, place = block.lines, block, page.blocks.index(block)
            block.lines = [lines[index] for index in runs[0]]
            for run in runs[1:]:
                part = Block(block.role, [lines[index] for index in run], block.page, block.label)
                part.reasons.append("goes on beside or below a picture")
                part.before, part.after, last.after = last, last.after, part
                if part.after is not None:
                    part.after.before = part
                last, place = part, place + 1
                page.blocks.insert(place, part)


def _beside(block: Block, drawn: list[Box]) -> list[bool]:
    """For every line, whether a picture keeps it from the edge the other lines reach."""
    box, size = block.box, block.look.size
    lines = [line.box for line in block.lines]
    pictures = [
        picture
        for picture in drawn
        if min(picture.width, picture.height) > 1.2 * size
        and picture.x_overlap(box) > size
        and picture.y_overlap(box) > size
        and all(line.overlap(picture) < 0.05 * line.area for line in lines)
    ]
    return [any(line.y_overlap(picture) > 0.2 * size for picture in pictures) for line in lines]
