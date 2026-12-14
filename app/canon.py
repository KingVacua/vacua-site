"""The one canon panel: text copied from KingVacua/VacuaInterval-Canon.

The file ``app/data/canon_panel.json`` is a copy of one canon file. It names
that file and the commit it came from. Nothing in it is written from memory:
story facts live in the Canon repo, never here.

When the file is missing or incomplete, ``panel()`` returns None, the template
shows no panel, and the page still loads.
"""
from __future__ import annotations

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
PANEL = BASE / "data" / "canon_panel.json"

REQUIRED_TEXT = ("character", "action")
REQUIRED_SOURCE = ("repo", "file", "commit")
OPTIONAL_TEXT = ("image", "image_alt", "caption")


def panel(path: Path | None = None) -> dict | None:
    """Return the panel data, or None when there is nothing safe to show."""
    target = PANEL if path is None else Path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for key in REQUIRED_TEXT:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            return None
    source = data.get("source")
    if not isinstance(source, dict):
        return None
    for key in REQUIRED_SOURCE:
        if not isinstance(source.get(key), str) or not source[key].strip():
            return None

    clean = {key: data[key].strip() for key in REQUIRED_TEXT}
    for key in OPTIONAL_TEXT:
        value = data.get(key)
        clean[key] = value.strip() if isinstance(value, str) else ""
    clean["source"] = {key: source[key].strip() for key in REQUIRED_SOURCE}
    return clean
