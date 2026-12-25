"""Correct the pages with what only the whole document shows."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable

from ..page.blocks import PageLayout
from .captions import find_captions
from .flow import join_paragraphs
from .headings import find_headings
from .margins import find_running_heads
from .notes import find_footnotes

# Applied in this order; each may rely on the ones before it. A new rule is one more line.
DOCUMENT_RULES: dict[str, Callable[[list[PageLayout]], None]] = {
    "running-heads": find_running_heads,
    "captions": find_captions,
    "headings": find_headings,
    "footnotes": find_footnotes,
    "flow": join_paragraphs,
}


def correct(pages: Iterable[PageLayout], without: Collection[str] = ()) -> list[PageLayout]:
    """Apply the document rules, except those named in ``without``."""
    if unknown := set(without) - set(DOCUMENT_RULES):
        raise ValueError(f"No rule {sorted(unknown)}; there are {', '.join(DOCUMENT_RULES)}")
    pages = list(pages)
    for name, rule in DOCUMENT_RULES.items():
        if name not in without:
            rule(pages)
    return pages
