"""A stand-in for a model: Chinese filler of a believable length, for trying the layout offline."""

from __future__ import annotations

import json
import re
from typing import Any

import wenyi_core as wy

_WORDS = "文字排版需要在原来的位置放下新的内容并且保持页面本来的样子所以这里只用一段没有意义的中文来检查版面"
_OBJECT = re.compile(r"〘object:[^〙]*〙")
_ITEM = re.compile(r"^\[(\d+)\] (.*?)(?=^\[\d+\] |\Z)", re.M | re.S)


def pretend_model() -> wy.Model:
    return wy.Model("pretend", call=answer, max_retries=0)


def filler(source: str) -> str:
    """About as long as a Chinese translation of ``source``, with its objects and numbers."""
    parts, position = [], 0
    for match in [*_OBJECT.finditer(source), None]:
        piece = source[position : match.start() if match else len(source)]
        words = re.findall(r"\d[\d.,%]*|\w+", piece)
        offset = len(piece) * 7
        for index, word in enumerate(words):
            if word[0].isdigit():
                parts.append(f" {word.rstrip('.,')} ")
            else:
                for step in range(max(1, round(len(word) * 0.33))):
                    parts.append(_WORDS[(offset + index * 3 + step) % len(_WORDS)])
            if index % 9 == 8 and index + 1 < len(words):
                parts.append("，")
        if match:
            parts.append(match.group())
            position = match.end()
    text = re.sub(r"\s+", " ", "".join(parts)).strip()
    return text + "。" if source.rstrip().endswith(".") else text


def answer(messages: list[dict[str, Any]], model: str) -> str:
    request = messages[-1]["content"]
    if "INPUT JSON:" in request:
        data = json.loads(request.split("INPUT JSON:", 1)[1])
        if "source_with_focus" in data:
            return _focus(data)
        return json.dumps(_point(data), ensure_ascii=False)
    head = re.search(r"^\[[^\]\n]*paragraphs? to translate\][^\n]*$", request, re.M)
    body = request[head.end() :].split("[Following source paragraph]")[0]
    texts = [match.group(2).strip() for match in _ITEM.finditer(body)]
    return json.dumps({"translations": [filler(text) for text in texts]}, ensure_ascii=False)


def _focus(data: dict[str, Any]) -> str:
    before, rest = data["source_with_focus"].split("<focus>", 1)
    focus, after = rest.split("</focus>", 1)
    target = data["immutable_target"]
    total = max(1, len(before) + len(focus) + len(after))
    start = round(len(before) / total * len(target))
    end = max(start + 1, round((len(before) + len(focus)) / total * len(target)))
    quote = target[start:end].strip()
    if not quote or target.count(quote) != 1:
        return json.dumps({"abstain": True})
    return json.dumps({"target_quote": quote, "context": target}, ensure_ascii=False)


def _point(data: dict[str, Any]) -> dict[str, Any]:
    target, marks = data["immutable_target"], data["markers"]
    source = data["source_with_markers"]
    place = round(source.index(marks[0]) / max(1, len(source)) * len(target))
    moved = target[:place] + "".join(marks) + target[place:]
    return {"id": data["id"], "search": target, "replacement": moved}
