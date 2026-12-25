"""Let Wenyi translate the units."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import wenyi_core as wy

from ..page.paragraph import Paragraph
from ..page.problems import STRICT, Problems, Unusable
from .notes import place_notes

_TABLE = (
    "These are the cells of one table, row by row. Read a short cell such as a column head by what "
    'the other cells show; "No." above numbers means the number of something.'
)


PATIENCE = 3  # So many failures one after another, and no more requests are sent.


class _Job(NamedTuple):
    """A batch with all its requests need, so that no other one running can change them."""

    batch: wy.Batch
    table: bool
    context: str
    glossary: list[wy.Term]  # The terms that occur in it.
    known: list[wy.Term]


class _Answer(NamedTuple):
    targets: list[wy.RichText] | None
    terms: list[wy.Term]
    error: Exception | None = None


def translate(
    engine: wy.Engine,
    project_file: str | Path,
    paragraphs: list[Paragraph],
    *,
    names: Collection[str] = (),
    terms: bool = True,
    jobs: int = 1,
    progress: Callable[[int, int], None] | None = None,
    problems: Problems = STRICT,
) -> None:
    """Translate what the project does not hold yet, and put every result in its paragraph.

    The cells of a table share a group, so one request sees the whole table. What the table
    is about stands in its caption, which goes along as context. ``names`` stay as they are.

    Up to ``jobs`` batches are translated at once. They do not see each other's wording: each
    gets the translations and terms that were there before the first of them began.

    A batch that fails is tried again text by text, so that one text the model refuses does not
    cost the others. What still has no translation stays as it is; the next run asks for it
    again. ``Unusable`` is raised if nothing at all could be translated.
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
        for name in names:
            term = wy.Term(name, name, type="person")
            problems.attempt(f"keeping the name {name}", project.glossary.add, term, default=None)

        def work(job: _Job) -> _Answer:
            try:
                targets = engine.translate(job.batch, glossary=job.glossary, context=job.context)
            except Exception as error:
                return _Answer(None, [], error)
            if job.table or not terms:
                return _Answer(targets, [])
            try:
                return _Answer(targets, engine.extract_terms(job.batch, targets, known=job.known))
            except Exception as error:  # The translation is paid for, and good without them.
                return _Answer(targets, [], error)

        in_a_row = 0
        refused: dict[str, Exception] = {}  # By the unit that has no translation yet.

        def run(batches: list[wy.Batch], last: bool) -> None:
            nonlocal done, in_a_row
            for start in range(0, len(batches), jobs):
                if in_a_row >= max(PATIENCE, jobs):
                    return
                known = list(project.glossary)
                wave = []
                for batch in batches[start : start + jobs]:
                    caption = captions.get(batch.units[0].group)
                    table = caption is not None
                    context = f"{_TABLE} {' '.join(caption)}".strip() if table else batch.recent()
                    wave.append(_Job(batch, table, context, batch.terms(), known))
                for job, answer in wy.parallel(work, wave, max_workers=jobs):
                    if answer.targets is None:
                        in_a_row += 1
                        refused.update((unit.id, answer.error) for unit in job.batch)
                        if last or problems.strict:
                            names = ", ".join(unit.id for unit in job.batch)
                            problems.add(f"translating {names}", answer.error)
                        continue
                    if answer.error is not None:
                        names = f"{job.batch.units[0].id} to {job.batch.units[-1].id}"
                        problems.add(f"finding terms in {names}", answer.error)
                    in_a_row = 0
                    for term in answer.terms:  # A known one stays as it is.
                        problems.attempt("adding a term", project.glossary.add, term, default=None)
                    job.batch.save(answer.targets)
                    for unit in job.batch:
                        refused.pop(unit.id, None)
                    done += len(job.batch)
                    if progress:
                        progress(done, len(paragraphs))

        batches = project.pending("translate")
        done = len(paragraphs) - sum(map(len, batches))  # Translated by an earlier run.
        run(batches, last=False)
        if refused:
            one_by_one = project.pending("translate", tokens=1, where=lambda u: u.id in refused)
            run(one_by_one, last=True)
        results = {unit.id: unit for unit in project.units()}
    if refused:
        reason = next(iter(refused.values()))
        if all(unit.target is None for unit in results.values()):
            raise Unusable(f"Nothing could be translated: {reason}") from reason
        left = sum(unit.target is None for unit in results.values())
        problems.found.append(f"{left} texts have no translation; the next run asks for them again")
    for paragraph in paragraphs:
        unit = results[paragraph.unit.id]
        if unit.target is not None:
            target = problems.attempt(
                f"note numbers of {unit.id}",
                place_notes,
                unit.text,
                unit.target,
                default=unit.target,
            )
            unit = replace(unit, target=target)
        paragraph.unit = unit
