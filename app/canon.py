"""The one canon panel: text copied from KingVacua/VacuaInterval-Canon.

The file ``app/data/canon_panel.json`` is a copy of one canon file. It names
that file and the commit it came from. Nothing in it is written from memory:
story facts live in the Canon repo, never here.

When the file is missing or incomplete, ``panel()`` returns None, the template
shows no panel, and the page still loads.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
PANEL = BASE / "data" / "canon_panel.json"

REQUIRED_TEXT = ("character", "action")
REQUIRED_SOURCE = ("repo", "file", "commit")
OPTIONAL_TEXT = ("image", "image_alt", "caption")

MAX_PANEL_BYTES = 65_536
MAX_CHARACTER_LENGTH = 120
MAX_ACTION_LENGTH = 500
MAX_OPTIONAL_LENGTH = 300
MAX_SOURCE_LENGTH = 200
MAX_IMAGE_LENGTH = 200

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")
PATH_PART_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"})

logger = logging.getLogger(__name__)


def _hidden(reason: str) -> None:
    logger.warning("canon panel hidden: %s", reason)
    return None


def _clean_text(value, max_length: int, required: bool) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if required and not text:
        return None
    if len(text) > max_length:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        return None
    return text


def _clean_source(source) -> dict | None:
    if not isinstance(source, dict):
        return None
    cleaned = {}
    for key in REQUIRED_SOURCE:
        value = source.get(key)
        if not isinstance(value, str):
            return None
        value = value.strip()
        if not value or len(value) > MAX_SOURCE_LENGTH:
            return None
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            return None
        cleaned[key] = value
    repo = cleaned["repo"]
    if not REPO_RE.fullmatch(repo):
        return None
    if any(part in (".", "..") for part in repo.split("/")):
        return None
    if not COMMIT_RE.fullmatch(cleaned["commit"]):
        return None
    path = cleaned["file"]
    if path.startswith("/") or "\\" in path or ":" in path:
        return None
    parts = path.split("/")
    if not parts or any(
        part in ("", ".", "..") or not PATH_PART_RE.fullmatch(part)
        for part in parts
    ):
        return None
    return cleaned


def _clean_image(value, alt) -> tuple[str, str] | None:
    if value == "":
        return "", alt
    if len(value) > MAX_IMAGE_LENGTH:
        return None
    if any(ord(char) < 32 or ord(char) == 127 or char.isspace() for char in value):
        return None
    if not value.startswith("/static/"):
        return None
    if "\\" in value or "?" in value or "#" in value:
        return None
    parts = value.lstrip("/").split("/")
    if any(
        part in ("", ".", "..") or not PATH_PART_RE.fullmatch(part)
        for part in parts
    ):
        return None
    suffix = Path(value).suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        return None
    if not alt:
        return None
    return value, alt


def panel(path: Path | None = None) -> dict | None:
    """Return the panel data, or None when there is nothing safe to show."""
    if path is None:
        target = PANEL
    else:
        if isinstance(path, (bytes, bytearray, bool)) or not isinstance(
            path, (str, Path)
        ):
            try:
                target = Path(path)
            except (TypeError, ValueError, OSError):
                return _hidden("path is not valid")
            if not isinstance(target, Path):
                return _hidden("path is not valid")
        else:
            try:
                target = Path(path)
            except (TypeError, ValueError, OSError):
                return _hidden("path is not valid")
    try:
        if target.is_symlink():
            return _hidden("file is a symlink")
        with target.open("rb") as handle:
            raw = handle.read(MAX_PANEL_BYTES + 1)
    except FileNotFoundError:
        return _hidden("file is missing")
    except IsADirectoryError:
        return _hidden("file is not a regular file")
    except OSError:
        return _hidden("file is not readable")
    if len(raw) > MAX_PANEL_BYTES:
        return _hidden("file is too large")
    if not raw.strip():
        return _hidden("file is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _hidden("file is not valid UTF-8 text")
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return _hidden("file is not valid JSON")
    if not isinstance(data, dict):
        return _hidden("file has the wrong shape")

    clean = {}
    for key, max_length in (
        ("character", MAX_CHARACTER_LENGTH),
        ("action", MAX_ACTION_LENGTH),
    ):
        value = _clean_text(data.get(key), max_length, required=True)
        if value is None:
            return _hidden("required text is not valid")
        clean[key] = value

    for key in ("image", "image_alt", "caption"):
        if key not in data:
            clean[key] = ""
            continue
        value = _clean_text(data[key], MAX_OPTIONAL_LENGTH, required=False)
        if value is None:
            return _hidden("optional text is not valid")
        clean[key] = value

    source = _clean_source(data.get("source"))
    if source is None:
        return _hidden("source is not valid")

    image = _clean_image(clean["image"], clean["image_alt"])
    if image is None:
        return _hidden("image is not valid")
    clean["image"], clean["image_alt"] = image
    clean["source"] = source
    return clean
