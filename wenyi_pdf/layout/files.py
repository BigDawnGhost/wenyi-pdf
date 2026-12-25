"""Model files: downloaded once, checked, and kept in the cache folder."""

from __future__ import annotations

import hashlib
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import onnxruntime as ort


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str

    def path(self) -> Path:
        """Return the file, downloading it if it is not there yet."""
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        path = cache / "wenyi-pdf" / self.name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".part")
            urllib.request.urlretrieve(self.url, partial)
            if hashlib.sha256(partial.read_bytes()).hexdigest() != self.sha256:
                partial.unlink()
                raise RuntimeError(f"The downloaded {self.name} does not match its checksum.")
            partial.replace(path)
        return path


def session(path: Path, threads: int = 4) -> ort.InferenceSession:
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
