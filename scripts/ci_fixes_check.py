#!/usr/bin/env python3
"""Fail when app/data/ci_fixes.json and app/data/ci-causes.md disagree."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from build_ci_fixes import check, check_state  # noqa: E402


def main(argv=None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        out("Error: ci_fixes_check takes no arguments")
        return 1
    problems = check() + check_state()
    if problems:
        for problem in problems:
            out("FAIL: " + problem)
        return 1
    out("PASS: fix library JSON matches the knowledge notes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
