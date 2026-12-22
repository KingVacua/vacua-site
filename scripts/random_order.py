#!/usr/bin/env python3
"""Run the test suite in a random order with a fixed seed.

The runner sets ``PYTEST_RANDOM_SEED`` for the test process. The small pytest
hook in ``conftest.py`` reads that value and shuffles the collected tests, so
the whole suite still runs in one process and no extra package is needed.

Usage:
    python scripts/random_order.py 20261222
    python scripts/random_order.py 20261222 tests/test_audit_intake.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip())
        return 2
    try:
        seed = int(argv[0])
    except ValueError:
        print("Error: the seed must be a whole number.")
        return 2
    paths = argv[1:]
    env = dict(os.environ)
    env["PYTEST_RANDOM_SEED"] = str(seed)
    print("Random order seed %d." % seed, flush=True)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *paths],
        cwd=str(ROOT),
        env=env,
    )
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
