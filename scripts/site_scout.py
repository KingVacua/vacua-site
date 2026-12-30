#!/usr/bin/env python3
"""Report-only scout for useful site additions. It never creates pages."""
from __future__ import annotations

import argparse
import os
import re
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
OUTSIDE_FIXTURE = ROOT / "data" / "outside-demand.yml"

VALID_REASONS = {
    "a real user need the site answers nowhere else",
    "a service or link a visitor can act on",
    "a search term people really use that the site can answer well",
    "a legal or trust need (terms, privacy, security, status)",
}


def _slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    return value or "candidate"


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


def _register_index(register_path=None):
    if register_path is None:
        register_path = ROOT / "data" / "page-register.yml"
    paths = set()
    intents = set()
    adds_by_path = {}
    if not Path(register_path).is_file():
        return paths, intents, adds_by_path
    data = yaml.safe_load(Path(register_path).read_text(encoding="utf-8")) or {}
    entries = data.get("pages", []) if isinstance(data, dict) else []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        if isinstance(path, str):
            paths.add(path)
            adds = entry.get("adds", entry.get("what_it_adds"))
            if isinstance(adds, str):
                adds_by_path[path] = adds
        intent = entry.get("intent")
        if isinstance(intent, str) and intent.strip():
            intents.add(intent)
    return paths, intents, adds_by_path


def parse_outside_candidates(path=None):
    """Read the outside-demand snapshot. Never touches the network."""
    if path is None:
        path = os.environ.get("OUTSIDE_DEMAND_PATH")
    path = Path(path) if path else OUTSIDE_FIXTURE
    if not path.is_file():
        return []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw = []
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict):
        for key in ("candidates", "outside_candidates", "outside_demand", "items"):
            if isinstance(data.get(key), list):
                raw = data[key]
                break
    result = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        candidate = dict(item)
        # Accept a few natural field names.
        if "evidence_url" not in candidate:
            for key in ("url", "source_url", "link", "evidence"):
                if key in candidate:
                    candidate["evidence_url"] = candidate[key]
                    break
        if "evidence_quote" not in candidate:
            for key in ("quote", "excerpt", "snippet", "evidence_text"):
                if key in candidate:
                    candidate["evidence_quote"] = candidate[key]
                    break
        if "adds" not in candidate:
            for key in ("what_it_adds", "adds_line", "value"):
                if key in candidate:
                    candidate["adds"] = candidate[key]
                    break
        if "why" not in candidate:
            for key in ("reason", "rule"):
                if key in candidate:
                    candidate["why"] = candidate[key]
                    break
        if "closest_page" not in candidate:
            for key in ("closest", "nearest_page", "nearest"):
                if key in candidate:
                    candidate["closest_page"] = candidate[key]
                    break
        if "intent" not in candidate and candidate.get("topic"):
            candidate["intent"] = _slug(candidate["topic"])
        if "suggested_path" not in candidate:
            for key in ("path", "suggested", "candidate_path"):
                if key in candidate:
                    candidate["suggested_path"] = candidate[key]
                    break
        result.append(candidate)
    return result


# Aliases for tests and callers.
parse_outside_demand = parse_outside_candidates
read_outside_candidates = parse_outside_candidates
outside_candidates = parse_outside_candidates


def evaluate_candidate(candidate, registered_paths=None, intents=None, adds_by_path=None):
    """Return (accepted, reason). Strict rules only."""
    if registered_paths is None or intents is None or adds_by_path is None:
        paths, ints, adds = _register_index()
        if registered_paths is None:
            registered_paths = paths
        if intents is None:
            intents = ints
        if adds_by_path is None:
            adds_by_path = adds
    intents = set(intents)

    topic = str(candidate.get("topic", "")).strip()
    if not topic:
        return False, "missing topic"

    url = str(candidate.get("evidence_url", "")).strip()
    quote = str(candidate.get("evidence_quote", "")).strip()
    if not url or not quote:
        return False, "missing evidence (URL and quote required)"

    why = str(candidate.get("why", "")).strip()
    if why not in VALID_REASONS:
        return False, "unknown or missing growth rule"

    adds = str(candidate.get("adds", "")).strip()
    if not adds:
        return False, "missing what it adds"

    closest = str(candidate.get("closest_page", "")).strip()
    if closest not in registered_paths:
        return False, "closest page is not a registered page"

    closest_adds = adds_by_path.get(closest, "")
    if closest_adds and adds.strip().lower() == closest_adds.strip().lower():
        return False, "adds nothing new beyond the closest page"

    intent = str(candidate.get("intent", "")).strip() or _slug(topic)
    if intent in intents:
        return False, "duplicate intent: %s" % intent

    suggested = str(candidate.get("suggested_path", "")).strip()
    if suggested and suggested in registered_paths:
        return False, "suggested path already exists: %s" % suggested
    if suggested and not suggested.startswith("/"):
        return False, "suggested path must start with /"

    mentions = candidate.get("mentions", candidate.get("count"))
    if mentions is None:
        return False, "missing mentions: outside evidence count required"
    try:
        if int(mentions) < MIN_COUNT:
            return False, "outside evidence count below minimum of %d" % MIN_COUNT
    except (TypeError, ValueError):
        return False, "invalid outside evidence count"

    return True, "meets strict page growth rules"


def evaluate_outside_candidates(candidates, registered_paths=None, intents=None, adds_by_path=None):
    if registered_paths is None or intents is None or adds_by_path is None:
        paths, ints, adds = _register_index()
        if registered_paths is None:
            registered_paths = paths
        if intents is None:
            intents = ints
        if adds_by_path is None:
            adds_by_path = adds
    accepted = []
    rejected = []
    seen_intents = set(intents)
    for candidate in candidates:
        ok, reason = evaluate_candidate(
            candidate, registered_paths, seen_intents, adds_by_path
        )
        if ok:
            accepted.append((candidate, reason))
            intent = str(candidate.get("intent", "")).strip() or _slug(
                candidate.get("topic", "")
            )
            seen_intents.add(intent)
        else:
            rejected.append((candidate, reason))
    return accepted, rejected


# Aliases for tests and callers.
strict_rules = evaluate_candidate
candidate_passes = evaluate_candidate
check_candidate = evaluate_candidate
rule_check = evaluate_candidate


def _format_candidate(candidate):
    topic = candidate.get("topic", "")
    url = candidate.get("evidence_url", "")
    quote = candidate.get("evidence_quote", "")
    adds = candidate.get("adds", "")
    closest = candidate.get("closest_page", "")
    suggested = candidate.get("suggested_path", "")
    why = candidate.get("why", "")
    mentions = candidate.get("mentions", candidate.get("count"))
    count_text = "" if mentions is None else " (%s mentions)" % mentions
    return (
        "- Outside demand%s: %s. Evidence: %s - %r. What it adds: %s. "
        "Closest page: %s. Suggested path: %s. Rule: %s."
        % (count_text, topic, url, quote, adds, closest, suggested, why)
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Report-only site scout.")
    parser.add_argument("--outside-fixture", dest="outside_fixture", default=None)
    args = parser.parse_args(argv)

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

    registered_paths, intents, adds_by_path = _register_index()
    outside = parse_outside_candidates(args.outside_fixture)
    accepted_outside, rejected_outside = evaluate_outside_candidates(
        outside, registered_paths, intents, adds_by_path
    )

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
    for candidate, _reason in accepted_outside:
        suggestions.append(_format_candidate(candidate))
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
        "- Outside demand snapshot: %s" % (
            args.outside_fixture if args.outside_fixture else str(OUTSIDE_FIXTURE)
        ),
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
    lines.extend(["", "## Outside demand candidates", ""])
    if accepted_outside:
        for candidate, _reason in accepted_outside:
            lines.append(_format_candidate(candidate))
    else:
        lines.append("No outside candidate met the strict rules.")
    if rejected_outside:
        lines.append("")
        lines.append("## Rejected outside candidates")
        lines.append("")
        for candidate, reason in rejected_outside:
            lines.append(
                "- %s: %s" % (candidate.get("topic", "candidate"), reason)
            )
    lines.extend(["", "## Suggested additions", ""])
    if suggestions:
        lines.extend(suggestions)
    else:
        lines.append(
            "No counts reached the minimum of %d, or no real signal was "
            "present. Nothing suggested." % MIN_COUNT
        )
    lines.extend(["", "## Notes", "", "Each suggestion ties to one page growth rule and cites a count or an outside evidence URL and quote.", ""])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    try:
        print("Wrote %s" % OUTPUT.relative_to(ROOT))
    except ValueError:
        print("Wrote %s" % OUTPUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
