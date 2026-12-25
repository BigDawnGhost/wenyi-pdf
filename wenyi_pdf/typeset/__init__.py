"""Typesetting engines: they print paragraphs into given frames on transparent pages.

``job.make_job`` describes the work as plain data; an engine never sees PDF pages or rules.
It answers two questions. ``measure`` finds, for every unit, the largest size and pitch at
which its text fits its frames. ``render`` prints all units, each at the size and pitch now
given in ``unit["fixed"]`` (a frame may have a ``pitch`` of its own), and returns a PDF with one
page per job page. Objects and links
are not printed: the engine leaves a link annotation with the token's ``tracer`` as its
address over their place, and the writer puts the real thing there.

To add one, write a module beside ``typst.py`` and name it in ``ENGINES``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol


class Typesetter(Protocol):
    def measure(self, job: dict[str, Any]) -> list[dict[str, Any]]:
        """Return ``id``, ``size``, ``pitch`` and ``done`` (whether it fits) of every unit.

        ``widest`` is the pitch at which a short text fills the place of the original. A unit
        with ``tries``, a list of pitches, gets ``heights`` instead: for every frame, how high
        its text is at its own pitch and at each of these.
        """
        ...

    def render(self, job: dict[str, Any]) -> bytes: ...


def _typst() -> Typesetter:
    from .typst import Typst

    return Typst()


DEFAULT = "typst"
ENGINES: dict[str, Callable[[], Typesetter]] = {"typst": _typst}


def load(engine: str | Typesetter = DEFAULT) -> Typesetter:
    """Return the engine with this name, or the given one."""
    if not isinstance(engine, str):
        return engine
    if engine not in ENGINES:
        raise ValueError(f"No typesetting engine {engine!r}; there are {', '.join(ENGINES)}")
    return ENGINES[engine]()
