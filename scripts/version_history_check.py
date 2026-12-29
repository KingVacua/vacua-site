#!/usr/bin/env python3
"""Fail if a legal page changed without a new version history entry."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "app" / "data" / "version_history.json"
PAGES = {
    "/terms": ROOT / "app" / "templates" / "terms.html",
    "/privacy": ROOT / "app" / "templates" / "privacy.html",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    try:
        history = json.loads(HISTORY.read_text(encoding="utf-8"))
    except Exception as exc:
        print("FAIL: version history could not be read: %s" % exc)
        return 1
    if not isinstance(history, list):
        print("FAIL: version history must be a list")
        return 1
    failures = []
    for page, path in PAGES.items():
        current_hash = sha256_file(path)
        entries = [item for item in history if isinstance(item, dict) and item.get("page") == page]
        if not entries:
            failures.append("FAIL: %s has no version history entry" % page)
            continue
        latest = entries[-1]
        if latest.get("content_hash") != current_hash:
            failures.append(
                "FAIL: %s changed without a new version history entry" % page
            )
    if failures:
        for item in failures:
            print(item)
        return 1
    print("PASS: version history matches legal pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
