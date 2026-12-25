"""What a layout model says about a page, in one vocabulary for every model."""

from __future__ import annotations

from dataclasses import dataclass

from .geometry import Box

LABELS = (
    "abstract algorithm aside_text chart content display_formula doc_title figure_title footer "
    "footer_image footnote formula_number header header_image image inline_formula number "
    "paragraph_title reference reference_content seal table text vertical_text vision_footnote"
).split()


@dataclass(frozen=True)
class Region:
    label: str
    score: float
    box: Box
    order: int  # Reading order predicted by the model.


def without_duplicates(regions: list[Region]) -> list[Region]:
    """The model may name one place twice; keep the name it is surest of."""
    kept: list[Region] = []
    for region in sorted(regions, key=lambda item: -item.score):
        inline = region.label == "inline_formula"
        if not any(
            (other.label == "inline_formula") == inline
            and region.box.overlap(other.box) > 0.7 * min(region.box.area, other.box.area)
            and (other.label == region.label or other.box.area < 3 * region.box.area)
            for other in kept
        ):
            kept.append(region)
    return sorted(kept, key=lambda item: item.order)


def in_columns(regions: list[Region]) -> list[Region]:
    """A reading order for models without one: cut the page at white gaps, again and again."""

    def cut(part: list[Region]) -> list[Region]:
        for low, high in (("y0", "y1"), ("x0", "x1")):
            row = sorted(part, key=lambda region: getattr(region.box, low))
            end = getattr(row[0].box, high) if row else 0
            for index in range(1, len(row)):
                if getattr(row[index].box, low) >= end - 2:
                    return cut(row[:index]) + cut(row[index:])
                end = max(end, getattr(row[index].box, high))
        return sorted(part, key=lambda region: (region.box.y0, region.box.x0))

    return [Region(r.label, r.score, r.box, n) for n, r in enumerate(cut(regions))]
