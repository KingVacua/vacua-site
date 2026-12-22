"""Content hashes for static asset URLs.

A URL like /static/style.css?v=<short hash> changes when the file bytes change,
so a browser loads the fresh file after each edit. The hash is the first six
hex characters of the SHA-256 of the file bytes. Missing or unsafe names fall
back to the plain static URL.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"
HASH_LENGTH = 6


def asset_hash(path: Path | str) -> str:
    """Return the short content hash for one file."""
    data = Path(path).read_bytes()
    return hashlib.sha256(data).hexdigest()[:HASH_LENGTH]


def asset_url(name: str, directory: Path | str | None = None) -> str:
    """Return the public URL for one static file, with a content hash."""
    base = STATIC_DIR if directory is None else Path(directory)
    relative = str(name).strip().lstrip("/")
    if relative.startswith("static/"):
        relative = relative[len("static/"):]
    plain = "/static/" + relative
    if not relative or ".." in relative.split("/") or "\\" in relative:
        return plain
    path = (base / relative).resolve()
    try:
        path.relative_to(base.resolve())
        if not path.is_file():
            return plain
        digest = asset_hash(path)
    except (OSError, ValueError):
        return plain
    return "%s?v=%s" % (plain, digest)
