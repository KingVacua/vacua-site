"""Free build reader: match a pasted build log to a fix page.

This module keeps no state. It reads a log, scores it against the fix
library, and returns a plain result. Nothing is stored.
"""

from __future__ import annotations

import html as _html

import app.fix_pages as fix_pages
import app.guides as guides

MAX_LOG_CHARS = 20000
RATE_LIMIT = 30
RATE_WINDOW_SECONDS = 60 * 60

import threading
import time

_rate: dict[str, list[float]] = {}
_rate_lock = threading.Lock()


def rate_allowed(address: str) -> bool:
    now = time.time()
    key = address or "anonymous"
    with _rate_lock:
        times = [t for t in _rate.get(key, []) if now - t < RATE_WINDOW_SECONDS]
        if len(times) >= RATE_LIMIT:
            _rate[key] = times
            return False
        _rate[key] = times + [now]
        return True

# Keywords that point at each fix page. Lower-case matching only.
KEYWORDS = {
    "scheduled-workflow-never-runs": ("schedule", "cron", "never run", "never runs", "did not run"),
    "scheduled-workflow-runs-at-wrong-time": ("wrong time", "time zone", "timezone", "utc"),
    "job-works-on-pr-but-fails-on-main": ("pull request", "pr but", "on main", "main branch"),
    "write-permission-at-top-level": ("write access", "top level", "top-level", "permissions: write"),
    "action-not-pinned-to-full-version": ("not pinned", "full version", "sha", "pin"),
    "missing-workflow-permissions": ("permission", "403", "forbidden", "access denied"),
    "actions-billing-limit": ("billing", "limit", "quota", "minutes"),
    "duplicate-workflow-runs": ("duplicate", "twice", "concurrency", "double"),
    "render-deploy-exits": ("deploy", "exits", "render", "exit"),
    "deploy-health-check-fails": ("health check", "healthcheck", "deploy"),
    "flaky-timeout": ("timeout", "timed out", "flaky"),
    "cache-restore-miss": ("cache", "restore", "miss", "cache miss"),
}

GUIDE_MAP = {
    "scheduled-workflow-never-runs": "scheduled-workflow-fails",
    "scheduled-workflow-runs-at-wrong-time": "scheduled-workflow-fails",
    "write-permission-at-top-level": "unused-workflow-permissions",
    "missing-workflow-permissions": "unused-workflow-permissions",
    "actions-billing-limit": "workflow-queued-billing",
    "duplicate-workflow-runs": "workflow-concurrency",
}


def _safe(text: str) -> str:
    return _html.escape(text, quote=True)


def match(log_text: str) -> dict:
    """Return a plain result dict. Never echoes the input."""
    text = (log_text or "").strip()
    if not text:
        return {
            "matched": False,
            "empty": True,
            "cause": "",
            "fix": "",
            "fix_url": "",
            "guide_url": "",
        }
    lowered = text.lower()
    scores: dict[str, int] = {}
    for slug, words in KEYWORDS.items():
        score = 0
        for word in words:
            if word in lowered:
                score += 1
        if score:
            scores[slug] = score
    if not scores:
        return {
            "matched": False,
            "empty": False,
            "cause": "",
            "fix": "",
            "fix_url": "",
            "guide_url": "",
        }
    best_slug = max(scores, key=lambda key: (scores[key], -list(KEYWORDS).index(key)))
    page = next((p for p in fix_pages.PAGES if p["slug"] == best_slug), None)
    if page is None:
        return {
            "matched": False,
            "empty": False,
            "cause": "",
            "fix": "",
            "fix_url": "",
            "guide_url": "",
        }
    causes = page.get("causes") or ()
    steps = page.get("steps") or ()
    cause = causes[0] if causes else page.get("symptom", "")
    fix = " ".join(steps) if steps else ""
    guide_slug = GUIDE_MAP.get(best_slug)
    guide_url = "/guides/" + guide_slug if guide_slug else "/guides"
    return {
        "matched": True,
        "empty": False,
        "slug": best_slug,
        "symptom": page.get("symptom", ""),
        "cause": cause,
        "fix": fix,
        "fix_url": "/fix/" + best_slug,
        "guide_url": guide_url,
    }
