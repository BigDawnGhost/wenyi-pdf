"""Give every layout model the same output, so that the rules can be measured with each.

The model files are not downloaded here; put them into work/bench/models:
v2.onnx, v4.onnx   PP-DocLayoutV2 and V4, the official ONNX exports (Apache-2.0)
heron.onnx         docling-layout-heron (Apache-2.0)
yolo.onnx          DocLayout-YOLO as BabelDOC uses it; read its licence before shipping it
V3 is the model of the package itself.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import onnxruntime as ort
from documents import WORK
from PIL import Image

from wenyi_pdf.geometry import Box
from wenyi_pdf.layout import LABELS, Region, _without_duplicates, model_path

THRESHOLD = {"v2": 0.5, "v3": 0.4, "v4": 0.5, "heron": 0.5, "yolo": 0.25}
HERON = (
    "figure_title footnote display_formula text footer header image paragraph_title table text "
    "doc_title content algorithm - - table text"
).split()
YOLO = (
    "paragraph_title text margin image figure_title table figure_title vision_footnote "
    "display_formula formula_number"
).split()
Found = list[tuple[str, float, tuple[float, float, float, float], int]]  # In pixels.


class LayoutModel:
    def __init__(self, name: str, threads: int = 3) -> None:
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.log_severity_level = 3
        path = model_path() if name == "v3" else WORK / "models" / f"{name}.onnx"
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self.name = name
        self.find: Callable[[Image.Image], Found] = {
            "heron": self._heron,
            "yolo": self._yolo,
        }.get(name, self._paddle)

    def __call__(self, page: Any) -> list[Region]:
        image = page.render(scale=1.5).to_pil().convert("RGB")
        x, y = page.get_width() / image.width, page.get_height() / image.height
        regions = []
        for label, score, (x0, y0, x1, y1), order in self.find(image):
            box = Box(float(x0 * x), float(y0 * y), float(x1 * x), float(y1 * y))
            if label == "margin":
                label = "header" if box.cy < page.get_height() / 2 else "footer"
            if label != "-" and score >= THRESHOLD[self.name]:
                regions.append(Region(label, float(score), box, order))
        regions = _without_duplicates(regions)
        return regions if self.find == self._paddle else in_columns(regions)

    def _paddle(self, image: Image.Image) -> Found:
        pixels = np.asarray(image.resize((800, 800), Image.Resampling.BICUBIC), np.float32)
        outputs = self.session.run(
            None,
            {
                "image": pixels.transpose(2, 0, 1)[None] / 255,
                "im_shape": np.array([[800, 800]], np.float32),
                "scale_factor": np.array([[800 / image.height, 800 / image.width]], np.float32),
            },
        )
        rows = outputs[0]
        kept = np.flatnonzero((rows[:, 1] >= THRESHOLD[self.name]) & (rows[:, 0] >= 0))
        rows = rows[kept]
        if self.name == "v4":  # Four corners, and how surely one region comes before another.
            corners = rows[:, 2:10].reshape(-1, 4, 2)
            boxes = np.concatenate([corners.min(1), corners.max(1)], 1)
            query = outputs[2][0][kept].astype(int)
            before = 1 / (1 + np.exp(-outputs[3][0][np.ix_(query, query)].astype(np.float64)))
            np.fill_diagonal(before, 0)
            order = np.argsort(np.argsort(before.sum(0), kind="stable"), kind="stable")
        elif self.name == "v2":
            boxes, order = rows[:, 2:6], np.empty(len(rows), int)
            order[np.lexsort((-rows[:, 7], rows[:, 6]))] = np.arange(len(rows))
        else:
            boxes, order = rows[:, 2:6], rows[:, 6]
        return [
            (LABELS[int(row[0])], row[1], tuple(box), int(place))
            for row, box, place in zip(rows, boxes, order)
        ]

    def _heron(self, image: Image.Image) -> Found:
        pixels = np.asarray(image.resize((640, 640), Image.Resampling.BILINEAR), np.uint8)
        labels, boxes, scores = self.session.run(
            None,
            {
                "images": pixels.transpose(2, 0, 1)[None],
                "orig_target_sizes": np.array([[image.width, image.height]], np.int64),
            },
        )
        return [
            (HERON[int(label)], score, tuple(box), 0)
            for label, box, score in zip(labels[0], boxes[0], scores[0])
        ]

    def _yolo(self, image: Image.Image) -> Found:
        ratio = min(1024 / image.width, 1024 / image.height)
        width, height = round(image.width * ratio), round(image.height * ratio)
        canvas = Image.new("RGB", (-(-width // 32) * 32, -(-height // 32) * 32), (114, 114, 114))
        left, top = (canvas.width - width) // 2, (canvas.height - height) // 2
        canvas.paste(image.resize((width, height), Image.Resampling.BILINEAR), (left, top))
        pixels = np.asarray(canvas, np.float32).transpose(2, 0, 1)[None] / 255
        rows = self.session.run(None, {"images": pixels})[0][0]
        found: Found = []
        for x0, y0, x1, y1, score, kind in sorted(rows.tolist(), key=lambda row: -row[4]):
            corners = [(x0 - left) / ratio, (y0 - top) / ratio, (x1 - left) / ratio]
            box = Box(*corners, (y1 - top) / ratio)
            label = YOLO[int(kind)]
            if score >= THRESHOLD["yolo"] and not any(
                other[0] == label and _iou(Box(*other[2]), box) > 0.45 for other in found
            ):
                found.append((label, score, tuple(box), 0))
        return found


def _iou(a: Box, b: Box) -> float:
    shared = a.overlap(b)
    return shared / (a.area + b.area - shared) if shared else 0.0


def in_columns(regions: list[Region]) -> list[Region]:
    """A reading order for models without one: cut the page at white gaps, again and again."""

    def cut(part: list[Region]) -> list[Region]:
        for low, high in (("y0", "y1"), ("x0", "x1")):
            row = sorted(part, key=lambda region: getattr(region.box, low))
            end = getattr(row[0].box, high) if row else 0
            for index in range(1, len(row)):
                if getattr(row[index].box, low) >= end - 2:
                    return cut(row[:index]) + cut(row[index:])
                end = max(end, getattr(row[index].box, high))
        return sorted(part, key=lambda region: (region.box.y0, region.box.x0))

    return [Region(r.label, r.score, r.box, n) for n, r in enumerate(cut(regions))]
