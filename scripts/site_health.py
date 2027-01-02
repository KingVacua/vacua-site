#!/usr/bin/env python3
"""Check that the closed site answers as designed and announce real breaks.

Run every 15 minutes from `.github/workflows/site-health.yml`, or by hand:

    python3 scripts/site_health.py

The site address comes from `VACUA_BASE_URL`. If that is empty, the script
prints `Waiting: no site address yet.` and exits 0. It makes no network call
and does not open, close or change any issue.

While the site is closed on purpose, `/healthz` must answer HTTP 200 and every
route in `CLOSED_ROUTES` must answer HTTP 503 with the construction body. Each
route must answer within the response time budget. A closed 503 with the
construction body is the expected closed design and never counts as a break.

A network error is retried once and the retry is logged. A real failure opens
one issue titled `site health: <what broke>` assigned to KingVacua. No second
issue opens while a `site health:` issue is open. When the next run is green,
that issue closes with a one-line note.
"""
from __future__ import annotations

import http.client
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_files import BadArguments, PlainArgumentParser
import live_watch

ISSUE_PREFIX = "site health:"
HEALTH_PATH = "/healthz"
HEALTH_CODE = 200
CLOSED_CODE = 503
CONSTRUCTION_MARKER = "under construction"
WAITING_LINE = "Waiting: no site address yet."
TIMEOUT_SECONDS = 10
RESPONSE_BUDGET_SECONDS = 3.0
RETRY_SECONDS = 1.0
MAX_BODY_BYTES = 200_000
USER_AGENT = "vacua-site-health/1"
CLOSED_ROUTES = (
    "/services",
    "/pricing",
    "/report",
    "/pack",
    "/join",
    "/owner",
    "/invoice/VAC-2026-0001",
    "/status/example-key",
    "/fixes",
    "/robots.txt",
    "/sitemap.xml",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_path(
    base_url: str, path: str, timeout: float = TIMEOUT_SECONDS
) -> tuple[int | None, str, float, str | None]:
    """Return (status, body, seconds, error) for one GET on the site."""
    url = base_url.rstrip("/") + path
    headers = {"Accept": "text/html,text/plain,*/*", "User-Agent": USER_AGENT}
    started = time.monotonic()
    try:
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = getattr(answer, "status", None)
            if isinstance(status, bool) or not isinstance(status, int):
                return None, "", time.monotonic() - started, "bad HTTP answer"
            body = answer.read(MAX_BODY_BYTES + 1)
            seconds = time.monotonic() - started
            return status, bytes(body).decode("utf-8", "replace"), seconds, None
    except urllib.error.HTTPError as error:
        status = getattr(error, "code", None)
        if isinstance(status, bool) or not isinstance(status, int):
            return None, "", time.monotonic() - started, "bad HTTP answer"
        try:
            body = error.read(MAX_BODY_BYTES + 1)
        except Exception:
            body = b""
        seconds = time.monotonic() - started
        return status, bytes(body).decode("utf-8", "replace"), seconds, None
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        http.client.HTTPException,
        ValueError,
        TypeError,
    ):
        return (
            None,
            "",
            time.monotonic() - started,
            "no answer within %s seconds" % timeout,
        )


def _code_word(status: int | None) -> str:
    return "HTTP %s" % status if status is not None else "no HTTP code"


def _check_one(
    base_url: str,
    path: str,
    wanted: int,
    closed_route: bool,
    fetch,
    out,
    sleep,
    timeout: float,
    budget: float,
) -> dict:
    status = None
    body = ""
    seconds = 0.0
    error = None
    for attempt in (1, 2):
        status, body, seconds, error = fetch(base_url, path, timeout=timeout)
        if error is None:
            break
        if attempt == 1:
            out("RETRY GET %s: %s. Retrying once." % (path, error))
            sleep(RETRY_SECONDS)
    time_text = utc_now()
    result = {
        "path": path,
        "wanted": _code_word(wanted),
        "got": _code_word(status),
        "seconds": seconds,
        "time": time_text,
        "ok": False,
        "title_part": "",
        "detail": "",
    }
    if error is not None:
        title = "%s gave no answer after one retry (wanted %s)" % (
            path,
            wanted,
        )
        detail = "No HTTP code after one retry (wanted %s): %s." % (
            _code_word(wanted),
            error,
        )
        out(
            "FAIL GET %s: %s (wanted %s) in %.3fs"
            % (path, detail, wanted, seconds)
        )
        result["title_part"] = title
        result["detail"] = detail
        return result
    if status != wanted:
        title = "%s answered %s (wanted %s)" % (
            path,
            _code_word(status),
            wanted,
        )
        detail = "Answer: %s, wanted %s." % (_code_word(status), _code_word(wanted))
        out(
            "FAIL GET %s: %s (wanted %s) in %.3fs"
            % (path, _code_word(status), wanted, seconds)
        )
        result["title_part"] = title
        result["detail"] = detail
        return result
    if closed_route and CONSTRUCTION_MARKER not in body.lower():
        title = "%s answered %s without the construction body (wanted %s with the construction body)" % (
            path,
            _code_word(status),
            wanted,
        )
        detail = "Answer: %s, wanted %s with the construction body." % (
            _code_word(status),
            _code_word(wanted),
        )
        out(
            "FAIL GET %s: %s without the construction body (wanted %s) in %.3fs"
            % (path, _code_word(status), wanted, seconds)
        )
        result["title_part"] = title
        result["detail"] = detail
        return result
    if seconds > budget:
        title = "%s took %.2fs (budget %.1fs)" % (path, seconds, budget)
        detail = "Answer: %s, wanted %s. Response took %.3fs, over the %.1fs budget." % (
            _code_word(status),
            _code_word(wanted),
            seconds,
            budget,
        )
        out(
            "FAIL GET %s: %s (wanted %s) in %.3fs, over the %.1fs budget"
            % (path, _code_word(status), wanted, seconds, budget)
        )
        result["title_part"] = title
        result["detail"] = detail
        return result
    out(
        "PASS GET %s: %s (wanted %s) in %.3fs"
        % (path, _code_word(status), wanted, seconds)
    )
    result["ok"] = True
    return result


def issue_title(failures: list[dict]) -> str:
    first = failures[0]["title_part"]
    if len(failures) == 1:
        return ISSUE_PREFIX + " " + first
    return ISSUE_PREFIX + " " + first + " and %d more" % (len(failures) - 1)


def issue_body(base_url: str, failures: list[dict], time_text: str) -> str:
    lines = [
        "The closed site health check found a real break.",
        "A closed route that answers HTTP 503 with the construction body is the closed design and is not a break.",
        "",
        "Address: %s" % base_url.rstrip("/"),
        "Time: %s" % time_text,
        "Failures:",
    ]
    for item in failures:
        lines.extend(
            (
                "- Route: %s" % item["path"],
                "  Code got: %s" % item["got"],
                "  Code wanted: %s" % item["wanted"],
                "  Time: %s" % item["time"],
                "  Detail: %s" % item["detail"],
            )
        )
    return "\n".join(lines) + "\n"


def run(
    env=None,
    out=print,
    sleep=time.sleep,
    fetch=None,
    github=None,
    now=None,
    timeout: float = TIMEOUT_SECONDS,
    budget: float = RESPONSE_BUDGET_SECONDS,
) -> int:
    source = os.environ if env is None else env
    try:
        base_url = live_watch.read_base_url(source)
    except live_watch.ConfigError as error:
        out("Error: %s. No check was made and no issue was opened." % error)
        return 1
    if not base_url:
        out(WAITING_LINE)
        return 0
    if not live_watch.valid_base_url(base_url):
        out("Error: site address is not valid. No check was made and no issue was opened.")
        return 1
    client = github
    if client is None:
        try:
            client = live_watch._github_from_env(source)
        except (live_watch.ConfigError, live_watch.GitHubError):
            client = None
    fetch = fetch_path if fetch is None else fetch
    now = utc_now if now is None else now
    results = [
        _check_one(
            base_url,
            HEALTH_PATH,
            HEALTH_CODE,
            False,
            fetch,
            out,
            sleep,
            timeout,
            budget,
        )
    ]
    for path in CLOSED_ROUTES:
        results.append(
            _check_one(
                base_url,
                path,
                CLOSED_CODE,
                True,
                fetch,
                out,
                sleep,
                timeout,
                budget,
            )
        )
    failures = [item for item in results if not item["ok"]]
    time_text = now()
    if failures:
        if client is None:
            out("FAIL: closed site health check failed. No GitHub issue settings were set.")
            return 1
        try:
            open_items = client.open_issues(prefix=ISSUE_PREFIX)
            if open_items:
                out(
                    "Closed site health check failed. Issue already open: #%s."
                    % live_watch._issue_number(open_items[0])
                )
                return 1
            created = client.create_issue(
                issue_body(base_url, failures, time_text),
                title=issue_title(failures),
            )
            out(
                "Closed site health check failed. Opened issue #%s."
                % live_watch._issue_number(created)
            )
            return 1
        except live_watch.GitHubError as error:
            out("FAIL: %s" % error)
            return 1
    if client is None:
        out("Closed site health check passed. No GitHub issue settings were set.")
        return 1
    try:
        open_items = client.open_issues(prefix=ISSUE_PREFIX)
        if not open_items:
            out("Closed site health check passed. No open issue to close.")
            return 0
        for item in open_items:
            number = live_watch._issue_number(item)
            client.close_issue(
                number,
                "The closed site health check passed at %s. Closing this issue."
                % time_text,
            )
            out("Closed issue #%s: closed site health check passed." % number)
        return 0
    except live_watch.GitHubError as error:
        out("FAIL: %s" % error)
        return 1


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Check the closed site health and keep one GitHub issue in step."
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="site address; default comes from VACUA_BASE_URL",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=TIMEOUT_SECONDS,
        help="seconds to wait for one answer (default: 10)",
    )
    parser.add_argument(
        "--budget",
        type=float,
        default=RESPONSE_BUDGET_SECONDS,
        help="response time budget in seconds (default: 3.0)",
    )
    try:
        args = parser.parse_args(argv)
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    env = dict(os.environ)
    if args.base_url is not None:
        env["VACUA_BASE_URL"] = args.base_url
    try:
        return run(
            env=env,
            out=out,
            timeout=args.timeout,
            budget=args.budget,
        )
    except Exception:
        out("Error: site health check failed.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
