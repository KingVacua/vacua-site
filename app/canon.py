"""The one canon panel: approved text copied from KingVacua/VacuaInterval-Canon.

The file ``app/data/canon_panel.json`` is a copy of approved canon text. It can
be the small panel shape (``source``, ``character`` and ``action``) or the
Canon shared-source shape (JSON or Markdown with the ``VACUA-CANON-SOURCE``
marker and section records). Story facts live in the Canon repo, never here.

Reads are strict and bounded. A missing, empty, too large, non-UTF-8, BOM,
outside-folder, symlink, malformed or hostile file hides the panel, logs one
plain line with a safe file name and a fixed reason, and never echoes file
contents or an absolute path. The module has no write path. Only a ``LOCKED``
shared-source section is settled canon for the panel; ``OPEN`` notes, patches
and other sections are never shown as settled canon.
"""
from __future__ import annotations

import json
import logging
import os
import re
import stat
import unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent
CANON_DIR = BASE / "data"
PANEL = CANON_DIR / "canon_panel.json"

SOURCE_MARKER = "VACUA-CANON-SOURCE"
MAX_SOURCE_BYTES = 1_048_576
MAX_PANEL_BYTES = 65_536
MAX_SOURCE_LINE = 4096
MAX_SECTIONS = 1000
MAX_TITLE_CHARS = 200
MAX_OWNER_CHARS = 200
MAX_BODY_CHARS = 100_000

REQUIRED_TEXT = ("character", "action")
REQUIRED_SOURCE = ("repo", "file", "commit")
OPTIONAL_TEXT = ("image", "image_alt", "caption")

MAX_CHARACTER_LENGTH = 120
MAX_ACTION_LENGTH = 500
MAX_OPTIONAL_LENGTH = 300
MAX_SOURCE_LENGTH = 200
MAX_IMAGE_LENGTH = 200

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")
PATH_PART_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"})

ID_RE = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+")
SECTION_MARKER_RE = re.compile(
    r"<!-- canon-section id=([A-Z0-9-]+) status=(OPEN|LOCKED) -->"
)
SHARED_FIELDS = ("id", "title", "status", "owner_note", "body")
DOCUMENT_FIELDS = ("marker", "version", "sections")

BLOCKED_CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}

logger = logging.getLogger(__name__)


class _Refusal(Exception):
    def __init__(self, label: str, reason: str):
        super().__init__(reason)
        self.label = label
        self.reason = reason


class _DuplicateField(Exception):
    pass


def _hidden(label: str, reason: str) -> None:
    logger.warning("canon panel hidden: %s: %s", label, reason)
    return None


def _refuse(label: str, reason: str) -> None:
    raise _Refusal(label, reason)


def _safe_label(path) -> str:
    if isinstance(path, Path):
        raw = path.name
    elif isinstance(path, str):
        raw = re.split(r"[\\/]", path)[-1]
    else:
        raw = ""
    raw = re.sub(r"github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9_]+", "token", raw)
    raw = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", "email", raw)
    safe = "".join(
        char
        if 32 <= ord(char) < 127 and char not in "<>\"'`$()[]"
        else "?"
        for char in raw
    )
    return safe[:80] or "source"


def _blocked_char(char: str) -> bool:
    return unicodedata.category(char) in BLOCKED_CATEGORIES


def _blocked_text(value: str, allow_newline: bool) -> bool:
    for char in value:
        if allow_newline and char == "\n":
            continue
        if _blocked_char(char):
            return True
    return False


def _text_safety_reason(text: str) -> str | None:
    if "\x00" in text:
        return "contains a NUL character"
    for char in text:
        if char in "\n\r":
            continue
        if _blocked_char(char):
            return "contains a control or invisible character"
    for number, line in enumerate(text.split("\n"), start=1):
        if len(line) > MAX_SOURCE_LINE:
            return "line %d is too long" % number
    return None


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except (OSError, ValueError):
        return False


def _target_in_canon_folder(path, root) -> tuple[Path, str]:
    label_path = Path(PANEL) if path is None else path
    if path is None:
        target = Path(PANEL)
    elif isinstance(path, (bytes, bytearray, bool)) or not isinstance(
        path, (str, Path)
    ):
        _refuse(_safe_label(label_path), "path is not valid")
    else:
        try:
            target = Path(path)
        except (TypeError, ValueError, OSError):
            _refuse(_safe_label(label_path), "path is not valid")
    label = _safe_label(target)
    root_path = Path(CANON_DIR if root is None else root)
    try:
        root_lexical = Path(os.path.abspath(str(root_path)))
        root_resolved = root_path.resolve(strict=False)
    except (OSError, ValueError, RuntimeError):
        _refuse(label, "canon folder is not valid")
    candidate = target if target.is_absolute() else root_lexical / target
    try:
        lexical = Path(os.path.abspath(str(candidate)))
    except (OSError, ValueError):
        _refuse(label, "path is not valid")
    if not _is_within(lexical, root_lexical):
        _refuse(label, "path is outside the canon folder")
    try:
        info = lexical.lstat()
    except FileNotFoundError:
        _refuse(label, "file is missing")
    except OSError:
        _refuse(label, "file is not readable")
    if stat.S_ISLNK(info.st_mode):
        try:
            resolved = lexical.resolve(strict=True)
        except (OSError, RuntimeError):
            _refuse(label, "symlink is broken or loops")
        if not _is_within(resolved, root_resolved):
            _refuse(label, "symlink points outside the canon folder")
        _refuse(label, "file is a symlink")
    try:
        resolved = lexical.resolve(strict=False)
    except (OSError, RuntimeError):
        _refuse(label, "file is not readable")
    if not _is_within(resolved, root_resolved):
        _refuse(label, "path is outside the canon folder")
    return lexical, label


def _read_source_text(path, root) -> tuple[str, int, str]:
    target, label = _target_in_canon_folder(path, root)
    try:
        info = target.stat()
    except FileNotFoundError:
        _refuse(label, "file is missing")
    except OSError:
        _refuse(label, "file is not readable")
    if not stat.S_ISREG(info.st_mode):
        _refuse(label, "file is not a regular file")
    if info.st_mode & 0o444 == 0:
        _refuse(label, "file is not readable")
    try:
        with target.open("rb") as handle:
            raw = handle.read(MAX_SOURCE_BYTES + 1)
    except (OSError, ValueError):
        _refuse(label, "file is not readable")
    if len(raw) > MAX_SOURCE_BYTES:
        _refuse(label, "file is too large (over 1 MiB)")
    if not raw.strip():
        _refuse(label, "file is empty")
    if raw.startswith(b"\xef\xbb\xbf"):
        _refuse(label, "starts with a byte order mark")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _refuse(label, "is not valid UTF-8")
    if text.startswith("\ufeff"):
        _refuse(label, "starts with a byte order mark")
    crlf = text.count("\r\n")
    lone_cr = text.count("\r") - crlf
    lf = text.count("\n") - crlf
    if lone_cr:
        _refuse(label, "line endings use a lone carriage return")
    if crlf and lf:
        _refuse(label, "mixed line endings")
    if crlf:
        text = re.sub(r"\r\n", "\n", text)
    problem = _text_safety_reason(text)
    if problem:
        _refuse(label, problem)
    return text, len(raw), label


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateField()
        result[key] = value
    return result


def _validate_sections(raw_sections, label: str) -> list[dict]:
    if len(raw_sections) > MAX_SECTIONS:
        _refuse(label, "too many sections")
    sections = []
    seen = set()
    for index, raw in enumerate(raw_sections, start=1):
        where = "section %d" % index
        if type(raw) is not dict:
            _refuse(label, "%s is not an object" % where)
        for key in raw:
            if key not in SHARED_FIELDS:
                _refuse(label, "%s has an unknown field" % where)
        for key in SHARED_FIELDS:
            if key not in raw:
                _refuse(label, "%s is missing field %s" % (where, key))
            if type(raw[key]) is not str:
                _refuse(label, "%s field %s must be text" % (where, key))
        ident = raw["id"]
        if not ID_RE.fullmatch(ident) or len(ident) > 64:
            _refuse(label, "%s has an invalid id" % where)
        if ident in seen:
            _refuse(label, "duplicate section id")
        seen.add(ident)
        title = raw["title"]
        if not title.strip():
            _refuse(label, "%s title is blank" % where)
        if len(title) > MAX_TITLE_CHARS:
            _refuse(label, "%s title is too long" % where)
        if "\r" in title or "\n" in title:
            _refuse(label, "%s title must be one line" % where)
        if _blocked_text(title, allow_newline=False):
            _refuse(label, "%s title contains a control or invisible character" % where)
        status = raw["status"]
        if status not in ("OPEN", "LOCKED"):
            _refuse(label, "%s has an invalid status" % where)
        owner_note = raw["owner_note"]
        if len(owner_note) > MAX_OWNER_CHARS:
            _refuse(label, "%s owner_note is too long" % where)
        if "\r" in owner_note or "\n" in owner_note:
            _refuse(label, "%s owner_note must be one line" % where)
        if _blocked_text(owner_note, allow_newline=False):
            _refuse(
                label,
                "%s owner_note contains a control or invisible character" % where,
            )
        if status == "LOCKED" and not owner_note.strip():
            _refuse(label, "%s LOCKED section needs an owner_note" % where)
        body = raw["body"]
        if len(body) > MAX_BODY_CHARS:
            _refuse(label, "%s body is too long" % where)
        if _blocked_text(body, allow_newline=True):
            _refuse(label, "%s body contains a control or invisible character" % where)
        sections.append(
            {
                "id": ident,
                "title": title,
                "status": status,
                "owner_note": owner_note,
                "body": body,
            }
        )
    return sections


def _parse_shared_json(data: dict, label: str) -> list[dict]:
    for key in data:
        if key not in DOCUMENT_FIELDS:
            _refuse(label, "unknown field in source document")
    if "marker" not in data:
        _refuse(label, "document marker is missing")
    if data["marker"] != SOURCE_MARKER:
        _refuse(label, "document marker is invalid")
    if "version" not in data:
        _refuse(label, "version is missing")
    if type(data["version"]) is not int or data["version"] != 1:
        _refuse(label, "version must be 1")
    if "sections" not in data:
        _refuse(label, "sections is missing")
    if not isinstance(data["sections"], list):
        _refuse(label, "sections must be a list")
    return _validate_sections(data["sections"], label)


def _parse_markdown(text: str, label: str) -> list[dict]:
    lines = text.split("\n")
    if not lines or lines[0] != "---":
        _refuse(label, "bad Markdown front matter")
    try:
        end = lines.index("---", 1)
    except ValueError:
        _refuse(label, "bad Markdown front matter")
    front = "\n".join(lines[1:end])
    if not front.strip():
        _refuse(label, "bad Markdown front matter")
    try:
        data = json.loads(front, object_pairs_hook=_no_duplicates)
    except _DuplicateField:
        _refuse(label, "duplicate field")
    except (json.JSONDecodeError, ValueError, TypeError, RecursionError):
        _refuse(label, "bad Markdown front matter")
    if type(data) is not dict:
        _refuse(label, "bad Markdown front matter")
    for key in data:
        if key not in {"marker", "version"}:
            _refuse(label, "unknown front matter field")
    if "marker" not in data:
        _refuse(label, "document marker is missing")
    if data["marker"] != SOURCE_MARKER:
        _refuse(label, "document marker is invalid")
    if "version" not in data:
        _refuse(label, "version is missing")
    if type(data["version"]) is not int or data["version"] != 1:
        _refuse(label, "version must be 1")
    body_lines = lines[end + 1:]
    starts = []
    for index, line in enumerate(body_lines):
        if "<!-- canon-section" in line:
            if not SECTION_MARKER_RE.fullmatch(line):
                _refuse(label, "malformed section marker on line %d" % (end + 2 + index))
            starts.append(index)
    prefix = body_lines[: starts[0] if starts else len(body_lines)]
    if any(line.strip() for line in prefix):
        _refuse(label, "unexpected text before first section")
    raw_sections = []
    for position, start in enumerate(starts, start=1):
        match = SECTION_MARKER_RE.fullmatch(body_lines[start])
        ident = match.group(1)
        status = match.group(2)
        stop = starts[position] if position < len(starts) else len(body_lines)
        if start + 1 >= stop or not body_lines[start + 1].startswith("# "):
            _refuse(label, "section %d title line is missing" % position)
        title = body_lines[start + 1][2:]
        if start + 2 >= stop or not body_lines[start + 2].startswith("owner_note:"):
            _refuse(label, "section %d owner_note line is missing" % position)
        owner_note = body_lines[start + 2][len("owner_note:") :].strip()
        body = "\n".join(body_lines[start + 3:stop])
        if body.endswith("\n"):
            body = body[:-1]
        raw_sections.append(
            {
                "id": ident,
                "title": title,
                "status": status,
                "owner_note": owner_note,
                "body": body,
            }
        )
    return _validate_sections(raw_sections, label)


def _clean_text(value, max_length: int, required: bool) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if required and not text:
        return None
    if len(text) > max_length:
        return None
    if any(_blocked_char(char) for char in text):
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
        if any(_blocked_char(char) for char in value):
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
    if any(_blocked_char(char) or char.isspace() for char in value):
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


def _parse_panel(data: dict, raw_length: int, label: str) -> dict:
    if raw_length > MAX_PANEL_BYTES:
        _refuse(label, "file is too large")
    if "status" in data:
        status = data["status"]
        if status != "LOCKED":
            if isinstance(status, str) and status.upper() == "PATCH":
                _refuse(label, "patch is not settled canon")
            _refuse(label, "OPEN note is not settled canon")
    if "patch" in data and data["patch"]:
        _refuse(label, "patch is not settled canon")

    clean = {}
    for key, max_length in (
        ("character", MAX_CHARACTER_LENGTH),
        ("action", MAX_ACTION_LENGTH),
    ):
        value = _clean_text(data.get(key), max_length, required=True)
        if value is None:
            _refuse(label, "required text is not valid")
        clean[key] = value

    for key in ("image", "image_alt", "caption"):
        if key not in data:
            clean[key] = ""
            continue
        value = _clean_text(data[key], MAX_OPTIONAL_LENGTH, required=False)
        if value is None:
            _refuse(label, "optional text is not valid")
        clean[key] = value

    source = _clean_source(data.get("source"))
    if source is None:
        _refuse(label, "source is not valid")

    image = _clean_image(clean["image"], clean["image_alt"])
    if image is None:
        _refuse(label, "image is not valid")
    clean["image"], clean["image_alt"] = image
    clean["source"] = source
    return clean


def _parse_shared_document(text: str, label: str) -> tuple[str, list[dict]]:
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates)
    except _DuplicateField:
        _refuse(label, "duplicate field")
    except (json.JSONDecodeError, ValueError, TypeError, RecursionError):
        _refuse(label, "file is not valid JSON")
    if type(data) is not dict:
        _refuse(label, "file has the wrong shape")
    if "marker" in data or "version" in data or "sections" in data:
        return "json", _parse_shared_json(data, label)
    return "panel", data


def _load(path, root):
    text, raw_length, label = _read_source_text(path, root)
    stripped = text.lstrip(" \t\r\n")
    if stripped.startswith("{"):
        kind, value = _parse_shared_document(text, label)
        if kind == "panel":
            return "panel", _parse_panel(value, raw_length, label), label
        return "source", (kind, value), label
    if stripped.startswith("---"):
        return "source", ("markdown", _parse_markdown(text, label)), label
    _refuse(label, "unrecognised source format")


def _settled_panel(sections: list[dict], label: str) -> dict:
    settled = sorted(
        (item for item in sections if item["status"] == "LOCKED"),
        key=lambda item: item["id"],
    )
    if not settled:
        _refuse(label, "no LOCKED section")
    chosen = settled[0]
    character = _clean_text(chosen["title"], MAX_CHARACTER_LENGTH, required=True)
    if character is None:
        _refuse(label, "settled title is not valid for the panel")
    action = _clean_text(chosen["body"], MAX_ACTION_LENGTH, required=True)
    if action is None:
        _refuse(label, "settled body is not valid for the panel")
    return {
        "character": character,
        "action": action,
        "image": "",
        "image_alt": "",
        "caption": "",
    }


def read_source(path=None, *, root=None) -> dict | None:
    """Read a shared canon source strictly, or return None after one plain line.

    The result holds only the detected format and validated section records.
    OPEN notes and other non-LOCKED records are reported as records, never as
    settled canon.
    """
    try:
        kind, value, label = _load(path, root)
        if kind != "source":
            _refuse(label, "file is not a shared canon source")
    except _Refusal as refusal:
        logger.warning("canon source hidden: %s: %s", refusal.label, refusal.reason)
        return None
    fmt, sections = value
    return {"format": fmt, "sections": sections}


def panel(path=None, root=None) -> dict | None:
    """Return approved panel data, or None when there is nothing safe to show."""
    try:
        kind, value, label = _load(path, root)
        if kind == "panel":
            return value
        _fmt, sections = value
        return _settled_panel(sections, label)
    except _Refusal as refusal:
        return _hidden(refusal.label, refusal.reason)
