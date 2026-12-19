#!/usr/bin/env python3
"""Check that LAUNCH.md and the launch report name the same items.

LAUNCH.md marks each numbered step with an item key, for example
`<!-- item: mail-sender -->`. Fail when the report has an item that
LAUNCH.md does not mention, or LAUNCH.md has an item that the report does
not know.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_report import ITEMS

import launch_files

LAUNCH_PATH = ROOT / "LAUNCH.md"
MARKER_RE = re.compile(r"<!--\s*item:\s*([A-Za-z0-9_-]+)\s*-->")
STEP_RE = re.compile(r"^\d+\.\s")


def check_launch_doc(doc_text: str, items=ITEMS) -> list[str]:
    """Return one failure line for each launch item missing on either side."""
    failures: list[str] = []
    doc_keys: list[str] = []
    for raw in doc_text.splitlines():
        doc_keys.extend(MARKER_RE.findall(raw))
    report_keys = {item.key: item for item in items}

    for key in sorted({key for key in doc_keys if doc_keys.count(key) > 1}):
        failures.append("FAIL: %s: listed more than once in LAUNCH.md" % key)

    for key in doc_keys:
        if key not in report_keys:
            line = "FAIL: %s: in LAUNCH.md but not in the launch report" % key
            if line not in failures:
                failures.append(line)

    seen = set(doc_keys)
    for item in items:
        if item.key not in seen:
            failures.append(
                "FAIL: %s (%s): in the launch report but not in LAUNCH.md"
                % (item.key, item.item)
            )

    for line_no, raw in enumerate(doc_text.splitlines(), 1):
        if STEP_RE.match(raw) and len(MARKER_RE.findall(raw)) != 1:
            failures.append(
                "FAIL: line %d: numbered step must name exactly one launch item"
                % line_no
            )
    return failures


def run(doc_text: str | None = None, out=print, items=ITEMS) -> int:
    if doc_text is None:
        try:
            text = launch_files.read_config(LAUNCH_PATH, "LAUNCH.md")
        except launch_files.ConfigFileError as error:
            out("Error: %s" % error)
            return 1
    else:
        if not isinstance(doc_text, str) or not doc_text.strip():
            out("Error: LAUNCH.md: file is empty")
            return 1
        text = doc_text
    failures = check_launch_doc(text, items=items)
    for failure in failures:
        out(failure)
    if failures:
        return 1
    out("PASS: LAUNCH.md matches all %d launch report items." % len(items))
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: launch_doc_check takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())
