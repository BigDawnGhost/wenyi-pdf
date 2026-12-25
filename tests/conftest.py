"""Errors that a user's document would be forgiven must still fail the tests."""

from __future__ import annotations

import pytest

from wenyi_pdf.page.problems import Problems


def pytest_configure(config):
    config.addinivalue_line("markers", "forgiving: steps may fail, as in a user's document")


@pytest.fixture(autouse=True)
def strict(request, monkeypatch):
    if "forgiving" in request.keywords:
        return

    def add(self, step, error):
        raise error

    monkeypatch.setattr(Problems, "add", add)
