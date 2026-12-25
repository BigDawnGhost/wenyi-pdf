"""Describe the work as plain data, so that any typesetting engine can do it."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..page.blocks import Block, PageLayout
from ..page.geometry import Box
from ..page.paragraph import Paragraph
from . import DEFAULT, Typesetter, load
from .arrange import Move, arrange, boxes_of
from .fonts import FONTS
from .frames import alignment_of, columns_of, frame_of
from .tokens import groups_of

SMALLEST = 5.5
# Ideographs fill their squares and need more white between the lines than letters do. Lines come
# as close as TIGHT, if they must, and go as far apart as WIDE, if there is room.
IDEOGRAPHIC = ("zh", "ja", "ko")
TIGHT, WIDE = 1.28, 1.5
RUNNING = ("body", "caption", "footnote", "note", "unknown")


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
    frames: dict[int, list[Box]] = field(default_factory=dict)  # Where the page may change.
    moves: dict[int, list[Move]] = field(default_factory=dict)  # Formulas and bullets, by page.


def typeset(
    pages: list[PageLayout],
    paragraphs: list[Paragraph],
    language: str = "zh",
    engine: str | Typesetter = DEFAULT,
    arranged: bool = True,
) -> Typeset:
    """Set the translations; without ``arranged``, every one keeps the place of its original."""
    engine = load(engine)
    job, frames = make_job(pages, paragraphs, language)
    settings = _harmonize(job["units"], {item["id"]: item for item in engine.measure(job)})
    chains = [chain for paragraph in paragraphs for chain in paragraph.places]
    moves = arrange(engine, job, pages, chains) if arranged else {}
    for index, found in moves.items():
        frames[index] += boxes_of(found)
    for unit, chain in zip(job["units"], chains):
        for frame, block in zip(unit["frames"], chain):
            if "pitch" in frame:
                frames[block.page].append(_box(frame, unit["size"]))
    return Typeset(engine.render(job), [page.index for page in pages], settings, frames, moves)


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
                frames[block.page].append(_box(frame, unit["size"]))
                frame["page"] = numbers[block.page]
            units.append(unit)
    job = {
        "language": language,
        "lang": language.split("-")[0],
        "region": {"zh": "cn", "zh-Hant": "tw"}.get(language),
        "tight": TIGHT if language[:2] in IDEOGRAPHIC else 1.12,
        "pages": [{"width": page.width, "height": page.height} for page in pages],
        "units": units,
    }
    return job, dict(frames)


def _box(frame: dict[str, Any], size: float) -> Box:
    y = frame["baseline"] - 0.88 * size
    return Box(frame["x"], y, frame["x"] + frame["width"], y + frame["height"])


def _harmonize(units: list[dict[str, Any]], found: dict[str, Any]) -> list[Setting]:
    """Let paragraphs that looked alike stay alike, unless one needs far smaller letters."""
    groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for unit in units:
        groups[tuple(unit["alike"])].append(unit)
    settings = []
    for group in groups.values():
        ratios = [found[unit["id"]]["size"] / unit["size"] for unit in group]
        # One paragraph in twenty may be smaller, rather than make all the others small.
        near = sorted(ratio for ratio in ratios if ratio >= 0.88)
        common = near[len(near) // 20] if near else 1.0
        widest = sorted(found[unit["id"]]["widest"] for unit in group)
        for unit, ratio in zip(group, ratios):
            item = found[unit["id"]]
            size = unit["size"] * min(ratio, common)
            pitch = item["pitch"] if ratio <= common else min(unit["pitch"], item["pitch"])
            # A shorter translation takes the place of the original with wider lines, as far as
            # most of its kind can.
            wide = min(item["widest"], widest[len(widest) // 2], unit["wide"] * size)
            within, pitch = wide > pitch, max(wide, pitch)
            unit["fixed"] = {"size": size, "pitch": pitch, "within": within}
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
    # Beside a picture there is room for as many lines as there were.
    wider = not any(
        b.page == a.page and not b.shown and 0 < b.lines[0].y - a.lines[-1].y < 2 * pitch
        for a, b in zip(chain, chain[1:])
    )
    return {
        "groups": groups_of(paragraph, chain),
        "frames": frames,
        "size": look.size,
        "pitch": max(pitch, look.size),
        "wide": WIDE if wider and first.role in RUNNING and language[:2] in IDEOGRAPHIC else 0,
        "least": min(look.size, max(SMALLEST, 0.55 * look.size)),
        "indent": indent,
        "align": align,
        "font": slanted if look.font.italic and not look.font.bold else upright,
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
