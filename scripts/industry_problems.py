#!/usr/bin/env python3
"""Alias entry point for the live problem collector."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import services_live  # noqa: E402


def main(argv=None):
    return services_live.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
