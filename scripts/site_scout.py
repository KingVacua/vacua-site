#!/usr/bin/env python3
"""Report-only scout for useful site additions. It never creates pages."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

os.environ.setdefault("VACUA_SECRET_KEY", "site-scout-secret-0123456789")
os.environ.setdefault("VACUA_EMAIL_SENDER", "check@example.com")
os.environ.setdefault("RESEND_API_KEY", "re_test")
os.environ.setdefault("VACUA_BASE_URL", "http://testserver")
os.environ.setdefault("VACUA_TRUSTED_PROXY", "no")
os.environ.setdefault("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
os.environ.setdefault("DATABASE_URL", "sqlite:///tmp/site-scout.db")

import yaml  # noqa: E402

from app import store  # noqa: E402

OUTPUT = ROOT / "docs" / "growth-scout.md"
MIN_COUNT = 5
DAYS = 30


def _review_pages() -> list[str]:
    register_path = ROOT / "data" / "page-register.yml"
    if not register_path.is_file():
        return []
    data = yaml.safe_load(register_path.read_text(encoding="utf-8")) or {}
    entries = data.get("pages", []) if isinstance(data, dict) else []
    return [
        str(entry.get("path"))
        for entry in entries
        if isinstance(entry, dict) and entry.get("review") is True
    ]


def main() -> int:
    if not store.enabled():
        metrics = {
            "top_pages": [],
            "top_404s": [],
            "search_terms": [],
            "waitlist_signups": [],
        }
        data_note = "No durable store is configured, so no request data exists."
    else:
        metrics = store.metrics_summary(days=DAYS)
        data_note = "Request events are stored in the site database."

    top_pages = metrics.get("top_pages", [])
    top_404s = metrics.get("top_404s", [])
    searches = metrics.get("search_terms", [])
    signups = metrics.get("waitlist_signups", [])
    review_pages = _review_pages()

    suggestions = []
    for item in top_404s:
        path = item.get("path", "")
        count = int(item.get("count", 0))
        if count >= MIN_COUNT:
            suggestions.append(
                "- Repeated 404 path %s (%d requests over the last %d days): "
                "add or repair the page people keep requesting. Rule: a real "
                "user need the site answers nowhere else." % (path, count, DAYS)
            )
    for item in searches:
        term = item.get("term", "")
        count = int(item.get("count", 0))
        if count >= MIN_COUNT:
            suggestions.append(
                "- Unanswered search %r (%d times over the last %d days): "
                "add a page that answers it. Rule: a search term people really "
                "use that the site can answer well." % (term, count, DAYS)
            )
    for path in review_pages:
        suggestions.append(
            "- Page flagged for review %s: decide whether it earns its place. "
            "Rule: no thin or duplicate pages." % path
        )

    lines = [
        "# Growth scout report",
        "",
        "Report only. This script does not create pages.",
        "",
        "## Evidence used",
        "",
        "- " + data_note,
        "- Live sitemap and the page register.",
        "- Counts below %d are treated as too small to mean anything." % MIN_COUNT,
        "",
        "## Observed data (last %d days)" % DAYS,
        "",
    ]
    if top_pages:
        lines.append("Top pages:")
        for item in top_pages[:10]:
            lines.append("- %s: %d" % (item.get("path"), item.get("count", 0)))
    else:
        lines.append("No page traffic recorded.")
    if top_404s:
        lines.append("")
        lines.append("Top 404 paths:")
        for item in top_404s[:10]:
            lines.append("- %s: %d" % (item.get("path"), item.get("count", 0)))
    if searches:
        lines.append("")
        lines.append("Search terms with no answer:")
        for item in searches[:10]:
            lines.append("- %r: %d" % (item.get("term"), item.get("count", 0)))
    if signups:
        lines.append("")
        lines.append("Waitlist signups by day:")
        for item in signups:
            lines.append("- %s: %d" % (item.get("date"), item.get("count", 0)))
    lines.extend(["", "## Suggested additions", ""])
    if suggestions:
        lines.extend(suggestions)
    else:
        lines.append(
            "No counts reached the minimum of %d, or no real signal was "
            "present. Nothing suggested." % MIN_COUNT
        )
    lines.extend(["", "## Notes", "", "Each suggestion ties to one page growth rule and cites a count.", ""])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print("Wrote %s" % OUTPUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
echo done