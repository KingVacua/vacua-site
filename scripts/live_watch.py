#!/usr/bin/env python3
"""Watch the live site and keep one GitHub issue in step.

Run every 15 minutes from `.github/workflows/live-watch.yml`, or by hand:

    python scripts/live_watch.py

The site address comes from `VACUA_BASE_URL`. If that is empty, the script
reads the address named with `VACUA_BASE_URL` in `LAUNCH.md`. With no address,
the script prints one plain line and stops without an issue.

The script checks `/healthz` twice, 30 seconds apart. When it answers, the
script fetches the main public pages once each and checks for a 200 answer. A
failed page is checked once more before it opens an issue. It opens one issue
assigned to KingVacua, adds no second one while an issue is open, and closes
the issue with a one-line note when the site answers again.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
LAUNCH_PATH = ROOT / "LAUNCH.md"
ISSUE_TITLE = "Site did not answer 2 times in a row"
PAGE_ISSUE_PREFIX = "Site page did not answer:"
ASSIGNEE = "KingVacua"
CHECK_SECONDS = 30
TIMEOUT_SECONDS = 10
PUBLIC_PATHS = (
    "/",
    "/universe",
    "/novel",
    "/game",
    "/workforce",
    "/services",
    "/services/sample",
    "/sample-report",
    "/privacy",
    "/contact",
    "/robots.txt",
    "/sitemap.xml",
)
URL_RE = re.compile(r"https?://[^\s`'\"<>)]+")


class GitHubError(RuntimeError):
    """The GitHub issue call did not work."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_url(value: str) -> str:
    return (value or "").strip().rstrip("/")


def valid_base_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username or parts.password or parts.query or parts.fragment:
        return False
    return parts.path in ("", "/")


def base_url_from_launch(text: str) -> str:
    """Find the site address named with VACUA_BASE_URL in LAUNCH.md."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if "VACUA_BASE_URL" not in line:
            continue
        nearby = [line]
        if index + 1 < len(lines):
            nearby.append(lines[index + 1])
        for candidate in nearby:
            match = URL_RE.search(candidate)
            if match:
                return _clean_url(match.group(0).rstrip(".,;:"))
    return ""


def read_base_url(env=None, launch_path: Path | str = LAUNCH_PATH) -> str:
    source = os.environ if env is None else env
    raw = _clean_url(source.get("VACUA_BASE_URL", ""))
    if raw:
        return raw
    try:
        text = Path(launch_path).read_text(encoding="utf-8")
    except OSError:
        return ""
    return base_url_from_launch(text)


def check_path(
    base_url: str, path: str, timeout: float = TIMEOUT_SECONDS
) -> tuple[bool, str]:
    """Return (ok, status seen) for one GET on the site."""
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,text/plain,*/*",
            "User-Agent": "vacua-live-watch/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = answer.status
            if status == 200:
                return True, "HTTP 200"
            return False, "HTTP %s" % status
    except urllib.error.HTTPError as error:
        return False, "HTTP %s" % error.code
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        return False, "no answer within %s seconds" % timeout


def check_health(base_url: str, timeout: float = TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Return (ok, status seen) for one GET /healthz."""
    return check_path(base_url, "/healthz", timeout=timeout)


def check_page(
    base_url: str, path: str, timeout: float = TIMEOUT_SECONDS
) -> tuple[bool, str]:
    """Return (ok, status seen) for one public page GET."""
    return check_path(base_url, path, timeout=timeout)


class GitHub:
    """Small GitHub issue client using only the standard library."""

    def __init__(
        self,
        repository: str,
        token: str,
        api_url: str = "https://api.github.com",
    ):
        self.repository = repository
        self.token = token
        self.api_url = api_url.rstrip("/")

    def _request(self, method: str, path: str, payload=None):
        url = self.api_url + path
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "vacua-live-watch/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            url, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
                raw = answer.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raise GitHubError("GitHub issue call answered HTTP %s" % error.code) from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
            raise GitHubError("GitHub issue call did not answer") from None

    def open_issues(
        self, title: str | None = None, prefix: str | None = None
    ) -> list[dict]:
        items = self._request(
            "GET",
            "/repos/%s/issues?state=open&per_page=100" % self.repository,
        )
        if not isinstance(items, list):
            return []
        found = []
        for item in items:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            item_title = str(item.get("title", ""))
            if title is not None and item_title != title:
                continue
            if prefix is not None and not item_title.startswith(prefix):
                continue
            found.append(item)
        return found

    def create_issue(self, body: str, title: str = ISSUE_TITLE) -> dict:
        created = self._request(
            "POST",
            "/repos/%s/issues" % self.repository,
            {
                "title": title,
                "body": body,
                "assignees": [ASSIGNEE],
            },
        )
        return created if isinstance(created, dict) else {}

    def close_issue(self, number: int, note: str) -> None:
        self._request(
            "POST",
            "/repos/%s/issues/%s/comments" % (self.repository, number),
            {"body": note},
        )
        self._request(
            "PATCH",
            "/repos/%s/issues/%s" % (self.repository, number),
            {"state": "closed"},
        )


def issue_body(base_url: str, time_text: str, statuses: tuple[str, str]) -> str:
    return "\n".join(
        (
            "The live site did not answer 2 checks in a row.",
            "",
            "Time: %s" % time_text,
            "Address: %s/healthz" % base_url.rstrip("/"),
            "Status seen:",
            "- Check 1: %s" % statuses[0],
            "- Check 2: %s" % statuses[1],
        )
    ) + "\n"


def page_issue_title(failures: list[tuple[str, str]]) -> str:
    return PAGE_ISSUE_PREFIX + " " + ", ".join(path for path, _ in failures)


def page_issue_body(
    base_url: str, time_text: str, failures: list[tuple[str, str]]
) -> str:
    lines = [
        "The live site did not answer for one or more public pages.",
        "",
        "Time: %s" % time_text,
        "Address: %s" % base_url.rstrip("/"),
        "Status seen:",
    ]
    for path, status in failures:
        lines.append("- %s: %s" % (path, status))
    return "\n".join(lines) + "\n"


def _github_from_env(source) -> GitHub | None:
    repository = (source.get("GITHUB_REPOSITORY", "") or "").strip()
    token = (
        (source.get("GH_TOKEN", "") or "").strip()
        or (source.get("GITHUB_TOKEN", "") or "").strip()
    )
    if not repository or not token:
        return None
    api_url = (source.get("GITHUB_API_URL", "") or "").strip()
    return GitHub(
        repository,
        token,
        api_url=api_url or "https://api.github.com",
    )


def run(
    env=None,
    out=print,
    sleep=time.sleep,
    health=None,
    page_check=None,
    github=None,
    interval: float = CHECK_SECONDS,
    timeout: float = TIMEOUT_SECONDS,
    launch_path: Path | str = LAUNCH_PATH,
    now=None,
) -> int:
    source = os.environ if env is None else env
    base_url = read_base_url(source, launch_path=launch_path)
    if not base_url:
        out("Site address is not set. No check was made and no issue was opened.")
        return 0
    if not valid_base_url(base_url):
        out("Site address is not valid. No check was made and no issue was opened.")
        return 1

    checker = check_health if health is None else health
    first_ok, first_status = checker(base_url, timeout=timeout)
    sleep(interval)
    second_ok, second_status = checker(base_url, timeout=timeout)

    client = github if github is not None else _github_from_env(source)
    statuses = (first_status, second_status)
    time_text = (utc_now if now is None else now)()

    if not (first_ok or second_ok):
        detail = "Site did not answer 2 times in a row at %s: %s; %s." % (
            time_text,
            first_status,
            second_status,
        )
        if client is None:
            out(detail + " No GitHub issue settings were set.")
            return 1
        try:
            open_items = client.open_issues(title=ISSUE_TITLE)
            if open_items:
                out(
                    "Site did not answer twice. Issue already open: #%s."
                    % open_items[0].get("number", "?")
                )
                return 0
            created = client.create_issue(
                issue_body(base_url, time_text, statuses)
            )
            out(
                "Site did not answer twice. Opened issue #%s."
                % created.get("number", "?")
            )
            return 0
        except GitHubError as error:
            out("FAIL: %s" % error)
            return 1

    detail = "Site answered at %s: check 1 %s, check 2 %s." % (
        time_text,
        first_status,
        second_status,
    )
    page_checker = check_page if page_check is None else page_check
    failed: list[tuple[str, str]] = []
    for path in PUBLIC_PATHS:
        ok, status = page_checker(base_url, path, timeout=timeout)
        if not ok:
            failed.append((path, status))
    if failed:
        sleep(interval)
        confirmed: list[tuple[str, str]] = []
        for path, _first_status in failed:
            ok, status = page_checker(base_url, path, timeout=timeout)
            if not ok:
                confirmed.append((path, status))
        failed = confirmed
    page_time = (utc_now if now is None else now)()

    if client is None:
        if failed:
            out(
                "Public page did not answer: %s. No GitHub issue settings were set."
                % ", ".join(path for path, _ in failed)
            )
            return 1
        out(detail + " Public pages answered. No GitHub issue settings were set.")
        return 0

    try:
        for item in client.open_issues(title=ISSUE_TITLE):
            number = item.get("number")
            if number is None:
                continue
            client.close_issue(
                number,
                "The site answered again at %s. Closing this issue." % time_text,
            )
            out("Closed issue #%s: the site answered again." % number)

        if failed:
            open_pages = client.open_issues(prefix=PAGE_ISSUE_PREFIX)
            if open_pages:
                out(
                    "Public page issue already open: #%s."
                    % open_pages[0].get("number", "?")
                )
                return 0
            created = client.create_issue(
                page_issue_body(base_url, page_time, failed),
                title=page_issue_title(failed),
            )
            out(
                "Public page did not answer: %s. Opened issue #%s."
                % (
                    ", ".join(path for path, _ in failed),
                    created.get("number", "?"),
                )
            )
            return 0

        open_pages = client.open_issues(prefix=PAGE_ISSUE_PREFIX)
        if open_pages:
            for item in open_pages:
                number = item.get("number")
                if number is None:
                    continue
                client.close_issue(
                    number,
                    "The site answered for all public pages again at %s. Closing this issue."
                    % page_time,
                )
                out("Closed issue #%s: all public pages answered again." % number)
            return 0
        out(detail + " Public pages answered. No open issue to close.")
        return 0
    except GitHubError as error:
        out("FAIL: %s" % error)
        return 1


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(
        description="Watch the live site and keep one GitHub issue in step."
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="site address; default comes from VACUA_BASE_URL or LAUNCH.md",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=CHECK_SECONDS,
        help="seconds between the two checks (default: 30)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=TIMEOUT_SECONDS,
        help="seconds to wait for one answer (default: 10)",
    )
    parser.add_argument(
        "--launch",
        default=str(LAUNCH_PATH),
        help="path to LAUNCH.md for the fallback site address",
    )
    args = parser.parse_args(argv)
    env = dict(os.environ)
    if args.base_url is not None:
        env["VACUA_BASE_URL"] = args.base_url
    return run(
        env=env,
        out=out,
        interval=args.interval,
        timeout=args.timeout,
        launch_path=Path(args.launch),
    )


if __name__ == "__main__":
    sys.exit(main())
