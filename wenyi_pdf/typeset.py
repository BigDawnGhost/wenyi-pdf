"""Decide where a translation may stand and have Typst set it there."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import typst

from .blocks import Block, PageLayout
from .geometry import Box
from .text import is_wide
from .units import Paragraph

TRACER = "wenyi-pdf:"
SMALLEST = 5.5
# Families by script. Latin letters keep a Latin face; Chinese has no italic, so by custom a
# brush-written face takes its place.
FONTS = {
    "zh": {
        "sans": ["Noto Sans", "Source Han Sans"],
        "serif": ["Noto Serif", "Source Han Serif"],
        "italic": "LXGW WenKai GB",
    },
}
_GAP = 0.2
_CLOSING = "，。；：、！？）》」』】…,.;:!?)]"
_STOPS = "，。；：、！？（）《》「」『』【】…"
_ATOM = re.compile(
    r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef][，。、；：？！）》」』”’]*|[^\s\u2e80-\u9fff\uff00-\uffef]+\s*|\s+"
)


@dataclass
class Setting:
    """How one paragraph was set."""

    id: str
    wanted: float
    size: float
    pitch: float
    done: bool


@dataclass
class Typeset:
    pdf: bytes
    pages: list[int]  # Index in the source document of every page of ``pdf``.
    settings: list[Setting]
    frames: dict[int, list[Box]] = field(default_factory=dict)  # Where new text may stand.


def font_folder(language: str) -> Path:
    if chosen := os.environ.get("WENYI_PDF_FONTS"):
        return Path(chosen)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache / "wenyi-pdf" / "fonts" / language


def typeset(pages: list[PageLayout], paragraphs: list[Paragraph], language: str = "zh") -> Typeset:
    numbers = {page.index: number for number, page in enumerate(pages)}
    by_index = {page.index: page for page in pages}
    margins = {page.index: _columns(page) for page in pages}
    units: list[dict[str, Any]] = []
    frames: dict[int, list[Box]] = defaultdict(list)
    for paragraph in paragraphs:
        for copy, chain in enumerate(paragraph.places):
            unit = _unit(paragraph, chain, by_index, margins, language)
            unit["id"] = f"{paragraph.unit.id}#{copy}"
            for block, frame in zip(chain, unit["frames"]):
                y = frame["baseline"] - 0.88 * unit["size"]
                box = Box(frame["x"], y, frame["x"] + frame["width"], y + frame["height"])
                frames[block.page].append(box)
                frame["page"] = numbers[block.page]
            units.append(unit)
    region = {"zh": "cn", "zh-Hant": "tw"}.get(language)
    data = {
        "lang": language.split("-")[0],
        "region": region,
        "tight": 1.28 if language[:2] in ("zh", "ja", "ko") else 1.12,
        "pages": [{"width": page.width, "height": page.height} for page in pages],
        "units": units,
        "measure": True,
    }
    with tempfile.TemporaryDirectory(prefix="wenyi-pdf-") as folder:
        root = Path(folder)
        (root / "main.typ").write_bytes((Path(__file__).parent / "page.typ").read_bytes())
        options = {
            "root": str(root),
            "font_paths": [str(font_folder(language))],
            "ignore_system_fonts": True,
        }
        (root / "data.json").write_text(json.dumps(data), encoding="utf-8")
        found = json.loads(typst.query(str(root / "main.typ"), "<fit>", field="value", **options))
        settings = _harmonize(units, {item["id"]: item for item in found})
        data["measure"] = False
        (root / "data.json").write_text(json.dumps(data), encoding="utf-8")
        pdf = typst.compile(str(root / "main.typ"), pdf_tags=False, **options)
    return Typeset(pdf, [page.index for page in pages], settings, dict(frames))


def _harmonize(units: list[dict[str, Any]], found: dict[str, Any]) -> list[Setting]:
    """Let paragraphs that looked alike stay alike, unless one needs far smaller letters."""
    groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for unit in units:
        groups[tuple(unit["alike"])].append(unit)
    settings = []
    for group in groups.values():
        ratios = [found[unit["id"]]["size"] / unit["size"] for unit in group]
        common = min((ratio for ratio in ratios if ratio >= 0.88), default=1.0)
        for unit, ratio in zip(group, ratios):
            item = found[unit["id"]]
            size = unit["size"] * min(ratio, common)
            pitch = item["pitch"] if ratio <= common else min(unit["pitch"], item["pitch"])
            unit["fixed"] = {"size": size, "pitch": pitch}
            settings.append(Setting(unit["id"], unit["size"], size, pitch, item["done"]))
    return settings


# One paragraph ---------------------------------------------------------------------------------


def _unit(
    paragraph: Paragraph,
    chain: list[Block],
    pages: dict[int, PageLayout],
    margins: dict[int, list[tuple[float, float]]],
    language: str,
) -> dict[str, Any]:
    look = paragraph.look
    first = chain[0]
    align = _alignment(first, pages[first.page], margins[first.page])
    pitches = [b.y - a.y for block in chain for a, b in zip(block.lines, block.lines[1:])]
    pitch = sorted(pitches)[len(pitches) // 2] if pitches else 1.3 * look.size
    frames, indent = [], 0.0
    for block in chain:
        frame, own_indent = _frame(block, pages[block.page], margins[block.page], align)
        if block is first:
            indent = own_indent
        frames.append(frame)
    families = FONTS.get(language, FONTS["zh"])
    upright = families["serif" if look.font.serif else "sans"]
    slanted = [upright[0], families["italic"], *upright[1:]]
    return {
        "groups": _groups(paragraph, chain),
        "frames": frames,
        "size": look.size,
        "pitch": max(pitch, look.size),
        "least": min(look.size, max(SMALLEST, 0.55 * look.size)),
        "indent": indent,
        "align": align,
        "font": slanted if look.font.italic else upright,
        "italic-font": slanted,
        "upright-font": upright,
        "even": len({block.page for block in chain}) > 1,
        "weight": "bold" if look.font.bold else "regular",
        "style": "italic" if look.font.italic else "normal",
        "color": look.color,
        "alike": [
            paragraph.role,
            look.font.name,
            round(look.size, 1),
            first.table is not None and first.page,
        ],
    }


def _groups(paragraph: Paragraph, chain: list[Block]) -> list[dict[str, Any]]:
    """Deal the text out to the runs of frames that lie between displayed formulas."""
    starts = [index for index, block in enumerate(chain) if index == 0 or block.shown]
    sizes = [b - a for a, b in zip(starts, [*starts[1:], len(chain)])]
    parts: list[list[dict[str, Any]]] = [[]]
    for token in _tokens(paragraph, split=len(chain) > 1):
        if "shown" in token:
            parts.append([])
        else:
            parts[-1].append(token)
    if len(parts) != len(starts):
        # The translation lost a formula: keep the shares the original had.
        tokens = [token for part in parts for token in part]
        letters = [
            sum(len(block.text) for block in chain[start : start + size])
            for start, size in zip(starts, sizes)
        ]
        ends = [
            round(sum(letters[: i + 1]) / sum(letters) * len(tokens)) for i in range(len(letters))
        ]
        parts = [tokens[a:b] for a, b in zip([0, *ends], ends)]
    for part in parts[1:]:
        # "Put (formula), where ...": no line begins with the comma after a displayed formula.
        while part and (
            "gap" in part[0] or part[0].get("text", "x")[:1] in tuple(" ，。；：、,.;:")
        ):
            if len(part[0].get("text", "")) > 1:
                part[0] = {**part[0], "text": part[0]["text"].lstrip(" ，。；：、,.;:")}
                if part[0]["text"]:
                    break
            part.pop(0)
    return [
        {"tokens": part, "start": start, "count": size}
        for part, start, size in zip(parts, starts, sizes)
    ]


def _tokens(paragraph: Paragraph, split: bool) -> list[dict[str, Any]]:
    output = paragraph.unit.output.with_fallback()
    tokens: list[dict[str, Any]] = []
    runs = list(output.iter_runs())
    for number, run in enumerate(runs):
        style: dict[str, Any] = dict(paragraph.whole)
        for span in run.spans:
            style.update(span.data)
        if (link := style.pop("link", None)) is not None:
            style["tracer"] = f"{TRACER}link/{link}"
        if run.placeholder is not None:
            data = run.placeholder.data
            if "shown" in data:
                tokens.append({"shown": True})
                continue
            if "note" in data:
                tokens.append({**style, "text": data["note"], "raised": 1, "note": True})
                continue
            for item in paragraph.objects[data["object"]]:
                if item.gap:
                    tokens.append({"gap": item.gap})
                tokens.append(
                    {
                        "object": True,
                        "tracer": f"{TRACER}object/{item.id}",
                        "width": item.box.width,
                        "height": item.box.height,
                        "depth": max(0.0, item.box.y1 - item.y),
                        "size": item.size,
                    }
                )
            continue
        text = run.text
        # Formulas stand a quarter apart from ideographs, whether or not a space was written.
        after, before = (
            0 <= other < len(runs)
            and runs[other].placeholder is not None
            and "object" in runs[other].placeholder.data
            for other in (number - 1, number + 1)
        )
        if after and is_wide(text.lstrip(" ")[:1]):
            text = text.lstrip(" ")
            if text[0] not in _STOPS:
                tokens.append({"gap": _GAP})
        spaced = before and is_wide(text.rstrip(" ")[-1:])
        if spaced:
            text = text.rstrip(" ")
        if split:
            tokens.extend({**style, "text": atom} for atom in _ATOM.findall(text))
        else:
            tokens.append({**style, "text": text})
        if spaced and text[-1] not in _STOPS:
            tokens.append({"gap": _GAP})
    for token in tokens:
        if "gap" in token or token.get("text", "")[:1] in tuple(_CLOSING):
            token["sticks"] = True
    return tokens


def _columns(page: PageLayout) -> list[tuple[float, float]]:
    """The left and right edges the running text keeps to; the widest text stands in for them."""
    found: list[tuple[float, float]] = []
    for block in sorted(page.blocks, key=lambda b: -b.box.width):
        if block.role not in ("body", "footnote") or len(block.lines) < 2:
            continue
        box = block.box
        if not any(x0 - 6 < box.cx < x1 + 6 for x0, x1 in found):
            found.append((box.x0, box.x1))
    if not found:
        text = [block.box for block in page.blocks if block.role in ("body", "title", "caption")]
        if text:
            found.append((min(box.x0 for box in text), max(box.x1 for box in text)))
    return found


def _alignment(block: Block, page: PageLayout, columns: list[tuple[float, float]]) -> str:
    lines = [line.box for line in block.lines]
    size = block.look.size
    if block.table is not None and (walls := _walls(block, page)):
        middle = (walls[0] + walls[1]) / 2
        near = 0.03 * (walls[1] - walls[0])
        if (
            all(abs(box.cx - middle) < near for box in lines)
            and lines[0].x0 - walls[0] > 0.8 * size
        ):
            return "center"
    column = next(((x0, x1) for x0, x1 in columns if x0 - 6 < block.box.cx < x1 + 6), None)
    left, right = column or (0.0, page.width)
    middles = ((left + right) / 2, page.width / 2)
    if block.role in ("title", "caption") and block.table is None:
        # Equal margins on both sides, too exact and too wide for chance.
        exact = any(all(abs(box.cx - m) < 0.15 * size for box in lines) for m in middles)
        uneven = _spread([box.x0 for box in lines]) > 0.1 * size
        if exact and (uneven or all(box.x0 > left + 1.2 * size for box in lines)):
            return "center"
    if len(lines) > 1:
        lefts = [box.x0 for box in lines[1:]]
        rights = [box.x1 for box in lines[:-1]]
        centers = [box.cx for box in lines]
        if _spread(centers) < 0.25 * size and _spread([box.x0 for box in lines]) > 0.5 * size:
            return "center"
        if _spread(lefts) < 0.4 * size:
            return "justify" if len(lines) > 2 and _spread(rights) < 0.15 * size else "left"
        if _spread([box.x1 for box in lines]) < 0.4 * size:
            return "right"
        return "left"
    box = lines[0]
    if block.table is not None:
        peers = [
            other.box
            for other in page.blocks
            if other.table == block.table and other.column == block.column and other is not block
        ]
        if sum(abs(box.x0 - peer.x0) < 1.5 for peer in peers) >= max(1, len(peers) // 4):
            return "left"
        if sum(abs(box.x1 - peer.x1) < 1.5 for peer in peers) >= max(1, len(peers) // 4):
            return "right"
        return "center" if peers and block.row == 0 else "left"
    if box.width > 0.8 * (right - left):
        return "left"
    if box.x0 > left + 2 * size and any(abs(box.cx - m) < 0.012 * page.width for m in middles):
        return "center"
    if abs(box.x1 - right) < 1.5 and box.x0 > (left + right) / 2:
        return "right"
    return "left"


def _walls(block: Block, page: PageLayout) -> tuple[float, float] | None:
    """The upright rules or table edges a cell stands between, if there is a rule at all."""
    box = block.box
    table = page.tables[block.table]
    upright = [r.box.cx for r in page.rules if not r.horizontal and r.box.y_overlap(box) > 0]
    left = [x for x in upright if x <= box.x0]
    right = [x for x in upright if x >= box.x1]
    if not left and not right:
        return None
    return max(left, default=table.x0), min(right, default=table.x1)


def _spread(values: list[float]) -> float:
    return max(values) - min(values)


def _frame(
    block: Block, page: PageLayout, columns: list[tuple[float, float]], align: str
) -> tuple[dict[str, float], float]:
    """The space a block may use: its own, and what lies empty beside and below it."""
    box, size = block.box, block.look.size
    lines = [line.box.x0 for line in block.lines]
    x0, x1 = min(lines), box.x1
    others = [min(lines[1:])] if len(lines) > 1 else [lines[0]]
    indent = lines[0] - others[0] if align in ("left", "justify") else 0.0
    if abs(indent) < 0.4 * size:
        indent = 0.0
    column = next(((a, b) for a, b in columns if a - 6 < x0 < b and x1 < b + 6), None)
    obstacles = [other.box for other in page.blocks if other is not block]
    obstacles += [other.marker.box for other in page.blocks if other.marker is not None]
    obstacles += [table for table in page.tables if block.table is None]
    obstacles += page.figures if block.role != "figure_text" else []
    rules = [rule.box for rule in page.rules]
    if block.room is not None:
        limit = block.room.x1
    elif column is not None:
        limit = max(x1, column[1])
    else:
        limit = max(x1, page.width - max(18.0, min(box.x0, 60.0)))
    level = Box(0, box.y0, 1, box.y1)
    beside = [
        o.x0 - 0.4 * size
        for o in [*obstacles, *rules]
        if o.x0 >= x1 - 0.5 and o.y_overlap(level) > 1
    ]
    right = max(x1, min([limit, *beside]))
    if align == "center":
        reach = min(right - box.cx, box.cx - (column[0] if column else 18.0))
        free = [box.cx - o.x1 for o in obstacles if o.x1 <= x0 + 0.5 and o.y_overlap(level) > 1]
        reach = max(box.width / 2, min([reach, *free]))
        x0, right = box.cx - reach, box.cx + reach
    elif align == "right":
        start = column[0] if column else 18.0
        free = [o.x1 + 0.4 * size for o in obstacles if o.x1 <= x0 + 0.5 and o.y_overlap(level) > 1]
        x0, right = min(x0, max([start, *free])), x1
    span = Box(x0, 0, right, 1)
    foot = max([other.box.y1 for other in page.blocks if other.role != "page_number"], default=0)
    bottom = block.room.y1 if block.room is not None else max(box.y1, min(foot, page.height))
    for other in [*obstacles, *rules]:
        if other.y0 >= box.y1 - 0.25 * size and other.x_overlap(span) > 0:
            bottom = min(bottom, max(box.y1, other.y0 - 0.5 * size))
    top = block.lines[0].y - 0.88 * size
    # Descenders of the last line may reach as far as those of the original did.
    height = max(bottom, box.y1) - top
    return (
        {
            "x": x0,
            "baseline": block.lines[0].y,
            "width": right - x0,
            "height": max(height, 1.0 * size),
            "printed": max(box.y1 - top, 1.0 * size),
        },
        indent,
    )


__all__ = ["SMALLEST", "TRACER", "Setting", "Typeset", "typeset"]
