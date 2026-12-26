"""Tests for the under-construction home page and versioned static asset URLs."""
from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import assets, main
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
STYLE = ROOT / "app" / "static" / "style.css"


@pytest.fixture
def home(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_home_shows_the_logo_heading_and_no_old_selling_blocks(home):
    html = home.get("/").text

    assert CONTENT["home"]["heading"] == "Under construction."
    assert "<h1>Under construction.</h1>" in html
    assert html.count("<h1>") == 1
    assert 'src="/static/uo-logo.jpg?v=' in html
    assert 'alt="%s"' % CONTENT["home"]["logo_alt"] in unescape(html)
    assert 'width="1254" height="1254"' in html
    assert 'class="game-logo-link" href="/game/play/"' in html
    assert 'aria-label="%s"' % CONTENT["home"]["logo_link_label"] in html
    assert 'class="game-frame"' in html
    assert 'loading="lazy"' in html and 'decoding="async"' in html
    assert 'class="pricing"' not in html
    assert CONTENT["pricing"]["price"] not in html


def test_service_pages_show_the_price_plainly(home):
    html = home.get("/services").text

    assert "$9.77 a month" in CONTENT["pricing"]["price"]
    assert CONTENT["pricing"]["price"] in html
    assert CONTENT["pricing"]["note"] == "Cancel any time."
    assert CONTENT["pricing"]["note"] in html
    assert 'class="price"' in html


def test_home_sends_visitors_to_the_service_pages_with_one_button(home):
    html = home.get("/").text
    link = '<a class="button" href="/services">%s</a>' % (
        CONTENT["home"]["services_link"]
    )

    main = re.search(r"<main\b.*?</main>", html, re.S).group(0)

    assert CONTENT["home"]["services_link"] == "See the service pages"
    assert html.count(link) == 1
    assert main.count('class="button"') == 1
    assert 'href="/checks"' in html
    services = home.get("/services").text
    cta = '<a class="button" href="%s">%s</a>' % (
        CONTENT["pricing"]["cta_href"], CONTENT["pricing"]["cta"]
    )
    assert CONTENT["pricing"]["cta"] == "Request a scan"
    assert services.count(cta) >= 2


def test_game_loader_shares_the_game_theme_frame(home):
    html = home.get("/game/play/").text

    assert '<main id="main" tabindex="-1" class="game-frame">' in html
    assert 'class="game-logo-link"' not in html
    assert 'class="game-logo"' not in html


def test_home_keeps_the_waitlist_form_and_status(home):
    html = home.get("/").text

    assert 'action="/join"' in html
    assert CONTENT["home"]["signup"]["heading"] in html
    assert CONTENT["home"]["status"] in html


def test_asset_url_carries_the_short_hash_of_the_file_bytes():
    digest = assets.asset_hash(STYLE)
    url = assets.asset_url("style.css")

    assert re.fullmatch(r"[0-9a-f]{6}", digest)
    assert url == "/static/style.css?v=%s" % digest
    assert re.fullmatch(r"/static/style\.css\?v=[0-9a-f]{6}", url)


def test_every_public_page_asks_for_the_versioned_stylesheet(home):
    expected = assets.asset_url("style.css")

    for path in main.PUBLIC_PAGES:
        answer = home.get(path)
        assert answer.status_code == 200, path
        assert 'href="%s"' % expected in answer.text, path


def test_a_changed_byte_changes_the_hash(tmp_path):
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = first_dir / "style.css"
    second = second_dir / "style.css"
    first.write_bytes(b"body{margin:0}")
    second.write_bytes(b"body{margin:0}")

    assert assets.asset_url("style.css", directory=first_dir) == assets.asset_url(
        "style.css", directory=second_dir
    )
    second.write_bytes(b"body{margin:1px}")
    assert assets.asset_url("style.css", directory=first_dir) != assets.asset_url(
        "style.css", directory=second_dir
    )
    assert assets.asset_hash(first) != assets.asset_hash(second)


def test_asset_url_caches_until_the_file_changes(tmp_path):
    target = tmp_path / "style.css"
    target.write_bytes(b"body{margin:0}")

    first = assets.asset_url("style.css", directory=tmp_path)
    assert assets.asset_url("style.css", directory=tmp_path) == first
    target.write_bytes(b"body{margin:1}")
    assert assets.asset_url("style.css", directory=tmp_path) != first


def test_asset_url_falls_back_for_missing_or_unsafe_names(tmp_path):
    assert assets.asset_url("missing.css", directory=tmp_path) == "/static/missing.css"
    assert assets.asset_url("../secret.txt", directory=tmp_path) == "/static/../secret.txt"
    assert assets.asset_url("", directory=tmp_path) == "/static/"
