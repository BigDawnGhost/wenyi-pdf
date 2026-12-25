"""Rich text as one line a person can edit: <1>styled words</1> and {2} for an object."""

from __future__ import annotations

import re

import wenyi_core as wy

_MARK = re.compile(r"<(\d+)>|</(\d+)>|\{(\d+)\}")


def to_marked(text: wy.RichText) -> str:
    spans = {id(span): index for index, span in enumerate(text.spans, 1)}
    objects = {id(item): index for index, item in enumerate(text.placeholders, 1)}
    parts = []
    for run in text.iter_runs():
        words = run.text if run.placeholder is None else f"{{{objects[id(run.placeholder)]}}}"
        for span in reversed(run.spans):
            words = f"<{spans[id(span)]}>{words}</{spans[id(span)]}>"
        parts.append(words)
    return "".join(parts)


def from_marked(value: str, source: wy.RichText) -> wy.RichText:
    """Read a translation whose marks refer to the spans and objects of ``source``."""
    builder = wy.RichTextBuilder()
    position = 0
    for match in _MARK.finditer(value):
        builder.text(value[position : match.start()])
        position = match.end()
        opened, closed, item = match.groups()
        if opened:
            builder.open(source.spans[int(opened) - 1].data)
        elif closed:
            builder.close()
        else:
            old = source.placeholders[int(item) - 1]
            builder.placeholder(old.data, hint=old.hint, note=old.note)
    return builder.text(value[position:]).build()
