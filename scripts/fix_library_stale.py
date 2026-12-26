#!/usr/bin/env python3
"""Fail when the site fix library copy is behind the notes by more than one day.

Reads the notes file (normally fetched from KingVacua/pre-push-audit main) and
app/data/ci_fixes_state.json. The state file holds the copy date and its rule
ids. When the copy falls more than one day behind, this check prints a FAIL
line and exits 1. With --report it opens or updates one issue in this repo
titled "Fix library behind the notes", and closes that issue again when the
copy matches the notes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date as Date
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import build_ci_fixes as builder  # noqa: E402

ISSUE_TITLE = "Fix library behind the notes"
MARKER = "<!-- fix-library-behind -->"
ASSIGNEE = "KingVacua"
TIMEOUT = 20
MAX_BODY = 8000


class CheckError(RuntimeError):
    """The check input is missing or not valid."""


class GitHubError(RuntimeError):
    """The GitHub issue call did not work."""


class GitHubClient:
    """Small issue client with the built-in token."""

    def __init__(self, token: str, repository: str, api_url: str = "https://api.github.com"):
        self.token = token
        self.repository = repository
        self.api_url = api_url.rstrip("/")

    def _call(self, method: str, path: str, payload=None):
        url = "%s/repos/%s%s" % (self.api_url, self.repository, path)
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "vacua-fix-library-stale/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
                raw = answer.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raise GitHubError("GitHub issue call answered HTTP %s" % error.code) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise GitHubError("GitHub issue call did not answer") from None

    def open_issues(self) -> list[dict]:
        items = self._call("GET", "/issues?state=open&per_page=100")
        if not isinstance(items, list):
            return []
        found = []
        for item in items:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            body = str(item.get("body") or "")
            if item.get("title") == ISSUE_TITLE and MARKER in body:
                found.append(item)
        return found

    def create_issue(self, body: str) -> dict:
        return self._call(
            "POST",
            "/issues",
            {"title": ISSUE_TITLE, "body": body, "assignees": [ASSIGNEE]},
        )

    def update_issue(self, number: int, body: str) -> dict:
        return self._call("PATCH", "/issues/%s" % number, {"body": body})

    def comment_and_close(self, number: int, text: str) -> None:
        self._call("POST", "/issues/%s/comments" % number, {"body": text})
        self._call("PATCH", "/issues/%s" % number, {"state": "closed"})


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _parse_date(value, label: str) -> Date:
    if not isinstance(value, str) or not builder.DATE_RE.fullmatch(value):
        raise CheckError("%s is missing or not a date" % label)
    try:
        return Date.fromisoformat(value)
    except ValueError:
        raise CheckError("%s is not a real date" % label) from None


def read_state(state_path: Path) -> dict:
    if not state_path.is_file():
        raise CheckError("the fix state file is missing: %s" % state_path.name)
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CheckError("%s is not valid JSON" % state_path.name) from None
    if not isinstance(state, dict):
        raise CheckError("%s is not a state record" % state_path.name)
    ids = state.get("rule_ids")
    if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
        raise CheckError("%s: rule_ids is missing or not a list" % state_path.name)
    _parse_date(state.get("copy_date"), "%s: copy_date" % state_path.name)
    return state


def evaluate(
    source_path: Path,
    copy_path: Path = builder.MARKDOWN,
    state_path: Path = builder.STATE,
    today: str | None = None,
) -> dict:
    """Return the plain check result. Makes no network call."""
    if not source_path.is_file():
        raise CheckError("the notes file is missing: %s" % source_path)
    today_text = today_utc() if today is None else today
    today_date = _parse_date(today_text, "today")
    source_text = source_path.read_text(encoding="utf-8")
    records = builder.parse_markdown(source_text)
    if not records:
        raise CheckError("the notes file has no rule entries")
    notes_ids = [record["id"] for record in records]
    state = read_state(state_path)
    copy_date_text = state["copy_date"]
    copy_date = Date.fromisoformat(copy_date_text)
    copy_ids = list(state["rule_ids"])
    copy_text = copy_path.read_text(encoding="utf-8") if copy_path.is_file() else ""
    content_differs = copy_text != source_text
    ids_differ = copy_ids != notes_ids
    behind = content_differs or ids_differ
    behind_days = (today_date - copy_date).days
    stale = behind and behind_days > 1
    missing = [rule_id for rule_id in notes_ids if rule_id not in set(copy_ids)]
    extra = [rule_id for rule_id in copy_ids if rule_id not in set(notes_ids)]
    return {
        "behind": behind,
        "stale": stale,
        "current": not behind,
        "behind_days": behind_days,
        "copy_date": copy_date_text,
        "copy_rule_count": len(copy_ids),
        "notes_rule_count": len(notes_ids),
        "missing": missing,
        "extra": extra,
        "content_differs": content_differs,
        "today": today_text,
    }


def issue_body(result: dict) -> str:
    missing = ", ".join(result["missing"]) or "none"
    extra = ", ".join(result["extra"]) or "none"
    lines = [
        MARKER,
        "The site copy of the fix library is behind the knowledge notes.",
        "",
        "- Copy date: %s." % result["copy_date"],
        "- Copy rules: %d." % result["copy_rule_count"],
        "- Notes rules: %d." % result["notes_rule_count"],
        "- Days behind: %d." % result["behind_days"],
        "- New rule ids in the notes: %s." % missing,
        "- Rule ids only in the copy: %s." % extra,
        "",
        "A sync pull request updates the copy, the fix JSON and the state file.",
        "This issue closes by itself when the copy matches the notes again.",
        "",
    ]
    return "\n".join(lines)


def report(result: dict, client, out=print) -> None:
    """Open or update the issue while stale, or close it when current."""
    issues = client.open_issues()
    if result["stale"]:
        body = issue_body(result)
        if issues:
            number = issues[0].get("number")
            client.update_issue(number, body)
            out("Updated issue #%s: fix library behind the notes." % number)
        else:
            created = client.create_issue(body)
            number = created.get("number") if isinstance(created, dict) else "?"
            out("Opened issue #%s: fix library behind the notes." % number)
        return
    if result["current"]:
        for item in issues:
            number = item.get("number")
            if number is None:
                continue
            client.comment_and_close(
                number,
                "The fix library copy matches the notes again. Closing this issue.",
            )
            out("Closed issue #%s: the fix library copy matches the notes." % number)


def stale_message(result: dict) -> str:
    return (
        "the fix library copy is behind the notes by %d days; copy date %s, "
        "copy rules %d, notes rules %d; new ids: %s"
        % (
            result["behind_days"],
            result["copy_date"],
            result["copy_rule_count"],
            result["notes_rule_count"],
            ", ".join(result["missing"]) or "none",
        )
    )


def main(argv: list[str] | None = None, out=print, client_factory=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="notes file to check against")
    parser.add_argument("--copy", type=Path, default=builder.MARKDOWN, help="site copy path")
    parser.add_argument("--state", type=Path, default=builder.STATE, help="copy state path")
    parser.add_argument("--today", default=None, help="today as YYYY-MM-DD (default: today UTC)")
    parser.add_argument(
        "--report",
        action="store_true",
        help="open, update or close the GitHub issue with the built-in token",
    )
    args = parser.parse_args(argv)
    try:
        result = evaluate(args.source, args.copy, args.state, args.today)
    except CheckError as error:
        out("FAIL: %s" % error)
        return 1
    if args.report:
        if client_factory is None:
            token = os.environ.get("GH_TOKEN", "") or os.environ.get("GITHUB_TOKEN", "")
            repository = os.environ.get("GITHUB_REPOSITORY", "")
            if not token or not repository:
                out("FAIL: GitHub issue settings are not set")
                return 1
            api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com")
            client_factory = lambda: GitHubClient(token, repository, api_url)
        try:
            client = client_factory()
            report(result, client, out=out)
        except GitHubError as error:
            out("FAIL: %s" % error)
            return 1
    if result["stale"]:
        out("FAIL: %s" % stale_message(result))
        return 1
    if result["behind"]:
        out(
            "Waiting: the fix library copy is behind the notes by %d day(s). "
            "The one-day grace keeps the daily run green while sync lands."
            % result["behind_days"]
        )
        return 0
    out(
        "PASS: the fix library copy matches the notes (%d rules, copy date %s)."
        % (result["notes_rule_count"], result["copy_date"])
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
