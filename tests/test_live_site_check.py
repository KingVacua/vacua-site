import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts import live_site_check as check

REQUIRED_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy-Report-Only": "default-src 'self'",
}


def _make_server(pages):
    class Handler(BaseHTTPRequestHandler):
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
            merged = dict(REQUIRED_HEADERS)
            merged.update(headers or {})
            headers = merged
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            if "Content-Type" not in headers:
                self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, "http://127.0.0.1:%d" % server.server_port


@pytest.fixture
def clean_site():
    home = b"""<!doctype html><html><head><title>Home</title><link rel="canonical" href="http://127.0.0.1/"><script type="application/ld+json">{}</script></head><body><a href="/about">about</a><a href="https://example.com/x">external</a></body></html>"""
    about = b"""<!doctype html><html><head><title>About</title><link rel="canonical" href="http://127.0.0.1/about"><script type="application/ld+json">{}</script></head><body>ok</body></html>"""
    robots = b"User-agent: *\nAllow: /\nAllow: /about\nSitemap: http://127.0.0.1/sitemap.xml\n"
    sitemap = b"""<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1/</loc></url><url><loc>http://127.0.0.1/about</loc></url></urlset>"""
    pages = {
        "/": (200, home, {}),
        "/about": (200, about, {}),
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
    home = b"""<!doctype html><html><head><title>Home</title><link rel="canonical" href="http://127.0.0.1/"><script type="application/ld+json">{}</script></head><body><a href="https://example.com/missing">external</a></body></html>"""
    robots = b"User-agent: *\nSitemap: http://127.0.0.1/sitemap.xml\n"
    sitemap = b"""<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>http://127.0.0.1/</loc></url></urlset>"""
    pages = {
        "/": (200, home, {}),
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
