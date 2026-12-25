"""score.py DOCUMENT...: how much of the tagged structure is found, by us and by BabelDOC.

"development" and "sealed" stand for all documents of a set. The regions of the layout models and
the paragraphs of BabelDOC must be there already; what is missing is left out.
"""

from __future__ import annotations

import pickle
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from babeldoc import layouts
from documents import WORK, names, pages_of, path_of

from wenyi_pdf.read import read_pages
from wenyi_pdf.score import Score, score_page
from wenyi_pdf.structure import correct, structure_page
from wenyi_pdf.tags import read_tags

MODELS = ("yolo", "heron", "v2", "v3", "v4")
PROSE = ("body", "footnote", "caption", "toc")
Key = tuple[str, str, int]  # System, document, page.


def scores_of(name: str) -> dict[Key, Score]:
    read = list(read_pages(path_of(name), pages_of(name)))
    tags = read_tags(path_of(name), read)
    systems = {}
    if (file := WORK / "babeldoc" / f"{name}.json").exists():
        systems["babeldoc"] = layouts(file, read)
    for model in MODELS:
        if (file := WORK / "regions" / f"{model}-{name}.pkl").exists():
            regions = pickle.loads(file.read_bytes())
            systems[model] = correct([structure_page(page, regions[page.index]) for page in read])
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
    chosen = names(sys.argv[1:] or ["development"])
    scores: dict[Key, Score] = {}
    with ProcessPoolExecutor(4) as pool:
        for part in pool.map(scores_of, chosen):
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
