"""Reader for the generated CI fix library.

The JSON file in ``app/data/ci_fixes.json`` is built from
``app/data/ci-causes.md`` by ``scripts/build_ci_fixes.py``. This module only
loads it and groups entries for the ``/fixes`` pages.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "data" / "ci_fixes.json"
STATE_PATH = Path(__file__).resolve().parent / "data" / "ci_fixes_state.json"
ENTRIES_PER_PAGE = 2


def _load() -> dict:
    with DATA_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def _load_state() -> dict:
    try:
        with STATE_PATH.open(encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _date_label(value) -> str:
    try:
        day = datetime.strptime(str(value), "%Y-%m-%d")
    except (TypeError, ValueError):
        return ""
    return "%d %s %d" % (day.day, day.strftime("%B"), day.year)


_DOCUMENT = _load()
_STATE = _load_state()
FAMILIES = tuple((item["key"], item["label"]) for item in _DOCUMENT["families"])
ENTRIES = tuple(_DOCUMENT["entries"])
BY_ID = {entry["id"]: entry for entry in ENTRIES}
BY_ANCHOR = {entry["anchor"]: entry for entry in ENTRIES}
FAMILY_LABELS = dict(FAMILIES)
LAST_CHECKED = {
    "rule_count": len(ENTRIES),
    "copy_date": str(_STATE.get("copy_date") or ""),
    "date_label": _date_label(_STATE.get("copy_date")),
}


def _family_entries(key: str) -> tuple[dict, ...]:
    return tuple(entry for entry in ENTRIES if entry["family"] == key)


def grouped() -> tuple[dict, ...]:
    return tuple(
        {
            "key": key,
            "label": label,
            "count": len(_family_entries(key)),
            "entries": _family_entries(key),
        }
        for key, label in FAMILIES
    )


def _family_url(key: str, page: int) -> str:
    url = "/fixes?family=" + key
    if page > 1:
        url += "&page=%d" % page
    return url


def family_page(key: str, page_text: str | None = None) -> dict | None:
    """Return one page of entries for a family, or None for an unknown key."""
    if key not in FAMILY_LABELS:
        return None
    entries = _family_entries(key)
    pages = max(1, (len(entries) + ENTRIES_PER_PAGE - 1) // ENTRIES_PER_PAGE)
    try:
        page = int(page_text or "1")
    except (TypeError, ValueError):
        page = 1
    if page < 1:
        page = 1
    if page > pages:
        page = pages
    start = (page - 1) * ENTRIES_PER_PAGE
    items = []
    for entry in entries[start : start + ENTRIES_PER_PAGE]:
        value = dict(entry)
        value["url"] = _family_url(key, page) + "#" + entry["anchor"]
        items.append(value)
    return {
        "key": key,
        "label": FAMILY_LABELS[key],
        "count": len(entries),
        "page": page,
        "pages": pages,
        "entries": tuple(items),
        "prev_url": _family_url(key, page - 1) if page > 1 else "",
        "next_url": _family_url(key, page + 1) if page < pages else "",
        "base_url": _family_url(key, 1),
    }


def page_for_request(query_params) -> dict | None:
    """Return the family page named by ?family=, or None for the hub."""
    key = str(query_params.get("family", "") or "").strip().lower()
    if not key:
        return None
    return family_page(key, query_params.get("page"))
