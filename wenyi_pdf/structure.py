"""Decide what every piece of text on a page is, then correct it with the whole document."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence

from .blocks import (
    ENDING,
    Block,
    PageLayout,
    is_data,
    marker_of,
    split_paragraphs,
    without_marker,
)
from .formulas import mark_formulas
from .geometry import Box, union
from .layout import Region
from .read import Page
from .tables import cells_of, without_leaders
from .text import Line, Word, lines_of, words_of

ROLES = {
    "text": "body",
    "abstract": "body",
    "aside_text": "body",
    "content": "toc",
    "doc_title": "title",
    "paragraph_title": "title",
    "figure_title": "caption",
    "header": "header",
    "footer": "footer",
    "number": "page_number",
    "footnote": "footnote",
    "vision_footnote": "note",
    "reference": "reference",
    "reference_content": "reference",
    "algorithm": "code",
    "display_formula": "formula",
    "formula_number": "formula",
    "seal": "figure_text",
    "vertical_text": "figure_text",
}
FIGURES = {"image", "chart", "header_image", "footer_image"}
# Text that interrupts a paragraph without ending it.
ASIDE = {"caption", "cell", "number_cell", "figure_text", "footnote", "note", "header", "footer"}
ASIDE |= {"page_number", "formula"}


def structure_page(page: Page, regions: Sequence[Region]) -> PageLayout:
    words = words_of(page.glyphs)
    _mark(words, page, regions)
    tables = [region for region in regions if region.label == "table"]
    figures = [region for region in regions if region.label in FIGURES]
    texts = [
        region
        for region in regions
        if region.label in ROLES
        and not any(_share(region.box, table.box) > 0.7 for table in tables)
    ]
    members, loose = _assign(words, texts, tables, figures)
    ordered: list[tuple[float, Block]] = []
    for region in texts:
        role = ROLES[region.label]
        lines = lines_of(members[id(region)])
        if role == "body" and (terms := _terms(lines, page)):
            for index, part in enumerate(terms):
                block = _block("cell", part, page.index, region.label)
                block.reasons.append("body → cell: a term and its definition")
                ordered.append((region.order + index / 1000, block))
            continue
        if role == "toc":
            for index, (entry, part) in enumerate(_entries(lines)):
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
        for index, cell in enumerate(cells_of(region.box, members[id(region)], page.rules)):
            kept = cell.is_number or is_data(" ".join(line.text for line in cell.lines))
            paragraphs = [cell.lines] if kept else split_paragraphs(cell.lines)
            for part, lines in enumerate(paragraphs):
                block = _block("number_cell" if kept else "cell", lines, page.index, "table")
                block.room = cell.room
                block.table, block.row, block.column = number, cell.row, cell.column
                ordered.append((region.order + index / 1000 + part / 100000, block))
    for region in figures:
        for index, lines in enumerate(_gather(members[id(region)])):
            block = _block("figure_text", lines, page.index, region.label)
            ordered.append((region.order + index / 1000, block))
    ordered.sort(key=lambda item: item[0])
    blocks = [block for _, block in ordered]
    for lines in _gather(loose):
        block = _block("unknown", lines, page.index, "")
        if sum(len(w.glyphs) for w in block.words if w.formula) > 0.5 * len(block.text):
            block.become("formula", "mostly mathematics, outside every region")
        _insert(blocks, block)
    return PageLayout(
        index=page.index,
        width=page.width,
        height=page.height,
        blocks=blocks,
        tables=[region.box for region in tables],
        figures=[region.box for region in figures],
        rules=page.rules,
        links=page.links,
        glyphs=page.glyphs,
    )


def _entries(lines: list[Line]) -> list[tuple[bool, list[Line]]]:
    """Split a table of contents into entries and the page numbers that stay where they are."""
    bare = [(line, without_leaders(line.words)) for line in lines]
    rows = [(line, words) for line, words in bare if words]
    edges = [words[-1].box.x1 for _, words in rows if _PAGE_NUMBER.match(words[-1].text)]
    starts = [words[0].box.x0 for _, words in rows]
    found: list[tuple[bool, list[Line]]] = []
    entry: list[Line] = []

    def close() -> None:
        nonlocal entry
        if entry:
            found.append((True, entry))
        entry = []

    for line, words in rows:
        last = words[-1]
        numbered = bool(_PAGE_NUMBER.match(last.text)) and (
            len(words) == 1
            or last.box.x0 - words[-2].box.x1 > line.size
            or sum(abs(last.box.x1 - edge) < 1.5 for edge in edges) > 2
        )
        if numbered:
            words = words[:-1]
        # "Chapter 1" or "2.1" before a tab is a piece of its own and starts an entry.
        stop = int(len(words) > 1 and bool(_ENTRY_NUMBER.match(words[0].text)))
        for index, (left, right) in enumerate(zip(words, words[1:]), 1):
            if stop:
                break
            gap = (right.box.x0 - left.box.x1) / line.size
            shared = sum(abs(right.box.x0 - start) < 1 for start in starts) > 1
            if gap > 0.7 or (gap > 0.3 and shared):
                stop = index
                break
        if stop:
            close()
            found.append((True, [Line(words[:stop])]))
        if words:
            entry.append(Line(words[stop:]))
        if numbered:
            close()
            found.append((False, [Line([last])]))
    close()
    return found


def _terms(lines: list[Line], page: Page) -> list[list[Line]] | None:
    """Split "term   definition" at its tab stop, if other lines of the page use the same one."""
    if not lines or marker_of(lines[0]) is not None:
        return None
    for index, (left, right) in enumerate(zip(lines[0].words, lines[0].words[1:]), 1):
        if right.box.x0 - left.box.x1 > 1.1 * lines[0].size:
            stop = right.box.x0
            break
    else:
        return None
    if any(abs(line.box.x0 - stop) > 2 for line in lines[1:]):
        return None
    starts = {
        round(b.y)
        for a, b in zip(page.glyphs, page.glyphs[1:])
        if abs(b.x - stop) < 2 and b.text.strip()
    }
    if len(starts - {round(line.y) for line in lines}) < 2:
        return None
    return [[Line(lines[0].words[:index])], [Line(lines[0].words[index:]), *lines[1:]]]


def _block(role: str, lines: list[Line], page: int, label: str) -> Block:
    marker = None
    if role in ("body", "footnote", "note", "cell", "unknown"):
        marker, lines = without_marker(lines, note=role == "footnote")
    if role not in ("formula", "code", "figure_text", "page_number"):
        lines = mark_formulas(lines)
    return Block(role, lines, page, label, marker=marker)


def _share(inner: Box, outer: Box) -> float:
    return inner.overlap(outer) / inner.area if inner.area else 0.0


def _mark(words: list[Word], page: Page, regions: Sequence[Region]) -> None:
    formulas = [region.box for region in regions if region.label == "inline_formula"]
    for word in words:
        x, y = word.box.cx, word.box.cy
        word.formula = (
            word.unreadable or word.font.math or any(box.contains(x, y) for box in formulas)
        )
        if re.fullmatch(r"st|nd|rd|th", word.text) and not word.unreadable:
            word.formula = False  # "i-th" is a word to translate; only the variable is an object.
        for link in page.links:
            if link.box.contains(x, y):
                word.link = link.annotation
        for rule in page.rules:
            if (
                rule.horizontal
                and rule.alone
                and -0.02 * word.size < rule.box.cy - word.y < 0.25 * word.size
                and rule.box.x0 - 1.5 < x < rule.box.x1 + 1.5
            ):
                word.underline = rule
    # A rule much longer than the words above it separates, and so does one below words that
    # stand far apart, such as the numbers of columns; neither underlines.
    covered: dict[int, list[Word]] = defaultdict(list)
    for word in words:
        if word.underline is not None:
            covered[id(word.underline)].append(word)
    for group in covered.values():
        rule = group[0].underline
        printed = sum(word.box.width + 0.3 * word.size for word in group)
        if (
            rule.box.width > 1.15 * union(word.box for word in group).width + 2
            or rule.box.width > 1.6 * printed
        ):
            for word in group:
                word.underline = None


def _assign(
    words: list[Word], texts: list[Region], tables: list[Region], figures: list[Region]
) -> tuple[dict[int, list[Word]], list[Word]]:
    members: dict[int, list[Word]] = defaultdict(list)
    loose: list[Word] = []
    for word in words:
        best = None
        for group, least in ((tables, 0.5), (texts, 0.5), (figures, 0.6)):
            hits = [region for region in group if _share(word.box, region.box) >= least]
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
    return members, loose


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


def _gather(words: list[Word]) -> list[list[Line]]:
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


def _insert(blocks: list[Block], block: Block) -> None:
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


# The whole document --------------------------------------------------------------------------

_CAPTION = re.compile(
    r"^(?:table|figure|fig\.?|chart|exhibit|box|plate|map|appendix table|表|图|圖|図)\s*"
    r"[A-Z]?\s?\d*(?:[.\-–]\d+)*[A-Za-z]?\s*(?:[.:：|–—-]|$|(?=[A-Z\u2e80-\u9fff]))",
    re.I,
)
_ENTRY_NUMBER = re.compile(r"^(?:\d{1,3}|[A-Z])(?:\.\d{1,3})*\.?$")
_FINAL = re.compile(r"[.!?。！？][\"'”’)\]]*$")
_ROMAN = re.compile(r"^[ivxlcdm]+$", re.I)
_PAGE_NUMBER = re.compile(
    r"^(?:page|p\.|第)?\s*[-–—]?\s*(\d{1,4}|[ivxlc]{1,7})\s*[-–—]?\s*(?:页|頁)?$", re.I
)
_NOTE_MARK = re.compile(r"^(?:\d{1,3}|[*†‡§]+|[a-z])$")


def correct(pages: Iterable[PageLayout]) -> list[PageLayout]:
    """Apply what only shows across pages: running heads, type sizes, broken paragraphs."""
    pages = list(pages)
    _running_heads(pages)
    body = _body_look(pages)
    _captions(pages)
    _headings(pages, body)
    _footnotes(pages, body)
    _join_paragraphs(pages)
    return pages


def _body_look(pages: list[PageLayout]) -> tuple[str, float, str]:
    looks: Counter[tuple[str, float, str]] = Counter()
    for page in pages:
        for block in page.blocks:
            if block.role == "body":
                looks[block.look.signature] += len(block.text)
    return looks.most_common(1)[0][0] if looks else ("", 10.0, "#000000")


def _running_heads(pages: list[PageLayout]) -> None:
    """Text that comes back at the same height; only its digits may change from page to page."""
    places: dict[tuple[str, bool], dict[int, tuple[Block, float]]] = defaultdict(dict)
    for page in pages:
        boxes = [block.box for block in page.blocks]
        for block in page.blocks:
            if len(block.lines) > 2 or block.role in ("cell", "number_cell", "formula", "toc"):
                continue
            if _CAPTION.match(block.text):
                continue
            box = block.box
            # Margins differ; what counts is that at most one more row stands further out.
            top = box.y1 < 0.3 * page.height and _rows_beyond(boxes, box, -1) <= 1
            bottom = box.y0 > 0.7 * page.height and _rows_beyond(boxes, box, 1) <= 1
            if not top and not bottom:
                continue
            text = block.text.strip()
            if _PAGE_NUMBER.match(text) and not (text.isalpha() and not _ROMAN.match(text)):
                block.become("page_number", "a number alone in the margin")
                continue
            key = re.sub(r"\d+", "#", text.casefold())
            places[key, top][page.index] = (block, box.y0)
    for (_, top), found in places.items():
        heights = [y for _, y in found.values()]
        if len(found) >= 2 and max(heights) - min(heights) < 12:
            for block, _ in found.values():
                block.become("header" if top else "footer", f"repeated on {len(found)} pages")


def _rows_beyond(boxes: list[Box], box: Box, side: int) -> int:
    """How many rows of text stand between a block and the edge of the page."""
    heights = [
        other.cy
        for other in boxes
        if (other.y1 <= box.y0 + 1 if side < 0 else other.y0 >= box.y1 - 1)
    ]
    rows = 0
    last = None
    for y in sorted(heights):
        if last is None or y - last > 6:
            rows += 1
            last = y
    return rows


def _captions(pages: list[PageLayout]) -> None:
    for page in pages:
        things = [*page.tables, *page.figures]
        for index, block in enumerate(page.blocks):
            if block.role not in ("title", "unknown", "body") or not _CAPTION.match(block.text):
                continue
            near = [
                thing
                for thing in things
                if thing.x_overlap(block.box) > 0
                and min(abs(thing.y0 - block.box.y1), abs(block.box.y0 - thing.y1)) < 70
            ]
            if near or block.role == "title":
                block.become("caption", "starts like a caption")
                # The rest of a caption stands between its first line and the thing it names.
                for other in page.blocks:
                    if other.role in ("unknown", "title") and any(
                        block.box.y1 - 3 <= other.box.y0
                        and other.box.y1 <= thing.y0 + 3
                        and other.box.x_overlap(thing) > 0
                        for thing in near
                    ):
                        other.become("caption", "between a caption and its table or figure")


def _headings(pages: list[PageLayout], body: tuple[str, float, str]) -> None:
    looks: Counter[tuple[str, float, str]] = Counter()
    for page in pages:
        for block in page.blocks:
            if block.role == "title":
                looks[block.look.signature] += 1
    for page in pages:
        for block in page.blocks:
            look = block.look.signature
            prominent = look != body and (block.look.font.bold or look[1] > 1.1 * body[1])
            short = len(block.lines) <= 6 and len(block.text) < 200
            if (
                block.role in ("body", "unknown")
                and looks[look] >= 1
                and prominent
                and short
                and block.marker is None
            ):
                block.become("title", "looks like the document's headings")
            elif block.role == "unknown" and short and look[1] > 1.3 * body[1]:
                block.become("title", "much larger than the running text")
            elif block.role == "title" and look == body and len(block.text) > 120:
                block.become("body", "looks like the running text")


def _footnotes(pages: list[PageLayout], body: tuple[str, float, str]) -> None:
    for page in pages:
        prose = [
            b for b in page.blocks if b.role == "body" and b.look.signature[1] >= body[1] - 0.3
        ]
        for block in page.blocks:
            if block.role not in ("body", "unknown") or block.look.size > 0.93 * body[1]:
                continue
            mark = block.marker or block.words[0]
            above = [b for b in prose if b.box.x_overlap(block.box) > 0]
            if (
                _NOTE_MARK.match(mark.text)
                and (mark is block.marker or mark.size < 0.85 * block.look.size)
                and block.box.y0 > 0.4 * page.height
                and all(b.box.y1 <= block.box.y0 + 3 for b in above)
            ):
                block.become("footnote", "small, marked and below the text")


def _join_paragraphs(pages: list[PageLayout]) -> None:
    last: Block | None = None
    interrupted = False
    shown: list[Block] = []  # Displayed formulas since the last text.
    for page in pages:
        for block in page.blocks:
            if block.role == "formula":
                shown.append(block)
            if block.role in ASIDE or block.role == "unknown":
                continue
            if block.role != "body":
                interrupted = True
                if block.role == "title":
                    last = None
                continue
            if last is not None and not interrupted:
                if shown and shown[-1].page == block.page == last.page:
                    # "Put (formula) where x is ..." is one sentence.
                    start = block.text.lstrip()[:1]
                    if start.islower() and block.marker is None and not _FINAL.search(last.text):
                        last.after, block.before, block.shown = block, last, shown
                elif _goes_on(last, block):
                    last.after, block.before = block, last
            last, interrupted, shown = block, False, []


def _justified(block: Block) -> bool:
    """Whether all lines but the last reach the same right edge."""
    edges = [line.box.x1 for line in block.lines[:-1]]
    return len(edges) >= 2 and max(edges) - min(edges) < 0.15 * block.look.size


def _starts_plain(block: Block) -> bool:
    first, look = block.lines[0].words[0], block.look
    return first.font.bold == look.font.bold and first.font.italic == look.font.italic


def _goes_on(first: Block, second: Block) -> bool:
    if second.marker is not None or second.page - first.page > 1:
        return False
    if second.words[0].font.bold and not second.look.font.bold and not first.look.font.bold:
        return False  # "Proposition 3.3" begins something, whatever the sentence before lacks.
    if abs(first.look.size - second.look.size) > 0.06 * first.look.size:
        return False
    moved = second.page != first.page or second.box.y0 < first.box.y0
    end, start = first.text.rstrip(), second.text.lstrip()
    if ENDING.search(end):
        # In justified text the last line of a paragraph is hardly ever a full one.
        return (
            moved
            and _justified(first)
            and first.lines[-1].box.x1 > first.box.x1 - 0.15 * first.look.size
            and second.lines[0].box.x0 < second.box.x0 + 0.5 * second.look.size
            and _starts_plain(second)
            and first.look.signature == second.look.signature
        )
    if start[:1].islower() or end.endswith("-"):
        return True
    full = first.lines[-1].box.width > 0.8 * first.box.width and len(first.lines) > 1
    return moved and full and first.look.font.name == second.look.font.name
