"""Describe the work as plain data, so that any typesetting engine can do it."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box
from ..page.paragraph import Paragraph
from . import DEFAULT, Typesetter, load
from .fonts import FONTS
from .frames import alignment_of, columns_of, frame_of
from .tokens import groups_of

SMALLEST = 5.5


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


def typeset(
    pages: list[PageLayout],
    paragraphs: list[Paragraph],
    language: str = "zh",
    engine: str | Typesetter = DEFAULT,
) -> Typeset:
    engine = load(engine)
    job, frames = make_job(pages, paragraphs, language)
    settings = _harmonize(job["units"], {item["id"]: item for item in engine.measure(job)})
    return Typeset(engine.render(job), [page.index for page in pages], settings, frames)


def make_job(
    pages: list[PageLayout], paragraphs: list[Paragraph], language: str
) -> tuple[dict[str, Any], dict[int, list[Box]]]:
    """Describe every paragraph and its frames; also return the frames by source page."""
    numbers = {page.index: number for number, page in enumerate(pages)}
    by_index = {page.index: page for page in pages}
    margins = {page.index: columns_of(page) for page in pages}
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
    job = {
        "language": language,
        "lang": language.split("-")[0],
        "region": {"zh": "cn", "zh-Hant": "tw"}.get(language),
        "tight": 1.28 if language[:2] in ("zh", "ja", "ko") else 1.12,
        "pages": [{"width": page.width, "height": page.height} for page in pages],
        "units": units,
    }
    return job, dict(frames)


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


def _unit(
    paragraph: Paragraph,
    chain: list[Block],
    pages: dict[int, PageLayout],
    margins: dict[int, list[tuple[float, float]]],
    language: str,
) -> dict[str, Any]:
    look = paragraph.look
    first = chain[0]
    align = alignment_of(first, pages[first.page], margins[first.page])
    pitches = [b.y - a.y for block in chain for a, b in zip(block.lines, block.lines[1:])]
    pitch = sorted(pitches)[len(pitches) // 2] if pitches else 1.3 * look.size
    frames, indent = [], 0.0
    for block in chain:
        frame, own_indent = frame_of(block, pages[block.page], margins[block.page], align)
        if block is first:
            indent = own_indent
        frames.append(frame)
    families = FONTS.get(language, FONTS["zh"])
    upright = families["serif" if look.font.serif else "sans"]
    slanted = [upright[0], families["italic"], *upright[1:]]
    return {
        "groups": groups_of(paragraph, chain),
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
