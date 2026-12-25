"""Text that nobody translates: numbers, codes and constants."""

from __future__ import annotations

import re

NUMBER = re.compile(r"^[\s\d.,:;%‰$€£¥#°+\-–−—()\[\]<>=≤≥≈~±×*/†‡|]*$")
# Words the translator should see in a table, but names of things stay as they are.
CODE = re.compile(r"^(?=.*\d)[A-Z0-9][A-Z0-9/._-]*$")


def is_data(text: str) -> bool:
    """Constants, hashes and bit strings: long hexadecimal numbers, or hardly a word at all."""
    tokens = text.split()
    if tokens and all(re.fullmatch(r"(?:0x)?[0-9a-fA-F]{8,}", token) for token in tokens):
        return True
    words = [t for t in tokens if re.fullmatch(r"[\"'(“‘]*[^\W\d_]{2,}[\"')”’.,;:!?]*", t)]
    codes = [t for t in tokens if re.search(r"\d", t)]
    if any(re.search(r"[^\W\d_]{4}", word) and not word.isupper() for word in words):
        return False
    return len(tokens) >= 3 and len(words) < 0.2 * len(tokens) and len(codes) > 0.6 * len(tokens)
