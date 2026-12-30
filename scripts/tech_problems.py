#!/usr/bin/env python3
"""Collector entry point for current tech-industry problems."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import tech_problems as _core  # noqa: E402
from app.tech_problems import *  # noqa: E402,F401,F403

def main(argv=None):
    return _core.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
