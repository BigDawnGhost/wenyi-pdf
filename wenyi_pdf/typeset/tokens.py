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
_BAR = re.compile(r"\s*[|｜]\s*")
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
        if paragraph.apart:
            text = _BAR.sub(" | ", text)
        tokens.extend({**style, "text": atom} for atom in _ATOM.findall(text))
        if spaced and text[-1] not in _STOPS:
            tokens.append({"gap": _GAP})
    if paragraph.apart:
        tokens = _with_gaps(tokens, paragraph.apart)
    join(tokens)
    return tokens


def join(tokens: list[dict[str, Any]]) -> None:
    """Mark what may not begin a frame, and what may not even begin a line."""
    for token in tokens:
        if "gap" in token or token.get("text", "")[:1] in tuple(_CLOSING):
            token["sticks"] = True
    for left, right in zip(tokens, tokens[1:]):
        if _are_joined(left, right):
            right["joined"] = right["sticks"] = True


def _are_joined(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Whether no line may end between a formula and its neighbour: "mL⁻¹" and "⁻¹；" are one."""
    if "object" in left and "text" in right:
        # Other closing signs never begin a line, and joined they would lose their narrow form.
        first = right["text"][:1]
        return first in ("；", "：") or not (first.isspace() or is_wide(first))
    if "text" in left and "object" in right:
        last = left["text"][-1:]
        return not (last.isspace() or is_wide(last) or last in tuple("-–—/"))
    return False


def _with_gaps(tokens: list[dict[str, Any]], apart: float) -> list[dict[str, Any]]:
    """Give a bar between words the white it had on both sides, in place of spaces."""
    result: list[dict[str, Any]] = []
    for token in tokens:
        if token.get("text", "").strip() != "|":
            result.append(token)
            continue
        while result and not result[-1].get("text", "x").strip():
            result.pop()
        if result and "text" in result[-1]:
            result[-1] = {**result[-1], "text": result[-1]["text"].rstrip()}
        result += [{"gap": apart}, {**token, "text": "|"}, {"gap": apart}]
    return result
