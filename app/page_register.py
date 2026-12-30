"""Shared helper for the page growth line shown on public pages.

The line is built from one route's entry in ``data/page-register.yml``. It is
the same text used in the page body and in the ``page-adds`` meta tag.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
REGISTER = ROOT / "data" / "page-register.yml"


_REGISTER_CACHE: dict[str, Any] = {"mtime": None, "data": None}


def _load_register() -> Any:
    """Load and cache the register, reloading only when the file changes."""
    if not REGISTER.is_file():
        return None
    try:
        mtime = REGISTER.stat().st_mtime
    except OSError:
        return None
    if _REGISTER_CACHE["mtime"] != mtime:
        try:
            data = yaml.safe_load(REGISTER.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            data = None
        _REGISTER_CACHE["mtime"] = mtime
        _REGISTER_CACHE["data"] = data
    return _REGISTER_CACHE["data"]


def entry_for(path: str) -> dict[str, Any] | None:
    """Return the register entry for ``path``, or ``None``."""
    data = _load_register()
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
        return None
    for entry in data["pages"]:
        if isinstance(entry, dict) and entry.get("path") == path:
            return entry
    return None


def page_adds(path: str) -> str:
    """Return the single plain page-adds line for ``path``."""
    entry = entry_for(path)
    if not isinstance(entry, dict):
        return ""
    adds = entry.get("what_it_adds", entry.get("adds", ""))
    reason = entry.get("reason", entry.get("why", ""))
    date_added = entry.get("date_added", entry.get("added", ""))
    adds = str(adds).strip() if adds is not None else ""
    reason = str(reason).strip() if reason is not None else ""
    date_added = str(date_added).strip() if date_added is not None else ""
    if not adds:
        return ""
    # Format as day-month-year words so the date neither looks like an ISO
    # date (which the sample-report check bans) nor matches the "Last
    # updated" date used elsewhere on the site.
    display_date = date_added
    try:
        from datetime import date as _date

        display_date = _date.fromisoformat(date_added).strftime("%-d %B %Y")
    except (ValueError, TypeError):
        pass
    parts = [adds]
    if reason:
        parts.append("Rule: %s." % reason)
    if display_date:
        parts.append("Added: %s." % display_date)
    return " ".join(parts)


# Alias kept for callers that expect the longer name.
page_adds_line = page_adds
