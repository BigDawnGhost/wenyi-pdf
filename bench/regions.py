"""regions.py MODEL DOCUMENT...: keep what a layout model finds on the measured pages."""

from __future__ import annotations

import pickle
import sys

import pypdfium2 as pdfium
from documents import WORK, names, pages_of, path_of
from models import LayoutModel

if __name__ == "__main__":
    chosen, model = sys.argv[1], None
    folder = WORK / "regions"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names(sys.argv[2:]):
        file = folder / f"{chosen}-{name}.pkl"
        if file.exists():
            continue
        model = model or LayoutModel(chosen)
        document = pdfium.PdfDocument(path_of(name))
        found = {index: model(document[index]) for index in pages_of(name)}
        file.write_bytes(pickle.dumps(found))
        print(chosen, name, len(found), "pages")
