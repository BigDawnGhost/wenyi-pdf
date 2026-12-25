"""Read which characters BabelDOC put into which paragraph.

As a program, ``babeldoc.py FOLDER FILE`` shortens its large intermediate file to that. As a
module it finds the same characters among our glyphs, so that one scorer can judge both.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROLES = {
    "title": "title",
    "plain text": "body",
    "figure_caption": "caption",
    "table_caption": "caption",
    "table_footnote": "note",
    "formula_caption": "formula",
    "isolate_formula": "formula",
    "figure": "figure_text",
    "table": "cell",
    "table_text": "cell",
}


def shorten(folder: Path) -> list[dict[str, Any]]:
    (file,) = folder.glob("**/styles_and_formulas.json")
    pages = []
    for page in json.loads(file.read_text())["pages"]:
        crop, paragraphs = page["cropbox"], []
        for paragraph in page["paragraphs"]:
            origin = paragraph["origin"]
            origin = origin.get("DocumentText", {}) if isinstance(origin, dict) else {}
            characters = []
            for item in _characters(paragraph["content"]):
                payload = item["payload"]
                glyph = payload.get("SourceGlyph") if isinstance(payload, dict) else None
                if glyph:
                    decoded, box = glyph["decode"], glyph["visual_bbox"]
                    text = decoded.get("Decoded", {}) if isinstance(decoded, dict) else {}
                    x = item["bounding_box"]["x"] - crop["x"]
                    y = crop["y2"] - (box["y"] + box["y2"]) / 2
                    characters.append((round(x, 2), round(y, 2), text.get("text", "")))
            paragraphs.append({"label": origin.get("raw_layout_label"), "characters": characters})
        pages.append({"page": page["page_number"], "paragraphs": paragraphs})
    return pages


def _characters(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        if "payload" in value and "bounding_box" in value:
            yield value
            return
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _characters(item)


def layouts(file: Path, read: list[Any]) -> list[Any]:
    from wenyi_pdf.page.blocks import PageLayout

    pages = {page["page"]: page["paragraphs"] for page in json.loads(file.read_text())}
    result = []
    for page in read:
        near = defaultdict(list)
        for glyph in page.glyphs:
            if glyph.text.strip() and not glyph.hidden:
                near[round(glyph.box.x0)].append(glyph)
        used: set[int] = set()
        blocks = []
        for paragraph in pages.get(page.index, []):
            glyphs = []
            for x, y, text in paragraph["characters"]:
                fitting = [
                    (abs(glyph.box.cy - y) + abs(glyph.box.x0 - x), id(glyph), glyph)
                    for column in (round(x) - 1, round(x), round(x) + 1)
                    for glyph in near[column]
                    if id(glyph) not in used
                    and abs(glyph.box.x0 - x) <= 1.2
                    and abs(glyph.box.cy - y) < 0.7 * glyph.size
                ]
                if text.strip() and fitting:
                    glyphs.append(min(fitting)[2])
                    used.add(id(glyphs[-1]))
            if glyphs:
                level = sum(glyph.box.cy for glyph in glyphs) / len(glyphs)
                margin = "header" if level < page.height / 2 else "footer"
                blocks.append(_block(_role(paragraph["label"] or "", margin), glyphs))
        size = (page.index, page.width, page.height)
        result.append(PageLayout(*size, blocks, [], [], [], [], page.glyphs))
    return result


def _role(label: str, margin: str) -> str:
    if label == "abandon":
        return margin
    fallback = "cell" if "table" in label or "fallback" in label else "body"
    return ROLES.get(label, fallback)


def _block(role: str, glyphs: list[Any]) -> Any:
    word = SimpleNamespace(glyphs=glyphs)
    place = {"marker": None, "table": None, "row": 0, "column": 0, "before": None}
    return SimpleNamespace(role=role, words=[word], **place)


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(json.dumps(shorten(Path(sys.argv[1]))))
