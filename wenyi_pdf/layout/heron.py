"""docling-layout-heron (Apache-2.0). It knows neither inline formulas nor a reading order."""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from ..page.geometry import Box
from ..page.regions import Region, in_columns, without_duplicates
from .files import ModelFile, session

FILE = ModelFile(
    "docling-layout-heron.onnx",
    "https://huggingface.co/docling-project/docling-layout-heron-onnx/resolve/main/model.onnx",
    "59c81a3a2923042d85034ffc487f8f47e4854117e879aef89b2b9f728fb4922a",
)
THRESHOLD = 0.5
# Its own labels in ours; "-" is a check box.
NAMES = (
    "figure_title footnote display_formula text footer header image paragraph_title table text "
    "doc_title content algorithm - - table text"
).split()


class HeronLayout:
    def __init__(self, threads: int = 4) -> None:
        self._session = session(FILE.path(), threads)

    def __call__(self, page: Any) -> list[Region]:
        image = page.render(scale=1.5).to_pil().convert("RGB")
        pixels = np.asarray(image.resize((640, 640), Image.Resampling.BILINEAR), np.uint8)
        labels, boxes, scores = self._session.run(
            None,
            {
                "images": pixels.transpose(2, 0, 1)[None],
                "orig_target_sizes": np.array([[image.width, image.height]], np.int64),
            },
        )
        x, y = page.get_width() / image.width, page.get_height() / image.height
        regions = [
            Region(NAMES[label], score, Box(x0 * x, y0 * y, x1 * x, y1 * y), 0)
            for label, (x0, y0, x1, y1), score in zip(
                labels[0].tolist(), boxes[0].tolist(), scores[0].tolist()
            )
            if score >= THRESHOLD and NAMES[label] != "-"
        ]
        return in_columns(without_duplicates(regions))
