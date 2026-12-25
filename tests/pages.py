"""Small PDFs written by hand, so that every number in them is known."""

from __future__ import annotations

from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name

from wenyi_pdf.page.geometry import Box
from wenyi_pdf.page.regions import Region


def write_pdf(path: Path, *contents: str, link: tuple[int, int, int, int] | None = None) -> Path:
    """Pages of 400 by 400 points; F1 is Times, F2 its bold, F3 its italic, F4 Symbol.

    F5 has a name that says nothing. Its "a" is a block that stands on the baseline, its "b" one
    that hangs from it like the large signs of TeX, and its "c" a flat piece of a line.
    """
    pdf = pikepdf.new()
    names = ("Times-Roman", "Times-Bold", "Times-Italic", "Symbol")
    fonts = Dictionary()
    for number, name in enumerate(names, 1):
        fonts[f"/F{number}"] = Dictionary(
            Type=Name.Font, Subtype=Name.Type1, BaseFont=Name(f"/{name}")
        )
    fonts.F4.FirstChar, fonts.F4.LastChar = 97, 99
    fonts.F4.Widths = Array([631, 549, 549])
    shapes = {"a": (0, 700), "b": (-1400, 0), "c": (600, 640)}
    fonts.F5 = Dictionary(
        Type=Name.Font,
        Subtype=Name.Type3,
        FontBBox=Array([0, -1400, 600, 700]),
        FontMatrix=Array([0.001, 0, 0, 0.001, 0, 0]),
        FirstChar=97,
        LastChar=99,
        Widths=Array([600] * 3),
        Encoding=Dictionary(
            Type=Name.Encoding, Differences=Array([97, *(Name(f"/{key}") for key in shapes)])
        ),
        CharProcs=Dictionary(
            {
                f"/{key}": pdf.make_stream(
                    f"600 0 50 {low} 550 {high} d1 50 {low} 500 {high - low} re f".encode()
                )
                for key, (low, high) in shapes.items()
            }
        ),
        Resources=Dictionary(),
    )
    for content in contents:
        page = pdf.add_blank_page(page_size=(400, 400))
        page.Resources = Dictionary(Font=fonts)
        page.Contents = pdf.make_stream(content.encode("latin-1"))
        if link:
            annotation = Dictionary(
                Type=Name.Annot,
                Subtype=Name.Link,
                Rect=Array(link),
                Border=Array([0, 0, 0]),
                A=Dictionary(S=Name.URI, URI="https://example.org/"),
            )
            page.Annots = Array([pdf.make_indirect(annotation)])
    pdf.save(path)
    return path


def region(label: str, box: tuple[float, float, float, float], order: int = 0) -> Region:
    return Region(label, 0.9, Box(*box), order)
