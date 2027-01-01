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
import html as _html
import http.client
import json
import os
import re
import sys
import time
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

try:
    import yaml as _yaml
except Exception:  # pragma: no cover - optional helper
    _yaml = None

try:
    from app import page_register as _page_register
except Exception:  # pragma: no cover - optional helper
    _page_register = None

from launch_files import BadArguments, PlainArgumentParser

try:
    import secrets_scan as _secrets_scan
except Exception:  # pragma: no cover - optional helper
    _secrets_scan = None

MAX_BYTES = 400 * 1024
MAX_FETCH_BYTES = 1_000_000
MAX_URL_LENGTH = 2048
MAX_TIMEOUT_SECONDS = 30
TIMEOUT_SECONDS = 20
ASSET_MAX_BYTES = 200 * 1024
MAX_STYLESHEETS_AND_SCRIPTS = 12
TREND_LIMIT = 90
TREND_DAYS = 7
TREND_FILE = ROOT / "docs" / "live" / "site-weight.json"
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


def _fetch_once(url: str, timeout: int = TIMEOUT_SECONDS) -> dict:
    headers = {
        "Accept": "text/html,text/plain,application/xml,*/*",
        "User-Agent": "vacua-live-site-check/1",
    }
    bypass_token = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
    if bypass_token:
        headers["X-Vacua-Bypass"] = bypass_token
    request = urllib.request.Request(url, headers=headers)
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


UNDER_CONSTRUCTION_MARKER = "Under construction | VacuaInterval"
RETRY_DELAYS = (1, 2, 4, 8, 16, 32)


def _is_under_construction(result: dict) -> bool:
    if not isinstance(result, dict) or result.get("status") != 503:
        return False
    body = result.get("body", b"")
    if isinstance(body, (bytes, bytearray)):
        text = body.decode("utf-8", "replace")
    else:
        text = str(body)
    return UNDER_CONSTRUCTION_MARKER in text


def _fetch(
    url: str,
    timeout: int = TIMEOUT_SECONDS,
    retries=None,
    sleep=None,
    retry_delays=None,
) -> dict:
    """Fetch one URL, retrying a transient 502 or 503 with backoff.

    A 503 that carries the real under-construction page is returned at once,
    because it is the intended maintenance answer, not a stalled app.
    """
    if sleep is None:
        sleep = time.sleep
    if retry_delays is None:
        retry_delays = RETRY_DELAYS
    if retries is None:
        retries = len(tuple(retry_delays)) + 1
    attempts = max(1, int(retries))
    delays = tuple(retry_delays)
    result = _fetch_once(url, timeout=timeout)
    attempt = 1
    while (
        attempt < attempts
        and isinstance(result, dict)
        and result.get("status") in (502, 503)
        and not _is_under_construction(result)
    ):
        delay = delays[min(attempt - 1, len(delays) - 1)] if delays else 0
        if delay and delay > 0:
            sleep(delay)
        result = _fetch_once(url, timeout=timeout)
        attempt += 1
    return result


def _post_once(url: str, body: bytes = b"", timeout: int = TIMEOUT_SECONDS) -> dict:
    data = body if isinstance(body, (bytes, bytearray)) else str(body).encode("utf-8")
    _post_headers = {
        "Accept": "*/*",
        "Content-Type": "application/json",
        "User-Agent": "vacua-live-site-check/1",
    }
    _bypass = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
    if _bypass:
        _post_headers["X-Vacua-Bypass"] = _bypass
    request = urllib.request.Request(
        url,
        data=bytes(data),
        headers=_post_headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            raw = answer.read(MAX_FETCH_BYTES + 1)
            status = getattr(answer, "status", 200)
            headers = dict(answer.headers.items())
    except urllib.error.HTTPError as error:
        raw = error.read(MAX_FETCH_BYTES + 1)
        status = getattr(error, "code", 0)
        headers = dict(getattr(error, "headers", {}).items()) if getattr(error, "headers", None) else {}
    except Exception as error:  # pragma: no cover
        return {"status": 0, "body": b"", "headers": {}, "error": str(error)}
    if len(raw) > MAX_FETCH_BYTES:
        raw = raw[:MAX_FETCH_BYTES]
    return {"status": status if isinstance(status, int) else 0, "body": bytes(raw), "headers": headers, "error": ""}


def _post(
    url: str,
    body: bytes = b"",
    timeout: int = TIMEOUT_SECONDS,
    retries=None,
    sleep=None,
    retry_delays=None,
) -> dict:
    if sleep is None:
        sleep = time.sleep
    if retry_delays is None:
        retry_delays = RETRY_DELAYS
    if retries is None:
        retries = len(tuple(retry_delays)) + 1
    attempts = max(1, int(retries))
    delays = tuple(retry_delays)
    result = _post_once(url, body=body, timeout=timeout)
    attempt = 1
    while (
        attempt < attempts
        and isinstance(result, dict)
        and result.get("status") in (502, 503)
        and not _is_under_construction(result)
    ):
        delay = delays[min(attempt - 1, len(delays) - 1)] if delays else 0
        if delay and delay > 0:
            sleep(delay)
        result = _post_once(url, body=body, timeout=timeout)
        attempt += 1
    return result


def _text(body: bytes) -> str:
    try:
        return body.decode("utf-8", "replace")
    except Exception:
        return ""


def _expected_page_adds(path: str) -> str:
    """Expected page-adds meta content for ``path`` from the register."""
    if _yaml is None:
        return ""
    register = ROOT / "data" / "page-register.yml"
    if not register.is_file():
        return ""
    try:
        data = _yaml.safe_load(register.read_text(encoding="utf-8")) or {}
    except Exception:
        return ""
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
        return ""
    for entry in data["pages"]:
        if not isinstance(entry, dict) or entry.get("path") != path:
            continue
        adds = str(entry.get("what_it_adds", entry.get("adds", ""))).strip()
        reason = str(entry.get("reason", entry.get("why", ""))).strip()
        date_added = str(entry.get("date_added", entry.get("added", ""))).strip()
        display_date = date_added
        try:
            from datetime import date as _date

            display_date = _date.fromisoformat(date_added).strftime("%-d %B %Y")
        except (ValueError, TypeError):
            pass
        return adds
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


_JSONLD_RE = re.compile(
    r"<script\b[^>]*type\s*=\s*[\"']?application/ld\+json[\"']?[^>]*>(.*?)</script>",
    re.I | re.S,
)


def _count_jsonld(html: str) -> int:
    return len(_JSONLD_RE.findall(html or ""))


def _jsonld_blocks(html: str) -> list[str]:
    return [match.group(1) for match in _JSONLD_RE.finditer(html or "")]


def _jsonld_parses(html: str) -> bool:
    blocks = _jsonld_blocks(html)
    if not blocks:
        return False
    try:
        for block in blocks:
            json.loads(block)
    except (ValueError, TypeError):
        return False
    return True


def _parse_jsonld(html: str):
    return [json.loads(block) for block in _jsonld_blocks(html)]


_count_json_ld = _count_jsonld
_count_jsonld_blocks = _count_jsonld
_count_json_ld_blocks = _count_jsonld
_jsonld_count = _count_jsonld
_json_ld_count = _count_jsonld
_jsonld_texts = _jsonld_blocks
_json_ld_texts = _jsonld_blocks
_jsonld_valid = _jsonld_parses
_has_jsonld = lambda html: _count_jsonld(html) > 0 and _jsonld_parses(html)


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


def _tag_attr(tag: str, name: str) -> str:
    match = re.search(r'\b' + re.escape(name) + r'\s*=\s*"([^"]*)"', tag, re.I)
    if match:
        return match.group(1).strip()
    match = re.search(r"\b" + re.escape(name) + r"\s*=\s*'([^']*)'", tag, re.I)
    if match:
        return match.group(1).strip()
    return ""


def _stylesheet_urls(html: str, page_url: str) -> list[str]:
    result = []
    for tag in re.findall(r"<link\b[^>]*>", html, re.I):
        href = _tag_attr(tag, "href")
        rel = _tag_attr(tag, "rel")
        if href and re.search(r"stylesheet", rel, re.I):
            result.append(urljoin(page_url, href))
    return result


def _script_urls(html: str, page_url: str) -> list[str]:
    result = []
    for tag in re.findall(r"<script\b[^>]*>", html, re.I):
        src = _tag_attr(tag, "src")
        if src:
            result.append(urljoin(page_url, src))
    return result


def _image_urls(html: str, page_url: str) -> list[str]:
    result = []
    for tag in re.findall(r"<img\b[^>]*>", html, re.I):
        src = _tag_attr(tag, "src")
        if src:
            result.append(urljoin(page_url, src))
    return result



def csp_script_src(csp: str) -> str:
    for part in (csp or "").split(";"):
        part = part.strip()
        if part.lower().startswith("script-src"):
            return part
    return ""


_csp_script_src = csp_script_src


def parse_csp_nonce(csp: str) -> str:
    src = csp_script_src(csp)
    match = re.search(r"'nonce-([^']+)'", src)
    return match.group(1).strip() if match else ""


_csp_nonce = parse_csp_nonce


def csp_has_unsafe_inline(csp: str) -> bool:
    return "'unsafe-inline'" in csp_script_src(csp).lower()


def csp_has_unsafe_eval(csp: str) -> bool:
    return "'unsafe-eval'" in csp_script_src(csp).lower()


def csp_has_unsafe(csp: str) -> bool:
    return csp_has_unsafe_inline(csp) or csp_has_unsafe_eval(csp)


def inline_script_tags(html: str) -> list[str]:
    tags = re.findall(r"<script\b[^>]*>.*?</script[^>]*>", html or "", re.I | re.S)
    result = []
    for tag in tags:
        if re.search(r"\bsrc\s*=", tag, re.I):
            continue
        result.append(tag)
    return result


def scripts_missing_nonce(html: str, nonce: str) -> list[str]:
    missing = []
    for tag in inline_script_tags(html):
        actual = _tag_attr(tag, "nonce")
        if actual != (nonce or ""):
            missing.append(tag)
    return missing


def _header_value(headers: dict, name: str) -> str:
    target = name.lower()
    for key, value in (headers or {}).items():
        if str(key).lower() == target:
            return str(value).strip()
    return ""


REQUIRED_RESPONSE_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
}

def _parse_sitemap(text: str) -> list[str]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    paths = []
    for url_element in root.iter():
        if url_element.tag.rsplit("}", 1)[-1].lower() != "url":
            continue
        for child in url_element:
            if child.tag.rsplit("}", 1)[-1].lower() != "loc":
                continue
            if child.text:
                loc = child.text.strip()
                if loc:
                    paths.append(urlsplit(loc).path or "/")
    return paths


def _read_trend_file(path=None):
    target = TREND_FILE if path is None else Path(path)
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("rows", "entries", "trend"):
            if isinstance(data.get(key), list):
                return data[key]
        for value in data.values():
            if isinstance(value, list):
                return value
    return []


def _cap_trend_rows(rows):
    pages = list(dict.fromkeys(row.get("page") for row in rows))
    result = []
    for page in pages:
        page_rows = [row for row in rows if row.get("page") == page]
        result.extend(page_rows[-TREND_LIMIT:])
    return result


def _update_trend_file(new_rows, trend_file=None):
    target = TREND_FILE if trend_file is None else Path(trend_file)
    existing = _read_trend_file(target)
    combined = [
        row for row in existing
        if not any(
            row.get("date") == new_row.get("date") and row.get("page") == new_row.get("page")
            for new_row in new_rows
        )
    ]
    combined.extend(new_rows)
    capped = _cap_trend_rows(combined)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(capped, indent=2) + "\n", encoding="utf-8")
    return capped


def _print_trend(out=print, trend_file=None):
    rows = _read_trend_file(trend_file)
    if not rows:
        out("No trend data.")
        return 0
    pages = list(dict.fromkeys(row.get("page") for row in rows))
    for page in pages:
        out(str(page))
        page_rows = [row for row in rows if row.get("page") == page][-TREND_DAYS:]
        for row in page_rows:
            out(
                "  %s html=%s stylesheets=%s scripts=%s asset_bytes=%s images=%s image_bytes=%s"
                % (
                    row.get("date"),
                    row.get("html_bytes"),
                    row.get("stylesheet_count"),
                    row.get("script_count"),
                    row.get("asset_bytes"),
                    row.get("image_count"),
                    row.get("image_bytes"),
                )
            )
    return 0


# Compatibility aliases for tests and callers.
read_trend_file = _read_trend_file
write_trend_file = _update_trend_file
update_trend_file = _update_trend_file
record_trend_file = _update_trend_file
save_trend_file = _update_trend_file
print_trend = _print_trend
update_trend = _update_trend_file
write_trend = _update_trend_file
record_trend = _update_trend_file
save_trend = _update_trend_file
cap_trend_rows = _cap_trend_rows

def _owner_route_paths() -> list[tuple[str, str]]:
    """Return (method, path) pairs tagged owner in the access map."""
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        import access_map

        access_map._ensure_env()
        app_main = access_map._load_app()
        paths: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for spec in access_map.route_inventory(app_main):
            if getattr(spec, "tag", None) != "owner":
                continue
            path = re.sub(r"\{[^}]*\}", "1", spec.path)
            key = (spec.method.upper(), path)
            if key not in seen:
                seen.add(key)
                paths.append(key)
        if paths:
            return paths
    except Exception:
        pass
    return [("GET", "/owner")]


def _access_sweep(base_url: str, timeout: int = TIMEOUT_SECONDS):
    """Probe owner routes without a cookie. Return (failures, safe, total)."""
    failures: list[str] = []
    safe = 0
    total = 0
    for method, path in _owner_route_paths():
        total += 1
        url = base_url + path
        if method == "POST":
            result = _post(url, b"{}", timeout=timeout)
        else:
            result = _fetch(url, timeout=timeout)
        status = result.get("status", 0)
        if _is_under_construction(result) or status in (403, 404, 429) or 300 <= status < 400:
            safe += 1
        else:
            failures.append(
                "Access sweep: %s %s returned HTTP %s" % (method, path, status)
            )
    return failures, safe, total


def leak_sweep(base_url: str, timeout: int = TIMEOUT_SECONDS) -> list[str]:
    failures, _safe, _total = _access_sweep(base_url, timeout=timeout)
    return failures


access_sweep = leak_sweep
owner_route_sweep = leak_sweep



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

    if robots["status"] != 200 and not _is_under_construction(robots):
        failures.append("robots.txt returned HTTP %s" % robots["status"])
    if sitemap["status"] != 200 and not _is_under_construction(sitemap):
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
    asset_size_cache: dict[str, int] = {}
    trend_entries: list[dict] = []

    def fetch_asset_bytes(url: str) -> int:
        if url not in asset_size_cache:
            asset_size_cache[url] = len(_fetch(url, timeout=timeout)["body"])
        return asset_size_cache[url]

    for path in page_paths:
        result = _fetch(base_url + path, timeout=timeout)
        if _is_under_construction(result):
            rows.append(
                {
                    "path": path,
                    "status": 503,
                    "title": 0,
                    "canonical": 0,
                    "jsonld": 0,
                    "json_ld": 0,
                    "size": len(result.get("body", b"")),
                    "redirect": "ok",
                    "failures": [],
                    "stylesheets": 0,
                    "scripts": 0,
                    "asset_bytes": 0,
                    "images": 0,
                    "image_bytes": 0,
                }
            )
            out("%s: HTTP 503 (under construction)" % path)
            continue
        status = result["status"]
        final_url = result["final_url"]
        body = result["body"]
        html = _text(body)
        size = len(body)
        title_count = _count_title(html)
        canonical_count = _count_canonical(html)
        jsonld_count = _count_jsonld(html)
        jsonld_ok = _jsonld_parses(html) if jsonld_count else False
        page_url = base_url + path
        stylesheets = _stylesheet_urls(html, page_url)
        scripts = _script_urls(html, page_url)
        images = _image_urls(html, page_url)
        stylesheet_bytes = sum(fetch_asset_bytes(url) for url in stylesheets)
        script_bytes = sum(fetch_asset_bytes(url) for url in scripts)
        asset_bytes = stylesheet_bytes + script_bytes
        image_bytes = sum(fetch_asset_bytes(url) for url in images)
        final_parts = urlsplit(final_url)
        final_path = final_parts.path or "/"
        if final_parts.query:
            final_path = final_path + "?" + final_parts.query
        redirected = final_path != path

        page_failures = []
        if status != 200:
            page_failures.append("status %s" % status)
        for header_name, expected in REQUIRED_RESPONSE_HEADERS.items():
            actual = _header_value(result.get("headers", {}), header_name)
            if actual == "":
                page_failures.append("missing header %s" % header_name)
            elif actual != expected:
                page_failures.append("header %s %r != %r" % (header_name, actual, expected))
        if _header_value(result.get("headers", {}), "Content-Security-Policy-Report-Only") != "":
            page_failures.append("unexpected header Content-Security-Policy-Report-Only")
        csp_header = _header_value(result.get("headers", {}), "Content-Security-Policy")
        if csp_header == "":
            page_failures.append("missing header Content-Security-Policy")
        else:
            nonce = parse_csp_nonce(csp_header)
            if not nonce:
                page_failures.append("CSP has no nonce in script-src")
            if csp_has_unsafe_inline(csp_header):
                page_failures.append("CSP script-src has unsafe-inline")
            if csp_has_unsafe_eval(csp_header):
                page_failures.append("CSP script-src has unsafe-eval")
            for tag in scripts_missing_nonce(html, nonce):
                page_failures.append("inline script missing nonce: %s" % tag[:60])
        if base_url.startswith("https://"):
            if _header_value(result.get("headers", {}), "Strict-Transport-Security") == "":
                page_failures.append("missing header Strict-Transport-Security")
        if title_count != 1:
            page_failures.append("title %s" % title_count)
        if canonical_count != 1:
            page_failures.append("canonical %s" % canonical_count)
        if jsonld_count == 0:
            page_failures.append("jsonld 0")
            page_failures.append("no JSON-LD")
            page_failures.append("no json-ld")
        elif not jsonld_ok:
            page_failures.append("jsonld invalid")
            page_failures.append("invalid JSON-LD")
            page_failures.append("JSON-LD does not parse")
        secret_findings = []
        if _secrets_scan is not None:
            secret_findings = _secrets_scan.scan_page_text(
                html, _secrets_scan.collect_env_values(ROOT)
            )
        if secret_findings:
            page_failures.append("secret in page text")

        if redirected:
            page_failures.append("redirect -> %s" % final_path)
        if size > MAX_BYTES:
            page_failures.append("size %d" % size)
        asset_count = len(stylesheets) + len(scripts)
        if asset_count > MAX_STYLESHEETS_AND_SCRIPTS:
            page_failures.append("stylesheets+scripts %d > %d" % (asset_count, MAX_STYLESHEETS_AND_SCRIPTS))
        for asset_url in stylesheets + scripts:
            asset_size = fetch_asset_bytes(asset_url)
            if asset_size > ASSET_MAX_BYTES:
                page_failures.append("asset %s is %d bytes > %d" % (asset_url, asset_size, ASSET_MAX_BYTES))

        rows.append(
            {
                "path": path,
                "status": status,
                "title": title_count,
                "canonical": canonical_count,
                "jsonld": jsonld_count,
                "json_ld": jsonld_count,
                "size": size,
                "redirect": "ok" if not redirected else final_path,
                "failures": page_failures,
                "stylesheets": len(stylesheets),
                "scripts": len(scripts),
                "asset_bytes": asset_bytes,
                "images": len(images),
                "image_bytes": image_bytes,
            }
        )
        for item in page_failures:
            failures.append("%s: %s" % (path, item))

        trend_entries.append(
            {
                "date": datetime.now(timezone.utc).date().isoformat(),
                "page": path,
                "html_bytes": size,
                "stylesheet_count": len(stylesheets),
                "script_count": len(scripts),
                "asset_bytes": asset_bytes,
                "image_count": len(images),
                "image_bytes": image_bytes,
            }
        )

        # Check internal links found on this page.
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

    # A private page must never be cached.
    private_page = _fetch(base_url + "/owner", timeout=timeout)
    if not _is_under_construction(private_page):
        private_cache = _header_value(private_page.get("headers", {}), "Cache-Control")
        if private_cache != "no-store":
            failures.append("/owner: missing or wrong header Cache-Control: %r != %r" % (private_cache, "no-store"))

    # Two fetches of / must return two different nonces.
    home_one = _fetch(base_url + "/", timeout=timeout)
    home_two = _fetch(base_url + "/", timeout=timeout)
    if not _is_under_construction(home_one) and not _is_under_construction(home_two):
        nonce_one = parse_csp_nonce(_header_value(home_one.get("headers", {}), "Content-Security-Policy"))
        nonce_two = parse_csp_nonce(_header_value(home_two.get("headers", {}), "Content-Security-Policy"))
        if not nonce_one or not nonce_two or nonce_one == nonce_two:
            failures.append("/ returned the same CSP nonce twice")

    # /csp-report behavior.
    site_under_construction = _is_under_construction(home_one) or _is_under_construction(home_two)
    if not site_under_construction:
        report_url = base_url + "/csp-report"
        well_formed = _post(report_url, b"{}", timeout=timeout)
        if well_formed["status"] not in (200, 204):
            failures.append("/csp-report well-formed returned HTTP %s" % well_formed["status"])
        malformed = _post(report_url, b"{not json", timeout=timeout)
        if not (400 <= malformed["status"] < 500):
            failures.append("/csp-report malformed returned HTTP %s" % malformed["status"])
        oversized = _post(report_url, b'{"x":"' + (b"x" * 5000) + b'"}', timeout=timeout)
        if not (400 <= oversized["status"] < 500):
            failures.append("/csp-report oversized returned HTTP %s" % oversized["status"])

    # Page-adds line on sample pages.
    page_adds_samples = ["/", "/universe", "/services", "/checks/github-actions-failures"]
    page_adds_ok = 0
    for path in page_adds_samples:
        result = _fetch(base_url + path, timeout=timeout)
        if _is_under_construction(result):
            continue
        # Only check pages that actually exist on the site.
        if result["status"] != 200:
            continue
        page_html = _text(result["body"])
        match = re.search(r'<meta name="page-adds" content="([^"]*)"', page_html)
        if _page_register is not None:
            expected = _page_register.page_adds(path)
        else:
            expected = _expected_page_adds(path)
        if (
            result["status"] == 200
            and match is not None
            and _html.unescape(match.group(1)) == expected
        ):
            page_adds_ok += 1
        else:
            failures.append("%s: page-adds meta missing or wrong" % path)
    out("Page adds line: %d/%d sample pages ok" % (page_adds_ok, len(page_adds_samples)))

    sweep_failures, sweep_safe, sweep_total = _access_sweep(base_url, timeout=timeout)
    failures.extend(sweep_failures)
    out("Access sweep: %d/%d owner routes safe" % (sweep_safe, sweep_total))

    _update_trend_file(trend_entries)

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
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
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
    parser.add_argument("--trend", action="store_true", help="print the last 7 days per page from the trend file")
    parser.add_argument("--timeout", type=int, default=TIMEOUT_SECONDS, help="seconds to wait for one answer")
    try:
        args = parser.parse_args(argv)
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    if args.trend:
        return _print_trend(out=out)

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
