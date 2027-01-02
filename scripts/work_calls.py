#!/usr/bin/env python3
"""Run the small read-only scripted work calls listed in data/work-calls.json.

Each call prints exactly one plain line. A disabled call does not run and
prints one line saying it is off. Any failed call makes the script exit 1.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import link_check  # noqa: E402
import live_watch  # noqa: E402
import site_health  # noqa: E402

TOGGLE_FILE = ROOT / "data" / "work-calls.json"
CALL_NAMES = ("site_code", "links", "demand")
HOME_PATH = "/"
FIX_PAGE_PATH = "/fix/push-to-protected-main"
DEMAND_SCRIPT = ROOT / "scripts" / "demand_board.py"
WAITING_LINE = "site_code: Waiting: no site address yet."


class ConfigError(RuntimeError):
    """The toggle file is missing or has a bad shape."""


def load_toggles(path: str | Path = TOGGLE_FILE) -> list[tuple[str, bool]]:
    """Return (call name, on) pairs from the toggle file."""
    target = Path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        raise ConfigError("calls file could not be read") from None
    if not isinstance(data, dict) or not isinstance(data.get("calls"), list):
        raise ConfigError("calls file has a bad shape")
    entries: list[tuple[str, bool]] = []
    seen: set[str] = set()
    for entry in data["calls"]:
        if not isinstance(entry, dict):
            raise ConfigError("call entry has a bad shape")
        name = entry.get("name")
        on = entry.get("on")
        if not isinstance(name, str) or name not in CALL_NAMES:
            raise ConfigError("call name is not known")
        if not isinstance(on, bool):
            raise ConfigError("call on value must be true or false")
        if name in seen:
            raise ConfigError("call name is listed twice")
        seen.add(name)
        entries.append((name, on))
    if set(seen) != set(CALL_NAMES):
        raise ConfigError("calls file must list each call")
    return entries


def _today_text() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def read_closed_state(env=None) -> bool:
    """Read the one setting that tells whether the site is still closed."""
    source = os.environ if env is None else env
    raw = source.get("VACUA_READ_ONLY", "")
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise ConfigError("read only setting has a bad type")
    if len(raw) > 32:
        raise ConfigError("read only setting is too large")
    return raw.strip().lower() not in ("1", "true", "yes", "on")


def call_site_code(
    env=None,
    out=print,
    fetch=None,
    timeout: float = site_health.TIMEOUT_SECONDS,
) -> int:
    """Check the home page and one fix page answer the code for today's state."""
    source = os.environ if env is None else env
    try:
        closed = read_closed_state(source)
        base_url = live_watch.read_base_url(source)
    except (ConfigError, live_watch.ConfigError) as error:
        out("site_code: FAIL site setting is not valid: %s." % error)
        return 1
    if not base_url:
        out(WAITING_LINE)
        return 0
    if not live_watch.valid_base_url(base_url):
        out("site_code: FAIL site address is not valid.")
        return 1
    fetcher = site_health.fetch_path if fetch is None else fetch
    paths = (HOME_PATH, FIX_PAGE_PATH)
    wanted = 503 if closed else 200
    for path in paths:
        try:
            status, body, _seconds, error = fetcher(base_url, path, timeout=timeout)
        except Exception as caught:  # noqa: BLE001 - report as one plain line
            out(
                "site_code: FAIL %s could not be checked: %s."
                % (path, " ".join(str(caught).split()) or type(caught).__name__)
            )
            return 1
        if error:
            out("site_code: FAIL %s gave no answer: %s." % (path, " ".join(str(error).split())))
            return 1
        if status != wanted:
            out(
                "site_code: FAIL %s answered HTTP %s, wanted HTTP %d."
                % (path, status, wanted)
            )
            return 1
        if closed and site_health.CONSTRUCTION_MARKER not in str(body).lower():
            out(
                "site_code: FAIL %s answered HTTP 503 without the construction body."
                % path
            )
            return 1
    if closed:
        out(
            "site_code: PASS closed site: %s and %s answered HTTP 503 with the construction body."
            % (paths[0], paths[1])
        )
    else:
        out(
            "site_code: PASS open site: %s and %s answered HTTP 200."
            % (paths[0], paths[1])
        )
    return 0


def call_links(
    out=print,
    module=None,
    today=None,
) -> int:
    """Check every public link on the public pages and print one dated line."""
    checker = link_check if module is None else module
    date_text = _today_text() if today is None else str(today)
    captured: list[str] = []
    try:
        status = checker.run(out=captured.append)
    except Exception as error:  # noqa: BLE001 - report as one plain line
        out(
            "links: FAIL link check could not run: %s (checked %s)."
            % (" ".join(str(error).split()) or type(error).__name__, date_text)
        )
        return 1
    if status != 0:
        finding = next(
            (line for line in captured if str(line).startswith("FAIL")),
            "link check failed",
        )
        out(
            "links: FAIL %s (checked %s)."
            % (" ".join(str(finding).split()), date_text)
        )
        return 1
    summary = str(captured[-1]) if captured else ""
    match = re.search(r"PASS: (\d+) pages and (\d+) links checked", summary)
    if not match:
        out(
            "links: FAIL link check gave no plain pass line (checked %s)."
            % date_text
        )
        return 1
    pages, links = match.groups()
    out(
        "links: PASS %s links on %s pages opened on %s."
        % (links, pages, date_text)
    )
    return 0


def call_demand(
    out=print,
    script_path: str | Path | None = None,
) -> int:
    """Refresh the demand board when its script exists, else print one no-op line."""
    path = DEMAND_SCRIPT if script_path is None else Path(script_path)
    if not path.is_file():
        out("demand: no demand board yet; no action.")
        return 0
    try:
        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception as error:  # noqa: BLE001 - report as one plain line
        out(
            "demand: FAIL demand board refresh could not run: %s."
            % (" ".join(str(error).split()) or type(error).__name__)
        )
        return 1
    if result.returncode != 0:
        out(
            "demand: FAIL demand board refresh exited %d."
            % result.returncode
        )
        return 1
    out("demand: PASS demand board refreshed.")
    return 0


def run(
    config_path: str | Path = TOGGLE_FILE,
    env=None,
    out=print,
    fetch=None,
    link_module=None,
    demand_path: str | Path | None = None,
    today=None,
) -> int:
    """Run every enabled call once and return 0 only when every call passed."""
    try:
        toggles = load_toggles(config_path)
    except ConfigError as error:
        out("work_calls: FAIL %s." % error)
        return 1
    failed = False
    for name, on in toggles:
        if not on:
            out("%s: off." % name)
            continue
        if name == "site_code":
            status = call_site_code(env=env, out=out, fetch=fetch)
        elif name == "links":
            status = call_links(out=out, module=link_module, today=today)
        else:
            status = call_demand(out=out, script_path=demand_path)
        if status != 0:
            failed = True
    return 1 if failed else 0


def main(argv=None, **kwargs) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args:
        print("Error: work_calls takes no arguments.")
        return 1
    return run(**kwargs)


if __name__ == "__main__":
    raise SystemExit(main())
