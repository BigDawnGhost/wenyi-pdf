"""Use a model connection saved in Wenyi Desktop. The key stays in the memory of this process."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import wenyi_core as wy

CATALOG = Path.home() / ".local/share/wenyi/Desktop/catalog.sqlite3"
SERVICE = "org.wenyi.desktop"


def desktop_model(name: str, connection: str = "deepseek", *, thinking: str = "off") -> wy.Model:
    """The model ``name`` with the key Wenyi Desktop keeps in the system vault."""
    import keyring

    with sqlite3.connect(f"{CATALOG.as_uri()}?mode=ro", uri=True) as catalog:
        row = catalog.execute(
            "SELECT document FROM desktop_credentials WHERE connection = ?", (connection,)
        ).fetchone()
    record = json.loads(row[0]) if row else {}
    key = record.get("storage") == "system" and keyring.get_password(SERVICE, record["reference"])
    if not key:
        raise SystemExit(f"Wenyi Desktop has no saved key for {connection!r}")
    return wy.Model(name, api_key=key, thinking=thinking)
