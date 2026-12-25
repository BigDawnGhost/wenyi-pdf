"""Layout models: they say roughly what stands where on a page. The rules do the rest.

An engine is called with a PDFium page and returns ``Region`` objects: a label out of
``page.regions.LABELS``, a box in displayed points from the top left, and the reading order.
To add one, write a module beside ``paddle.py`` and name it in ``ENGINES``; to try one from
outside the package, pass the object itself wherever a name is accepted.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any, Protocol

from ..page.regions import Region


class LayoutEngine(Protocol):
    def __call__(self, page: Any) -> list[Region]: ...


def _paddle(version: str) -> LayoutEngine:
    from .paddle import PaddleLayout  # Imported late: the libraries of an engine load slowly.

    return PaddleLayout(version)


def _heron() -> LayoutEngine:
    from .heron import HeronLayout

    return HeronLayout()


DEFAULT = "v3"  # The thresholds of the rules were found with it.
ENGINES: dict[str, Callable[[], LayoutEngine]] = {
    "v2": partial(_paddle, "v2"),
    "v3": partial(_paddle, "v3"),
    "v4": partial(_paddle, "v4"),
    "heron": _heron,
}


def load(engine: str | LayoutEngine = DEFAULT) -> LayoutEngine:
    """Return the engine with this name, or the given one."""
    if not isinstance(engine, str):
        return engine
    if engine not in ENGINES:
        raise ValueError(f"No layout engine {engine!r}; there are {', '.join(ENGINES)}")
    return ENGINES[engine]()
