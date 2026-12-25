"""Give every word its region: the boxes of a layout model cut words and lines off."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence

from ..page.blocks import Block
from ..page.geometry import Box, union
from ..page.regions import Region
from ..page.text import Line, Word, lines_of
from .roles import ROLES


def share(inner: Box, outer: Box) -> float:
    return inner.overlap(outer) / inner.area if inner.area else 0.0


def assign(
    words: list[Word],
    texts: list[Region],
    tables: list[Region],
    figures: list[Region],
    icons: Sequence[Region] = (),
) -> tuple[dict[int, list[Word]], list[Word]]:
    members: dict[int, list[Word]] = defaultdict(list)
    loose: list[Word] = []
    for word in words:
        best = None
        for group, least in ((icons, 0.6), (tables, 0.5), (texts, 0.5), (figures, 0.6)):
            hits = [region for region in group if share(word.box, region.box) >= least]
            if hits:
                best = min(hits, key=lambda region: region.box.area)
                break
        if best is None:
            loose.append(word)
        else:
            members[id(best)].append(word)
    # The model's boxes cut words off at their edges. Words that go on on the same line belong in.
    loose = _next_lines(texts, members, loose)
    changed = True
    while changed and loose:
        changed = False
        for region in texts:
            own = members[id(region)]
            for word in list(loose):
                if any(
                    abs(word.y - other.y) < 0.15 * other.size
                    and abs(word.size - other.size) < 0.1 * other.size
                    and -other.size
                    < max(word.box.x0 - other.box.x1, other.box.x0 - word.box.x1)
                    < 0.8 * other.size
                    for other in own
                ):
                    own.append(word)
                    loose.remove(word)
                    changed = True
    _whole_formulas(texts, members, loose)
    return members, loose


def _whole_formulas(texts: list[Region], members: dict[int, list[Word]], loose: list[Word]) -> None:
    """An index may hang out of the region its formula is in, or reach into the next one."""
    parts: dict[int, Counter[int]] = defaultdict(Counter)
    for region in texts:
        for word in members[id(region)]:
            if word.frame is not None:
                parts[word.frame][id(region)] += len(word.glyphs)
    homes = {frame: count.most_common(1)[0][0] for frame, count in parts.items()}
    others = [members[id(region)] for region in texts]
    for own in [loose, *others]:
        for word in list(own):
            home = members[homes[word.frame]] if word.frame in homes else own
            if home is not own:
                own.remove(word)
                home.append(word)


def _next_lines(
    texts: list[Region], members: dict[int, list[Word]], loose: list[Word]
) -> list[Word]:
    """Take in a line right above or below a region that keeps the region's pitch and width."""
    for region in texts:
        if ROLES[region.label] not in ("body", "toc", "reference", "footnote"):
            continue
        for _ in range(3):
            own = lines_of(members[id(region)])
            if len(own) < 3 or not loose:
                break
            pitches = sorted(b.y - a.y for a, b in zip(own, own[1:]))
            pitch, size = pitches[len(pitches) // 2], own[0].size
            box = union(line.box for line in own)
            taken = []
            for edge, sign in ((own[0], -1), (own[-1], 1)):
                row = [
                    word
                    for word in loose
                    if abs((word.y - edge.y) * sign - pitch) < 0.25 * pitch
                    and abs(word.size - edge.size) < 0.1 * size
                    and box.x0 - size < word.box.x0
                    and word.box.x1 < box.x1 + size
                ]
                if row:
                    taken += row
            if not taken:
                break
            members[id(region)] += taken
            loose = [word for word in loose if not any(word is other for other in taken)]
    return loose


def gather(words: list[Word]) -> list[list[Line]]:
    """Group text outside every region into blocks of level, similar lines."""
    blocks: list[list[Line]] = []
    for line in lines_of(words, gap=1.5):
        bold = line.words[0].font.bold
        for block in blocks:
            last = block[-1]
            if (
                0 < line.y - last.y < 1.6 * line.size
                and abs(line.size - last.size) < 0.06 * line.size
                and last.words[0].font.bold == bold
                and last.words[0].color == line.words[0].color
                and line.box.x_overlap(last.box) > 0.5 * min(line.box.width, last.box.width)
            ):
                block.append(line)
                break
        else:
            blocks.append([line])
    return blocks


def insert(blocks: list[Block], block: Block) -> None:
    """Put a block the model did not order in front of the next one in its column."""
    below = [
        index
        for index, other in enumerate(blocks)
        if other.box.y0 >= block.box.y1 - 2 and other.box.x_overlap(block.box) > 0
    ]
    if below:
        nearest = min(below, key=lambda index: (round(blocks[index].box.y0), index))
        table = blocks[nearest].table
        while table is not None and nearest and blocks[nearest - 1].table == table:
            nearest -= 1
        blocks.insert(nearest, block)
        return
    above = [
        index
        for index, other in enumerate(blocks)
        if other.box.y1 <= block.box.y0 + 2 and other.box.x_overlap(block.box) > 0
    ]
    blocks.insert(max(above) + 1 if above else len(blocks), block)
