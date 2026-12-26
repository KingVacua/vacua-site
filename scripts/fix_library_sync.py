#!/usr/bin/env python3
"""Sync the site copy of the knowledge notes and rebuild the fix library.

Reads one notes file (normally fetched from KingVacua/pre-push-audit main) and
compares it with app/data/ci-causes.md. When they differ, it copies the notes,
rebuilds app/data/ci_fixes.json with scripts/build_ci_fixes.py, and writes
app/data/ci_fixes_state.json with the copy date and rule ids.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date as Date
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import build_ci_fixes as builder  # noqa: E402


class SyncError(RuntimeError):
    """The sync input is missing or not valid."""


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def valid_date(value: str) -> bool:
    if not isinstance(value, str) or not builder.DATE_RE.fullmatch(value):
        return False
    try:
        Date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _read_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _summary(before: list[dict], after: list[dict]) -> dict:
    before_by_id = {record["id"]: record for record in before}
    after_by_id = {record["id"]: record for record in after}
    added = [rule_id for rule_id in after_by_id if rule_id not in before_by_id]
    removed = [rule_id for rule_id in before_by_id if rule_id not in after_by_id]
    changed = [
        rule_id
        for rule_id, record in after_by_id.items()
        if rule_id in before_by_id
        and any(
            before_by_id[rule_id].get(field) != record.get(field)
            for field in ("name", "symptom", "cause", "fix")
        )
    ]
    return {"added": added, "removed": removed, "changed": changed}


def _year_label(value: str) -> str:
    day = Date.fromisoformat(value)
    return "%s %d, %d" % (day.strftime("%B"), day.day, day.year)


def update_dates_file(dates_path: Path, copy_date: str) -> bool:
    """Bump the shared Last updated date when the copy date is newer."""
    if dates_path is None or not dates_path.is_file():
        return False
    text = dates_path.read_text(encoding="utf-8")
    match = re.search(r'LAST_UPDATED = "([^"]+)"', text)
    if not match:
        return False
    try:
        shown = datetime.strptime(match.group(1), "%B %d, %Y").date()
    except ValueError:
        return False
    newer = Date.fromisoformat(copy_date)
    if newer <= shown:
        return False
    replacement = 'LAST_UPDATED = "%s"' % _year_label(copy_date)
    updated = text[: match.start()] + replacement + text[match.end() :]
    dates_path.write_text(updated, encoding="utf-8")
    return True


def sync(
    source_path: Path,
    copy_path: Path = builder.MARKDOWN,
    output_path: Path = builder.OUTPUT,
    state_path: Path = builder.STATE,
    copy_date: str | None = None,
    dates_path: Path | None = None,
) -> dict:
    """Update the copy, JSON and state when the notes differ.

    Returns a record with ``changed``, ``copy_changed``, ``json_changed``,
    ``state_changed``, ``rule_count`` and ``summary``.
    """
    if not source_path.is_file():
        raise SyncError("the notes file is missing: %s" % source_path)
    date_text = today_utc() if copy_date is None else copy_date
    if not valid_date(date_text):
        raise SyncError("the copy date is not a real date: %s" % date_text)
    source_text = source_path.read_text(encoding="utf-8")
    records = builder.parse_markdown(source_text)
    if not records:
        raise SyncError("the notes file has no rule entries")
    ids = [record["id"] for record in records]
    if len(set(ids)) != len(ids):
        raise SyncError("the notes file has duplicate rule ids")

    copy_text = ""
    copy_changed = False
    if copy_path.is_file():
        copy_text = copy_path.read_text(encoding="utf-8")
    copy_changed = copy_text != source_text
    before = builder.parse_markdown(copy_text) if copy_text else []

    expected_json = builder.dump_document(builder.build_document(source_text))
    actual_json = ""
    if output_path.is_file():
        actual_json = output_path.read_text(encoding="utf-8")
    json_changed = actual_json != expected_json

    state = _read_state(state_path)
    if copy_changed:
        copy_path.write_text(source_text, encoding="utf-8")
        builder.build(markdown_path=copy_path, output_path=output_path)
        json_changed = False
        desired_date = date_text
        state_changed = True
    else:
        if json_changed:
            builder.build(markdown_path=copy_path, output_path=output_path)
            json_changed = True
        existing_date = state.get("copy_date")
        keep_date = existing_date if valid_date(existing_date) else date_text
        desired_date = keep_date
        state_changed = state != builder.state_document(source_text, desired_date)

    if state_changed:
        state_path.write_text(
            builder.dump_state(builder.state_document(source_text, desired_date)),
            encoding="utf-8",
        )

    dates_changed = False
    if copy_changed and dates_path is not None:
        dates_changed = update_dates_file(dates_path, desired_date)

    summary = _summary(before, records)
    return {
        "changed": copy_changed or json_changed or state_changed or dates_changed,
        "copy_changed": copy_changed,
        "json_changed": json_changed,
        "state_changed": state_changed,
        "dates_changed": dates_changed,
        "rule_count": len(records),
        "copy_date": desired_date,
        "summary": summary,
    }


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="notes file to copy from")
    parser.add_argument("--copy", type=Path, default=builder.MARKDOWN, help="site copy path")
    parser.add_argument("--output", type=Path, default=builder.OUTPUT, help="fix JSON path")
    parser.add_argument("--state", type=Path, default=builder.STATE, help="copy state path")
    parser.add_argument("--dates", type=Path, default=None, help="shared site date file to bump when newer")
    parser.add_argument("--date", default=None, help="copy date as YYYY-MM-DD (default: today UTC)")
    args = parser.parse_args(argv)
    try:
        result = sync(args.source, args.copy, args.output, args.state, args.date, args.dates)
    except SyncError as error:
        out("FAIL: %s" % error)
        return 1
    summary = result["summary"]
    if result["copy_changed"]:
        out(
            "Updated the fix library copy: %d rules, %d added, %d changed, %d removed."
            % (
                result["rule_count"],
                len(summary["added"]),
                len(summary["changed"]),
                len(summary["removed"]),
            )
        )
    elif result["changed"]:
        out("Updated the fix library files for %d rules." % result["rule_count"])
    else:
        out("The fix library copy matches the notes (%d rules)." % result["rule_count"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
