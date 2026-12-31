"""Content hashes for static asset URLs.

A URL like /static/style.css?v=<short hash> changes when the file bytes change,
so a browser loads the fresh file after each edit. The hash is the first six
hex characters of the SHA-256 of the file bytes. Missing or unsafe names fall
back to the plain static URL. Hashes are cached by file identity and times so
a page render does not read and hash the same file again on every request.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"
HASH_LENGTH = 6


@lru_cache(maxsize=256)
def _cached_hash(
    path_text: str,
    mtime_ns: int,
    ctime_ns: int,
    size: int,
    inode: int,
) -> str:
    data = Path(path_text).read_bytes()
    return hashlib.sha256(data).hexdigest()[:HASH_LENGTH]


def asset_hash(path: Path | str) -> str:
    """Return the short content hash for one file."""
    target = Path(path)
    info = target.stat()
    return _cached_hash(
        str(target.resolve()),
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_size,
        info.st_ino,
    )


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
    if "." in relative.rsplit("/", 1)[-1]:
        stem, suffix = relative.rsplit(".", 1)
        return "/static/%s.%s.%s" % (stem, digest, suffix)
    return "%s?v=%s" % (plain, digest)
