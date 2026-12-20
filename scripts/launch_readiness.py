#!/usr/bin/env python3
"""Check the launch steps from outside and keep one GitHub issue in step.

Run from `.github/workflows/launch-readiness.yml` every day at 15:37 UTC or
by hand:

    python scripts/launch_readiness.py

The script checks the live site over HTTP and DNS, reads the owner key and
mail sender settings only to report set or not set, checks the database
through the site health path, reads the store through the owner export, and
checks the newest `store-backup.yml` run through the GitHub API.

It updates one issue titled `Launch readiness` in place. Missing settings,
API errors and timeouts never become done; a timeout is unknown.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_files import BadArguments, PlainArgumentParser

ISSUE_TITLE = "Launch readiness"
ASSIGNEE = "KingVacua"
MARKER = "<!-- launch-readiness -->"
BACKUP_WORKFLOW = "store-backup.yml"
TIMEOUT_SECONDS = 10
GITHUB_TIMEOUT_SECONDS = 20
MAX_URL_LENGTH = 2048
MAX_TOKEN_LENGTH = 4096
MAX_EMAIL_LENGTH = 254
MAX_RESPONSE_BYTES = 50_000_000
MAX_GITHUB_BYTES = 1_000_000
OWNER_TOKEN_MIN_LENGTH = 32
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

STEP_NAMES = (
    "Site answers on the base URL",
    "URL resolves in DNS",
    "Owner key on the site is long enough",
    "Store answers a read",
    "Mail sender is set",
    "Database is reachable",
    "Newest store backup run passed",
)

NEXT_STEPS = {
    "Site answers on the base URL": (
        "On Render, open Dashboard, open the vacua-site web service, click "
        "Manual Deploy, and click Deploy latest commit. Wait for the health "
        "check path /healthz to pass."
    ),
    "URL resolves in DNS": (
        "At your domain company, open DNS settings for vacuainterval.com, add "
        "or fix the CNAME record for www and the ALIAS or A record for the "
        "root to point at vacua-site.onrender.com, and save."
    ),
    "Owner key on the site is long enough": (
        "On Render, open Dashboard, open vacua-site, click Environment, add or "
        "edit VACUA_OWNER_TOKEN with 32 or more characters, and click Save "
        "Changes."
    ),
    "Store answers a read": (
        "On Render, open Dashboard, open vacua-site, click Environment, make "
        "sure DATABASE_URL is filled from vacua-waitlist, then click Manual "
        "Deploy and Deploy latest commit."
    ),
    "Mail sender is set": (
        "In Resend, open Domains and verify a sender address. On Render, open "
        "Dashboard, open vacua-site, click Environment, set "
        "VACUA_EMAIL_SENDER to that exact address, and click Save Changes."
    ),
    "Database is reachable": (
        "On Render, open Dashboard, open vacua-site, click Environment, check "
        "DATABASE_URL is filled from vacua-waitlist, then click Manual Deploy "
        "and Deploy latest commit."
    ),
    "Newest store backup run passed": (
        "On GitHub, open KingVacua/vacua-site, click Actions, click store "
        "backup, and click Run workflow. Check the repository secret "
        "VACUA_OWNER_TOKEN and variable VACUA_BASE_URL are set."
    ),
}


class ReadinessError(RuntimeError):
    """A plain readiness error that never contains a secret."""


class ConfigError(ReadinessError):
    """A readiness setting is missing or not valid."""


class GitHubError(ReadinessError):
    """A GitHub API call failed with a plain safe reason."""


class FetchResult(NamedTuple):
    outcome: str  # "response", "timeout", "error" or "too_large"
    status: int | None = None
    body: bytes = b""


class StepResult(NamedTuple):
    name: str
    state: str  # "done", "not done" or "unknown"
    detail: str
    source: str
    next_step: str = ""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_url(value) -> str:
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


def read_base_url(source) -> str:
    try:
        raw_value = source.get("VACUA_BASE_URL", "")
    except Exception:
        raise ConfigError("VACUA_BASE_URL could not be read") from None
    if raw_value is None:
        raw_value = ""
    if not isinstance(raw_value, str):
        raise ConfigError("VACUA_BASE_URL has a bad type")
    if len(raw_value) > MAX_URL_LENGTH:
        raise ConfigError("VACUA_BASE_URL is too large")
    raw = _clean_url(raw_value)
    if not raw:
        raise ConfigError("VACUA_BASE_URL is not set")
    if not valid_base_url(raw):
        raise ConfigError("VACUA_BASE_URL is not valid")
    return raw


def _read_setting(source, name: str, limit: int) -> str:
    try:
        value = source.get(name, "")
    except Exception:
        return ""
    if value is None or not isinstance(value, str):
        return ""
    if len(value) > limit:
        return ""
    return value.strip()


def owner_key_is_set(source) -> bool:
    value = _read_setting(source, "VACUA_OWNER_TOKEN", MAX_TOKEN_LENGTH)
    if len(value) < OWNER_TOKEN_MIN_LENGTH:
        return False
    if not value.isascii():
        return False
    return not any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value)


def mail_sender_is_set(source) -> bool:
    value = _read_setting(source, "VACUA_EMAIL_SENDER", MAX_EMAIL_LENGTH)
    return bool(value) and "@" in value and not any(ch.isspace() for ch in value)


def fetch(
    url: str,
    headers: dict | None = None,
    timeout: float = TIMEOUT_SECONDS,
) -> FetchResult:
    request_headers = {
        "Accept": "text/html,text/plain,application/json,*/*",
        "User-Agent": "vacua-launch-readiness/1",
    }
    if headers:
        request_headers.update(headers)
    try:
        request = urllib.request.Request(url, headers=request_headers)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = getattr(answer, "status", None)
            if isinstance(status, bool) or not isinstance(status, int):
                return FetchResult("error")
            raw = answer.read(MAX_RESPONSE_BYTES + 1)
            if not isinstance(raw, (bytes, bytearray)):
                return FetchResult("error", status)
            data = bytes(raw)
            if len(data) > MAX_RESPONSE_BYTES:
                return FetchResult("too_large", status)
            return FetchResult("response", status, data)
    except urllib.error.HTTPError as error:
        code = getattr(error, "code", None)
        if isinstance(code, bool) or not isinstance(code, int):
            return FetchResult("error")
        return FetchResult("response", code, b"")
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            return FetchResult("timeout")
        return FetchResult("error")
    except TimeoutError:
        return FetchResult("timeout")
    except (OSError, http.client.HTTPException, ValueError):
        return FetchResult("error")


def dns_lookup(host: str):
    return socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)


def _safe_fetch(http_get, url: str, headers=None, timeout=TIMEOUT_SECONDS) -> FetchResult:
    try:
        result = http_get(url, headers=headers, timeout=timeout)
    except TimeoutError:
        return FetchResult("timeout")
    except Exception:
        return FetchResult("error")
    if isinstance(result, FetchResult):
        return result
    if isinstance(result, (tuple, list)) and len(result) == 3:
        outcome, status, body = result
        if isinstance(outcome, str) and (
            status is None or (isinstance(status, int) and not isinstance(status, bool))
        ) and isinstance(body, (bytes, bytearray)):
            return FetchResult(outcome, status, bytes(body))
    return FetchResult("error")


def _safe_dns(lookup, host: str) -> tuple[str, str]:
    try:
        records = lookup(host)
    except TimeoutError:
        return "unknown", "timed out"
    except socket.gaierror:
        return "not done", "no DNS record"
    except Exception:
        return "unknown", "DNS lookup failed"
    addresses = []
    try:
        for record in records or []:
            if isinstance(record, (tuple, list)) and len(record) > 4:
                sockaddr = record[4]
                if isinstance(sockaddr, (tuple, list)) and sockaddr:
                    addresses.append(str(sockaddr[0]))
    except Exception:
        return "unknown", "DNS lookup gave a bad answer"
    if addresses:
        return "done", "resolved"
    return "not done", "no address"


def _step(name: str, state: str, detail: str, source: str) -> StepResult:
    next_step = NEXT_STEPS[name] if state == "not done" else ""
    return StepResult(name, state, detail, source, next_step)


def _health_steps(base_url: str, http_get, timeout: float) -> tuple[StepResult, StepResult]:
    source = "page GET %s/healthz" % base_url
    health = _safe_fetch(http_get, base_url + "/healthz", timeout=timeout)
    if health.outcome == "timeout":
        site = _step(STEP_NAMES[0], "unknown", "timed out", source)
        database = _step(STEP_NAMES[5], "unknown", "timed out", source)
        return site, database
    if health.outcome == "too_large":
        site = _step(STEP_NAMES[0], "not done", "answer too large", source)
        return site, _step(STEP_NAMES[5], "unknown", "answer too large", source)
    if health.outcome != "response" or health.status is None:
        site = _step(STEP_NAMES[0], "not done", "no answer", source)
        return site, _step(STEP_NAMES[5], "unknown", "no answer", source)
    body = health.body.decode("utf-8", "replace").strip().lower()
    if health.status == 200 and body == "ok":
        site = _step(STEP_NAMES[0], "done", "HTTP 200 ok", source)
        database = _step(STEP_NAMES[5], "done", "health check passed", source)
        return site, database
    if health.status == 503:
        site = _step(STEP_NAMES[0], "not done", "HTTP 503", source)
        database = _step(STEP_NAMES[5], "not done", "HTTP 503", source)
        return site, database
    detail = "HTTP %s" % health.status
    site = _step(STEP_NAMES[0], "not done", detail, source)
    database = _step(STEP_NAMES[5], "unknown", detail, source)
    return site, database


def _store_step(
    base_url: str,
    source_env,
    http_get,
    timeout: float,
    owner_set: bool,
) -> StepResult:
    source = "page GET %s/owner/export" % base_url
    if not owner_set:
        return _step(STEP_NAMES[3], "unknown", "owner key is not set", source)
    token = _read_setting(source_env, "VACUA_OWNER_TOKEN", MAX_TOKEN_LENGTH)
    result = _safe_fetch(
        http_get,
        base_url + "/owner/export",
        headers={
            "Accept": "application/json",
            "Authorization": "Bearer " + token,
        },
        timeout=timeout,
    )
    if result.outcome == "timeout":
        return _step(STEP_NAMES[3], "unknown", "timed out", source)
    if result.outcome == "too_large":
        return _step(STEP_NAMES[3], "unknown", "answer too large", source)
    if result.outcome != "response" or result.status is None:
        return _step(STEP_NAMES[3], "not done", "no answer", source)
    if result.status == 200:
        try:
            document = json.loads(result.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return _step(STEP_NAMES[3], "unknown", "bad export answer", source)
        if isinstance(document, dict) and isinstance(document.get("tables"), dict):
            return _step(STEP_NAMES[3], "done", "export read", source)
        return _step(STEP_NAMES[3], "unknown", "bad export answer", source)
    if result.status in (401, 403, 404):
        return _step(STEP_NAMES[3], "not done", "HTTP %s" % result.status, source)
    if result.status == 503:
        return _step(STEP_NAMES[3], "not done", "HTTP 503", source)
    if 400 <= result.status < 500:
        return _step(STEP_NAMES[3], "not done", "HTTP %s" % result.status, source)
    return _step(STEP_NAMES[3], "unknown", "HTTP %s" % result.status, source)


def _backup_step(github) -> StepResult:
    source = "run %s on GitHub Actions" % BACKUP_WORKFLOW
    run = github.latest_backup_run()
    if run is None:
        return _step(STEP_NAMES[6], "not done", "no run yet", source)
    if not isinstance(run, dict):
        raise GitHubError("GitHub API gave a bad workflow run answer")
    status = str(run.get("status", "")).strip().lower()
    conclusion = str(run.get("conclusion") or "").strip().lower()
    number = run.get("run_number")
    if isinstance(number, bool) or not isinstance(number, int):
        number = run.get("id")
    label = (
        "run %s #%s" % (BACKUP_WORKFLOW, number)
        if isinstance(number, int) and not isinstance(number, bool)
        else source
    )
    html_url = run.get("html_url")
    if isinstance(html_url, str) and html_url.startswith(("https://", "http://")):
        label = "%s (%s)" % (label, html_url)
    if status == "completed":
        if conclusion == "success":
            return _step(STEP_NAMES[6], "done", "latest run passed", label)
        detail = "latest run %s" % (conclusion or "did not pass")
        return _step(STEP_NAMES[6], "not done", detail, label)
    return _step(STEP_NAMES[6], "unknown", "latest run is %s" % (status or "open"), label)


def collect_steps(
    env,
    base_url: str,
    http_get=fetch,
    dns_lookup=dns_lookup,
    github=None,
    timeout: float = TIMEOUT_SECONDS,
) -> list[StepResult]:
    if github is None:
        raise ConfigError("GitHub issue settings are not set")
    host = urlsplit(base_url).hostname or ""
    site, database = _health_steps(base_url, http_get, timeout)
    dns_state, dns_detail = _safe_dns(dns_lookup, host)
    dns_step = _step(
        STEP_NAMES[1], dns_state, dns_detail, "DNS lookup for %s" % host
    )
    owner_set = owner_key_is_set(env)
    owner_step = _step(
        STEP_NAMES[2],
        "done" if owner_set else "not done",
        "set" if owner_set else "not set",
        "setting VACUA_OWNER_TOKEN",
    )
    store_step = _store_step(base_url, env, http_get, timeout, owner_set)
    sender_set = mail_sender_is_set(env)
    mail_step = _step(
        STEP_NAMES[4],
        "done" if sender_set else "not done",
        "set" if sender_set else "not set",
        "setting VACUA_EMAIL_SENDER",
    )
    backup_step = _backup_step(github)
    return [
        site,
        dns_step,
        owner_step,
        store_step,
        mail_step,
        database,
        backup_step,
    ]


def _clean_cell(value) -> str:
    text = " ".join(str(value).split())
    return text.replace("|", "/")


def issue_body(results: list[StepResult], time_text: str) -> str:
    lines = [
        MARKER,
        "Updated: %s" % time_text,
        "",
        "| Step | State | Detail | Checked from |",
        "| --- | --- | --- | --- |",
    ]
    for result in results:
        lines.append(
            "| %s | %s | %s | %s |"
            % (
                _clean_cell(result.name),
                _clean_cell(result.state),
                _clean_cell(result.detail),
                _clean_cell(result.source),
            )
        )
    next_steps = [result for result in results if result.state == "not done"]
    if next_steps:
        lines.append("")
        for result in next_steps:
            lines.append(
                "Next step: %s - %s"
                % (_clean_cell(result.name), _clean_cell(result.next_step))
            )
    return "\n".join(lines) + "\n"


def _read_body(response) -> bytes:
    try:
        raw = response.read(MAX_GITHUB_BYTES + 1)
    except TypeError:
        raw = response.read()
    if not isinstance(raw, (bytes, bytearray)):
        raise GitHubError("GitHub API gave a bad answer")
    data = bytes(raw)
    if len(data) > MAX_GITHUB_BYTES:
        raise GitHubError("GitHub API answer was too large")
    return data


def _valid_token(value) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or len(text) > MAX_TOKEN_LENGTH:
        return False
    return text.isascii() and not any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text
    )


class GitHub:
    """Small standard-library GitHub client that never prints its token."""

    def __init__(
        self,
        repository: str,
        token: str,
        api_url: str = "https://api.github.com",
    ):
        if not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository):
            raise GitHubError("GitHub repository is not valid")
        if not _valid_token(token):
            raise GitHubError("GitHub token is not valid")
        if not valid_base_url(api_url):
            raise GitHubError("GitHub API URL is not valid")
        self.repository = repository
        self.token = token
        self.api_url = api_url.rstrip("/")

    def _request(self, method: str, path: str, payload=None):
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "vacua-launch-readiness/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            request = urllib.request.Request(
                self.api_url + path, data=data, headers=headers, method=method
            )
            with urllib.request.urlopen(
                request, timeout=GITHUB_TIMEOUT_SECONDS
            ) as answer:
                status = getattr(answer, "status", 200)
                if isinstance(status, bool) or not isinstance(status, int):
                    raise GitHubError("GitHub API gave a bad answer")
                if status < 200 or status >= 300:
                    raise GitHubError("GitHub API answered HTTP %s" % status)
                raw = _read_body(answer)
        except GitHubError:
            raise
        except urllib.error.HTTPError as error:
            code = getattr(error, "code", None)
            if isinstance(code, bool) or not isinstance(code, int):
                raise GitHubError("GitHub API gave a bad answer") from None
            raise GitHubError("GitHub API answered HTTP %s" % code) from None
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise GitHubError("GitHub API timed out") from None
            raise GitHubError("GitHub API did not answer") from None
        except TimeoutError:
            raise GitHubError("GitHub API timed out") from None
        except (OSError, http.client.HTTPException):
            raise GitHubError("GitHub API did not answer") from None
        except Exception:
            raise GitHubError("GitHub API failed") from None
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise GitHubError("GitHub API gave a bad answer") from None
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            raise GitHubError("GitHub API gave a bad answer") from None

    def find_issue(self, title: str) -> dict | None:
        items = self._request(
            "GET",
            "/repos/%s/issues?state=all&per_page=100" % self.repository,
        )
        if not isinstance(items, list):
            raise GitHubError("GitHub issue call answered a bad issue list")
        found = []
        for item in items:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            if str(item.get("title", "")) != title:
                continue
            number = item.get("number")
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                raise GitHubError("GitHub issue call answered a bad issue number")
            found.append(item)
        found.sort(key=lambda item: item["number"])
        return found[0] if found else None

    def create_issue(self, title: str, body: str) -> dict:
        created = self._request(
            "POST",
            "/repos/%s/issues" % self.repository,
            {"title": title, "body": body, "assignees": [ASSIGNEE]},
        )
        if not isinstance(created, dict):
            raise GitHubError("GitHub issue could not be created")
        number = created.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            raise GitHubError("GitHub issue could not be created")
        return created

    def update_issue(self, number: int, body: str) -> dict:
        updated = self._request(
            "PATCH",
            "/repos/%s/issues/%s" % (self.repository, number),
            {"body": body},
        )
        if not isinstance(updated, dict):
            raise GitHubError("GitHub issue could not be updated")
        updated_number = updated.get("number")
        if (
            isinstance(updated_number, bool)
            or not isinstance(updated_number, int)
            or updated_number != number
        ):
            raise GitHubError("GitHub issue could not be updated")
        return updated

    def latest_backup_run(self) -> dict | None:
        data = self._request(
            "GET",
            "/repos/%s/actions/workflows/%s/runs?per_page=1"
            % (self.repository, BACKUP_WORKFLOW),
        )
        if not isinstance(data, dict):
            raise GitHubError("GitHub API gave a bad workflow run answer")
        runs = data.get("workflow_runs")
        if not isinstance(runs, list):
            raise GitHubError("GitHub API gave a bad workflow run answer")
        if not runs:
            return None
        run = runs[0]
        if not isinstance(run, dict):
            raise GitHubError("GitHub API gave a bad workflow run answer")
        return run


def _github_from_env(source) -> GitHub:
    repository = _read_setting(source, "GITHUB_REPOSITORY", 200)
    gh_token = _read_setting(source, "GH_TOKEN", MAX_TOKEN_LENGTH)
    github_token = _read_setting(source, "GITHUB_TOKEN", MAX_TOKEN_LENGTH)
    token = gh_token or github_token
    if not repository and not token:
        raise ConfigError("GitHub issue settings are not set")
    if not REPOSITORY_RE.fullmatch(repository or ""):
        raise ConfigError("GitHub repository is not valid")
    if not _valid_token(token):
        raise ConfigError("GitHub token is not valid")
    api_url = _read_setting(source, "GITHUB_API_URL", MAX_URL_LENGTH)
    api_url = api_url or "https://api.github.com"
    if not valid_base_url(api_url):
        raise ConfigError("GitHub API URL is not valid")
    return GitHub(repository, token, api_url=api_url)


def _issue_number(item, action: str) -> int:
    if not isinstance(item, dict):
        raise GitHubError("GitHub issue could not be %s" % action)
    number = item.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise GitHubError("GitHub issue could not be %s" % action)
    return number


def _safe_steps(env, base_url, http_get, dns_lookup, github, timeout) -> list[StepResult]:
    return collect_steps(
        env,
        base_url,
        http_get=http_get,
        dns_lookup=dns_lookup,
        github=github,
        timeout=timeout,
    )


def run(
    env=None,
    out=print,
    http_get=fetch,
    dns_lookup=dns_lookup,
    github=None,
    timeout: float = TIMEOUT_SECONDS,
    now=None,
) -> int:
    source = os.environ if env is None else env
    try:
        base_url = read_base_url(source)
    except ConfigError as error:
        out("Error: %s. No readiness check was made and no issue was updated." % error)
        return 1
    try:
        client = github if github is not None else _github_from_env(source)
    except (ConfigError, GitHubError) as error:
        out("Error: %s. No readiness check was made and no issue was updated." % error)
        return 1
    if client is None:
        out("Error: GitHub issue settings are not set. No readiness check was made and no issue was updated.")
        return 1
    try:
        results = _safe_steps(source, base_url, http_get, dns_lookup, client, timeout)
    except GitHubError as error:
        out("Error: %s. No readiness issue was updated." % error)
        return 1
    except Exception:
        out("Error: readiness check failed. No readiness issue was updated.")
        return 1
    time_text = (utc_now if now is None else now)()
    body = issue_body(results, time_text)
    try:
        existing = client.find_issue(ISSUE_TITLE)
        if existing is None:
            created = client.create_issue(ISSUE_TITLE, body)
            number = _issue_number(created, "created")
            action = "Opened"
        else:
            number = _issue_number(existing, "found")
            updated = client.update_issue(number, body)
            _issue_number(updated, "updated")
            action = "Updated"
    except (GitHubError, ReadinessError) as error:
        out("Error: %s. No readiness issue was updated." % error)
        return 1
    done = sum(1 for item in results if item.state == "done")
    not_done = sum(1 for item in results if item.state == "not done")
    unknown = sum(1 for item in results if item.state == "unknown")
    out(
        "%s issue #%d: %d done, %d not done, %d unknown."
        % (action, number, done, not_done, unknown)
    )
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Update the Launch readiness GitHub issue from outside checks."
    )
    try:
        parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    try:
        return run(out=out)
    except Exception:
        out("Error: launch readiness failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
