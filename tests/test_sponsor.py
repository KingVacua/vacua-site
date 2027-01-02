"""Tests for the sponsor slots and the /sponsor page."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, sponsor


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def slot_block(**overrides):
    block = {
        "enabled": True,
        "name": "Sample Sponsor",
        "url": "https://sponsor.test/spot",
        "line": "One plain line about the sponsor.",
        "start": "2000-01-01",
        "end": "2999-12-31",
    }
    block.update(overrides)
    return block


def config_with(header=None, footer=None, rates=None):
    return {
        "rates": rates or {"header": "$15 a month", "footer": "$10 a month"},
        "slots": {
            "header": slot_block(name="Header Sponsor", url="https://sponsor.test/header")
            if header is None
            else header,
            "footer": slot_block(name="Footer Sponsor", url="https://sponsor.test/footer")
            if footer is None
            else footer,
        },
    }


def use_config(monkeypatch, tmp_path, data) -> Path:
    path = tmp_path / "site_sponsor.json"
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(sponsor, "CONFIG_PATH", path)
    return path


def test_enabled_slots_render_one_plain_link_each_with_sponsored_text(
    client, monkeypatch, tmp_path
):
    use_config(monkeypatch, tmp_path, config_with())

    html = client.get("/services").text
    assert html.count("Sponsored") == 2
    assert html.count('rel="sponsored noopener"') == 2
    assert html.count('target="_blank"') >= 2
    header_link = (
        '<a href="https://sponsor.test/header" rel="sponsored noopener" '
        'target="_blank">Header Sponsor</a>'
    )
    footer_link = (
        '<a href="https://sponsor.test/footer" rel="sponsored noopener" '
        'target="_blank">Footer Sponsor</a>'
    )
    assert html.count(header_link) == 1
    assert html.count(footer_link) == 1
    assert html.index(header_link) < html.index("<main")
    assert html.index(footer_link) > html.index("</main>")
    assert html.count("sponsor.test") == 2
    assert "<iframe" not in html


def test_header_slot_shows_only_inside_its_date_window(monkeypatch, tmp_path):
    use_config(
        monkeypatch,
        tmp_path,
        config_with(header=slot_block(start="2026-12-25", end="2026-12-25")),
    )
    path = tmp_path / "site_sponsor.json"

    assert sponsor.slot("header", today=date(2026, 12, 25), path=path) is not None
    assert sponsor.slot("header", today=date(2026, 12, 24), path=path) is None
    assert sponsor.slot("header", today=date(2026, 12, 26), path=path) is None


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   \n",
        "not json",
        "[]",
        '"text"',
        "{}",
        '{"slots": []}',
        '{"slots": {"header": "yes"}}',
        '{"slots": {"header": {"enabled": true}}}',
        '{"slots": {"header": {"enabled": "true", "name": "X", '
        '"url": "https://sponsor.test/x", "line": "One line", '
        '"start": "2000-01-01", "end": "2999-12-31"}}}',
    ],
)
def test_empty_or_invalid_config_shows_nothing_at_all(
    client, monkeypatch, tmp_path, raw
):
    use_config(monkeypatch, tmp_path, raw)

    for path in ("/", "/services", "/sponsor"):
        html = client.get(path).text
        assert "Sponsored" not in html, path
        assert "sponsor.test" not in html, path
        assert 'rel="sponsored noopener"' not in html, path


def test_missing_config_file_shows_nothing_at_all(client, monkeypatch, tmp_path):
    monkeypatch.setattr(sponsor, "CONFIG_PATH", tmp_path / "missing.json")

    html = client.get("/services").text
    assert "Sponsored" not in html
    assert 'rel="sponsored noopener"' not in html


def test_config_past_end_date_shows_nothing(client, monkeypatch, tmp_path):
    use_config(
        monkeypatch,
        tmp_path,
        config_with(
            header=slot_block(start="2000-01-01", end="2000-01-02"),
            footer=slot_block(start="2999-01-01", end="2999-12-31"),
        ),
    )

    for path in ("/", "/services", "/sponsor"):
        html = client.get(path).text
        assert "Sponsored" not in html, path
        assert "Header Sponsor" not in html, path
        assert "Footer Sponsor" not in html, path


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,hello",
        "ftp://sponsor.test/spot",
        "mailto:sponsor@sponsor.test",
        "/sponsor",
        "//sponsor.test/spot",
        "https://",
        "https://user:secret@sponsor.test/spot",
        "sponsor.test/spot",
    ],
)
def test_bad_url_never_renders(client, monkeypatch, tmp_path, url):
    use_config(
        monkeypatch,
        tmp_path,
        config_with(
            header=slot_block(url=url),
            footer=slot_block(enabled=False),
        ),
    )

    for path in ("/", "/services", "/sponsor"):
        html = client.get(path).text
        assert "Sponsored" not in html, path
        assert "Header Sponsor" not in html, path
        assert 'rel="sponsored noopener"' not in html, path


def test_price_text_on_sponsor_page_matches_site_sponsor_json(
    client, monkeypatch, tmp_path
):
    shipped = json.loads(sponsor.CONFIG_PATH.read_text(encoding="utf-8"))
    assert shipped["rates"] == {"header": "$15 a month", "footer": "$10 a month"}
    shipped_page = client.get("/sponsor").text
    for name in ("header", "footer"):
        assert shipped["rates"][name] in shipped_page, name

    rates = {"header": "$21 a month", "footer": "$11 a month"}
    use_config(monkeypatch, tmp_path, config_with(rates=rates))
    changed = client.get("/sponsor").text
    for name in ("header", "footer"):
        assert rates[name] in changed, name
    assert "$15 a month" not in changed
    assert "$10 a month" not in changed


PAYPAL_LINK = "https://www.paypal.com/ncp/payment/SAMPLE123"
SQUARE_LINK = "https://square.link/u/SAMPLE456"


def test_sponsor_page_lists_rates_booking_and_safety(client, monkeypatch):
    monkeypatch.setenv("VACUA_PAYPAL_LINK", PAYPAL_LINK)
    monkeypatch.setenv("VACUA_SQUARE_LINK", SQUARE_LINK)
    page = client.get("/sponsor")
    assert page.status_code == 200
    html = page.text
    assert "$15 a month" in html
    assert "$10 a month" in html
    assert 'href="%s"' % PAYPAL_LINK in html
    assert 'href="%s"' % SQUARE_LINK in html
    assert "keeps no tracker of its own" in html
    assert "No data leaves the page" in html
    assert "Sponsored" not in html


def test_sponsor_page_shows_both_payment_names_and_has_no_third_party_script(
    client, monkeypatch
):
    monkeypatch.setenv("VACUA_PAYPAL_LINK", PAYPAL_LINK)
    monkeypatch.setenv("VACUA_SQUARE_LINK", SQUARE_LINK)
    html = client.get("/sponsor").text

    assert "Pay with PayPal" in html
    assert "Pay with Cash App" in html
    assert '@Jermontpowell' not in html
    assert "Jermontpowell" not in html
    assert "paypal.me" not in html
    assert "cash.app" not in html
    assert 'href="%s"' % PAYPAL_LINK in html
    assert 'href="%s"' % SQUARE_LINK in html
    for src in re.findall(r'<script[^>]+src=["\']([^"\']+)', html, re.I):
        assert src.startswith("/"), src
    assert not re.search(r'<iframe\b', html, re.I)
    assert not re.search(r'<img[^>]+src=["\']https?://', html, re.I)


def test_sponsor_page_is_linked_and_listed(client):
    for path in ("/", "/services", "/sponsor"):
        html = client.get(path).text
        assert 'href="/sponsor"' in html, path
    assert "/sponsor</loc>" in client.get("/sitemap.xml").text
    assert "(/sponsor)" in client.get("/llms.txt").text
