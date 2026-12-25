"""The names of the authors, and the numbers that point from them to their institutes."""

from __future__ import annotations

import re
from dataclasses import replace
from types import SimpleNamespace

import pytest
import wenyi_core as wy
from pages import region, write_pdf

import wenyi_pdf
from wenyi_pdf.rules.authors import find_authors
from wenyi_pdf.translate.notes import place_notes
from wenyi_pdf.translate.run import translate


def read(tmp_path, *lines: str, title: str = "doc_title", without: tuple[str, ...] = ()):
    """A title with lines below it, each a block of its own; \x01 to \x09 are raised digits."""
    content = "BT /F2 16 Tf 50 350 Td (On Moving Text) Tj ET "
    regions = [region(title, (48, 34, 200, 56))]
    for number, line in enumerate(lines, 1):
        shown = "".join(
            f") Tj /F1 6 Tf 4 Ts ({ord(char)}) Tj 0 Ts /F1 10 Tf (" if char < "\n" else char
            for char in line
        )
        content += f"BT /F1 10 Tf 50 {350 - 30 * number} Td ({shown}) Tj ET "
        top = 50 + 30 * number
        regions.append(region("text", (48, top - 14, 390, top + 6), number))
    source = write_pdf(tmp_path / "a.pdf", content)
    return wenyi_pdf.read(source, layout=lambda page: regions, without=without)


@pytest.mark.parametrize(
    ("line", "names"),
    [
        (
            "Ann B. Smith\x01 | Carl Miles-Jones\x02 | Li Wu\x01",
            ["Ann B. Smith", "Carl Miles-Jones", "Li Wu"],
        ),
        ("I. Singer, E. Turkel *", ["I. Singer", "E. Turkel"]),
        ("By Ludwig van der Berg", ["Ludwig van der Berg"]),
        ("ANN SMITH AND PLATO", ["ANN SMITH"]),  # A single word may mean something else later.
    ],
)
def test_the_names_below_the_title_stay_as_they_are(tmp_path, line, names):
    document = read(tmp_path, line, "Boston University")
    assert document.names == names
    assert [unit.text.text for unit in document.units] == ["On Moving Text", "Boston University"]


@pytest.mark.parametrize(
    "line",
    [
        "Joint Task Force",
        "Computer Security",
        "Penny Smith, Secretary",
        "National Institute of Standards and Technology",
        "Boston, Berlin",
        "Text, Pictures and what they need",
        "A.2 Implementation Notes",
        "June 4, 2026",
        "Boston College, State University",
        "Ann Smith, Overview",  # A single word is a name only where names are to be expected.
        "Queens, New York January 13, 2023",  # A number behind a space is no mark.
        "Section A, Statistical Analysis",
        "System Design and Safety Culture",
    ],
)
def test_other_lines_below_a_title_are_translated(tmp_path, line):
    document = read(tmp_path, "For everybody", line)
    assert document.names == [] and line in [unit.text.text for unit in document.units]


@pytest.mark.parametrize(
    ("lines", "found"),
    [
        (("Ann Smith, Carl Jones", "Some words about it"), False),
        (("Ann Smith, Carl Jones", "Some words about it", "Boston University"), True),
        (("Ann Smith, Carl Jones", "ann@example.org"), True),
        (("Ann B. Smith and Carl Jones", "Some words about it"), True),
        (("Ann Smith\x01, Carl Jones", "Some words about it"), True),
    ],
)
def test_names_need_more_than_capitals(tmp_path, lines, found):
    assert read(tmp_path, *lines).names[-1:] == (["Carl Jones"] if found else [])


@pytest.mark.parametrize("names", [("Ann Smith", "Carl Jones", "Li Wu"), ("Risk", "Two Parts")])
def test_a_line_for_each_name_is_enough(tmp_path, names):
    shown = "".join(
        f"BT /F1 10 Tf 50 {320 - 12 * n} Td ({name}) Tj ET " for n, name in enumerate(names)
    )
    content = "BT /F2 16 Tf 50 350 Td (On Moving Text) Tj ET " + shown
    regions = [region("doc_title", (48, 34, 200, 56)), region("text", (48, 70, 200, 110), 1)]
    source = write_pdf(tmp_path / "a.pdf", content)
    found = wenyi_pdf.read(source, layout=lambda page: regions).names
    assert found == (list(names) if len(names) > 2 else [])


def test_names_elsewhere_are_translated(tmp_path):
    line = "Ann B. Smith, Carl Jones"
    assert read(tmp_path, line).names == ["Ann B. Smith", "Carl Jones"]
    assert read(tmp_path, line, without=("authors",)).names == []
    assert read(tmp_path, line, title="paragraph_title").names == []
    assert read(tmp_path, "Abstract", line).names == []


def test_a_long_text_ends_the_search_for_names(tmp_path):
    def block(text: str, lines: int = 1, label: str = "") -> SimpleNamespace:
        return SimpleNamespace(
            text=text, lines=[0] * lines, label=label, role="body", marker=object()
        )

    source = write_pdf(tmp_path / "a.pdf", "BT /F1 10 Tf 50 350 Td (A. Smith, Carl Jones) Tj ET")
    layout = [region("text", (48, 41, 390, 54))]
    (page,) = wenyi_pdf.read(source, layout=lambda page: layout).layouts
    (names,) = page.blocks
    texts = [block("Title", label="doc_title"), block("Text", 9), names]
    find_authors([SimpleNamespace(blocks=texts)])
    assert names.role == "body"
    find_authors([SimpleNamespace(blocks=[texts[0], block("Text", 2), names])])
    assert names.role == "authors"


def test_the_text_mentions_the_authors_by_the_same_names(tmp_path):
    """Whatever a model proposes for them later."""

    def answer(messages, model):
        request = messages[-1]["content"]
        if "translations" in request or "to translate]" in request:
            return '{"translations": ["论文字移动", "写信给 Ann Smith。"]}'
        return '{"terms": [{"source": "Ann Smith", "target": "安·史密斯", "type": "person"}]}'

    document = read(tmp_path, "Ann Smith\x01, Carl Jones", "Write to Ann Smith.")
    engine = wy.Engine(wy.Model("test", call=answer, max_retries=0), "en", "zh", genre="academic")
    file = tmp_path / "a.wenyi"
    translate(engine, file, document.paragraphs, names=document.names)
    with engine.open(file, document.units) as project:
        terms = {term.source: term.target for term in project.glossary}
    assert terms["Ann Smith"] == "Ann Smith" and terms["Carl Jones"] == "Carl Jones"


def rich(marked: str) -> wy.RichText:
    """Numbers in braces are notes, a letter is a formula; each keeps its key in a translation."""
    pieces = re.split(r"\{(\w)\}", marked)
    items = tuple(
        wy.Placeholder(
            {"note" if name.isdigit() else "object": name}, key=name, note=name.isdigit()
        )
        for name in pieces[1::2]
    )
    return wy.RichText("\ufffc".join(pieces[::2]), items)


def plain(text: wy.RichText) -> str:
    return "".join(
        run.text
        if run.placeholder is None
        else "{" + next(iter(run.placeholder.data.values())) + "}"
        for run in text.iter_runs()
    )


def test_translations_come_with_the_numbers_in_their_places(tmp_path):
    document = read(tmp_path, "\x01Department of Physics | \x02School of Law | \x03Museum")
    second, third = document.paragraphs[1].unit.text.placeholders
    engine = SimpleNamespace(open=lambda file, units: Opened(units))

    class Opened:
        """A project that has the translations already, one number at the wrong place."""

        def __init__(self, units):
            self.found = [replace(unit, target=wy.RichText("译文")) for unit in units]
            wrong = wy.RichText("\ufffc物理系 | 法学院 | 博物馆", (second,), unresolved=(third,))
            self.found[1] = replace(self.found[1], target=wrong)
            self.glossary = wy.Glossary()

        def __enter__(self):
            return self

        def __exit__(self, *error):
            return None

        def pending(self, step):
            return []

        def units(self):
            return self.found

    translate(engine, tmp_path / "a.wenyi", document.paragraphs)
    target = document.paragraphs[1].unit.target
    assert target.text == "物理系 | \ufffc法学院 | \ufffc博物馆"
    assert target.placeholders == (second, third)


@pytest.mark.parametrize(
    ("source", "target", "wanted"),
    [
        # The numbers stand at the wrong institutes, one of them nowhere.
        ("A | {2}B | {3}C", "甲 | 乙 | {2}丙", "甲 | {2}乙 | {3}丙"),
        ("A{1} | B{2}{3} | C", "甲｜乙{1}｜丙{2}{3}", "甲{1} ｜ 乙{2}{3} ｜ 丙"),
        ("{1}A; {2}B", "{2}甲；乙{1}", "{1}甲；{2}乙"),
        # Formulas stay with their words.
        ("{1}A {f} | {2}B", "甲 {f} | {1}{2}乙", "{1}甲 {f} | {2}乙"),
        # Another number of parts, a number within the words, or no list at all.
        ("A | {2}B | {3}C", "甲 | 乙{2}丙{3}", "甲 | 乙{2}丙{3}"),
        ("A{1} is | B", "甲{1} | 乙", "甲{1} | 乙"),
        ("A word{1} here | {2}B", "甲 | {1}{2}乙", "甲 | {1}{2}乙"),
        ("A word{1}", "{1}甲", "{1}甲"),
        ("{f} | {2}B", "{f} | 乙{2}", "{f} | 乙{2}"),  # A part without words, as in "‖x‖".
        ("{1}A;", "甲{1}；", "甲{1}；"),
    ],
)
def test_numbers_return_to_their_part_of_a_list(source, target, wanted):
    assert plain(place_notes(rich(source), rich(target))) == wanted


def test_a_number_the_translation_lost_comes_back():
    source = rich("A | {2}B")
    lost = wy.RichText("甲 | 乙", unresolved=source.placeholders)
    found = place_notes(source, lost)
    assert plain(found) == "甲 | {2}乙" and not found.unresolved


def test_styles_stay_with_their_words():
    bold = wy.RichText("甲 | 乙丙", spans=(wy.Span(4, 6, {"bold": True}),))
    found = place_notes(rich("A | {2}B"), bold)
    (span,) = found.spans
    assert plain(found) == "甲 | {2}乙丙" and found.text[span.start : span.end] == "乙丙"
