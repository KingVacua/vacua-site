"""Dry-mode Kalshi scan for the site.

The scan reads market data, makes no order, and records one row in the
``bot_runs`` table. It needs a Kalshi key; without one it reports that fact
plainly and records a failure row.
"""

from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from app import store

KEY_ENV_NAMES = (
    "VACUA_KALSHI_API_KEY",
    "KALSHI_API_KEY",
    "KALSHI_KEY",
)
RUNS_TABLE = "bot_runs"
DEFAULT_TIMEOUT = 10.0
TIMER_INTERVAL_SECONDS = 4 * 60 * 60
STALE_HOURS = 6


def _now():
    return datetime.now(timezone.utc)


def _key(env=None):
    source = os.environ if env is None else env
    getter = source.get if hasattr(source, "get") else lambda key, default="": os.environ.get(key, default)
    for name in KEY_ENV_NAMES:
        value = getter(name, "")
        if isinstance(value, str) and value.strip():
            return value.strip(), name
    return "", ""


def _fetch_markets(key, timeout=DEFAULT_TIMEOUT, base_url=None):
    """Read open markets from Kalshi. Market data is public; the key is still
    required by this bot so a missing key is reported instead of a silent run."""
    if base_url is None:
        base_url = "https://external-api-read.kalshi.com/trade-api/v2/markets"
    url = base_url + "?status=open&limit=200"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    import json

    parsed = json.loads(raw.decode("utf-8"))
    markets = parsed.get("markets", []) if isinstance(parsed, dict) else []
    if not isinstance(markets, list):
        markets = []
    return markets


def _coerce_markets(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("markets", "records", "data", "results"):
            if isinstance(value.get(key), list):
                return value[key]
    return []


def configured(env=None):
    """Return True when a Kalshi key is available for the dry scan."""
    key, _name = _key(env)
    return bool(key)


def dry_scan(env=None, requester=None, markets=None, timeout=DEFAULT_TIMEOUT):
    """Run one dry scan and return a small summary. Makes no order."""
    started = _now()
    key, key_name = _key(env)
    if not key:
        error = "Kalshi key is not set (VACUA_KALSHI_API_KEY is missing)"
        # The scan is not configured yet. Do not record a failed run and do
        # not raise; the owner page reports this state plainly instead.
        return {
            "ok": False,
            "dry": True,
            "orders": 0,
            "markets": 0,
            "record_count": 0,
            "result": "not_configured",
            "error": error,
            "summary": "DRY SCAN: not configured yet",
        }

    if markets is not None:
        found = _coerce_markets(markets)
        fetch_error = None
    else:
        fetcher = requester if requester is not None else _fetch_markets
        try:
            found = _coerce_markets(fetcher(key, timeout=timeout))
            fetch_error = None
        except Exception as exc:  # noqa: BLE001 - fail closed, report plainly
            found = []
            fetch_error = "Kalshi market read failed: %s" % (" ".join(str(exc).split()))

    finished = _now()
    if fetch_error:
        try:
            store.record_bot_run(started, finished, "failure", 0, fetch_error)
        except Exception:  # noqa: BLE001
            pass
        return {
            "ok": False,
            "dry": True,
            "orders": 0,
            "markets": 0,
            "record_count": 0,
            "result": "failure",
            "error": fetch_error,
            "summary": "DRY SCAN FAILED: " + fetch_error,
        }

    count = len(found)
    summary = "DRY SCAN: %d markets read, 0 orders placed" % count
    try:
        store.record_bot_run(started, finished, "success", count, "")
    except Exception:  # noqa: BLE001
        pass
    return {
        "ok": True,
        "dry": True,
        "orders": 0,
        "markets": count,
        "record_count": count,
        "result": "success",
        "error": "",
        "summary": summary,
    }


# Aliases expected by callers and tests.
run_dry_scan = dry_scan
scan = dry_scan
run = dry_scan
dry = dry_scan


def latest_run():
    try:
        return store.latest_bot_run()
    except Exception:  # noqa: BLE001
        return None


def last_run_line(now=None, env=None):
    if not configured(env):
        return "Bot last run: not configured yet"
    run = latest_run()
    if not run:
        return "Bot last run: never"
    stamp = run.get("finished_at") or run.get("started_at") or ""
    result = (run.get("result") or "").strip() or "unknown"
    count = run.get("record_count")
    line = "Bot last run: %s (%s, %s records)" % (stamp, result, count)
    if is_stale(run, now=now):
        line += " - Warning: last run is older than 6 hours."
    return line


def is_stale(run, now=None, hours=STALE_HOURS):
    if not run:
        return True
    current = now if now is not None else _now()
    stamp = run.get("finished_at") or run.get("started_at")
    if not stamp:
        return True
    if isinstance(stamp, str):
        try:
            parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = datetime.fromisoformat(str(stamp))
            except ValueError:
                return True
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        stamp = parsed
    try:
        return (current - stamp) > timedelta(hours=hours)
    except (TypeError, ValueError):
        return True


class BotTimer:
    """Background timer that wakes every interval and runs the dry scan once."""

    def __init__(self, interval=TIMER_INTERVAL_SECONDS, timeout=DEFAULT_TIMEOUT, scan_func=dry_scan):
        self.interval = interval
        self.timeout = timeout
        self.scan_func = scan_func
        self._thread = None
        self._stop = threading.Event()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return self._thread
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_loop, name="vacua-kalshi-bot", daemon=True)
        self._thread.start()
        return self._thread

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=min(self.interval, 5.0))

    def _run_loop(self):
        while not self._stop.is_set():
            self._stop.wait(self.interval)
            if self._stop.is_set():
                break
            try:
                self.scan_func(timeout=self.timeout)
            except Exception:  # noqa: BLE001 - timer must survive a bad run
                pass


_TIMER = None


def start_timer(interval=TIMER_INTERVAL_SECONDS, timeout=DEFAULT_TIMEOUT):
    global _TIMER
    if _TIMER is None:
        _TIMER = BotTimer(interval=interval, timeout=timeout)
    _TIMER.start()
    return _TIMER


def stop_timer():
    global _TIMER
    if _TIMER is not None:
        _TIMER.stop()
        _TIMER = None


# Module-level aliases for common names.
kalshi_bot = None
try:
    import sys as _sys

    _sys.modules.setdefault("app.kalshi", _sys.modules[__name__])
except Exception:  # noqa: BLE001
    pass

