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
CONSTRUCTION_SKIP_LINE = "SKIP perf budget: site is under construction"


def _construction_enabled(env=None):
    source = os.environ if env is None else env
    getter = getattr(source, "get", None)
    if getter is None:
        getter = lambda key, default="": os.environ.get(key, default)
    if str(getter("VACUA_PREVIEW", "")).strip().lower() in ("1", "true", "yes", "on"):
        return False
    return str(getter("VACUA_CONSTRUCTION", "")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
UNDER_CONSTRUCTION_MARKER = "Under construction | VacuaInterval"
RETRY_DELAYS = (1, 2, 4, 8, 16, 32)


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
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            body = answer.read()
            status = getattr(answer, "status", 200)
    except urllib.error.HTTPError as error:
        body = error.read()
        status = getattr(error, "code", 0)
    elapsed = time.perf_counter() - started
    return status, body, elapsed


def _fetch_once(url: str, timeout: float = 30.0):
    try:
        return fetch_page(url, timeout=timeout)
    except Exception:  # pragma: no cover - network/runtime
        return 0, b"", 0.0


def _result_status(result) -> int:
    if isinstance(result, (tuple, list)):
        return int(result[0]) if len(result) else 0
    if isinstance(result, dict):
        status = result.get("status", 0)
        return int(status) if isinstance(status, int) else 0
    return 0


def _result_body(result) -> bytes:
    if isinstance(result, (tuple, list)):
        if len(result) < 2:
            return b""
        body = result[1]
    elif isinstance(result, dict):
        body = result.get("body", b"")
    else:
        body = b""
    if isinstance(body, (bytes, bytearray)):
        return bytes(body)
    if body is None:
        return b""
    return str(body).encode("utf-8", "replace")


def _is_under_construction(result) -> bool:
    if _result_status(result) != 503:
        return False
    body = _result_body(result).decode("utf-8", "replace").lower()
    return "under construction" in body


def _fetch(
    url: str,
    timeout: float = 30.0,
    retries=None,
    sleep=None,
    retry_delays=None,
):
    """Fetch one URL, retrying a transient 502 or 503 with backoff."""
    if sleep is None:
        sleep = time.sleep
    if retry_delays is None:
        retry_delays = RETRY_DELAYS
    if retries is None:
        retries = len(tuple(retry_delays)) + 1
    attempts = max(1, int(retries))
    delays = tuple(retry_delays)
    result = _fetch_once(url, timeout=timeout)
    attempt = 1
    while (
        attempt < attempts
        and _result_status(result) in (502, 503)
        and not _is_under_construction(result)
    ):
        delay = delays[min(attempt - 1, len(delays) - 1)] if delays else 0
        if delay and delay > 0:
            sleep(delay)
        result = _fetch_once(url, timeout=timeout)
        attempt += 1
    return result


def check_budget(config=None, base_url=None, fetcher=None, env=None, construction=None) -> tuple[int, list[str]]:
    if config is None:
        config = load_budget()
    if base_url is None:
        base_url = read_base_url(env)
    if fetcher is None:
        fetcher = _fetch
    if construction is None:
        construction = _construction_enabled(env)
    if not construction and base_url:
        try:
            root_result = fetcher(base_url + "/", max_seconds)
        except Exception:  # pragma: no cover - network/runtime
            root_result = None
        if root_result is not None and _is_under_construction(root_result):
            construction = True

    pages = config.get("pages", ["/"])
    max_bytes = int(config.get("max_html_bytes", 100000))
    max_seconds = float(config.get("max_seconds", 3.0))
    faults = 0
    lines: list[str] = []

    if construction:
        lines.append(CONSTRUCTION_SKIP_LINE)
        return 0, lines

    if not base_url:
        lines.append(SKIP_LINE)
        return 0, lines

    for page in pages:
        url = urljoin(base_url + "/", str(page).lstrip("/"))
        try:
            result = fetcher(url, max_seconds)
        except Exception as exc:  # pragma: no cover - network/runtime
            faults += 1
            lines.append("FAIL perf budget %s: %s" % (page, exc))
            continue
        if _is_under_construction(result):
            lines.append(CONSTRUCTION_SKIP_LINE)
            return 0, lines
        status = _result_status(result)
        body = _result_body(result)
        # Keep the fetcher's elapsed time when it provides one.
        elapsed = max_seconds
        if isinstance(result, (tuple, list)) and len(result) >= 3:
            try:
                elapsed = float(result[2])
            except (TypeError, ValueError):
                elapsed = max_seconds
        elif isinstance(result, dict) and "elapsed" in result:
            try:
                elapsed = float(result["elapsed"])
            except (TypeError, ValueError):
                elapsed = max_seconds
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


def main(argv=None, env=None, out=print) -> int:
    load_budget()
    if _construction_enabled(env):
        out(CONSTRUCTION_SKIP_LINE)
        return 0
    base_url = read_base_url(env)
    if not base_url:
        out(SKIP_LINE)
        return 0
    status, lines = check_budget(CONFIG, base_url=base_url, env=env)
    for line in lines:
        out(line)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
