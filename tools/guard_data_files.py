#!/usr/bin/env python3
"""Entry point for the data guard checks."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data_guards import *  # noqa: E402,F403
import data_guards  # noqa: E402


def main(argv=None):
    return data_guards.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
PY