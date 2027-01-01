import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts import live_site_check as check
from app import page_register


def _page_adds_meta(path):
    return ('<meta name="page-adds" content="%s">' % page_register.page_adds(path)).encode()

REQUIRED_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'nonce-__NONCE__'; style-src 'self' 'nonce-__NONCE__'",
}


import secrets as _secrets


def _make_server(pages):
    class Handler(BaseHTTPRequestHandler):
        def _nonce(self):
            return _secrets.token_urlsafe(8)

        def _render(self, status, body, headers):
            nonce = self._nonce()
            merged = dict(REQUIRED_HEADERS)
            merged.update(headers or {})
            headers = {}
            for key, value in merged.items():
                headers[key] = value.replace("__NONCE__", nonce) if isinstance(value, str) else value
            if isinstance(body, (bytes, bytearray)):
                body = bytes(body).replace(b"__NONCE__", nonce.encode("ascii"))
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            if "Content-Type" not in headers:
                self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            item = pages.get(path)
            if item is None:
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<title>Not found</title>")
                return
            status, body, headers = item
            self._render(status, body, headers)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b""
            if path != "/csp-report":
                self.send_response(404)
                self.end_headers()
                return
            if length > 4096:
                self.send_response(413)
                self.end_headers()
                return
            try:
                import json as _json

                parsed = _json.loads(raw.decode("utf-8", "replace") or "{}")
            except Exception:
                self.send_response(400)
                self.end_headers()
                return
            if not isinstance(parsed, dict):
                self.send_response(400)
                self.end_headers()
                return
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, "http://127.0.0.1:%d" % server.server_port


def _html_page(title, path, meta=b"", body=b"ok"):
    return (
        b'<!doctype html><html><head><title>' + title + b'</title>'
        + b'<link rel="canonical" href="http://127.0.0.1' + path.encode() + b'">'
        + meta
        + b'<script type="application/ld+json" nonce="__NONCE__">{}</script>'
        + b'</head><body>' + body + b'</body></html>'
    )


@pytest.fixture
def clean_site():
    home = _html_page(b"Home", "/", _page_adds_meta("/"), b'<a href="/about">about</a><a href="https://example.com/x">external</a>')
    about = _html_page(b"About", "/about")
    owner = _html_page(b"Owner", "/owner", b"", b"private")
    universe = _html_page(b"Universe", "/universe", _page_adds_meta("/universe"))
    services = _html_page(b"Services", "/services", _page_adds_meta("/services"))
    robots = b"User-agent: *\nAllow: /\nAllow: /about\nSitemap: http://127.0.0.1/sitemap.xml\n"
    sitemap = b"""<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1/</loc></url><url><loc>http://127.0.0.1/about</loc></url></urlset>"""
    pages = {
        "/": (200, home, {}),
        "/about": (200, about, {}),
        "/owner": (404, owner, {"Cache-Control": "no-store"}),
        "/universe": (200, universe, {}),
        "/services": (200, services, {}),
        "/robots.txt": (200, robots, {"Content-Type": "text/plain; charset=utf-8"}),
        "/sitemap.xml": (200, sitemap, {"Content-Type": "application/xml"}),
    }
    server, base = _make_server(pages)
    yield base
    server.shutdown()


def test_live_site_check_passes_clean_site(clean_site, capsys):
    code = check.main(["--base-url", clean_site, "--check"])
    assert code == 0
    output = capsys.readouterr().out
    assert "PASS: live site check passed." in output
    assert "External links reported only: 1" in output


def test_live_site_check_catches_planted_failures(capsys):
    home = b"""<!doctype html><html><head><link rel="canonical" href="http://127.0.0.1/"><link rel="canonical" href="http://127.0.0.1/"></head><body><a href="/missing">broken</a></body></html>"""
    big = b"<title>Big</title><link rel='canonical' href='http://127.0.0.1/big'>" + b"x" * (400 * 1024)
    robots = b"User-agent: *\n"
    sitemap = b"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1/</loc></url><url><loc>http://127.0.0.1/</loc></url><url><loc>http://127.0.0.1/big</loc></url></urlset>"""
    pages = {
        "/": (200, home, {}),
        "/big": (200, big, {}),
        "/redirect": (301, b"", {"Location": "/elsewhere"}),
        "/robots.txt": (200, robots, {"Content-Type": "text/plain; charset=utf-8"}),
        "/sitemap.xml": (200, sitemap, {"Content-Type": "application/xml"}),
    }
    server, base = _make_server(pages)
    try:
        code = check.main(["--base-url", base, "--check"])
        assert code == 1
        output = capsys.readouterr().out
        assert "/: title 0" in output
        assert "/: canonical 2" in output
        assert "/big: size" in output
        assert "internal link /missing returned HTTP 404" in output
        assert "sitemap.xml lists a page more than once" in output
    finally:
        server.shutdown()


def test_live_site_check_reports_external_links_without_failing(capsys):
    home = _html_page(b"Home", "/", _page_adds_meta("/"), b'<a href="https://example.com/missing">external</a>')
    owner = _html_page(b"Owner", "/owner", b"", b"private")
    universe = _html_page(b"Universe", "/universe", _page_adds_meta("/universe"))
    services = _html_page(b"Services", "/services", _page_adds_meta("/services"))
    robots = b"User-agent: *\nSitemap: http://127.0.0.1/sitemap.xml\n"
    sitemap = b"""<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1/</loc></url></urlset>"""
    pages = {
        "/": (200, home, {}),
        "/owner": (404, owner, {"Cache-Control": "no-store"}),
        "/universe": (200, universe, {}),
        "/services": (200, services, {}),
        "/robots.txt": (200, robots, {"Content-Type": "text/plain; charset=utf-8"}),
        "/sitemap.xml": (200, sitemap, {"Content-Type": "application/xml"}),
    }
    server, base = _make_server(pages)
    try:
        code = check.main(["--base-url", base, "--check"])
        assert code == 0
        output = capsys.readouterr().out
        assert "External links reported only: 1" in output
    finally:
        server.shutdown()


def test_live_site_check_csp_helpers():
    csp = "default-src 'self'; script-src 'self' 'nonce-abc123'; style-src 'self' 'nonce-abc123'"
    assert check.parse_csp_nonce(csp) == "abc123"
    assert check.csp_script_src(csp) == "script-src 'self' 'nonce-abc123'"
    assert check.csp_has_unsafe_inline(csp) is False
    assert check.csp_has_unsafe_eval(csp) is False
    assert check.csp_has_unsafe(csp) is False
    unsafe = "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'"
    assert check.csp_has_unsafe(unsafe) is True
    html = '<script nonce="abc123">x()</script><script src="/a.js"></script><script>y()</script>'
    assert check.scripts_missing_nonce(html, "abc123") == ['<script>y()</script>']
    assert check.inline_script_tags(html) == ['<script nonce="abc123">x()</script>', '<script>y()</script>']


def test_parse_sitemap_ignores_image_locs():
    text = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
  <url>
    <loc>http://127.0.0.1/</loc>
    <image:image><image:loc>http://127.0.0.1/static/preview.png</image:loc></image:image>
  </url>
  <url><loc>http://127.0.0.1/about</loc></url>
</urlset>"""
    assert check._parse_sitemap(text) == ["/", "/about"]


def test_fetch_retries_transient_502_or_503(monkeypatch):
    statuses = [503, 502, 200]

    def fake_once(url, timeout=check.TIMEOUT_SECONDS):
        status = statuses.pop(0)
        return {
            "status": status,
            "body": b"",
            "headers": {},
            "final_url": url,
            "error": "",
        }

    monkeypatch.setattr(check, "_fetch_once", fake_once)
    sleeps = []
    result = check._fetch("http://example.com/", retries=3, sleep=sleeps.append)
    assert result["status"] == 200
    assert len(sleeps) == 2


def test_fetch_does_not_retry_under_construction_503(monkeypatch):
    calls = {"count": 0}

    def fake_once(url, timeout=check.TIMEOUT_SECONDS):
        calls["count"] += 1
        return {
            "status": 503,
            "body": b"Under construction | VacuaInterval",
            "headers": {},
            "final_url": url,
            "error": "",
        }

    monkeypatch.setattr(check, "_fetch_once", fake_once)
    sleeps = []
    result = check._fetch(
        "http://example.com/",
        retries=3,
        sleep=lambda delay: sleeps.append(delay) or (_ for _ in ()).throw(AssertionError("slept")),
    )
    assert result["status"] == 503
    assert calls["count"] == 1
    assert sleeps == []


def test_live_site_check_fails_on_genuine_200_with_missing_header(capsys):
    home = _html_page(b"Home", "/", _page_adds_meta("/"), b'<a href="/about">about</a>')
    about = _html_page(b"About", "/about")
    owner = _html_page(b"Owner", "/owner", b"", b"private")
    universe = _html_page(b"Universe", "/universe", _page_adds_meta("/universe"))
    services = _html_page(b"Services", "/services", _page_adds_meta("/services"))
    robots = b"User-agent: *\nSitemap: http://127.0.0.1/sitemap.xml\n"
    sitemap = b'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1/</loc></url></urlset>'
    pages = {
        "/": (200, home, {"X-Content-Type-Options": ""}),
        "/owner": (404, owner, {"Cache-Control": "no-store"}),
        "/universe": (200, universe, {}),
        "/services": (200, services, {}),
        "/robots.txt": (200, robots, {"Content-Type": "text/plain; charset=utf-8"}),
        "/sitemap.xml": (200, sitemap, {"Content-Type": "application/xml"}),
    }
    server, base = _make_server(pages)
    try:
        code = check.main(["--base-url", base, "--check"])
        assert code == 1
        output = capsys.readouterr().out
        assert "missing header X-Content-Type-Options" in output
    finally:
        server.shutdown()
