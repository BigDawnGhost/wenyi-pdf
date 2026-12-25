"""What a reader should know about a file that was written."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Report:
    """What a reader should know about the new file."""

    translated: int = 0
    unchanged: list[str] = field(default_factory=list)  # Not translated, or the same words.
    no_room: list[str] = field(default_factory=list)  # Left as they were.
    smaller: dict[str, float] = field(default_factory=dict)  # Below 85 % of the original size.
    lost: dict[str, list[str]] = field(default_factory=dict)  # Styles, links, objects unplaced.
    missing: dict[str, str] = field(default_factory=dict)  # Characters no font has.
    not_printed: list[str] = field(default_factory=list)  # Formulas missing, or there twice.
    torn: list[str] = field(default_factory=list)  # Texts with only a part of a formula.
    untouched_pages: dict[int, str] = field(default_factory=dict)
    stray_pixels: dict[int, int] = field(default_factory=dict)  # Changes where none belong.
    problems: list[str] = field(default_factory=list)  # Steps that failed and were left out.

    def lines(self) -> list[str]:
        out = [f"{self.translated} paragraphs translated, {len(self.unchanged)} left unchanged"]
        for title, value in (
            ("no room, original kept", self.no_room),
            ("set much smaller", self.smaller),
            ("styles or objects without a place", self.lost),
            ("characters missing in the fonts", self.missing),
            ("formulas missing, or there twice", self.not_printed),
            ("texts that may hold only a part of a formula", self.torn),
            ("pages left alone", self.untouched_pages),
            ("changed pixels outside the text", self.stray_pixels),
        ):
            if value:
                out.append(f"{title}: {value}")
        if self.problems:
            out.append(f"{len(self.problems)} steps failed and were left out:")
            out += [f"  {problem}" for problem in self.problems]
        return out
