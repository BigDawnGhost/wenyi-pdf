"""Let paragraphs and displayed formulas make room for each other.

A translation is longer or shorter than the original. Two things may then leave their place, and
only up or down: paragraphs that follow each other without white share the place they have
together, and a displayed formula follows the text above it. The items of a list with bullets stay
together, however short they became. Everything else stays, so that a page can be read beside the
original, and so does whatever is not entirely ours to move: a formula with a drawing in it, or an
item whose bullet is a picture.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box, union
from ..page.glyphs import Glyph, Stroke
from ..page.paragraph import Object
from . import Typesetter

STEP = 0.05  # Between the pitches that are tried, in ems.
LEAST = 1.15  # Few originals set their lines closer.


@dataclass
class Move:
    """Something printed that goes down by ``down`` points, or up if that is negative."""

    item: Object
    down: float

    @property
    def box(self) -> Box:
        box = self.item.box
        return Box(box.x0, box.y0 + self.down, box.x1, box.y1 + self.down)


@dataclass(eq=False)
class _Part:
    """The text of one frame: a paragraph, or what a formula or a page break leaves of it."""

    unit: dict[str, Any]
    index: int
    block: Block
    pitch: float = 0.0
    heights: tuple[float, ...] = ()  # At its own pitch, and at every one that is tried.
    size: float = 0.0
    listed: bool = False  # The next one is an item of the same list.

    def __post_init__(self) -> None:
        self.frame = self.unit["frames"][self.index]
        self.start = self.place = self.frame["baseline"]

    def step(self, height: float, pitch: float) -> float:
        """From its first baseline to the first one of a text that goes on below it."""
        return height - self.size + pitch

    @property
    def last(self) -> float:
        """Its last baseline."""
        return self.place + self.step(self.heights[0], 0)


@dataclass(eq=False)
class _Formula:
    """A displayed formula with its number and its lines."""

    above: _Part
    glyphs: list[Glyph]
    strokes: list[Stroke]
    box: Box
    alone: bool  # Nothing stands close below it.


def arrange(
    engine: Typesetter, job: dict[str, Any], pages: list[PageLayout], chains: list[list[Block]]
) -> dict[int, list[Move]]:
    """Give frames of ``job`` a new baseline and pitch; return what else moves on each page.

    ``chains`` holds the blocks of every unit, in the order of ``job["units"]``.
    """
    parts = {
        id(block): _Part(unit, index, block)
        for unit, chain in zip(job["units"], chains)
        if unit["wide"]
        for index, block in enumerate(chain)
        if block.table is None
    }
    ours = {id(block) for chain in chains for block in chain}
    stacks = [stack for page in pages for stack in _stacks(page, parts)]
    formulas = {page.index: _formulas(page, parts, ours) for page in pages}
    stacked = {id(part.unit) for stack in stacks for part in stack}
    asked = stacked | {id(item.above.unit) for found in formulas.values() for item in found}
    units = [unit for unit in job["units"] if id(unit) in asked]
    if not units:
        return {}
    for unit in units:
        ratios = _ratios(unit) if id(unit) in stacked else []
        unit["tries"] = [ratio * unit["fixed"]["size"] for ratio in ratios]
    answers = {item["id"]: item for item in engine.measure({**job, "units": units})}
    for part in parts.values():
        if id(part.unit) in asked:
            answer = answers[part.unit["id"]]
            part.size, part.pitch = answer["size"], answer["pitch"]
            part.heights = tuple(answer["heights"][part.index])
    moves: dict[int, list[Move]] = {page.index: [] for page in pages}
    for stack in stacks:
        _share(stack)
        for part in stack:
            part.frame["baseline"], part.frame["pitch"] = part.place, part.pitch
            marker, down = part.block.marker, part.place - part.start
            if marker is not None and abs(down) > 0.05:
                name = f"{part.unit['id']}/marker"
                page = part.block.page
                item = Object(
                    name, page, marker.glyphs, marker.box, marker.y, marker.size, strokes=[]
                )
                moves[page].append(Move(item, down))
    for page, found in formulas.items():
        for number, item in enumerate(found):
            if up := _follow(item):
                name = f"{page + 1}/shown/{number}"
                box, size = item.box, item.above.size
                shown = Object(name, page, item.glyphs, box, box.y1, size, strokes=item.strokes)
                moves[page].append(Move(shown, -up))
    return {page: found for page, found in moves.items() if found}


def _ratios(unit: dict[str, Any]) -> list[float]:
    count = round((unit["wide"] - LEAST) / STEP)
    return [unit["wide"] - number * STEP for number in range(count + 1)]


# Paragraphs without white between them ------------------------------------------------------


def _stacks(page: PageLayout, parts: dict[int, _Part]) -> list[list[_Part]]:
    """Runs of paragraphs whose lines go on at one pitch, as those of most lists do."""
    after: dict[int, _Part] = {}
    before: dict[int, _Part] = {}
    for block in page.blocks:
        part = parts.get(id(block))
        if part is None:
            continue
        below = [
            other
            for other in page.blocks
            if other is not block
            and other.lines[0].y > block.lines[-1].y + 1
            and other.box.x_overlap(block.box) > 0
        ]
        if not below:
            continue
        other = min(below, key=lambda other: other.lines[0].y)
        following = parts.get(id(other))
        if following is None or id(following) in before:
            continue
        step = other.lines[0].y - block.lines[-1].y
        pitch = min(part.unit["pitch"], following.unit["pitch"], 1.3 * part.unit["size"])
        if step < 1.2 * pitch and _can_move(following, page):
            part.listed = _has_bullet(block) and _has_bullet(other)
            after[id(part)], before[id(following)] = following, part
    stacks = []
    for part in parts.values():
        if id(part) in after and id(part) not in before:
            stack = [part]
            while id(stack[-1]) in after:
                stack.append(after[id(stack[-1])])
            stacks.append(stack)
    return stacks


def _has_bullet(block: Block) -> bool:
    """Some programs print the letter "o" as a hollow one."""
    text = "" if block.marker is None else block.marker.text
    return bool(text) and (text == "o" or not any(map(str.isalnum, text)))


def _can_move(part: _Part, page: PageLayout) -> bool:
    """Whether nothing is drawn within a paragraph or in front of it, such as a bullet."""
    block, size = part.block, part.block.look.size
    box = block.box
    around = Box(box.x0 - 2.5 * size, box.y0, box.x1, box.y1)
    own = {id(line) for word in block.words for line in (*word.underline, word.bar)}
    formulas = [word.box.grow(0.5 * size) for word in block.words if word.formula]
    for line in [*page.strokes, *page.short_strokes]:
        if line.horizontal and _touch(around, line.box) and id(line) not in own:
            if not any(_touch(formula, line.box) for formula in formulas):
                return False
    # A coloured area below the text does no harm, if the text does not leave it.
    room = box.grow(0, 2 * size)
    return all(_holds(area, room) for area in page.drawings if _touch(around, area))


def _touch(box: Box, other: Box) -> bool:
    return box.x_overlap(other.grow(0.1)) > 0 and box.y_overlap(other.grow(0.1)) > 0


def _holds(outer: Box, inner: Box) -> bool:
    return (
        outer.x0 <= inner.x0
        and outer.y0 <= inner.y0
        and outer.x1 >= inner.x1
        and outer.y1 >= inner.y1
    )


def _share(stack: list[_Part]) -> None:
    """Set all at the widest pitch they have room for, each as near its place as possible.

    The first one stays, and an item goes up to the one before it. The last one takes at most
    half of the white below the stack.
    """
    tight = any(
        left.step(left.heights[0], left.pitch) > right.start - left.start + 0.05
        for left, right in zip(stack, stack[1:])
    )
    narrowest = min(part.pitch / part.size for part in stack)
    last = stack[-1]
    top = last.start - 0.88 * last.size
    printed = last.block.lines[-1].y + 0.12 * last.size
    bottom = max(printed, (printed + top + last.frame["reach"]) / 2, top + last.heights[0])
    for number, ratio in enumerate(_ratios(stack[0].unit), 1):
        if not tight and ratio < narrowest + STEP / 2:
            steps = [part.step(part.heights[0], part.pitch) for part in stack]
            for part, place in zip(stack, _places(stack, steps)):
                part.place = place
            return
        steps = [part.step(part.heights[number], ratio * part.size) for part in stack]
        # At a closer pitch a formula may need more room above a single line.
        height = last.heights[number]
        if last.pitch >= ratio * last.size:
            height = min(height, last.heights[0])
        limit = bottom - height + 0.88 * last.size
        places = _places(stack, steps)
        places[-1] = min(places[-1], limit)
        for index in range(len(places) - 2, -1, -1):
            places[index] = min(places[index], places[index + 1] - steps[index])
        if places[0] < stack[0].start - 0.05 or limit < last.start - 0.05:
            continue
        for part, place, following in zip(stack, places, [*places[1:], None]):
            part.place = place
            room = (bottom + 0.88 * part.size if following is None else following) - place
            own = part.heights[0] if following is None else part.step(part.heights[0], part.pitch)
            if part.pitch < ratio * part.size or own > room + 0.05:
                part.pitch = ratio * part.size
                part.heights = (part.heights[number], *part.heights[1:])
        return


def _places(stack: list[_Part], steps: list[float]) -> list[float]:
    places = [stack[0].start]
    for before, part, step in zip(stack, stack[1:], steps):
        place = places[-1] + step
        places.append(place if before.listed else max(part.start, place))
    return places


# Displayed formulas -------------------------------------------------------------------------


def _formulas(page: PageLayout, parts: dict[int, _Part], ours: set[int]) -> list[_Formula]:
    """The displayed formulas that stand below a translated text and can be moved."""
    found: list[_Formula] = []
    seen: set[int] = set()
    for block in sorted(page.blocks, key=lambda block: block.box.y0):
        if block.role != "formula" or id(block) in seen or block.label == "formula_number":
            continue
        inside = _in_column(page, block)
        group = [block]
        for other in inside:
            box = union(item.box for item in group)
            if other is block or other.box.y1 < box.y0:
                continue
            if other.box.y0 > box.y1 + 3 * block.look.size:
                break
            level = other.box.y_overlap(box) > 0.5 * other.box.height
            if other.role != "formula" and (id(other) in ours or not level):
                if other.box.cy > box.cy:
                    break
                continue
            group.append(other)
        seen.update(id(item) for item in group)
        others = [other for other in inside if all(other is not item for item in group)]
        above = [other for other in others if other.box.cy < union(i.box for i in group).y0]
        part = parts.get(id(max(above, key=lambda other: other.box.y1))) if above else None
        if part is not None and (formula := _movable(page, group, part, others)):
            found.append(formula)
    return found


def _in_column(page: PageLayout, formula: Block) -> list[Block]:
    """What stands in the same column, from top to bottom; nothing if there is no such column.

    The narrowest text that is as wide as the formula tells the column: an abstract above two
    columns is wider than either of them.
    """
    texts = [other.box for other in page.blocks if other.role == "body" and len(other.lines) > 1]
    box = formula.box
    around = [text for text in texts if text.x0 - 6 < box.x0 and box.x1 < text.x1 + 6]
    if not around:
        return []
    column = min(around, key=lambda text: text.width)
    elsewhere = [text for text in texts if text.x_overlap(column) == 0]
    return sorted(
        (
            other
            for other in page.blocks
            if column.x0 - 6 < other.box.cx < column.x1 + 6
            or other.label == "formula_number"
            and not any(text.x0 - 6 < other.box.cx < text.x1 + 6 for text in elsewhere)
        ),
        key=lambda other: other.box.y0,
    )


def _movable(
    page: PageLayout, group: list[Block], above: _Part, others: list[Block]
) -> _Formula | None:
    """The formula with everything that belongs to it, unless something there cannot move."""
    size = above.block.look.size
    words = [word for block in group for word in block.words]
    words += [block.marker for block in group if block.marker is not None]
    glyphs = [glyph for word in words for glyph in word.glyphs]
    box = union(word.box for word in words)
    around = box.grow(0.3 * size, 0.35 * size)
    lines = [line for line in [*page.strokes, *page.short_strokes] if _touch(around, line.box)]
    if any(word.link is not None for word in words) or any(not line.alone for line in lines):
        return None
    box = union([box, *(line.box for line in lines)])
    if not _holds(around.grow(0.5 * size), box):
        return None  # A line that goes on beyond the formula is not a part of it.
    room = Box(box.x0, above.block.box.y1, box.x1, box.y1)
    if any(
        _touch(around, drawing) and not _holds(drawing, room)
        for drawing in [*page.drawings, *page.tables, *page.figures]
    ):
        return None
    own = {id(glyph) for glyph in glyphs}
    if any(box.y0 < other.box.cy < box.y1 for other in others) or any(
        id(glyph) not in own
        and not glyph.hidden
        and glyph.text.strip()
        and box.contains(glyph.box.cx, glyph.box.cy)
        for glyph in page.glyphs
    ):
        return None
    below = [
        other.box.y0
        for other in others
        if other.box.cy > box.cy and other.role not in ("header", "footer", "page_number")
    ]
    below += [
        other.y0
        for other in [*page.tables, *page.figures, *(line.box for line in page.strokes)]
        if other.y0 > box.y1 and other.x_overlap(box) > 0
    ]
    white = box.y0 - above.block.box.y1
    alone = min(below, default=page.height) - box.y1 > 3 * max(white, size)
    return _Formula(above, glyphs, lines, box, alone)


def _follow(formula: _Formula) -> float:
    """How far a formula goes up, if the text above it ends higher than the original did.

    With a text close below, half of the way: then the white above and below it is alike.
    """
    part = formula.above
    if not part.heights or not part.heights[0]:
        return 0.0
    higher = part.block.lines[-1].y - part.last
    if higher < 0.6 * part.size:
        return 0.0
    return higher if formula.alone else higher / 2


def boxes_of(moves: Iterable[Move]) -> list[Box]:
    """Where the page changes: the places that were left, and the new ones."""
    return [
        box.grow(1, 0.15 * move.item.size) for move in moves for box in (move.item.box, move.box)
    ]
