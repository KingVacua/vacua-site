#!/usr/bin/env python3
"""Check live page size and response time against a small budget.

Usage:
    python scripts/perf_budget_check.py

The limits live in app/data/perf_budget.json so a future change updates them
in one place.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

CONFIG_CANDIDATES = (
    ROOT / "app" / "data" / "perf_budget.json",
    ROOT / "config" / "performance_budget.json",
    ROOT / "config" / "perf_budget.json",
)
CONFIG_PATH = CONFIG_CANDIDATES[0]
CONFIG_FILE = CONFIG_PATH
BUDGET_PATH = CONFIG_PATH
PERF_BUDGET_PATH = CONFIG_PATH
PERF_BUDGET_FILE = CONFIG_PATH

SKIP_LINE = "SKIP perf budget: site address is not set"


def _config_path() -> Path:
    for candidate in CONFIG_CANDIDATES:
        if candidate.is_file():
            return candidate
    return CONFIG_CANDIDATES[0]


def load_config(path=None) -> dict:
    target = Path(path) if path is not None else _config_path()
    with target.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("performance budget config must be an object")
    return data


CONFIG = None


def load_budget(path=None) -> dict:
    global CONFIG
    data = load_config(path)
    CONFIG = data
    return data


def read_base_url(env=None) -> str:
    source = os.environ if env is None else env
    raw = source.get("VACUA_BASE_URL", "")
    if not isinstance(raw, str):
        return ""
    return raw.strip().rstrip("/")


def fetch_page(url: str, timeout: float = 30.0):
    """Return (status_code, body_bytes, elapsed_seconds)."""
    started = time.perf_counter()
    _headers = {"User-Agent": "vacua-perf-budget/1", "Accept": "text/html,*/*"}
    _bypass = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
    if _bypass:
        _headers["X-Vacua-Bypass"] = _bypass
    request = urllib.request.Request(url, headers=_headers)
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        body = answer.read()
        status = getattr(answer, "status", 200)
    elapsed = time.perf_counter() - started
    return status, body, elapsed


def _fetch(url: str, timeout: float = 30.0):
    return fetch_page(url, timeout=timeout)


def check_budget(config=None, base_url=None, fetcher=None) -> tuple[int, list[str]]:
    if config is None:
        config = load_budget()
    if base_url is None:
        base_url = read_base_url()
    if fetcher is None:
        fetcher = fetch_page

    pages = config.get("pages", ["/"])
    max_bytes = int(config.get("max_html_bytes", 100000))
    max_seconds = float(config.get("max_seconds", 3.0))
    faults = 0
    lines: list[str] = []

    if not base_url:
        lines.append(SKIP_LINE)
        return 0, lines

    for page in pages:
        url = urljoin(base_url + "/", str(page).lstrip("/"))
        try:
            status, body, elapsed = fetcher(url, max_seconds)
        except Exception as exc:  # pragma: no cover - network/runtime
            faults += 1
            lines.append("FAIL perf budget %s: %s" % (page, exc))
            continue
        size = len(body)
        if status != 200:
            faults += 1
            lines.append(
                "FAIL perf budget %s: got status %s" % (page, status)
            )
            continue
        if size > max_bytes:
            faults += 1
            lines.append(
                "FAIL perf budget %s: %d bytes over %d" % (page, size, max_bytes)
            )
            continue
        if elapsed > max_seconds:
            faults += 1
            lines.append(
                "FAIL perf budget %s: %.2fs over %.2fs" % (page, elapsed, max_seconds)
            )
            continue
        lines.append(
            "PASS perf budget %s: %d bytes in %.2fs" % (page, size, elapsed)
        )

    if faults:
        lines.append("FAIL perf budget: %d page(s) over budget" % faults)
    else:
        lines.append("PASS perf budget: all pages within budget")
    return (1 if faults else 0), lines


def main(argv=None) -> int:
    load_budget()
    base_url = read_base_url()
    if not base_url:
        print(SKIP_LINE)
        return 0
    status, lines = check_budget(CONFIG, base_url=base_url)
    for line in lines:
        print(line)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
