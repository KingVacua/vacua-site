#!/usr/bin/env python3
"""Watch the live site and keep one GitHub issue in step.

Run every 15 minutes from `.github/workflows/live-watch.yml`, or by hand:

    python scripts/live_watch.py

The site address comes from `VACUA_BASE_URL`. If that is empty, the script
prints `Waiting: no site address yet.` and exits 0. It makes no network call
and does not open, close or change any issue.

The script checks `/healthz` twice, 30 seconds apart. When it answers, the
script fetches the main public pages once each and checks for a 200 answer. A
failed page is checked once more before it opens an issue. It opens one issue
assigned to KingVacua, adds no second one while an issue is open, and closes
the issue with a one-line note when the site answers again. A failed site or
page check exits 1 even when the issue call works.
"""
from __future__ import annotations

import http.client
import json
import math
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
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_files import BadArguments, PlainArgumentParser

ISSUE_TITLE = "Site did not answer 2 times in a row"
PAGE_ISSUE_PREFIX = "Site page did not answer:"
UNDER_CONSTRUCTION_MARKER_TEXT = "under construction"
CONSTRUCTION_NOTE = "Note: site is under construction; live checks skipped."
DNS_FIX_LINE = "The domain is not pointed at the site yet, see docs/DNS.md."
ASSIGNEE = "KingVacua"
WAITING_LINE = "Waiting: no site address yet."
CHECK_SECONDS = 30
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000
MAX_URL_LENGTH = 2048
MAX_STATUS_LENGTH = 120
MAX_INTERVAL_SECONDS = 3600
MAX_TIMEOUT_SECONDS = 300
MAX_TOKEN_LENGTH = 4096
MAX_REPOSITORY_LENGTH = 200
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
PLACEHOLDER_RE = re.compile(
    r"(?i)(replace[_-]?me|change[_-]?me|placeholder|your[_-]|^<.*>$)"
)
PUBLIC_PATHS = (
    "/",
    "/universe",
    "/novel",
    "/game",
    "/services",
    "/report",
    "/pack",
    "/checks",
    "/checks/github-actions-failures",
    "/services/sample",
    "/sample-report",
    "/sample-work",
    "/faq",
    "/limits",
    "/privacy",
    "/terms",
    "/security",
    "/contact",
    "/fix",
    "/fixes",
    "/music",
    "/fix-log",
    "/fix/scheduled-workflow-never-runs",
    "/fix/scheduled-workflow-runs-at-wrong-time",
    "/fix/job-works-on-pr-but-fails-on-main",
    "/fix/write-permission-at-top-level",
    "/fix/action-not-pinned-to-full-version",
    "/fix/missing-workflow-permissions",
    "/fix/actions-billing-limit",
    "/fix/duplicate-workflow-runs",
    "/fix/render-deploy-exits",
    "/fix/deploy-health-check-fails",
    "/fix/flaky-timeout",
    "/fix/cache-restore-miss",
    "/fixes/push-to-protected-main",
    "/fixes/concurrency-cancel",
    "/fixes/missing-permission",
    "/fixes/pinned-tool-too-new",
    "/fixes/flaky-network-step",
    "/fixes/cve-strict-audit",
    "/fixes/dead-model-id",
    "/fixes/empty-table-regression",
    "/fixes/one-timeout-in-a-large-suite",
    "/fixes/leftover-node-warning",
    "/robots.txt",
    "/sitemap.xml",
)


class GitHubError(RuntimeError):
    """The GitHub issue call did not work."""


class ConfigError(RuntimeError):
    """A live watch setting is missing, has a bad type or is not valid."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_url(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().rstrip("/")


def valid_base_url(value: str) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if len(value) > MAX_URL_LENGTH:
        return False
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.query or parts.fragment:
        return False
    return parts.path in ("", "/")


def read_base_url(env=None) -> str:
    """Read VACUA_BASE_URL. An empty value returns an empty string."""
    source = os.environ if env is None else env
    try:
        raw_value = source.get("VACUA_BASE_URL", "")
    except Exception:
        raise ConfigError("site address setting could not be read") from None
    if raw_value is None:
        raw_value = ""
    if not isinstance(raw_value, str):
        raise ConfigError("site address setting has a bad type")
    if len(raw_value) > MAX_URL_LENGTH:
        raise ConfigError("site address setting is too large")
    return _clean_url(raw_value)


def check_path(
    base_url: str, path: str, timeout: float = TIMEOUT_SECONDS
) -> tuple[bool, str]:
    """Return (ok, status seen) for one GET on the site."""
    if not isinstance(base_url, str) or not isinstance(path, str):
        return False, "site check gave a bad answer"
    url = base_url.rstrip("/") + path
    try:
        headers = {
            "Accept": "text/html,text/plain,*/*",
            "User-Agent": "vacua-live-watch/1",
        }
        bypass_token = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
        if bypass_token:
            headers["X-Vacua-Bypass"] = bypass_token
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = getattr(answer, "status", None)
            if isinstance(status, bool) or not isinstance(status, int):
                return False, "site check gave a bad answer"
            if status == 200:
                return True, "HTTP 200"
            body = b""
            if status == 503:
                try:
                    body = answer.read(MAX_RESPONSE_BYTES + 1)
                except Exception:
                    body = b""
            if status == 503 and "under construction" in body.decode("utf-8", "replace").lower():
                return False, "HTTP 503 (under construction)"
            return False, "HTTP %s" % status
    except urllib.error.HTTPError as error:
        code = getattr(error, "code", None)
        if isinstance(code, bool) or not isinstance(code, int):
            return False, "site check gave a bad answer"
        body = b""
        if code == 503:
            try:
                body = error.read(MAX_RESPONSE_BYTES + 1)
            except Exception:
                body = b""
        if code == 503 and "under construction" in body.decode("utf-8", "replace").lower():
            return False, "HTTP 503 (under construction)"
        return False, "HTTP %s" % code
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        http.client.HTTPException,
        ValueError,
        TypeError,
    ):
        return False, "no answer within %s seconds" % timeout


def check_health(base_url: str, timeout: float = TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Return (ok, status seen) for one GET /healthz."""
    return check_path(base_url, "/healthz", timeout=timeout)


def check_page(
    base_url: str, path: str, timeout: float = TIMEOUT_SECONDS
) -> tuple[bool, str]:
    """Return (ok, status seen) for one public page GET."""
    return check_path(base_url, path, timeout=timeout)


def _site_under_construction(base_url: str, timeout: float = TIMEOUT_SECONDS) -> bool:
    """True when VACUA_CONSTRUCTION is on or the public home page is the construction page."""
    value = os.environ.get("VACUA_CONSTRUCTION", "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    url = base_url.rstrip("/") + "/"
    status = 0
    body = b""
    try:
        headers = {"User-Agent": "vacua-live-watch/1"}
        bypass_token = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
        if bypass_token:
            headers["X-Vacua-Bypass"] = bypass_token
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = getattr(answer, "status", 0)
            body = answer.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        status = getattr(error, "code", 0)
        try:
            body = error.read(MAX_RESPONSE_BYTES + 1)
        except Exception:
            body = b""
    except Exception:
        return False
    if status != 503:
        return False
    text = body.decode("utf-8", "replace").lower()
    return UNDER_CONSTRUCTION_MARKER_TEXT in text


def _valid_token(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or len(text) > MAX_TOKEN_LENGTH:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return False
    return not PLACEHOLDER_RE.search(text)


def _read_setting(source, name: str, limit: int) -> str:
    value = source.get(name, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ConfigError("%s has a bad type" % name)
    if len(value) > limit:
        raise ConfigError("%s is too large" % name)
    return value.strip()


def _valid_repository(value) -> bool:
    if not isinstance(value, str) or len(value) > MAX_REPOSITORY_LENGTH:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return False
    return bool(REPOSITORY_RE.fullmatch(value))


def _read_body(response) -> bytes:
    try:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    except TypeError:
        raw = response.read()
    if not isinstance(raw, (bytes, bytearray)):
        raise GitHubError("GitHub issue call gave a bad answer")
    data = bytes(raw)
    if len(data) > MAX_RESPONSE_BYTES:
        raise GitHubError("GitHub issue call answer was too large")
    return data


class GitHub:
    """Small GitHub issue client using only the standard library."""

    def __init__(
        self,
        repository: str,
        token: str,
        api_url: str = "https://api.github.com",
    ):
        if not _valid_repository(repository):
            raise GitHubError("GitHub repository is not valid")
        if not _valid_token(token):
            raise GitHubError("GitHub token is not valid")
        if not valid_base_url(api_url):
            raise GitHubError("GitHub API URL is not valid")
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
        try:
            request = urllib.request.Request(
                url, data=data, headers=headers, method=method
            )
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
                status = getattr(answer, "status", 200)
                if isinstance(status, bool) or not isinstance(status, int):
                    raise GitHubError("GitHub issue call gave a bad answer")
                if status < 200 or status >= 300:
                    raise GitHubError("GitHub issue call answered HTTP %s" % status)
                raw = _read_body(answer)
        except GitHubError:
            raise
        except urllib.error.HTTPError as error:
            code = getattr(error, "code", None)
            if isinstance(code, bool) or not isinstance(code, int):
                raise GitHubError("GitHub issue call gave a bad answer") from None
            raise GitHubError("GitHub issue call answered HTTP %s" % code) from None
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise GitHubError("GitHub issue call timed out") from None
            raise GitHubError("GitHub issue call did not answer") from None
        except TimeoutError:
            raise GitHubError("GitHub issue call timed out") from None
        except (OSError, http.client.HTTPException):
            raise GitHubError("GitHub issue call did not answer") from None
        except Exception:
            raise GitHubError("GitHub issue call failed") from None
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise GitHubError("GitHub issue call gave a bad answer") from None
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            raise GitHubError("GitHub issue call gave a bad answer") from None

    def open_issues(
        self, title: str | None = None, prefix: str | None = None
    ) -> list[dict]:
        items = self._request(
            "GET",
            "/repos/%s/issues?state=open&per_page=100" % self.repository,
        )
        if not isinstance(items, list):
            raise GitHubError("GitHub issue call answered a bad issue list")
        found = []
        for item in items:
            if not isinstance(item, dict):
                raise GitHubError("GitHub issue call answered a bad issue list")
            if "pull_request" in item:
                continue
            item_title = str(item.get("title", ""))
            if title is not None and item_title != title:
                continue
            if prefix is not None and not item_title.startswith(prefix):
                continue
            number = item.get("number")
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                raise GitHubError("GitHub issue call answered a bad issue number")
            found.append(item)
        found.sort(key=lambda item: item["number"])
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
        if not isinstance(created, dict):
            raise GitHubError("GitHub issue call answered without a number")
        number = created.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            raise GitHubError("GitHub issue call answered without a number")
        return created

    def close_issue(self, number: int, note: str) -> None:
        comment = self._request(
            "POST",
            "/repos/%s/issues/%s/comments" % (self.repository, number),
            {"body": note},
        )
        if not isinstance(comment, dict):
            raise GitHubError("GitHub issue close gave a bad answer")
        comment_id = comment.get("id")
        if (
            isinstance(comment_id, bool)
            or not isinstance(comment_id, int)
            or comment_id <= 0
        ):
            raise GitHubError("GitHub issue close gave a bad answer")
        closed = self._request(
            "PATCH",
            "/repos/%s/issues/%s" % (self.repository, number),
            {"state": "closed"},
        )
        if not isinstance(closed, dict) or closed.get("state") != "closed":
            raise GitHubError("GitHub issue close gave a bad answer")


def issue_body(base_url: str, time_text: str, statuses: tuple[str, str]) -> str:
    return "\n".join(
        (
            "The live site did not answer 2 checks in a row.",
            DNS_FIX_LINE,
            "If the domain is pointed here, the site itself did not answer.",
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


def _github_from_env(source) -> GitHub:
    repository = _read_setting(source, "GITHUB_REPOSITORY", MAX_REPOSITORY_LENGTH)
    gh_token = _read_setting(source, "GH_TOKEN", MAX_TOKEN_LENGTH)
    github_token = _read_setting(source, "GITHUB_TOKEN", MAX_TOKEN_LENGTH)
    token = gh_token or github_token
    if not repository or not token:
        raise ConfigError("No GitHub issue settings were set")
    if not _valid_repository(repository):
        raise ConfigError("GitHub repository is not valid")
    if not _valid_token(token):
        raise ConfigError("GitHub token is not valid")
    api_url = _read_setting(source, "GITHUB_API_URL", MAX_URL_LENGTH)
    api_url = api_url or "https://api.github.com"
    if not valid_base_url(api_url):
        raise ConfigError("GitHub API URL is not valid")
    return GitHub(repository, token, api_url=api_url)


def _valid_timing(value, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError("%s must be a number of seconds" % name)
    if not math.isfinite(value) or value < low or value > high:
        if name == "interval":
            raise ConfigError(
                "interval must be a number of seconds from 0 to %s" % MAX_INTERVAL_SECONDS
            )
        raise ConfigError(
            "timeout must be a number of seconds above 0 and up to %s"
            % MAX_TIMEOUT_SECONDS
        )
    return value


def _safe_check(checker, *args, **kwargs) -> tuple[bool, str]:
    try:
        result = checker(*args, **kwargs)
    except Exception:
        return False, "check failed"
    if not isinstance(result, (tuple, list)) or len(result) != 2:
        return False, "check gave a bad answer"
    ok, status = result
    if not isinstance(ok, bool):
        return False, "check gave a bad answer"
    if not isinstance(status, str) or not status.strip():
        return False, "check gave a bad answer"
    clean = " ".join(status.split())
    if len(clean) > MAX_STATUS_LENGTH:
        clean = clean[: MAX_STATUS_LENGTH - 3] + "..."
    return ok, clean


def _issue_number(item) -> int:
    if not isinstance(item, dict):
        raise GitHubError("GitHub issue call answered a bad issue number")
    number = item.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise GitHubError("GitHub issue call answered a bad issue number")
    return number


def run(
    env=None,
    out=print,
    sleep=time.sleep,
    health=None,
    page_check=None,
    github=None,
    interval: float = CHECK_SECONDS,
    timeout: float = TIMEOUT_SECONDS,
    now=None,
) -> int:
    source = os.environ if env is None else env
    try:
        base_url = read_base_url(source)
    except ConfigError as error:
        out("Error: %s. No check was made and no issue was opened." % error)
        return 1
    if not base_url:
        out(WAITING_LINE)
        return 0
    if not valid_base_url(base_url):
        out("Error: site address is not valid. No check was made and no issue was opened.")
        return 1
    if os.environ.get("VACUA_CONSTRUCTION", "").strip().lower() in ("1", "true", "yes", "on"):
        out(CONSTRUCTION_NOTE)
        return 0
    try:
        interval = _valid_timing(interval, "interval", 0, MAX_INTERVAL_SECONDS)
        timeout = _valid_timing(timeout, "timeout", 0.000001, MAX_TIMEOUT_SECONDS)
        client = github if github is not None else _github_from_env(source)
    except (ConfigError, GitHubError) as error:
        out("Error: %s. No check was made and no issue was opened." % error)
        return 1

    checker = check_health if health is None else health
    first_ok, first_status = _safe_check(checker, base_url, timeout=timeout)
    sleep(interval)
    second_ok, second_status = _safe_check(checker, base_url, timeout=timeout)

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
                    % _issue_number(open_items[0])
                )
                return 1
            created = client.create_issue(
                issue_body(base_url, time_text, statuses)
            )
            out(
                "Site did not answer twice. Opened issue #%s."
                % _issue_number(created)
            )
            return 1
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
        ok, status = _safe_check(page_checker, base_url, path, timeout=timeout)
        if not ok:
            failed.append((path, status))
    if failed:
        sleep(interval)
        confirmed: list[tuple[str, str]] = []
        for path, _first_status in failed:
            ok, status = _safe_check(page_checker, base_url, path, timeout=timeout)
            if not ok:
                confirmed.append((path, status))
        failed = confirmed
    if failed and all(
        "under construction" in status.lower() for _, status in failed
    ):
        out(CONSTRUCTION_NOTE)
        return 0
    page_time = (utc_now if now is None else now)()

    if client is None:
        if failed:
            out(
                "Public page did not answer: %s. No GitHub issue settings were set."
                % ", ".join(path for path, _ in failed)
            )
            return 1
        out(detail + " Public pages answered. No GitHub issue settings were set.")
        return 1

    try:
        for item in client.open_issues(title=ISSUE_TITLE):
            number = _issue_number(item)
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
                    % _issue_number(open_pages[0])
                )
                return 1
            created = client.create_issue(
                page_issue_body(base_url, page_time, failed),
                title=page_issue_title(failed),
            )
            out(
                "Public page did not answer: %s. Opened issue #%s."
                % (
                    ", ".join(path for path, _ in failed),
                    _issue_number(created),
                )
            )
            return 1

        open_pages = client.open_issues(prefix=PAGE_ISSUE_PREFIX)
        if open_pages:
            for item in open_pages:
                number = _issue_number(item)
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
    parser = PlainArgumentParser(
        description="Watch the live site and keep one GitHub issue in step."
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="site address; default comes from VACUA_BASE_URL",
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
            interval=args.interval,
            timeout=args.timeout,
        )
    except Exception:
        out("Error: live watch failed.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
