"""DocLayout-YOLO, the layout model of BabelDOC, only to compare with it.

Its file says AGPL, so it is no engine of the package. It is not downloaded here: put it into
work/bench/models/yolo.onnx.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from documents import WORK
from PIL import Image

from wenyi_pdf.layout.files import session
from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.regions import Region, in_columns, without_duplicates

THRESHOLD = 0.25
NAMES = (
    "paragraph_title text margin image figure_title table figure_title vision_footnote "
    "display_formula formula_number"
).split()


class YoloLayout:
    def __init__(self) -> None:
        self._session = session(WORK / "models" / "yolo.onnx", 3)

    def __call__(self, page: Any) -> list[Region]:
        image = page.render(scale=1.5).to_pil().convert("RGB")
        ratio = min(1024 / image.width, 1024 / image.height)
        width, height = round(image.width * ratio), round(image.height * ratio)
        canvas = Image.new("RGB", (-(-width // 32) * 32, -(-height // 32) * 32), (114, 114, 114))
        left, top = (canvas.width - width) // 2, (canvas.height - height) // 2
        canvas.paste(image.resize((width, height), Image.Resampling.BILINEAR), (left, top))
        pixels = np.asarray(canvas, np.float32).transpose(2, 0, 1)[None] / 255
        rows = self._session.run(None, {"images": pixels})[0][0]
        found: list[tuple[str, float, Box]] = []  # In pixels.
        for x0, y0, x1, y1, score, kind in sorted(rows.tolist(), key=lambda row: -row[4]):
            corners = [(x0 - left) / ratio, (y0 - top) / ratio, (x1 - left) / ratio]
            box = Box(*corners, (y1 - top) / ratio)
            label = NAMES[int(kind)]
            if score >= THRESHOLD and not any(
                other == label and _iou(place, box) > 0.45 for other, _, place in found
            ):
                found.append((label, score, box))
        x, y = page.get_width() / image.width, page.get_height() / image.height
        regions = []
        for label, score, box in found:
            box = Box(box.x0 * x, box.y0 * y, box.x1 * x, box.y1 * y)
            if label == "margin":
                label = "header" if box.cy < page.get_height() / 2 else "footer"
            regions.append(Region(label, score, box, 0))
        return in_columns(without_duplicates(regions))


def _iou(a: Box, b: Box) -> float:
    shared = a.overlap(b)
    return shared / (a.area + b.area - shared) if shared else 0.0
