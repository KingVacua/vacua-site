"""Tests for the selling home page and versioned static asset URLs."""
from __future__ import annotations

import re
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


def test_home_headline_says_what_the_visitor_gets(home):
    html = home.get("/").text

    assert CONTENT["home"]["headline_line_one"] == "GitHub Actions that keep working."
    assert CONTENT["home"]["headline_line_two"] == "Fixed for you, watched every month."
    assert "<h1>%s<br>%s</h1>" % (
        CONTENT["home"]["headline_line_one"],
        CONTENT["home"]["headline_line_two"],
    ) in html
    assert html.count("<h1>") == 1


def test_home_shows_the_price_plainly(home):
    html = home.get("/").text

    assert "$19.77 a month" in CONTENT["pricing"]["price"]
    assert CONTENT["pricing"]["price"] in html
    assert CONTENT["pricing"]["note"] == "Cancel any time."
    assert "Cancel any time." in html
    assert 'class="price"' in html


def test_home_repeats_one_clear_call_to_action_top_and_bottom(home):
    html = home.get("/").text
    link = '<a class="button" href="/services#request">Request a scan</a>'

    assert CONTENT["pricing"]["cta"] == "Request a scan"
    assert html.count(link) == 2
    first = html.index(link)
    second = html.index(link, first + 1)
    assert first < html.index(CONTENT["home"]["cards"][0]["heading"])
    assert second > html.index(CONTENT["home"]["who"])
    assert '<section class="join next-step">' in html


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


def test_asset_url_falls_back_for_missing_or_unsafe_names(tmp_path):
    assert assets.asset_url("missing.css", directory=tmp_path) == "/static/missing.css"
    assert assets.asset_url("../secret.txt", directory=tmp_path) == "/static/../secret.txt"
    assert assets.asset_url("", directory=tmp_path) == "/static/"
