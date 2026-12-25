"""Correct the pages with what only the whole document shows."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable

from ..page.blocks import PageLayout
from .authors import find_authors
from .captions import find_captions
from .flow import join_paragraphs
from .headings import find_headings
from .margins import find_running_heads
from .notes import find_footnotes
from .page import PAGE_RULES
from .panels import find_panels
from .paragraphs import PARAGRAPH_RULES
from .wraps import part_beside_pictures

# Applied in this order; each may rely on the ones before it. A new rule is one more line.
DOCUMENT_RULES: dict[str, Callable[[list[PageLayout]], None]] = {
    "running-heads": find_running_heads,
    "captions": find_captions,
    "panels": find_panels,
    "authors": find_authors,
    "headings": find_headings,
    "footnotes": find_footnotes,
    "flow": join_paragraphs,
    "wraps": part_beside_pictures,
}


RULES = (*PAGE_RULES, *PARAGRAPH_RULES, *DOCUMENT_RULES)


class RuleFailed(Exception):
    """A rule stopped half way. The pages it was changing are of no use any more."""

    def __init__(self, rule: str) -> None:
        super().__init__(f"the rule {rule!r} failed")
        self.rule = rule


def check_names(without: Iterable[str]) -> None:
    if unknown := set(without) - set(RULES):
        raise ValueError(f"No rule {sorted(unknown)}; there are {', '.join(RULES)}")


def correct(pages: Iterable[PageLayout], without: Collection[str] = ()) -> list[PageLayout]:
    """Apply the document rules, except those named in ``without``."""
    check_names(without)
    pages = list(pages)
    for name, rule in DOCUMENT_RULES.items():
        if name not in without:
            try:
                rule(pages)
            except Exception as error:
                raise RuleFailed(name) from error
    return pages
