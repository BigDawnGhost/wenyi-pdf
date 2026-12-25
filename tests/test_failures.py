"""One bad place costs that place, never the rest of the document."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import pikepdf
import pytest
import wenyi_core as wy
from pages import region, write_pdf

import wenyi_pdf
from wenyi_pdf import typeset
from wenyi_pdf.output import build
from wenyi_pdf.page.problems import Problems, Unusable
from wenyi_pdf.pdf.read import read_pages
from wenyi_pdf.rules import document as document_rules
from wenyi_pdf.rules import page as page_rules
from wenyi_pdf.rules import units
from wenyi_pdf.translate import run
from wenyi_pdf.typeset.fonts import font_folder

pytestmark = pytest.mark.forgiving
needs_fonts = pytest.mark.skipif(
    not any(font_folder("zh").glob("*.[to]tf")), reason="the fonts for Chinese are not installed"
)
FIRST = "BT /F1 10 Tf 50 350 Td (The first text.) Tj 0 -60 Td (The second text.) Tj ET"
SECOND = "BT /F1 10 Tf 50 350 Td (The third text.) Tj ET"


def broken(name: str):
    def fail(*_, **__):
        raise IndexError("nobody thought of this")

    fail.__name__ = name
    return fail


def look(page):
    return [region("text", (48, 38, 200, 56), 0), region("text", (48, 98, 200, 116), 1)]


def texts(document) -> list[str]:
    return [unit.text.text for unit in document.units]


def translated(document) -> list[wy.Unit]:
    names = {"The first text.": "第一段。", "The second text.": "第二段。"}
    return [
        replace(unit, target=wy.RichText(names.get(unit.text.text, "第三段。")))
        for unit in document.units
    ]


def printed(path) -> list[str]:
    return ["".join(glyph.text for glyph in page.glyphs) for page in read_pages(path)]


@pytest.mark.parametrize(
    "rule",
    [
        "find_small_signs",
        "find_bars",
        "name_bullets",
        "split_term",
        "split_paragraphs",
        "without_marker",
        "mark_formulas",
        "is_data",
    ],
)
def test_a_rule_that_fails_on_a_page_leaves_its_text_to_translate(tmp_path, monkeypatch, rule):
    monkeypatch.setattr(page_rules, rule, broken(rule))
    document = wenyi_pdf.read(write_pdf(tmp_path / "a.pdf", FIRST, SECOND), layout=look)
    assert texts(document) == ["The first text.", "The second text.", "The third text."]
    assert any(f"page 2, {rule}: IndexError" in problem for problem in document.problems.found)


@pytest.mark.parametrize(
    ("label", "rule"), [("content", "entries_of"), ("table", "cells_of"), ("image", "gather")]
)
def test_what_a_rule_cannot_take_apart_costs_nothing_else(tmp_path, monkeypatch, label, rule):
    monkeypatch.setattr(page_rules, rule, broken(rule))
    document = wenyi_pdf.read(
        write_pdf(tmp_path / "a.pdf", FIRST),
        layout=lambda page: [region(label, (48, 38, 200, 56), 0), look(page)[1]],
    )
    assert texts(document)[-1] == "The second text." and document.problems.found


def test_a_text_that_cannot_be_written_as_a_unit_is_left_out(tmp_path, monkeypatch):
    rich = units._rich

    def fail(chain, *rest):
        return broken("_rich")() if "first" in chain[0].text else rich(chain, *rest)

    monkeypatch.setattr(units, "_rich", fail)
    document = wenyi_pdf.read(write_pdf(tmp_path / "a.pdf", FIRST, SECOND), layout=look)
    assert texts(document) == ["The second text.", "The third text."]
    assert len(document.problems.found) == 1


def test_a_document_rule_that_fails_leaves_no_trace(tmp_path, monkeypatch):
    def half_way(pages):
        for page in pages:
            page.blocks.clear()
            broken("rule")()

    monkeypatch.setitem(document_rules.DOCUMENT_RULES, "headings", half_way)
    document = wenyi_pdf.read(write_pdf(tmp_path / "a.pdf", FIRST, SECOND), layout=look)
    assert texts(document) == ["The first text.", "The second text.", "The third text."]
    (problem,) = document.problems.found
    assert problem.startswith("rule headings, left out: IndexError")


@needs_fonts
@pytest.mark.parametrize("step", ["reading", "layout", "rules", "writing"])
def test_a_page_that_fails_stays_as_it_is(tmp_path, monkeypatch, step):
    def on_first(work):
        def maybe(*args):
            page = next((item for item in args if hasattr(item, "glyphs")), args[0])
            index = getattr(page, "index", page)
            return broken("step")() if index == 0 else work(*args)

        return maybe

    def layout(page):
        if step == "layout" and "first" in page.get_textpage().get_text_range():
            broken("layout")()
        return look(page)

    source = write_pdf(tmp_path / "a.pdf", FIRST, SECOND)
    module, name = {
        "reading": ("wenyi_pdf.pdf.read", "_read_page"),
        "layout": (None, None),
        "rules": ("wenyi_pdf.document", "structure_page"),
        "writing": ("wenyi_pdf.output.build", "overlay"),
    }[step]
    if module:
        target = f"{module}.{name}"
        original = getattr(__import__(module, fromlist=[name]), name)
        monkeypatch.setattr(target, on_first(original))
    document = wenyi_pdf.read(source, layout=layout)
    report = document.write(tmp_path / "b.pdf", translated(document))
    monkeypatch.undo()
    first, second = printed(tmp_path / "b.pdf")
    assert first == printed(source)[0]
    assert "第三段。" in second and "third" not in second
    assert report.translated == 1 and report.problems


@needs_fonts
def test_a_text_the_typesetter_fails_at_stays_and_the_others_are_set(tmp_path):
    class Fragile:
        def __init__(self):
            self.engine = typeset.load("typst")

        def measure(self, job):
            if any(unit["id"].startswith("1.1#") for unit in job["units"]):
                raise RuntimeError("cannot set this")
            return self.engine.measure(job)

        def render(self, job):
            return self.engine.render(job)

    document = wenyi_pdf.read(write_pdf(tmp_path / "a.pdf", FIRST, SECOND), layout=look)
    report = document.write(tmp_path / "b.pdf", translated(document), typesetter=Fragile())
    first, second = printed(tmp_path / "b.pdf")
    assert "第一段。" in first and "The" in first and "second" in first
    assert "第三段。" in second and report.translated == 2
    assert any("setting 1.1, left as it is" in problem for problem in report.problems)


@needs_fonts
@pytest.mark.parametrize("step", ["missing_characters", "translate_outline", "compare"])
def test_extras_that_fail_do_not_cost_the_file(tmp_path, monkeypatch, step):
    monkeypatch.setattr(build, step, broken(step))
    document = wenyi_pdf.read(write_pdf(tmp_path / "a.pdf", FIRST), layout=look)
    report = document.write(tmp_path / "b.pdf", translated(document))
    assert report.translated == 2 and "第一段。" in printed(tmp_path / "b.pdf")[0]
    assert report.problems


def test_files_that_cannot_be_used_are_refused_with_the_reason(tmp_path):
    source = write_pdf(tmp_path / "a.pdf", FIRST)
    with pikepdf.open(source) as pdf:
        pdf.save(tmp_path / "locked.pdf", encryption=pikepdf.Encryption(user="u", owner="o"))
    (tmp_path / "text.pdf").write_text("This is no PDF.")
    with pytest.raises(Unusable, match="locked with a password"):
        wenyi_pdf.read(tmp_path / "locked.pdf", layout=look)
    with pytest.raises(Unusable, match="cannot be opened"):
        wenyi_pdf.read(tmp_path / "text.pdf", layout=look)
    with pytest.raises(Unusable, match="No page.*nobody thought of this"):
        wenyi_pdf.read(source, layout=broken("layout"))


class Model:
    """Answers like a translator, but for the texts in ``refused`` and for terms."""

    def __init__(self, refused: str) -> None:
        self.refused, self.asked = refused, 0

    def __call__(self, messages, model):
        request = "\n".join(message["content"] for message in messages)
        self.asked += 1
        if "to translate]" not in request:
            raise RuntimeError("no terms today")
        wanted = request.split("to translate]")[-1]
        numbers = re.findall(r"^\[\d+\] Text (\d+)\.", wanted, re.M)
        if any(re.search(self.refused, f"Text {number}.") for number in numbers):
            raise RuntimeError("refused")
        return json.dumps({"translations": [f"译文{number}" for number in numbers]})


def translate(folder, model: Model, count: int = 4, **options):
    document = [
        type("P", (), {"unit": wy.Unit(f"Text {number}. " + "Some words. " * 9, id=str(number))})()
        for number in range(count)
    ]
    engine = wy.Engine(wy.Model("test", call=model, max_retries=0), "en", "zh")
    problems = Problems()
    run.translate(engine, folder / "a.wenyi", document, problems=problems, **options)
    return [item.unit.target and item.unit.target.text for item in document], problems.found


@pytest.mark.parametrize("jobs", [1, 3])
def test_a_text_the_model_refuses_costs_no_other_and_is_asked_for_again(tmp_path, jobs):
    done, problems = translate(tmp_path, Model(r"Text 2\."), jobs=jobs, terms=False)
    assert done == ["译文0", "译文1", None, "译文3"]
    assert "translating 2: " in problems[0] and "1 texts have no translation" in problems[1]
    model = Model("nothing")
    done, problems = translate(tmp_path, model, jobs=jobs, terms=False)
    assert done[2] == "译文2" and not problems and model.asked == 1


def test_a_translation_is_kept_when_its_terms_cannot_be_found(tmp_path):
    done, problems = translate(tmp_path, Model("nothing"))
    assert done == ["译文0", "译文1", "译文2", "译文3"]
    assert problems and all("finding terms" in problem for problem in problems)


def test_no_more_requests_when_nothing_works(tmp_path):
    model = Model("Text")
    with pytest.raises(Unusable, match="Nothing could be translated.*refused"):
        translate(tmp_path, model, count=60, terms=False)
    assert model.asked <= 2 * run.PATIENCE


def test_note_numbers_that_cannot_be_placed_leave_the_translation(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "place_notes", broken("place_notes"))
    done, problems = translate(tmp_path, Model("nothing"), terms=False)
    assert done[0] == "译文0" and "note numbers of 0" in problems[0]
