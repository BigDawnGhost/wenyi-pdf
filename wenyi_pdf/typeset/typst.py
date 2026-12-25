"""Typesetting with Typst (Apache-2.0); ``page.typ`` holds the layout itself."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import typst

from .fonts import font_folder


class Typst:
    def measure(self, job: dict[str, Any]) -> list[dict[str, Any]]:
        with _project({**job, "measure": True}) as (file, options), _no_panic():
            return json.loads(typst.query(file, "<fit>", field="value", **options))

    def render(self, job: dict[str, Any]) -> bytes:
        with _project({**job, "measure": False}) as (file, options), _no_panic():
            return typst.compile(file, pdf_tags=False, **options)


@contextmanager
def _no_panic() -> Iterator[None]:
    """Typst is written in Rust, whose panics would end the program: they are no ``Exception``."""
    try:
        yield
    except BaseException as error:
        if type(error).__name__ == "PanicException":
            raise RuntimeError(f"Typst gave up: {error}") from None
        raise


@contextmanager
def _project(data: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    with tempfile.TemporaryDirectory(prefix="wenyi-pdf-") as folder:
        root = Path(folder)
        (root / "main.typ").write_bytes((Path(__file__).parent / "page.typ").read_bytes())
        (root / "data.json").write_text(json.dumps(data), encoding="utf-8")
        yield (
            str(root / "main.typ"),
            {
                "root": folder,
                "font_paths": [str(font_folder(data["language"]))],
                "ignore_system_fonts": True,
            },
        )
