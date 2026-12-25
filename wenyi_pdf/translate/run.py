"""Let Wenyi translate the units."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import wenyi_core as wy

from ..page.paragraph import Paragraph

_TABLE = (
    "These are the cells of one table, row by row. Read a short cell such as a column head by what "
    'the other cells show; "No." above numbers means the number of something.'
)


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
            if table:
                caption = " ".join(captions[units[0].group])
                targets = engine.translate(batch, context=f"{_TABLE} {caption}".strip())
            else:
                targets = engine.translate(batch)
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
