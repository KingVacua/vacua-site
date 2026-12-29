#!/usr/bin/env python3
"""Check the live site every day and keep one GitHub issue in step.

Usage:
    python scripts/live_site_check.py --check
    python scripts/live_site_check.py --base-url https://vacuainterval.com --check

The script fetches every page in sitemap.xml, plus the home page. It records
the status code, final URL, title, canonical link and HTML byte size. It fails
when a page is not 200, when a title or canonical tag is missing or duplicated,
when a page redirects away from its intended address, or when the HTML is over
400 KB. It also checks internal links, robots.txt and sitemap.xml.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_files import BadArguments, PlainArgumentParser

MAX_BYTES = 400 * 1024
MAX_FETCH_BYTES = 1_000_000
MAX_URL_LENGTH = 2048
MAX_TIMEOUT_SECONDS = 30
TIMEOUT_SECONDS = 20
ISSUE_TITLE = "Live site check"
ASSIGNEE = "KingVacua"
MAX_RESPONSE_BYTES = 2_000_000
MAX_TOKEN_LENGTH = 4096
MAX_REPOSITORY_LENGTH = 200
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
PLACEHOLDER_RE = re.compile(r"(?i)(replace[_-]?me|change[_-]?me|placeholder|your[_-]|^<.*>$)")


class ConfigError(RuntimeError):
    pass


class GitHubError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_base(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    if parts.path not in ("", "/"):
        return ""
    return value


def read_base_url(env=None) -> str:
    source = os.environ if env is None else env
    raw = source.get("VACUA_BASE_URL", "")
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise ConfigError("site address has a bad type")
    if len(raw) > MAX_URL_LENGTH:
        raise ConfigError("site address is too large")
    return _clean_base(raw)


def _fetch(url: str, timeout: int = TIMEOUT_SECONDS) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,text/plain,application/xml,*/*",
            "User-Agent": "vacua-live-site-check/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            raw = answer.read(MAX_FETCH_BYTES + 1)
            status = getattr(answer, "status", 200)
            final_url = answer.geturl()
            headers = dict(answer.headers.items())
    except urllib.error.HTTPError as error:
        raw = error.read(MAX_FETCH_BYTES + 1)
        status = getattr(error, "code", 0)
        final_url = getattr(error, "url", url) or url
        headers = dict(getattr(error, "headers", {}).items()) if getattr(error, "headers", None) else {}
    except Exception as error:  # pragma: no cover - network failures are reported as rows
        return {
            "status": 0,
            "final_url": url,
            "body": b"",
            "headers": {},
            "error": str(error),
        }
    if len(raw) > MAX_FETCH_BYTES:
        raw = raw[:MAX_FETCH_BYTES]
    return {
        "status": status if isinstance(status, int) else 0,
        "final_url": final_url or url,
        "body": bytes(raw),
        "headers": headers,
        "error": "",
    }


def _text(body: bytes) -> str:
    try:
        return body.decode("utf-8", "replace")
    except Exception:
        return ""


def _count_title(html: str) -> int:
    return len(re.findall(r"<title\b[^>]*>.*?</title>", html, re.I | re.S))


def _count_canonical(html: str) -> int:
    return len(
        re.findall(
            r"<link\b[^>]*\brel\s*=\s*[\"']?canonical[\"']?[^>]*>",
            html,
            re.I,
        )
    )


def _page_links(html: str, page_url: str) -> list[str]:
    hrefs = re.findall(r'<a\b[^>]*?\shref\s*=\s*"([^"]*)"', html, re.I)
    hrefs += re.findall(r"<a\b[^>]*?\shref\s*=\s*'([^']*)'", html, re.I)
    result = []
    for href in hrefs:
        href = href.strip()
        if not href or href.startswith("#") or href.startswith("mailto:") or href.startswith("tel:"):
            continue
        absolute = urljoin(page_url, href)
        result.append(absolute)
    return result


def _same_site(url: str, base_netloc: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return False
    return parts.netloc.lower() == base_netloc.lower()


def _parse_sitemap(text: str) -> list[str]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    paths = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() != "loc":
            continue
        if element.text:
            loc = element.text.strip()
            if loc:
                paths.append(urlsplit(loc).path or "/")
    return paths


def run(base_url: str, out=print, timeout: int = TIMEOUT_SECONDS, github=None) -> int:
    base_url = _clean_base(base_url)
    if not base_url:
        out("Error: site address is not valid.")
        return 1

    base_parts = urlsplit(base_url)
    base_netloc = base_parts.netloc

    # Fetch robots.txt and sitemap.xml first.
    robots = _fetch(base_url + "/robots.txt", timeout=timeout)
    sitemap = _fetch(base_url + "/sitemap.xml", timeout=timeout)

    failures: list[str] = []
    rows: list[dict] = []

    if robots["status"] != 200:
        failures.append("robots.txt returned HTTP %s" % robots["status"])
    if sitemap["status"] != 200:
        failures.append("sitemap.xml returned HTTP %s" % sitemap["status"])

    sitemap_paths = _parse_sitemap(_text(sitemap["body"])) if sitemap["status"] == 200 else []
    if sitemap["status"] == 200:
        if not sitemap_paths:
            failures.append("sitemap.xml lists no pages")
        seen = set()
        duplicates = set()
        for path in sitemap_paths:
            if path in seen:
                duplicates.add(path)
            seen.add(path)
        if duplicates:
            failures.append("sitemap.xml lists a page more than once: %s" % ", ".join(sorted(duplicates)))

    # Pages to check: sitemap paths plus home, de-duplicated.
    page_paths = []
    for path in ["/"] + sitemap_paths:
        if path not in page_paths:
            page_paths.append(path)

    internal_link_cache: dict[str, int] = {}
    external_link_count = 0

    for path in page_paths:
        result = _fetch(base_url + path, timeout=timeout)
        status = result["status"]
        final_url = result["final_url"]
        body = result["body"]
        html = _text(body)
        size = len(body)
        title_count = _count_title(html)
        canonical_count = _count_canonical(html)
        final_parts = urlsplit(final_url)
        final_path = final_parts.path or "/"
        if final_parts.query:
            final_path = final_path + "?" + final_parts.query
        redirected = final_path != path

        page_failures = []
        if status != 200:
            page_failures.append("status %s" % status)
        if title_count != 1:
            page_failures.append("title %s" % title_count)
        if canonical_count != 1:
            page_failures.append("canonical %s" % canonical_count)
        if redirected:
            page_failures.append("redirect -> %s" % final_path)
        if size > MAX_BYTES:
            page_failures.append("size %d" % size)

        rows.append(
            {
                "path": path,
                "status": status,
                "title": title_count,
                "canonical": canonical_count,
                "size": size,
                "redirect": "ok" if not redirected else final_path,
                "failures": page_failures,
            }
        )
        for item in page_failures:
            failures.append("%s: %s" % (path, item))

        # Check internal links found on this page.
        page_url = base_url + path
        for link in _page_links(html, page_url):
            if not _same_site(link, base_netloc):
                external_link_count += 1
                continue
            link_parts = urlsplit(link)
            link_path = link_parts.path or "/"
            if link_parts.query:
                link_path = link_path + "?" + link_parts.query
            if link_path in internal_link_cache:
                code = internal_link_cache[link_path]
            else:
                code = _fetch(link, timeout=timeout)["status"]
                internal_link_cache[link_path] = code
            if code >= 400:
                failures.append("%s: internal link %s returned HTTP %s" % (path, link_path, code))

    # Print the table.
    out("Live site check: %s" % base_url)
    out("Page                 Status  Title  Canonical  Bytes    Redirect")
    for row in rows:
        out(
            "%-20s %-7s %-6s %-10s %-8s %s"
            % (
                row["path"],
                row["status"],
                row["title"],
                row["canonical"],
                row["size"],
                row["redirect"],
            )
        )
    out("Internal links checked: %d" % len(internal_link_cache))
    out("External links reported only: %d" % external_link_count)
    if robots["status"] == 200:
        out("robots.txt: HTTP 200")
    else:
        out("robots.txt: HTTP %s" % robots["status"])
    if sitemap["status"] == 200:
        out("sitemap.xml: HTTP 200 (%d paths)" % len(sitemap_paths))
    else:
        out("sitemap.xml: HTTP %s" % sitemap["status"])

    if failures:
        out("FAILURES:")
        for failure in failures:
            out("- " + failure)
    else:
        out("PASS: live site check passed.")

    # Issue management.
    client = github
    if client is None:
        try:
            client = _github_from_env(os.environ)
        except ConfigError:
            client = None
    if client is not None:
        _manage_issue(client, base_url, utc_now(), failures, rows)

    return 1 if failures else 0


def _github_from_env(source) -> object:
    repository = source.get("GITHUB_REPOSITORY", "")
    gh_token = source.get("GH_TOKEN", "")
    github_token = source.get("GITHUB_TOKEN", "")
    token = gh_token or github_token
    if not repository or not token:
        raise ConfigError("no GitHub issue settings")
    if not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository):
        raise ConfigError("GitHub repository is not valid")
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        raise ConfigError("GitHub token is not valid")
    api_url = source.get("GITHUB_API_URL", "") or "https://api.github.com"
    if not isinstance(api_url, str):
        raise ConfigError("GitHub API URL is not valid")
    return SimpleGitHub(repository, token, api_url.rstrip("/"))


class SimpleGitHub:
    def __init__(self, repository: str, token: str, api_url: str):
        self.repository = repository
        self.token = token
        self.api_url = api_url

    def _request(self, method: str, path: str, payload=None):
        url = self.api_url + path
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "vacua-live-site-check/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                raw = answer.read(MAX_RESPONSE_BYTES)
                status = getattr(answer, "status", 200)
        except urllib.error.HTTPError as error:
            raw = error.read(MAX_RESPONSE_BYTES)
            status = getattr(error, "code", 0)
            if status >= 400:
                raise GitHubError("HTTP %s" % status)
        except Exception as error:
            raise GitHubError(str(error))
        text = raw.decode("utf-8", "replace") if raw else ""
        return status, (json.loads(text) if text.strip() else None)

    def open_issues(self) -> list[dict]:
        _status, data = self._request("GET", "/repos/%s/issues?state=open&per_page=100" % self.repository)
        if not isinstance(data, list):
            raise GitHubError("bad issue list")
        result = []
        for item in data:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            if item.get("title") == ISSUE_TITLE:
                result.append(item)
        return result

    def create_issue(self, body: str) -> dict:
        _status, data = self._request(
            "POST",
            "/repos/%s/issues" % self.repository,
            {"title": ISSUE_TITLE, "body": body, "assignees": [ASSIGNEE]},
        )
        if not isinstance(data, dict):
            raise GitHubError("bad issue answer")
        return data

    def update_issue(self, number: int, body: str) -> None:
        self._request("PATCH", "/repos/%s/issues/%s" % (self.repository, number), {"body": body})

    def close_issue(self, number: int, note: str) -> None:
        self._request("POST", "/repos/%s/issues/%s/comments" % (self.repository, number), {"body": note})
        self._request("PATCH", "/repos/%s/issues/%s" % (self.repository, number), {"state": "closed"})


def _issue_body(base_url: str, time_text: str, failures: list[str], rows: list[dict]) -> str:
    lines = ["Live site check failed.", "", "Time: %s" % time_text, "Address: %s" % base_url, ""]
    if failures:
        lines.append("Failures:")
        for failure in failures:
            lines.append("- " + failure)
        lines.append("")
    lines.append("Page status table:")
    lines.append("| Page | Status | Title | Canonical | Bytes | Redirect |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for row in rows:
        lines.append(
            "| %s | %s | %s | %s | %s | %s |"
            % (row["path"], row["status"], row["title"], row["canonical"], row["size"], row["redirect"])
        )
    return "\n".join(lines) + "\n"


def _manage_issue(client, base_url: str, time_text: str, failures: list[str], rows: list[dict]) -> None:
    try:
        open_items = client.open_issues()
        if failures:
            body = _issue_body(base_url, time_text, failures, rows)
            if open_items:
                number = open_items[0].get("number")
                if isinstance(number, int):
                    client.update_issue(number, body)
                    print("Updated issue #%s." % number)
            else:
                created = client.create_issue(body)
                number = created.get("number")
                if isinstance(number, int):
                    print("Opened issue #%s." % number)
        else:
            for item in open_items:
                number = item.get("number")
                if isinstance(number, int):
                    client.close_issue(number, "Live site check passed at %s. Closing this issue." % time_text)
                    print("Closed issue #%s." % number)
    except GitHubError as error:
        print("FAIL: %s" % error)


def main(argv=None, out=print) -> int:
    parser = PlainArgumentParser(description="Check the live site.")
    parser.add_argument("--base-url", default=None, help="site address; default comes from VACUA_BASE_URL")
    parser.add_argument("--check", action="store_true", help="print the table and exit non-zero on failure")
    parser.add_argument("--timeout", type=int, default=TIMEOUT_SECONDS, help="seconds to wait for one answer")
    try:
        args = parser.parse_args(argv)
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    env = dict(os.environ)
    if args.base_url is not None:
        env["VACUA_BASE_URL"] = args.base_url
    try:
        base_url = read_base_url(env)
    except ConfigError as error:
        out("Error: %s." % error)
        return 1
    if not base_url and args.base_url is None:
        # Allow tests to pass a base URL only; otherwise require env.
        pass
    if not base_url:
        out("Error: site address is not set.")
        return 1
    try:
        return run(base_url, out=out, timeout=args.timeout)
    except Exception:
        out("Error: live site check failed.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
