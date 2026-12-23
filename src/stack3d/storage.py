"""Shared JSON checkpoints, fingerprints and asset header validation."""

import hashlib
import json
import os
import tempfile
from pathlib import Path


def atomic(path, value):
    """Replace a checkpoint atomically, retaining the old file on write failure."""
    path = Path(path)
    payload = json.dumps(value, indent=2, allow_nan=False)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, encoding="utf-8", mode="w"
    ) as stream:
        temp = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def glb(path):
    with path.open("rb") as f:
        header = f.read(12)
    if (
        len(header) != 12
        or header[:4] != b"glTF"
        or int.from_bytes(header[4:8], "little") != 2
        or int.from_bytes(header[8:12], "little") != path.stat().st_size
    ):
        raise ValueError("Invalid GLB v2 header or length")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
