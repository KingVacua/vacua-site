#!/usr/bin/env python3
"""Fail when the page register and the public routes disagree."""
from __future__ import annotations

import html
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# The app needs these settings to import. Use harmless local values.
os.environ.setdefault("VACUA_SECRET_KEY", "page-growth-check-secret-0123456789")
os.environ.setdefault("VACUA_EMAIL_SENDER", "check@example.com")
os.environ.setdefault("RESEND_API_KEY", "re_test")
os.environ.setdefault("VACUA_BASE_URL", "http://testserver")
os.environ.setdefault("VACUA_TRUSTED_PROXY", "no")
os.environ.setdefault("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
os.environ.setdefault("DATABASE_URL", "sqlite:///tmp/page-growth-check.db")

import yaml  # noqa: E402

from app import main as base  # noqa: E402
from app import page_register  # noqa: E402

REGISTER = ROOT / "data" / "page-register.yml"
VALID_REASONS = {
    "a real user need the site answers nowhere else",
    "a service or link a visitor can act on",
    "a search term people really use that the site can answer well",
    "a legal or trust need (terms, privacy, security, status)",
}


def main() -> int:
    if not REGISTER.is_file():
        print("FAIL: page register is missing: %s" % REGISTER)
        return 1
    try:
        data = yaml.safe_load(REGISTER.read_text(encoding="utf-8"))
    except Exception as error:
        print("FAIL: page register is not valid YAML: %s" % error)
        return 1
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
        print("FAIL: page register must contain a pages list")
        return 1

    entries = data["pages"]
    routes = set(base.PUBLIC_PAGES)
    registered_paths = []
    failures = []

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            failures.append("entry %d is not a mapping" % index)
            continue
        path = entry.get("path")
        if not isinstance(path, str) or not path:
            failures.append("entry %d has no path" % index)
            continue
        registered_paths.append(path)
        if path not in routes:
            failures.append("%s points at a route that no longer exists" % path)
        reason = entry.get("why", entry.get("reason"))
        if not isinstance(reason, str) or not reason.strip():
            failures.append("%s has no reason" % path)
        elif reason.strip() not in VALID_REASONS:
            failures.append("%s has an unknown reason: %r" % (path, reason))
        adds = entry.get("adds", entry.get("what_it_adds"))
        if not isinstance(adds, str) or not adds.strip():
            failures.append("%s has no 'what it adds' line" % path)

    for path in sorted(routes):
        if path not in registered_paths:
            failures.append("%s has no register entry" % path)

    # Duplicate intents.
    seen_intents = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        intent = entry.get("intent")
        if not isinstance(intent, str) or not intent.strip():
            continue
        if intent in seen_intents and seen_intents[intent] != path:
            failures.append(
                "duplicate intent %r: %s and %s"
                % (intent, seen_intents[intent], path)
            )
        else:
            seen_intents[intent] = path

    # Every public page must show the page-adds line, and the line must match
    # its register entry. Render each route and check both the body and the
    # page-adds meta tag.
    from fastapi.testclient import TestClient

    base.store.count_confirmed = lambda: None
    base.store.ping = lambda: True
    client = TestClient(base.app)
    meta_re = re.compile(r'<meta name="page-adds" content="([^"]*)"')
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        if not isinstance(path, str) or path not in routes:
            continue
        adds = str(entry.get("what_it_adds", entry.get("adds", ""))).strip()
        reason = str(entry.get("reason", entry.get("why", ""))).strip()
        date_added = str(entry.get("date_added", entry.get("added", ""))).strip()
        display_date = date_added
        try:
            from datetime import date as _date

            display_date = _date.fromisoformat(date_added).strftime("%B %-d, %Y")
        except (ValueError, TypeError):
            pass
        expected = "%s Rule: %s. Added: %s." % (adds, reason, display_date)
        try:
            response = client.get(path)
        except Exception as error:
            failures.append("%s could not be rendered: %s" % (path, error))
            continue
        if response.status_code != 200:
            failures.append("%s rendered with HTTP %s" % (path, response.status_code))
            continue
        body = response.text
        match = meta_re.search(body)
        if match is None:
            failures.append("%s has no page-adds meta line" % path)
            continue
        meta_value = html.unescape(match.group(1))
        if meta_value != expected:
            failures.append("%s page-adds meta does not match the register entry" % path)
        if expected not in html.unescape(body):
            failures.append("%s has no page-adds line in the page body" % path)

    if failures:
        print("FAIL: page growth check")
        for failure in failures:
            print("- " + failure)
        return 1
    print("PASS: page growth check: %d routes, %d entries" % (len(routes), len(entries)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY