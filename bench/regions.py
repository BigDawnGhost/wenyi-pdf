"""regions.py MODEL DOCUMENT...: keep what a layout model finds on the measured pages."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pypdfium2 as pdfium
from documents import WORK, names, pages_of, path_of

from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.regions import Region


def load_regions(file: Path) -> dict[int, list[Region]]:
    pages = json.loads(file.read_text(encoding="utf-8"))
    return {
        int(index): [Region(label, score, Box(*box), order) for label, score, box, order in found]
        for index, found in pages.items()
    }


def save_regions(file: Path, pages: dict[int, list[Region]]) -> None:
    data = {
        index: [[r.label, r.score, list(r.box), r.order] for r in found]
        for index, found in pages.items()
    }
    file.write_text(json.dumps(data), encoding="utf-8")


def main() -> None:
    from yolo import YoloLayout

    from wenyi_pdf.layout import load

    chosen, engine = sys.argv[1], None
    folder = WORK / "regions"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names(sys.argv[2:]):
        file = folder / f"{chosen}-{name}.json"
        if file.exists():
            continue
        engine = engine or (YoloLayout() if chosen == "yolo" else load(chosen))
        document = pdfium.PdfDocument(path_of(name))
        found = {index: engine(document[index]) for index in pages_of(name)}
        save_regions(file, found)
        print(chosen, name, len(found), "pages")


if __name__ == "__main__":
    main()
