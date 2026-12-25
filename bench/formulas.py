"""formulas.py [--show] PAPER...: how many inline formulas of LaTeX papers stay in one piece.

"tuning" and "unseen" stand for all papers of a set, see ``latex.py``. A formula is whole if all of
its letters move as one object. The full stop or comma in front of the second dollar counts as the
sentence's; bare numbers and marks of notes do not count, they may be set either way.
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby

import pypdfium2 as pdfium
from latex import compile_paper, file_of, papers
from regions import load_regions, save_regions

from wenyi_pdf.page.glyphs import Glyph, Page
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import correct, paragraphs_of, structure_page

RED = "#ff0000"
PROSE = ("body", "caption", "title", "footnote", "note", "unknown")
KINDS = ("whole", "whole on two lines", "torn", "in part", "missed", "text in a formula")
_NUMBER = re.compile(r"[\d,.∗*†‡•§¶−–-]+")
Found = tuple[int, str, str]  # Page, one of KINDS, text.


def judge(paper: str) -> list[Found]:
    regions = load_regions(file_of(paper, "regions"))
    read = list(read_pages(file_of(paper, "plain"), sorted(regions)))
    red = {page.index: page for page in read_pages(file_of(paper, "red"), sorted(regions))}
    layouts = correct([structure_page(page, regions[page.index]) for page in read])
    objects = {
        id(glyph): (paragraph.unit.id, name)
        for paragraph in paragraphs_of(layouts)
        for name, parts in paragraph.objects.items()
        for part in parts
        for glyph in part.glyphs
    }
    found: list[Found] = []
    for page, layout in zip(read, layouts):
        marked = _marked(page, red[page.index])
        if marked is None:
            continue
        lines = {
            id(glyph): (number, line.y)
            for number, block in enumerate(layout.blocks)
            if block.role in PROSE
            for line in block.lines
            for word in line.words
            for glyph in word.glyphs
        }
        glyphs = [glyph for glyph in page.glyphs if glyph.text.strip()]
        kinds = [
            "text" if id(glyph) not in lines or glyph.hidden else id(glyph) in marked
            for glyph in glyphs
        ]
        for kind, pairs in groupby(zip(glyphs, kinds), key=lambda pair: pair[1]):
            run = [glyph for glyph, _ in pairs]
            if kind is True:
                found += _formula(page.index, run, objects, lines)
            elif kind is False:
                for inside, letters in groupby(run, key=lambda glyph: id(glyph) in objects):
                    if inside:
                        found.append((page.index, "text in a formula", _text(letters)))
    return found


def _marked(page: Page, red: Page) -> set[int] | None:
    """The letters that are red in the other version, or None if that came out differently."""
    places: dict[tuple[int, int, str], list[Glyph]] = {}
    for glyph in red.glyphs:
        places.setdefault((round(glyph.x), round(glyph.y), glyph.text), []).append(glyph)
    marked, lost = set(), 0
    for glyph in page.glyphs:
        near = [
            other
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for other in places.get((round(glyph.x) + dx, round(glyph.y) + dy, glyph.text), ())
        ]
        if not near:
            lost += 1
            continue
        twin = min(near, key=lambda other: abs(other.x - glyph.x) + abs(other.y - glyph.y))
        if twin.color == RED != glyph.color:
            marked.add(id(glyph))
    return marked if lost <= 0.03 * len(page.glyphs) else None


def _formula(
    page: int,
    run: list[Glyph],
    objects: dict[int, tuple[str, str]],
    lines: dict[int, tuple[int, float]],
) -> list[Found]:
    while run and run[-1].text in ",.;:":
        run.pop()
    text = _text(run)
    own = [objects.get(id(glyph)) for glyph in run]
    if not run or "://" in text or (_NUMBER.fullmatch(text) and not any(own)):
        return []
    size = max(glyph.size for glyph in run)
    level = sorted(glyph.y for glyph in run if glyph.size > 0.85 * size)
    wrapped = any(below - above > 0.95 * size for above, below in zip(level, level[1:]))
    if None not in own and len(set(own)) == 1:
        kind = "whole on two lines" if wrapped else "whole"
    elif not any(own):
        kind = "missed"
    elif not wrapped and len({lines[id(glyph)] for glyph in run}) > 1:
        kind = "torn"
    else:
        kind = "in part"
    return [(page, kind, text)]


def _text(glyphs: Iterable[Glyph]) -> str:
    return "".join(glyph.text for glyph in glyphs)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("papers", nargs="*", default=["tuning"])
    parser.add_argument("--show", action="store_true", help="list what is not whole")
    options = parser.parse_args()
    chosen, engine = papers(options.papers), None
    for paper in chosen:
        compile_paper(paper)
        if not (file := file_of(paper, "regions")).exists():
            from wenyi_pdf.layout import load

            engine = engine or load("v3")
            document = pdfium.PdfDocument(file_of(paper, "plain"))
            file.parent.mkdir(parents=True, exist_ok=True)
            save_regions(file, {index: engine(page) for index, page in enumerate(document)})
    totals: Counter[str] = Counter()
    print(f"{'':18}{'formulas':>9}" + "".join(f"{kind:>20}" for kind in KINDS))
    with ProcessPoolExecutor(5) as pool:
        for paper, found in zip(chosen, pool.map(judge, chosen)):
            counts = Counter(kind for _, kind, _ in found)
            totals.update(counts)
            _print(paper, counts)
            for page, kind, text in found if options.show else ():
                if not kind.startswith("whole"):
                    print(f"  page {page + 1}, {kind}: {text[:70]}")
    _print("all", totals)


def _print(name: str, counts: Counter[str]) -> None:
    formulas = sum(counts[kind] for kind in KINDS[:-1])
    whole = counts["whole"] + counts["whole on two lines"]
    cells = "".join(f"{counts[kind]:20}" for kind in KINDS)
    print(f"{name:18}{formulas:9}{cells}{whole / max(1, formulas):8.1%}")


if __name__ == "__main__":
    main()
