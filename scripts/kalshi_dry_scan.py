#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import kalshi_bot


def main(argv=None):
    return kalshi_bot.run()


if __name__ == "__main__":
    raise SystemExit(main())
PY