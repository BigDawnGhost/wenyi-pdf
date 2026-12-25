"""Cut a translation into what a typesetter moves about: words, objects and gaps."""

from __future__ import annotations

import re
from typing import Any

from ..page.blocks import Block
from ..page.paragraph import Paragraph
from ..page.text import is_wide

TRACER = "wenyi-pdf:"
_GAP = 0.2
_CLOSING = "，。；：、！？）》」』】…,.;:!?)]"
_STOPS = "，。；：、！？（）《》「」『』【】…"
_ATOM = re.compile(
    r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef][，。、；：？！）》」』”’]*|[^\s\u2e80-\u9fff\uff00-\uffef]+\s*|\s+"
)


def groups_of(paragraph: Paragraph, chain: list[Block]) -> list[dict[str, Any]]:
    """Deal the text out to the runs of frames that lie between displayed formulas."""
    starts = [index for index, block in enumerate(chain) if index == 0 or block.shown]
    sizes = [b - a for a, b in zip(starts, [*starts[1:], len(chain)])]
    parts: list[list[dict[str, Any]]] = [[]]
    for token in _tokens(paragraph):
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


def _tokens(paragraph: Paragraph) -> list[dict[str, Any]]:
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
        tokens.extend({**style, "text": atom} for atom in _ATOM.findall(text))
        if spaced and text[-1] not in _STOPS:
            tokens.append({"gap": _GAP})
    for token in tokens:
        if "gap" in token or token.get("text", "")[:1] in tuple(_CLOSING):
            token["sticks"] = True
    return tokens
