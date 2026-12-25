"""Bookmarks say what the translated headings say."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

import pikepdf

from ..page.paragraph import Paragraph

_NUMBER = re.compile(r"^\s*((?:(?:[A-Z]|\d{1,3})(?:\.\d{1,3})*\.?|[IVXLC]+\.)\s+)?(.*)$", re.S)


def translate_outline(pdf: pikepdf.Pdf, paragraphs: Iterable[Paragraph]) -> None:
    """Give a bookmark the translation of the heading with the same words, if there is one."""
    known: dict[str, str] = {}
    for paragraph in sorted(paragraphs, key=lambda item: item.role != "title"):
        source, target = paragraph.unit.text, paragraph.unit.target
        if paragraph.role in ("title", "toc", "body") and target and not source.placeholders:
            known.setdefault(_key(source.text), _split(target.text)[1])
    if not known or "/Outlines" not in pdf.Root:
        return
    for item in _items(pdf.Root.Outlines.get("/First"), set()):
        title = str(item.get("/Title", ""))
        if translation := known.get(_key(title)):
            item.Title = pikepdf.String(_split(title)[0] + translation)


def _items(item: Any, seen: set[tuple[int, int]]) -> Iterator[Any]:
    while item is not None and item.objgen not in seen:
        seen.add(item.objgen)
        yield item
        yield from _items(item.get("/First"), seen)
        item = item.get("/Next")


def _split(text: str) -> tuple[str, str]:
    number, words = _NUMBER.match(text).groups()
    return number or "", words


def _key(text: str) -> str:
    return re.sub(r"\W+", "", _split(text)[1]).casefold()
