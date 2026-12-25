"""What failed on the way: one bad place must not cost the reader the rest of the document."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


class Unusable(Exception):
    """The document as a whole cannot be worked on; the message tells the user why."""


@dataclass
class Problems:
    """Runs the steps that may fail and remembers which did.

    ``strict`` lets every error through. Rules are tested and measured that way, so that what is
    forgiven in a user's document is still noticed here.
    """

    strict: bool = False
    found: list[str] = field(default_factory=list)

    def attempt(self, step: str, work: Callable[..., T], *args: Any, default: T) -> T:
        """Return what ``work`` makes of ``args``, or ``default`` if it fails."""
        try:
            return work(*args)
        except Exception as error:
            self.add(step, error)
            return default

    def add(self, step: str, error: Exception) -> None:
        if self.strict:
            raise error
        frames = traceback.extract_tb(error.__traceback__)
        where = f" ({Path(frames[-1].filename).name}:{frames[-1].lineno})" if frames else ""
        text = " ".join(str(error).split())[:200]
        self.found.append(f"{step}: {type(error).__name__}: {text}{where}")


STRICT = Problems(strict=True)
