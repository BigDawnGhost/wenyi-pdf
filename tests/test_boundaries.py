"""The directions of docs/architecture.md, so that engines and rules can be changed alone."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from wenyi_pdf.rules import DOCUMENT_RULES

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT / "wenyi_pdf"
ALLOWED = {
    "page": set(),
    "layout": {"page"},
    "rules": {"page"},
    "typeset": {"page"},
    "translate": {"page"},
    "pdf": {"page", "rules.fonts"},
    "output": {"page", "pdf", "typeset"},
}


def imports(file: Path) -> set[str]:
    """Modules of the package that a file imports, named from the package."""
    found = set()
    here = file.relative_to(PACKAGE).with_suffix("").parts[:-1]
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = here[: len(here) - node.level + 1]
            names = [node.module] if node.module else [alias.name for alias in node.names]
            found.update(".".join((*base, name)) for name in names)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("wenyi_pdf"):
            found.add(node.module.partition(".")[2])
    return found


@pytest.mark.parametrize("layer", ALLOWED)
def test_a_layer_knows_only_the_layers_below_it(layer):
    files = list((PACKAGE / layer).glob("*.py"))
    assert len(files) > 1
    for file in files:
        for name in imports(file):
            known = name.split(".")[0] == layer or any(
                name == other or name.startswith(f"{other}.") for other in ALLOWED[layer]
            )
            assert known, f"{file.relative_to(ROOT)} imports {name}"


def test_every_folder_of_the_package_is_a_known_layer():
    folders = {file.parent.name for file in PACKAGE.glob("*/__init__.py")}
    assert folders == set(ALLOWED)


def test_every_document_rule_is_explained():
    text = (ROOT / "docs" / "rules.md").read_text(encoding="utf-8")
    assert not [name for name in DOCUMENT_RULES if f"`{name}`" not in text]
