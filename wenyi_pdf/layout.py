"""Find the regions of a page with PP-DocLayoutV3 (Apache-2.0, official ONNX export)."""

from __future__ import annotations

import hashlib
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
from PIL import Image

from .geometry import Box

URL = "https://huggingface.co/PaddlePaddle/PP-DocLayoutV3_onnx/resolve/main/inference.onnx"
SHA256 = "45bf71750b00739a41fc209f132eb104a4d6b5bb29483c9078164d8b87cf28ba"
LABELS = (
    "abstract algorithm aside_text chart content display_formula doc_title figure_title footer "
    "footer_image footnote formula_number header header_image image inline_formula number "
    "paragraph_title reference reference_content seal table text vertical_text vision_footnote"
).split()


@dataclass(frozen=True)
class Region:
    label: str
    score: float
    box: Box
    order: int  # Reading order predicted by the model.


def model_path() -> Path:
    """Return the model file, downloading it once."""
    if chosen := os.environ.get("WENYI_PDF_MODEL"):
        return Path(chosen)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    path = cache / "wenyi-pdf" / "PP-DocLayoutV3.onnx"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        urllib.request.urlretrieve(URL, partial)
        if hashlib.sha256(partial.read_bytes()).hexdigest() != SHA256:
            partial.unlink()
            raise RuntimeError("The downloaded layout model does not match its checksum.")
        partial.replace(path)
    return path


class LayoutModel:
    def __init__(self, path: Path | None = None, threads: int = 4) -> None:
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = ort.InferenceSession(
            str(path or model_path()), options, providers=["CPUExecutionProvider"]
        )

    def __call__(self, page: Any, *, threshold: float = 0.4) -> list[Region]:
        """Find the regions of a PDFium page."""
        image = page.render(scale=1.5).to_pil().convert("RGB")
        size = np.asarray(image.resize((800, 800), Image.Resampling.BICUBIC), np.float32)
        rows = self._session.run(
            None,
            {
                "image": size.transpose(2, 0, 1)[None] / 255,
                "im_shape": np.array([[800, 800]], np.float32),
                "scale_factor": np.array([[800 / image.height, 800 / image.width]], np.float32),
            },
        )[0]
        scale_x, scale_y = page.get_width() / image.width, page.get_height() / image.height
        regions = [
            Region(
                LABELS[int(kind)],
                float(score),
                Box(x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y),
                int(order),
            )
            for kind, score, x0, y0, x1, y1, order in rows.tolist()
            if score >= threshold
        ]
        return _without_duplicates(regions)


def _without_duplicates(regions: list[Region]) -> list[Region]:
    """The model may name one place twice; keep the name it is surest of."""
    kept: list[Region] = []
    for region in sorted(regions, key=lambda item: -item.score):
        inline = region.label == "inline_formula"
        if not any(
            (other.label == "inline_formula") == inline
            and region.box.overlap(other.box) > 0.7 * min(region.box.area, other.box.area)
            and (other.label == region.label or other.box.area < 3 * region.box.area)
            for other in kept
        ):
            kept.append(region)
    return sorted(kept, key=lambda item: item.order)
