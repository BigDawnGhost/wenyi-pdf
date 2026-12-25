"""score.py [--without RULE] DOCUMENT...: how much of the tagged structure is found.

"development", "sealed", "review" and "control" stand for all documents of a set. The regions of the
layout models and the paragraphs of BabelDOC must be there already; what is missing is left out.
``--without`` leaves out a rule, to see what it is worth; ``ablate.py`` does so for all of them.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import numpy as np
from babeldoc import layouts
from documents import WORK, names, pages_of, path_of
from measure import Score, score_page
from regions import load_regions
from tags import read_tags

from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import RULES, correct, structure_page

MODELS = ("yolo", "heron", "v2", "v3", "v4")
PROSE = ("body", "footnote", "caption", "toc")
Key = tuple[str, str, int]  # System, document, page.


def scores_of(name: str, without: list[str]) -> dict[Key, Score]:
    read = list(read_pages(path_of(name), pages_of(name)))
    tags = read_tags(path_of(name), read)
    systems = {}
    if (file := WORK / "babeldoc" / f"{name}.json").exists():
        systems["babeldoc"] = layouts(file, read)
    for model in MODELS:
        if (file := WORK / "regions" / f"{model}-{name}.json").exists():
            regions = load_regions(file)
            found = [structure_page(page, regions[page.index], without=without) for page in read]
            systems[model] = correct(found, without)
    return {
        (system, name, page.index): score_page(page, tags.get(page.index, []))
        for system, pages in systems.items()
        for page in pages
    }


def total(scores: dict[Key, Score], system: str, name: str | None = None) -> Score:
    result = Score()
    for (other, document, _), score in scores.items():
        if other == system and name in (None, document):
            result.add(score)
    return result


def share(counted: dict[str, int], pieces: dict[str, int]) -> float:
    return sum(counted.values()) / max(1, sum(pieces.values()))


def interval(scores: dict[Key, Score], system: str, other: str) -> np.ndarray:
    """What the difference of two systems could be, had other pages of the kind been drawn."""
    pages = sorted({key[1:] for key in scores if key[0] == system})
    counts = np.array(
        [
            [sum(scores[(who, *page)].whole.values()), sum(scores[(who, *page)].pieces.values())]
            for who in (system, other)
            for page in pages
        ]
    ).reshape(2, len(pages), 2)
    drawn = np.random.default_rng(1).integers(0, len(pages), (4000, len(pages)))
    sums = counts[:, drawn].sum(2)
    shares = sums[..., 0] / np.maximum(1, sums[..., 1])
    return np.percentile(shares[0] - shares[1], [2.5, 50, 97.5]) * 100


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("documents", nargs="*", default=["development"])
    parser.add_argument("--without", action="append", default=[], choices=RULES)
    options = parser.parse_args()
    chosen = names(options.documents)
    scores: dict[Key, Score] = {}
    with ProcessPoolExecutor(4) as pool:
        for part in pool.map(partial(scores_of, without=options.without), chosen):
            scores.update(part)
    found = {key[0] for key in scores}
    systems = [system for system in ("babeldoc", *MODELS) if system in found]
    print(f"{'':12}" + "".join(f"{system:>10}" for system in systems))
    for name in chosen:
        cells = (f"{total(scores, system, name).share():10.1%}" for system in systems)
        print(f"{name:12}" + "".join(cells))
    totals = {system: total(scores, system) for system in systems}
    for label, value in (
        ("all", Score.share),
        ("prose", lambda score: score.share(*PROSE)),
        ("cells", lambda score: score.share("cell")),
        ("titles", lambda score: score.share("title")),
        ("role right", Score.right_role),
        ("split", lambda score: share(score.split, score.pieces)),
        ("merged", lambda score: share(score.merged, score.pieces)),
    ):
        cells = (f"{value(totals[system]):10.1%}" for system in systems)
        print(f"{label:12}" + "".join(cells))
    print(sum(totals[systems[-1]].pieces.values()), "pieces")
    for system in systems[1:]:
        low, middle, high = interval(scores, system, systems[0])
        print(
            f"{system} - {systems[0]}: {middle:+.1f} points, 95 % of draws {low:+.1f} to {high:+.1f}"
        )


if __name__ == "__main__":
    main()
