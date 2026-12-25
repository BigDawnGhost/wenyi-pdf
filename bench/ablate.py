"""ablate.py [DOCUMENT...]: what every rule is worth, by leaving it out alone.

A rule earns its place where documents get worse without it. Run this on documents nobody looked
at while the rule was written: it has to help several of them and must not harm more than it
helps. A rule that never acts may still be needed for a kind of file that is not among them; look
at what it is for before removing it.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial

from documents import WORK, names, pages_of, path_of
from measure import Score, score_page
from regions import load_regions
from tags import read_tags

from wenyi_pdf.page.blocks import PageLayout
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import RULES, correct, structure_page


def shape_of(page: PageLayout) -> list[tuple[object, ...]]:
    """What the score of a page depends on: its blocks, and which of them go on in the next."""
    return [
        (block.role, block.text, tuple(round(value) for value in block.box), block.after is None)
        for block in page.blocks
    ]


def without_each(name: str, model: str) -> dict[str, tuple[Score, int]]:
    """The score of a document without each of the rules, and how many pages come out changed."""
    read = list(read_pages(path_of(name), pages_of(name)))
    tags = read_tags(path_of(name), read)
    regions = load_regions(WORK / "regions" / f"{model}-{name}.json")
    found: dict[str, tuple[Score, int]] = {}
    usual: list[tuple[list[tuple[object, ...]], Score]] = []
    for rule in ("", *RULES):
        off = [rule] if rule else []
        pages = correct(
            [structure_page(page, regions[page.index], without=off) for page in read], off
        )
        score, changed = Score(), 0
        for number, page in enumerate(pages):
            shape = shape_of(page)
            if rule and usual[number][0] == shape:
                own = usual[number][1]
            else:
                own = score_page(page, tags.get(page.index, []))
                changed += 1
            if not rule:
                usual.append((shape, own))
            score.add(own)
        found[rule] = score, changed
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("documents", nargs="*", default=["review"])
    parser.add_argument("--model", default="v3")
    options = parser.parse_args()
    chosen = names(options.documents)
    totals: dict[str, Score] = defaultdict(Score)
    helped: dict[str, list[str]] = defaultdict(list)
    harmed: dict[str, list[str]] = defaultdict(list)
    touched: dict[str, int] = defaultdict(int)
    with ProcessPoolExecutor(6) as pool:
        found = pool.map(partial(without_each, model=options.model), chosen)
        for name, scores in zip(chosen, found):
            usual = sum(scores[""][0].whole.values())
            for rule, (score, pages) in scores.items():
                totals[rule].add(score)
                touched[rule] += pages
                less = usual - sum(score.whole.values())
                if less:
                    (helped if less > 0 else harmed)[rule].append(f"{name} {less:+d}")
    pieces, whole = (sum(count.values()) for count in (totals[""].pieces, totals[""].whole))
    print(f"{whole / pieces:.1%} of {pieces} pieces with all rules")
    print(f"{'rule':16}{'worth':>7}{'pages':>7}{'helps':>7}{'harms':>7}")
    for rule in RULES:
        worth = (whole - sum(totals[rule].whole.values())) / pieces * 100
        counts = f"{touched[rule]:7}{len(helped[rule]):7}{len(harmed[rule]):7}"
        doubt = "  ?  " if harmed[rule] and len(harmed[rule]) >= len(helped[rule]) else "     "
        print(f"{rule:16}{worth:+7.1f}{counts}{doubt}{', '.join(harmed[rule])}")


if __name__ == "__main__":
    main()
