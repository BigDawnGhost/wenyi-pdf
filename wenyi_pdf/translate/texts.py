"""Texts in a file that a person can fill in."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ..page.paragraph import Paragraph
from .marks import from_marked, to_marked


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
