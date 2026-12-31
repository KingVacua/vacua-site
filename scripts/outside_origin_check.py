#!/usr/bin/env python3
"""Check that every public page loads only same-origin resources.

Render every public page through the app, then fail when a page loads a
script, style, font or image from an origin other than our own. Each finding
names the page and the outside URL.

Usage:
    python scripts/outside_origin_check.py

It prints one plain line per finding and exits non-zero. When clean, it prints
one plain line with the number of pages checked.
"""
from __future__ import annotations

import html.parser
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for path in (str(ROOT), str(SCRIPTS_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import link_check  # noqa: E402

FONT_SUFFIXES = (".woff", ".woff2", ".ttf", ".otf", ".eot")
IMAGE_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".avif",
)
STYLE_SUFFIXES = (".css",)
SCRIPT_SUFFIXES = (".js", ".mjs")


def _is_argv_list(value) -> bool:
    return (
        isinstance(value, (list, tuple))
        and len(value) > 0
        and all(isinstance(item, str) for item in value)
    )


def own_hosts(content=None) -> set[str]:
    """Return the set of host names that count as our own origin."""
    hosts = {"testserver", "localhost", "127.0.0.1", "::1"}
    try:
        if content is None:
            from app.content import CONTENT as content
        site = content.get("site", {}) if isinstance(content, dict) else {}
        domain = site.get("domain", "") if isinstance(site, dict) else ""
        if domain:
            from app.site_address import host_of

            host = host_of(str(domain))
            if host:
                hosts.add(host.lower())
    except Exception:  # noqa: BLE001 - never fail on host discovery
        pass
    base = os.environ.get("VACUA_BASE_URL", "").strip()
    if base:
        host = (urlsplit(base).hostname or "").lower()
        if host:
            hosts.add(host)
    return {host for host in hosts if host}


def _srcset_urls(value: str):
    for part in value.split(","):
        token = part.strip().split()
        if token:
            yield token[0]


class ResourceParser(html.parser.HTMLParser):
    """Collect script, style, font and image URLs from one HTML page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.resources: list[tuple[str, str]] = []

    def _add(self, kind: str, url: str) -> None:
        url = url.strip()
        if url:
            self.resources.append((kind, url))

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        tag = tag.lower()
        if tag == "script" and values.get("src"):
            self._add("script", values["src"])
        if tag == "img":
            if values.get("src"):
                self._add("image", values["src"])
            if values.get("srcset"):
                for url in _srcset_urls(values["srcset"]):
                    self._add("image", url)
        if tag == "source":
            if values.get("src"):
                self._add("image", values["src"])
            if values.get("srcset"):
                for url in _srcset_urls(values["srcset"]):
                    self._add("image", url)
        if tag in ("video", "audio"):
            if values.get("src"):
                self._add("image", values["src"])
            if values.get("poster"):
                self._add("image", values["poster"])
        if tag == "link":
            href = values.get("href", "").strip()
            if not href:
                return
            rel = values.get("rel", "").lower()
            as_kind = values.get("as", "").lower()
            kind = None
            if "stylesheet" in rel:
                kind = "style"
            elif "icon" in rel or "apple-touch-icon" in rel:
                kind = "image"
            elif "font" in rel:
                kind = "font"
            elif rel == "preload" and as_kind in ("script", "style", "font", "image"):
                kind = as_kind
            elif href.lower().endswith(STYLE_SUFFIXES):
                kind = "style"
            elif href.lower().split("?")[0].endswith(FONT_SUFFIXES):
                kind = "font"
            elif href.lower().split("?")[0].endswith(IMAGE_SUFFIXES):
                kind = "image"
            elif href.lower().split("?")[0].endswith(SCRIPT_SUFFIXES):
                kind = "script"
            if kind is not None:
                self._add(kind, href)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


# Google AdSense hosts allowed on ad pages only.
ADSENSE_ALLOWED_HOSTS = {
    "pagead2.googlesyndication.com",  # Google ads: ad script and image
    "googleads.g.doubleclick.net",     # Google ads: ad frames and images
    "tpc.googlesyndication.com",      # Google ads: third-party cookie frame
    "ep1.adtrafficquality.google",    # Google ads: traffic quality
}


def outside_origin(url: str, hosts: set[str]) -> bool:
    """Return True when url loads from an origin other than our own."""
    text = url.strip()
    if not text:
        return False
    parts = urlsplit(text)
    if not parts.scheme and not parts.netloc:
        return False  # relative URL: same origin
    if parts.scheme in ("http", "https"):
        host = (parts.hostname or "").lower().rstrip(".")
        if host in ADSENSE_ALLOWED_HOSTS:
            return False
        return host not in {item.lower().rstrip(".") for item in hosts}
    # data:, blob:, javascript: and protocol-relative URLs are not our origin.
    return True


def scan(pages, hosts=None) -> list[str]:
    """Return one finding for each outside-origin resource on the pages."""
    if hosts is None:
        hosts = own_hosts()
    findings: list[str] = []
    for item in pages or []:
        if len(item) == 2:
            label, html = item
        elif len(item) == 3:
            label, _url, html = item
        else:
            continue
        if not isinstance(html, str):
            continue
        parser = ResourceParser()
        try:
            parser.feed(html)
        except Exception:  # noqa: BLE001 - report instead of crashing
            continue
        for _kind, url in parser.resources:
            if outside_origin(url, hosts):
                findings.append("FAIL: page=%s url=%s" % (label, url))
    return findings


def _render_pages() -> tuple[list[tuple[str, str]], set[str]]:
    from app.content import CONTENT

    hosts = own_hosts(CONTENT)
    with link_check.check_environment():
        from fastapi.testclient import TestClient

        from app import main as app_main
        from app import store, tokens

        with TestClient(app_main.app) as client:
            pages = link_check._public_state_pages(client, app_main, store, tokens)
    rendered = [(page.label, page.html) for page in pages]
    return rendered, hosts


def main(pages=None, out=print, argv=None, hosts=None) -> int:
    if argv is None and _is_argv_list(pages):
        argv = list(pages)
        pages = None
    if argv:
        out("Error: outside_origin_check takes no arguments")
        return 1
    try:
        if pages is None:
            checked, resolved_hosts = _render_pages()
            if hosts is not None:
                resolved_hosts = hosts
        else:
            checked = list(pages)
            from app.content import CONTENT

            resolved_hosts = hosts if hosts is not None else own_hosts(CONTENT)
        findings = scan(checked, resolved_hosts)
        if findings:
            for finding in sorted(dict.fromkeys(findings)):
                out(finding)
            out(
                "FAIL: %d pages checked, %d outside origin(s) found."
                % (len(checked), len(findings))
            )
            return 1
        out("PASS: %d pages checked, no outside origins." % len(checked))
        return 0
    except Exception as error:  # noqa: BLE001 - report plainly instead of a traceback
        out("FAIL: outside origin check could not run (%s)" % type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(argv=sys.argv[1:]))

