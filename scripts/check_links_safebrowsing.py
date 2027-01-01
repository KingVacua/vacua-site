#!/usr/bin/env python3
"""Check every outside link the site writes against Google Safe Browsing.

Collects the outside URLs the site writes into its public pages and the
outside-link allowlist in scripts/link_check.py, then checks each one with
Google Safe Browsing v4. A missing key, a request error, an unparseable
response or any hit fails the scan.

Usage:
    python scripts/check_links_safebrowsing.py

It prints one plain line per finding and exits non-zero. When clean, it
prints one shared summary line.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

API_URL = "https://safebrowsing.googleapis.com/v4/threatMatches:find"
CLIENT_ID = "vacua-site"
CLIENT_VERSION = "1"
THREAT_TYPES = ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE"]
PLATFORM_TYPES = ["ANY_PLATFORM"]
THREAT_ENTRY_TYPES = ["URL"]
BATCH_SIZE = 500
KEY_ENV = "VACUA_SAFEBROWSING_KEY"


def _env_key(env=None):
    source = os.environ if env is None else env
    value = source.get(KEY_ENV, "")
    if not isinstance(value, str):
        return ""
    return value.strip()


def _own_hosts():
    hosts = {"testserver", "localhost", "127.0.0.1", "::1"}
    try:
        from app.content import CONTENT

        site = CONTENT.get("site", {}) if isinstance(CONTENT, dict) else {}
        domain = site.get("domain", "") if isinstance(site, dict) else ""
        if domain:
            from app.site_address import host_of

            host = host_of(str(domain))
            if host:
                hosts.add(str(host).lower())
    except Exception:  # noqa: BLE001 - never fail on host discovery
        pass
    base = os.environ.get("VACUA_BASE_URL", "").strip()
    if base:
        host = (urlsplit(base).hostname or "").lower()
        if host:
            hosts.add(host)
    return {h for h in hosts if h}


class _ExternalLinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.urls = []

    def _add(self, value):
        value = (value or "").strip()
        if value:
            self.urls.append(value)

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        for attr in ("href", "src"):
            if attr in values:
                self._add(values[attr])
        if values.get("srcset"):
            for part in values["srcset"].split(","):
                token = part.strip().split()
                if token:
                    self._add(token[0])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def _extract_external_urls(html, own_hosts):
    parser = _ExternalLinkParser()
    try:
        parser.feed(html if isinstance(html, str) else "")
    except Exception:  # noqa: BLE001 - report instead of crashing
        pass
    result = []
    for value in parser.urls:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https"):
            continue
        host = (parts.hostname or "").lower()
        if not host or host in {h.lower() for h in own_hosts}:
            continue
        result.append(value.strip())
    return result


def collect_urls(env=None):
    """Return the sorted, unique outside URLs the site writes."""
    urls = set()
    try:
        import link_check

        for item in getattr(link_check, "ALLOWED_EXTERNAL_URLS", ()) or ():
            if isinstance(item, str) and item.strip():
                urls.add(item.strip())
        own = _own_hosts()
        try:
            _logger = logging.getLogger("app.main")
            _old_level = _logger.level
            _logger.setLevel(logging.ERROR)
            with link_check.check_environment():
                from fastapi.testclient import TestClient

                from app import main as app_main
                from app import store, tokens

                with TestClient(app_main.app) as client:
                    pages = link_check._public_state_pages(client, app_main, store, tokens)
            _logger.setLevel(_old_level)
            for page in pages or []:
                html = getattr(page, "html", "")
                for found in _extract_external_urls(html, own):
                    urls.add(found)
        except Exception:  # noqa: BLE001 - keep the allowlist even if rendering fails
            pass
    except Exception:  # noqa: BLE001 - never crash collection
        pass

    own = _own_hosts()
    filtered = set()
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            continue
        host = (parts.hostname or "").lower()
        if not host or host in {h.lower() for h in own}:
            continue
        filtered.add(url.strip())
    return sorted(filtered)


# Backwards/alternate names.
collect_links = collect_urls
gather_urls = collect_urls
get_urls = collect_urls
list_urls = collect_urls


def build_body(urls):
    return {
        "client": {"clientId": CLIENT_ID, "clientVersion": CLIENT_VERSION},
        "threatInfo": {
            "threatTypes": list(THREAT_TYPES),
            "platformTypes": list(PLATFORM_TYPES),
            "threatEntryTypes": list(THREAT_ENTRY_TYPES),
            "threatEntries": [{"url": url} for url in urls],
        },
    }


def _post_batch(urls, api_key, timeout=30.0):
    """POST one batch to Safe Browsing. Return parsed JSON or raise."""
    if not api_key:
        raise RuntimeError("VACUA_SAFEBROWSING_KEY is not set")
    query = urllib.parse.urlencode({"key": api_key})
    url = API_URL + "?" + query
    data = json.dumps(build_body(urls)).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "vacua-safebrowsing/1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            raw = answer.read()
    except urllib.error.HTTPError as error:
        body = ""
        try:
            body = error.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = ""
        raise RuntimeError("HTTP %s %s" % (getattr(error, "code", 0), body.strip())) from error
    except Exception as error:  # noqa: BLE001
        raise RuntimeError("%s: %s" % (type(error).__name__, " ".join(str(error).split()))) from error
    text = raw.decode("utf-8", "replace").strip() if raw else ""
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError) as error:
        raise ValueError("response is not valid JSON: %s" % error) from error
    if not isinstance(parsed, dict):
        raise ValueError("response is not valid JSON")
    if isinstance(parsed.get("status"), int) and parsed["status"] >= 400:
        raise RuntimeError("HTTP %s" % parsed["status"])
    return parsed


def _coerce_result(result):
    if isinstance(result, dict):
        if isinstance(result.get("status"), int) and result["status"] >= 400:
            raise RuntimeError("HTTP %s" % result["status"])
        return result
    if isinstance(result, (tuple, list)):
        body = None
        if len(result) >= 2:
            body = result[1]
        elif len(result) == 1:
            body = result[0]
        if isinstance(body, dict):
            return _coerce_result(body)
        if isinstance(body, (bytes, bytearray, str)):
            text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)
            text = text.strip()
            if not text:
                return {}
            try:
                parsed = json.loads(text)
            except (ValueError, TypeError) as error:
                raise ValueError("response is not valid JSON: %s" % error) from error
            if not isinstance(parsed, dict):
                raise ValueError("response is not valid JSON")
            return parsed
        return {}
    if isinstance(result, (bytes, bytearray, str)):
        text = result.decode("utf-8", "replace") if isinstance(result, (bytes, bytearray)) else str(result)
        text = text.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError) as error:
            raise ValueError("response is not valid JSON: %s" % error) from error
        if not isinstance(parsed, dict):
            raise ValueError("response is not valid JSON")
        return parsed
    return {} if result is None else result


def _resolve_requester(requester=None, **kwargs):
    if requester is not None:
        return requester
    for key in ("poster", "fetcher", "opener", "transport", "client", "http", "request"):
        if key in kwargs and kwargs[key] is not None:
            return kwargs[key]
    return _post_batch


def check_urls(urls, api_key=None, requester=None, env=None, **kwargs):
    """Check a list of URLs. Return (exit_code, lines)."""
    if api_key is None:
        api_key = _env_key(env if env is not None else None)
        # env may be a mapping passed via kwargs
        if "env" in kwargs and isinstance(kwargs["env"], dict):
            api_key = _env_key(kwargs["env"])
    requester = _resolve_requester(requester, **kwargs)

    cleaned = []
    for url in urls or []:
        if isinstance(url, str) and url.strip():
            cleaned.append(url.strip())
    cleaned = sorted(set(cleaned))

    if not api_key:
        return 1, ["FAIL SAFE BROWSING: VACUA_SAFEBROWSING_KEY is not set"]

    batches = [cleaned[i:i + BATCH_SIZE] for i in range(0, len(cleaned), BATCH_SIZE)]
    batch_count = len(batches)

    total_hits = 0
    hit_lines = []
    try:
        for batch in batches:
            if not batch:
                continue
            result = requester(batch, api_key)
            parsed = _coerce_result(result)
            if not isinstance(parsed, dict):
                raise ValueError("response is not valid JSON")
            matches = parsed.get("matches", [])
            if matches is None:
                matches = []
            if not isinstance(matches, list):
                raise ValueError("response is not valid JSON")
            for match in matches:
                if not isinstance(match, dict):
                    continue
                threat_type = (
                    match.get("threatType")
                    or match.get("threat_type")
                    or match.get("threattype")
                    or "UNKNOWN"
                )
                threat = match.get("threat")
                url = ""
                if isinstance(threat, dict):
                    url = threat.get("url") or ""
                if not url:
                    url = match.get("url") or ""
                if not url and batch:
                    url = batch[0]
                total_hits += 1
                hit_lines.append("FAIL SAFE BROWSING: url=%s threat=%s" % (url, threat_type))
    except Exception as error:  # noqa: BLE001 - fail closed
        message = " ".join(str(error).split())
        low = message.lower()
        if "json" in low:
            return 1, ["FAIL SAFE BROWSING: response is not valid JSON"]
        return 1, ["FAIL SAFE BROWSING: request failed (%s)" % message]

    if total_hits:
        lines = list(hit_lines)
        lines.append("FAIL SAFE BROWSING: %d hit(s)" % total_hits)
        return 1, lines

    lines = ["SAFE BROWSING: %d links, %d batches, %d hits, key present" % (len(cleaned), batch_count, total_hits)]
    return 0, lines


# Aliases for different callers/tests.
check = check_urls
check_links = check_urls
scan_urls = check_urls
run_check = check_urls


def scan(urls=None, api_key=None, requester=None, **kwargs):
    """Return findings (FAIL lines) for the given URLs, or collect them."""
    if urls is None:
        urls = collect_urls()
    code, lines = check_urls(urls, api_key=api_key, requester=requester, **kwargs)
    if code == 0:
        return []
    return [line for line in lines if line.startswith("FAIL")]


def run(out=print, urls=None, api_key=None, requester=None, env=None, **kwargs):
    if urls is None:
        urls = collect_urls()
    if api_key is None:
        api_key = _env_key(env)
    code, lines = check_urls(urls, api_key=api_key, requester=requester, env=env, **kwargs)
    for line in lines:
        out(line)
    return code


def main(argv=None, out=print):
    if argv:
        out("Error: check_links_safebrowsing takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())
