"""Where on the page a translation may stand, and how it is aligned there."""

from __future__ import annotations

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box


def columns_of(page: PageLayout) -> list[tuple[float, float]]:
    """The left and right edges the running text keeps to; the widest text stands in for them."""
    found: list[tuple[float, float]] = []
    for roles in (("body", "footnote"), ("reference",)):  # A page of nothing but references.
        for block in sorted(page.blocks, key=lambda b: -b.box.width):
            if block.role not in roles or len(block.lines) < 2:
                continue
            box = block.box
            if not any(x0 - 6 < box.cx < x1 + 6 for x0, x1 in found):
                found.append((box.x0, box.x1))
        if found:
            break
    if not found:
        text = [block.box for block in page.blocks if block.role in ("body", "title", "caption")]
        if text:
            found.append((min(box.x0 for box in text), max(box.x1 for box in text)))
    return found


def alignment_of(block: Block, page: PageLayout, columns: list[tuple[float, float]]) -> str:
    lines = [line.box for line in block.lines]
    size = block.look.size
    if block.table is not None and (walls := _walls(block, page)):
        middle = (walls[0] + walls[1]) / 2
        near = 0.03 * (walls[1] - walls[0])
        if (
            all(abs(box.cx - middle) < near for box in lines)
            and lines[0].x0 - walls[0] > 0.8 * size
        ):
            return "center"
    column = next(((x0, x1) for x0, x1 in columns if x0 - 6 < block.box.cx < x1 + 6), None)
    left, right = column or (0.0, page.width)
    middles = ((left + right) / 2, page.width / 2)
    if block.role in ("title", "caption") and block.table is None:
        # Equal margins on both sides, too exact and too wide for chance.
        exact = any(all(abs(box.cx - m) < 0.15 * size for box in lines) for m in middles)
        uneven = _spread([box.x0 for box in lines]) > 0.1 * size
        if exact and (uneven or all(box.x0 > left + 1.2 * size for box in lines)):
            return "center"
    if len(lines) > 1:
        lefts = [box.x0 for box in lines[1:]]
        rights = [box.x1 for box in lines[:-1]]
        centers = [box.cx for box in lines]
        if _spread(centers) < 0.25 * size and _spread([box.x0 for box in lines]) > 0.5 * size:
            return "center"
        if _spread(lefts) < 0.4 * size:
            return "justify" if len(lines) > 2 and _spread(rights) < 0.15 * size else "left"
        if _spread([box.x1 for box in lines]) < 0.4 * size:
            return "right"
        return "left"
    box = lines[0]
    if block.table is not None:
        peers = [
            other.box
            for other in page.blocks
            if other.table == block.table and other.column == block.column and other is not block
        ]
        if sum(abs(box.x0 - peer.x0) < 1.5 for peer in peers) >= max(1, len(peers) // 4):
            return "left"
        if sum(abs(box.x1 - peer.x1) < 1.5 for peer in peers) >= max(1, len(peers) // 4):
            return "right"
        return "center" if peers and block.row == 0 else "left"
    if block.role in ("header", "footer") and box.x0 > page.width / 2:
        # A running head on the right ends at the margin or the page number; an address does not.
        others = [other for other in page.blocks if other.role == block.role and other is not block]
        return "left" if any(abs(other.box.x0 - box.x0) < 1.5 for other in others) else "right"
    if box.width > 0.8 * (right - left):
        return "left"
    if box.x0 > left + 2 * size and any(abs(box.cx - m) < 0.012 * page.width for m in middles):
        return "center"
    if abs(box.x1 - right) < 1.5 and box.x0 > (left + right) / 2:
        return "right"
    return "left"


def _walls(block: Block, page: PageLayout) -> tuple[float, float] | None:
    """The upright strokes or table edges a cell stands between, if there is a stroke at all."""
    box = block.box
    table = page.tables[block.table]
    upright = [r.box.cx for r in page.strokes if not r.horizontal and r.box.y_overlap(box) > 0]
    left = [x for x in upright if x <= box.x0]
    right = [x for x in upright if x >= box.x1]
    if not left and not right:
        return None
    return max(left, default=table.x0), min(right, default=table.x1)


def _collide(one: Box, other: Box) -> bool:
    return one.x_overlap(other) > 1 and one.y_overlap(other) > 0.5 * min(one.height, other.height)


def _spread(values: list[float]) -> float:
    return max(values) - min(values)


def frame_of(
    block: Block, page: PageLayout, columns: list[tuple[float, float]], align: str
) -> tuple[dict[str, float], float]:
    """The space a block may use: its own, and what lies empty beside and below it."""
    box, size = block.box, block.look.size
    lines = [line.box.x0 for line in block.lines]
    x0, x1 = min(lines), box.x1
    others = [min(lines[1:])] if len(lines) > 1 else [lines[0]]
    indent = lines[0] - others[0] if align in ("left", "justify") else 0.0
    # However little it is, the text may not begin on the number in front of it.
    marked = block.marker is not None and others[0] < block.marker.box.x1
    if abs(indent) < 0.4 * size and not marked:
        indent = 0.0
    column = next(((a, b) for a, b in columns if a - 6 < x0 < b and x1 < b + 6), None)
    obstacles = [other.box for other in page.blocks if other is not block]
    obstacles += [other.marker.box for other in page.blocks if other.marker is not None]
    obstacles += [table for table in page.tables if block.table is None]
    obstacles += page.figures if block.role != "figure_text" else []
    strokes = [stroke.box for stroke in page.strokes]
    if block.room is not None:
        limit = block.room.x1
    elif align == "justify" and len(block.lines) > 3:
        limit = x1  # So many lines do not end at one place by chance.
    elif column is not None:
        limit = max(x1, column[1])
    else:
        limit = max(x1, page.width - max(18.0, min(box.x0, 60.0)))
    level = Box(0, box.y0, 1, box.y1)
    beside = [
        o.x0 - 0.4 * size
        for o in [*obstacles, *strokes, *page.drawings]
        if o.x0 >= x1 - 0.5 and (o.y_overlap(level) > 1 or box.y0 < o.cy < box.y1)
    ]
    right = max(x1, min([limit, *beside]))
    if align == "center":
        reach = min(right - box.cx, box.cx - (column[0] if column else 18.0))
        free = [box.cx - o.x1 for o in obstacles if o.x1 <= x0 + 0.5 and o.y_overlap(level) > 1]
        reach = max(box.width / 2, min([reach, *free]))
        x0, right = box.cx - reach, box.cx + reach
    elif align == "right":
        start = column[0] if column else 18.0
        free = [o.x1 + 0.4 * size for o in obstacles if o.x1 <= x0 + 0.5 and o.y_overlap(level) > 1]
        x0, right = min(x0, max([start, *free])), x1
    elif block.table is not None:
        # Where two cells touch, a line of one may have taken in words of the other.
        cells = [other.box for other in page.blocks if other.table == block.table]
        right = min([right, *(o.x0 for o in cells if o.x0 > x0 + size and _collide(o, box))])
    span = Box(x0, 0, right, 1)
    foot = max([other.box.y1 for other in page.blocks if other.role != "page_number"], default=0)
    clear = block.room.y1 if block.room is not None else min(max(foot, box.y1), page.height)
    for other in [*obstacles, *strokes]:
        if other.y0 >= box.y1 - 0.25 * size and other.x_overlap(span) > 0:
            clear = min(clear, other.y0 - 0.5 * size)
    top = block.lines[0].y - 0.88 * size
    # Descenders of the last line may reach as far as those of the original did. Wider lines may
    # not, if something follows at once: then the last baseline comes no nearer to it. Else they
    # may take half of the white, so that a text as long as before is not set closer than others.
    own = (box.y1 + clear) / 2 if clear > box.y1 else block.lines[-1].y + 0.12 * size
    height = max(clear, box.y1) - top
    # A formula in the first line may reach above it, and it did so in the original.
    over = min(max(0.0, top - box.y0), size)
    return (
        {
            "x": x0,
            "baseline": block.lines[0].y,
            "width": right - x0,
            "height": max(height, 1.0 * size),
            "printed": max(box.y1 - top, 1.0 * size),
            "own": own - top,
            "reach": clear - top,
            "over": over,
        },
        indent,
    )
