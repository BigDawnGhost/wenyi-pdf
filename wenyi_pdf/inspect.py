"""Show what the structure layer decided: a listing and a picture of every page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from PIL import ImageDraw, ImageFont

from .blocks import PageLayout

COLORS = {
    "title": "#c2185b",
    "body": "#1565c0",
    "caption": "#6a1b9a",
    "footnote": "#00838f",
    "note": "#00838f",
    "cell": "#2e7d32",
    "number_cell": "#9e9e9e",
    "header": "#ef6c00",
    "footer": "#ef6c00",
    "page_number": "#9e9e9e",
    "unknown": "#d50000",
}


def describe(page: PageLayout) -> list[dict[str, Any]]:
    """Return the blocks as plain data, in reading order."""
    numbers = {id(block): index for index, block in enumerate(page.blocks)}
    rows = []
    for index, block in enumerate(page.blocks):
        row: dict[str, Any] = {
            "id": f"{page.index + 1}.{index}",
            "role": block.role,
            "label": block.label,
            "box": [round(value, 1) for value in block.box],
            "text": block.text,
        }
        if block.marker is not None:
            row["marker"] = block.marker.text
        if block.table is not None:
            row["cell"] = [block.table, block.row, block.column]
        if block.after is not None:
            after = block.after
            row["continues_on_page"] = after.page + 1
            if after.page == page.index:
                row["continues_in"] = f"{page.index + 1}.{numbers[id(after)]}"
        if block.reasons:
            row["reasons"] = block.reasons
        rows.append(row)
    return rows


def draw(source: str | Path, page: PageLayout, target: Path, *, scale: float = 2.0) -> None:
    document = pdfium.PdfDocument(source)
    image = document[page.index].render(scale=scale).to_pil().convert("RGB")
    document.close()
    pen = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=11)
    for table in page.tables:
        pen.rectangle([value * scale for value in table], outline="#a5d6a7", width=1)
    for index, block in enumerate(page.blocks):
        color = COLORS.get(block.role, "#795548")
        box = [value * scale for value in block.box.grow(1)]
        pen.rectangle(box, outline=color, width=2)
        if block.role != "number_cell":
            pen.text((box[0] + 2, box[1] - 12), f"{index} {block.role}", fill=color, font=font)
        if block.after is not None and block.after.page == page.index:
            other = block.after.box
            pen.line(
                [box[2], box[3], other.x0 * scale, other.y0 * scale], fill="#ff9100", width=3
            )
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)


def dump(pages: list[PageLayout], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {str(page.index + 1): describe(page) for page in pages}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
