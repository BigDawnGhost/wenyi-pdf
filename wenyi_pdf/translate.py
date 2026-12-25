"""Let Wenyi translate the units, or take the translations from a file."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import wenyi_core as wy

from .marks import from_marked, to_marked
from .units import Paragraph


def translate(
    engine: wy.Engine,
    project_file: str | Path,
    paragraphs: list[Paragraph],
    *,
    terms: bool = True,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Translate what the project does not hold yet, and put every result in its paragraph.

    The cells of a table share a group, so one request sees the whole table. What the table
    is about stands in its caption, which goes along as context.
    """
    captions: dict[str, list[str]] = {}
    recent: list[str] = []
    for paragraph in paragraphs:
        unit = paragraph.unit
        if unit.role == "caption":
            recent.append(str(unit.text))
        elif unit.group.startswith("table"):
            captions.setdefault(unit.group, list(recent))
            recent = []
        elif unit.role in ("body", "title"):
            recent = []
    with engine.open(project_file, [paragraph.unit for paragraph in paragraphs]) as project:
        done = 0
        for batch in project.pending("translate"):
            units = list(batch)
            table = units[0].group in captions
            context = None
            if table and captions[units[0].group]:
                context = "Cells of the table: " + " ".join(captions[units[0].group])
            targets = (
                engine.translate(batch, context=context) if context else engine.translate(batch)
            )
            if terms and not table:
                for term in engine.extract_terms(batch, targets):
                    project.glossary.add(term)
            batch.save(targets)
            done += len(units)
            if progress:
                progress(done, len(paragraphs))
        results = {unit.id: unit for unit in project.units()}
    for paragraph in paragraphs:
        paragraph.unit = results[paragraph.unit.id]


def write_texts(path: str | Path, paragraphs: list[Paragraph]) -> None:
    """Write every unit to a file whose ``target`` fields a person can fill in."""
    rows = [
        {
            "id": paragraph.unit.id,
            "role": paragraph.role,
            "source": to_marked(paragraph.unit.text),
            "target": "" if paragraph.unit.target is None else to_marked(paragraph.unit.target),
        }
        for paragraph in paragraphs
    ]
    Path(path).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


def read_texts(path: str | Path, paragraphs: list[Paragraph]) -> int:
    """Take translations from such a file, matching them by the source text; return the misses."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(rows, dict):  # A short form: source and translation.
        rows = [{"source": source, "target": target} for source, target in rows.items()]
    targets = {row["source"]: row["target"] for row in rows if row["target"]}
    missed = 0
    for paragraph in paragraphs:
        value = targets.get(to_marked(paragraph.unit.text))
        if value is None:
            missed += 1
            continue
        paragraph.unit = replace(paragraph.unit, target=from_marked(value, paragraph.unit.text))
    return missed
