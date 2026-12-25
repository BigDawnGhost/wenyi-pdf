"""Several batches at once: quicker, and still the same requests every time."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import wenyi_core as wy

from wenyi_pdf.translate.run import translate


def paragraphs(count: int) -> list[SimpleNamespace]:
    """Texts long enough to be a batch each."""
    return [
        SimpleNamespace(unit=wy.Unit(f"Text {number}. " + "Many words. " * 700, id=str(number)))
        for number in range(count)
    ]


def run(folder: Path, jobs: int, texts: list, slow: str) -> tuple[dict[str, str], int]:
    """What was asked for every text, and how many requests ran at the same time."""
    asked: dict[str, str] = {}
    running, most, lock = 0, 0, threading.Lock()

    def answer(messages, model):
        nonlocal running, most
        request = "\n".join(message["content"] for message in messages)
        with lock:
            running += 1
            most = max(most, running)
        number = re.search(r"Text (\d)\.", request.split("to translate]")[-1])[1]
        time.sleep(0.15 if number == slow else 0.03)
        with lock:
            running -= 1
        if "to translate]" not in request:
            term = {"source": f"Text {number}", "target": f"课文{number}", "type": "term"}
            return json.dumps({"terms": [term]})
        asked[number] = request
        return json.dumps({"translations": [f"译文{number}"]})

    engine = wy.Engine(wy.Model("test", call=answer, max_retries=0), "en", "zh")
    translate(engine, folder / f"{jobs}-{slow}.wenyi", texts, jobs=jobs)
    return asked, most


@pytest.mark.parametrize(
    ("jobs", "waves"), [(1, [[0], [1], [2], [3], [4]]), (2, [[0, 1], [2, 3], [4]])]
)
def test_batches_of_a_wave_see_what_was_there_before_it(tmp_path, jobs, waves):
    first, second = paragraphs(5), paragraphs(5)
    asked, most = run(tmp_path, jobs, first, slow="0")
    again, _ = run(tmp_path, jobs, second, slow="1")
    assert asked == again and most == jobs
    for texts in (first, second):
        assert [item.unit.target.text for item in texts] == [f"译文{n}" for n in range(5)]
    for wave in waves:
        for number in wave:
            seen = {int(found) for found in re.findall(r"译文(\d)", asked[str(number)])}
            assert seen == set(range(wave[0]))
