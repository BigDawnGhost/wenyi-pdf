"""PP-DocLayout V2, V3 and V4 (Apache-2.0), as exported to ONNX by their authors."""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from ..page.geometry import Box
from ..page.regions import LABELS, Region, without_duplicates
from .files import ModelFile, session

_HOME = "https://huggingface.co/PaddlePaddle/PP-DocLayout{}_onnx/resolve/main/inference.onnx"
FILES = {
    "v2": ModelFile(
        "PP-DocLayoutV2.onnx",
        _HOME.format("V2"),
        "cd540dc296ff3115fe78efa65b68501e6a8dc74b198acc9834a725ffaa095aac",
    ),
    "v3": ModelFile(
        "PP-DocLayoutV3.onnx",
        _HOME.format("V3"),
        "45bf71750b00739a41fc209f132eb104a4d6b5bb29483c9078164d8b87cf28ba",
    ),
    "v4": ModelFile(
        "PP-DocLayoutV4.onnx",
        _HOME.format("V4"),
        "47e158c877ba082674a00463e01a52aa84917f3ba5a2c77731688c85eb4b6e75",
    ),
}
THRESHOLD = {"v2": 0.5, "v3": 0.4, "v4": 0.5}


class PaddleLayout:
    """These models also find inline formulas and predict the reading order."""

    def __init__(self, version: str = "v3", threads: int = 4) -> None:
        self.version = version
        self._session = session(FILES[version].path(), threads)

    def __call__(self, page: Any) -> list[Region]:
        image = page.render(scale=1.5).to_pil().convert("RGB")
        pixels = np.asarray(image.resize((800, 800), Image.Resampling.BICUBIC), np.float32)
        outputs = self._session.run(
            None,
            {
                "image": pixels.transpose(2, 0, 1)[None] / 255,
                "im_shape": np.array([[800, 800]], np.float32),
                "scale_factor": np.array([[800 / image.height, 800 / image.width]], np.float32),
            },
        )
        rows = outputs[0]
        kept = np.flatnonzero((rows[:, 1] >= THRESHOLD[self.version]) & (rows[:, 0] >= 0))
        rows = rows[kept]
        boxes, order = rows[:, 2:6], rows[:, 6]
        if self.version == "v2":
            order = np.empty(len(rows), int)
            order[np.lexsort((-rows[:, 7], rows[:, 6]))] = np.arange(len(rows))
        elif self.version == "v4":
            # Four corners, and how surely one region comes before another.
            corners = rows[:, 2:10].reshape(-1, 4, 2)
            boxes = np.concatenate([corners.min(1), corners.max(1)], 1)
            query = outputs[2][0][kept].astype(int)
            before = 1 / (1 + np.exp(-outputs[3][0][np.ix_(query, query)].astype(np.float64)))
            np.fill_diagonal(before, 0)
            order = np.argsort(np.argsort(before.sum(0), kind="stable"), kind="stable")
        x, y = page.get_width() / image.width, page.get_height() / image.height
        regions = [
            Region(LABELS[int(kind)], score, Box(x0 * x, y0 * y, x1 * x, y1 * y), int(place))
            for (kind, score), (x0, y0, x1, y1), place in zip(
                rows[:, :2].tolist(), boxes.tolist(), order.tolist()
            )
        ]
        return without_duplicates(regions)
