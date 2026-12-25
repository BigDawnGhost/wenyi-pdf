"""Papers from arXiv, set once as they are and once with their inline formulas in red.

The colour says of every letter whether the author wrote it between dollars, so nobody has to
label formulas. Needs ``tectonic``. The sources are other people's programs: they are unpacked
without links or paths that lead outside, and run without a shell.

``TUNING`` was used to find and mend rules. ``UNSEEN`` was opened once, on 2026-12-26; since then it
is material for mending, too.
"""

from __future__ import annotations

import gzip
import io
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from documents import WORK

TUNING = ["1011.1669", "1207.0580", "1312.6114", "1512.03385", "1710.10903", "math/0211159"]
UNSEEN = [
    "1301.3781",
    "1406.2661",
    "1503.02531",
    "1905.11946",
    "2006.11239",
    "math/0303109",
    "quant-ph/9508027",
]
FOLDER = WORK / "latex"
_RED = r"""
\makeatletter\AtBeginDocument{\def\wenyi@pop{\special{color pop}}%
\everymath\expandafter{\the\everymath\special{color push rgb 1 0 0}\aftergroup\wenyi@pop}}
\makeatother
"""
_START = "\\begin{document}"


def papers(chosen: list[str]) -> list[str]:
    """Papers by number; "tuning" and "unseen" stand for all of a set."""
    sets = {"tuning": TUNING, "unseen": UNSEEN}
    return [paper for item in chosen for paper in sets.get(item, [item])]


def file_of(paper: str, kind: str) -> Path:
    """The paper as it is ("plain"), with red formulas ("red"), or its regions."""
    suffix = "json" if kind == "regions" else "pdf"
    return FOLDER / kind / f"{paper.replace('/', '_')}.{suffix}"


def compile_paper(paper: str) -> None:
    """Make both PDFs of a paper, unless they are there."""
    kinds = [kind for kind in ("plain", "red") if not file_of(paper, kind).exists()]
    source = _source(paper) if kinds else b""
    for kind in kinds:
        with tempfile.TemporaryDirectory() as folder:
            main = _unpack(source, Path(folder))
            text = main.read_text(encoding="latin-1").replace("\\pdfoutput=1", "")
            if kind == "red":
                text = text.replace(_START, _RED + _START, 1)
            main.write_text(text, encoding="latin-1")
            # Twice more, for the references. Tectonic must not run other programs.
            command = ["tectonic", "--untrusted", "-r", "2", "-o", folder, main.name]
            subprocess.run(command, cwd=main.parent, capture_output=True, check=True, timeout=900)
            target = file_of(paper, kind)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(Path(folder) / f"{main.stem}.pdf", target)


def _source(paper: str) -> bytes:
    request = urllib.request.Request(
        f"https://arxiv.org/e-print/{paper}", headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(request, timeout=60) as answer:
        data = answer.read()
    if data.startswith(b"%PDF"):
        raise ValueError(f"{paper} has no source")
    return gzip.decompress(data) if data.startswith(b"\x1f\x8b") else data


def _unpack(source: bytes, folder: Path) -> Path:
    """Write the files of a paper into a folder and find the one to compile."""
    try:
        with tarfile.open(fileobj=io.BytesIO(source)) as archive:
            archive.extractall(folder, filter="data")
    except tarfile.ReadError:  # A single file.
        (folder / "main.tex").write_bytes(source)
    found = [
        file
        for file in [*folder.rglob("*.tex"), *folder.rglob("*.ltx")]
        if re.search(rb"^\s*\\document(class|style)", text := file.read_bytes(), re.M)
        and _START.encode() in text
    ]
    if not found:
        raise ValueError("no LaTeX document")
    return max(found, key=lambda file: (file.parent == folder, file.stat().st_size))
