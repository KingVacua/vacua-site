"""Dry-mode Kalshi scan for the site.

The site never calls Kalshi and never needs a Kalshi key. It reads the safe
dry-scan report that the bot workflow publishes at app/data/bot_dry_scan.json
(run time, markets scanned, picks and near-misses by reason code only).
Without a report it says "no report yet" plainly.
"""

from __future__ import annotations

import json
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
REPORT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "bot_dry_scan.json")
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
    """Read open markets from Kalshi. Kept for compatibility; not used by dry_scan."""
    if base_url is None:
        base_url = "https://external-api-read.kalshi.com/trade-api/v2/markets"
    url = base_url + "?status=open&limit=200"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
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


def report_path(env=None):
    source = os.environ if env is None else env
    getter = source.get if hasattr(source, "get") else lambda key, default="": os.environ.get(key, default)
    return str(getter("VACUA_BOT_DRY_SCAN_PATH", "") or REPORT_PATH)


def load_report(env=None):
    """Read the safe dry-scan report file. Returns None when there is no report yet."""
    path = report_path(env)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    safe = ("run_time", "markets_scanned", "picks", "near_misses")
    if not any(key in data for key in safe):
        return None
    return {key: data.get(key) for key in safe if key in data}


def configured(env=None):
    """True when a dry-scan report file is present."""
    return load_report(env) is not None


def dry_scan(env=None, requester=None, markets=None, timeout=DEFAULT_TIMEOUT):
    """Read the dry-scan report and record one row. Makes no order and no Kalshi call."""
    started = _now()
    report = load_report(env)
    if report is None:
        return {
            "ok": False,
            "dry": True,
            "orders": 0,
            "markets": 0,
            "record_count": 0,
            "result": "no_report",
            "error": "No dry-scan report yet",
            "summary": "DRY SCAN: no report yet",
        }
    if markets is not None:
        count = len(_coerce_markets(markets))
        picks = 0
        near = 0
    else:
        count = int(report.get("markets_scanned") or 0)
        picks_obj = report.get("picks") or {}
        near_obj = report.get("near_misses") or {}
        picks = int(picks_obj.get("count") or 0) if isinstance(picks_obj, dict) else 0
        near = int(near_obj.get("count") or 0) if isinstance(near_obj, dict) else 0
    finished = _now()
    summary = "DRY SCAN: %d markets scanned, %d picks, %d near-misses (report %s)" % (
        count, picks, near, report.get("run_time") or "unknown"
    )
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
        "picks": picks,
        "near_misses": near,
        "result": "success",
        "error": "",
        "summary": summary,
    }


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
    report = load_report(env)
    if report is None:
        return "Bot last run: no report yet"
    run = latest_run()
    if not run:
        return "Bot last run: %s (dry scan report, %s markets scanned)" % (
            report.get("run_time") or "unknown", report.get("markets_scanned", 0)
        )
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


kalshi_bot = None
try:
    import sys as _sys

    _sys.modules.setdefault("app.kalshi", _sys.modules[__name__])
except Exception:  # noqa: BLE001
    pass
