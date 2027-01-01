"""Tests for page weight, compression, share meta, print style and images."""
from __future__ import annotations

import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import assets, main, security
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "style.css"
CHECKER_SCRIPT = ROOT / "scripts" / "public_words_check.py"

# Budgets from the After numbers in docs/audits/site-speed.md, with headroom.
HTML_RAW_BUDGET = 10500
HTML_GZIP_BUDGET = 3450
CSS_RAW_BUDGET = 9600
CSS_GZIP_BUDGET = 2400
IMAGE_BUDGET = 5000


def load_checker():
    spec = importlib.util.spec_from_file_location(
        "public_words_check_site_speed", CHECKER_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


class HeadParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.title = []
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            key = values.get("property") or values.get("name")
            if key:
                self.meta[key] = values.get("content", "")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)


class ImageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.images.append(
                {key.lower(): (value or "") for key, value in attrs}
            )


def parse_head(html):
    parser = HeadParser()
    parser.feed(html)
    return "".join(parser.title).strip(), parser.meta


def test_every_public_page_has_share_meta_from_its_title_and_description(client):
    for path in main.PUBLIC_PAGES:
        answer = client.get(path)
        assert answer.status_code == 200, path
        title, meta = parse_head(answer.text)

        assert meta.get("og:title") == title, path
        assert meta.get("og:description") == meta.get("description"), path
        assert meta.get("og:description"), path
        assert meta.get("og:type") == "website", path
        assert meta.get("twitter:card") == "summary_large_image", path
        assert meta.get("twitter:title") == title, path
        assert meta.get("twitter:description") == meta.get("description"), path


def test_every_public_page_fits_the_html_byte_budget(client):
    for path in main.PUBLIC_PAGES:
        answer = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert answer.status_code == 200, path
        assert len(answer.content) <= HTML_RAW_BUDGET, (path, len(answer.content))
        assert answer.headers.get("content-encoding") == "gzip", path
        sent = int(answer.headers["content-length"])
        assert sent <= HTML_GZIP_BUDGET, (path, sent)
        assert "accept-encoding" in answer.headers.get("vary", "").lower(), path


def test_css_and_hashed_static_urls_fit_budget_and_cache_plainly(client):
    css_url = assets.asset_url("style.css")
    assert re.search(r"/static/style\.[0-9a-f]{6}\.css", css_url)
    css = client.get(css_url, headers={"Accept-Encoding": "gzip"})

    assert css.status_code == 200
    assert len(css.content) <= CSS_RAW_BUDGET
    assert css.headers.get("content-encoding") == "gzip"
    sent = int(css.headers["content-length"])
    assert sent <= CSS_GZIP_BUDGET, sent
    assert css.headers["cache-control"] == security.STATIC_CACHE_CONTROL
    assert "immutable" in css.headers["cache-control"]
    assert "max-age=31536000" in css.headers["cache-control"]
    assert "strict-transport-security" not in css.headers

    plain = client.get("/static/style.css", headers={"Accept-Encoding": "gzip"})
    assert plain.headers["cache-control"] == security.STATIC_CACHE_CONTROL

    image_url = assets.asset_url("preview.png")
    assert re.search(r"/static/preview\.[0-9a-f]{6}\.png", image_url)
    image = client.get(image_url, headers={"Accept-Encoding": "gzip"})
    assert image.status_code == 200
    assert image.headers["cache-control"] == security.STATIC_CACHE_CONTROL
    assert "content-encoding" not in image.headers
    assert len(image.content) <= IMAGE_BUDGET
    assert int(image.headers["content-length"]) == len(image.content)
    assert "strict-transport-security" not in image.headers


def test_text_is_compressed_only_when_the_client_accepts_gzip(client):
    packed = client.get("/universe", headers={"Accept-Encoding": "gzip"})
    plain = client.get("/universe", headers={"Accept-Encoding": "identity"})

    assert packed.headers.get("content-encoding") == "gzip"
    assert "content-encoding" not in plain.headers
    import re
    assert re.sub(rb'nonce="[^"]*"', b'nonce=""', packed.content) == re.sub(rb'nonce="[^"]*"', b'nonce=""', plain.content)
    assert int(packed.headers["content-length"]) < len(packed.content)
    assert "accept-encoding" in packed.headers.get("vary", "").lower()


def test_every_rendered_image_has_size_alt_and_lazy_loading():
    pages = checker.render_public_pages()
    seen = []
    for label, html in pages:
        parser = ImageParser()
        parser.feed(html)
        for image in parser.images:
            seen.append((label, image))
            assert image.get("src"), (label, image)
            assert image.get("alt", "").strip(), (label, image)
            assert re.fullmatch(r"[1-9][0-9]*", image.get("width", "")), (
                label,
                image,
            )
            assert re.fullmatch(r"[1-9][0-9]*", image.get("height", "")), (
                label,
                image,
            )
            assert image.get("loading") in (None, "", "lazy"), (label, image)
            assert image.get("decoding") == "async", (label, image)
    assert seen, "no image state was rendered"


def test_print_style_hides_navigation_and_buttons_but_keeps_content():
    css = STYLE.read_text(encoding="utf-8")
    assert "@media print" in css
    block = css[css.index("@media print"):]
    first_rule = block.split("{", 1)[1].split("}", 1)[0]
    assert re.search(r"display:\s*none", first_rule)
    for part in (
        "header", ".site-header", "footer", ".skip", ".start-strip", ".button", "button",
    ):
        assert part in first_rule, part
    assert re.search(r"break-inside:\s*avoid", block)
    assert re.search(r"font-size:\s*var\(--font-small\)", block)


def test_preview_image_keeps_its_share_dimensions():
    data = (ROOT / "app" / CONTENT["site"]["preview_image"].lstrip("/")).read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    assert (width, height) == (
        CONTENT["site"]["preview_image_width"],
        CONTENT["site"]["preview_image_height"],
    )
    assert len(data) <= IMAGE_BUDGET
