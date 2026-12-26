#!/usr/bin/env python3
"""Check the shared VacuaInterval foundation.

Run with:

    python scripts/foundation_check.py

It checks the single source of truth for each layer, the game budget caps,
cash and game currency separation, pinned workflows, theme tokens, security
policies and the foundation map in docs/FOUNDATION.md. It prints one plain
line and exits non-zero on the first problem.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import foundation  # noqa: E402


def main(argv=None, out=None, root: Path = ROOT) -> int:
    if out is None:
        out = print
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        out("Error: foundation_check takes no arguments")
        return 1
    problems, checks = foundation.foundation_problems(root)
    if problems:
        out("FAIL: " + problems[0])
        return 1
    out("PASS: foundation checks passed (%d checks)" % checks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
