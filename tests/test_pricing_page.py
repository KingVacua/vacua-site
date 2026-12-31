"""Tests for the /pricing page route."""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from app import fixes_data, fix_pages, guides, main
from app.content import CONTENT


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_pricing_page_returns_200_and_shows_the_audit_price(client):
    answer = client.get("/pricing")

    assert answer.status_code == 200
    assert "<title>Pricing — VacuaInterval</title>" in answer.text
    assert CONTENT["pricing"]["price"] in answer.text
    assert "$9.77 a month" in answer.text
    assert 'class="pricing"' in answer.text


def test_pricing_page_shows_every_live_price_from_content(client):
    html = client.get("/pricing").text

    assert "Audit and repair" in html
    assert "One-off report" in html
    assert "Guide pack" in html
    assert "Broken build mail" in html
    for key in ("price", "one_time", "pack", "fix_log"):
        assert CONTENT["pricing"][key] in html, key
    assert CONTENT["pricing"]["fix_log"] == "$5 a log"
    assert "$9.77 a month" in html
    assert "$7.77" in html
    assert "$5 a log" in html
    assert "$5 a log, paid once" not in html


def test_pricing_page_takes_all_prices_from_the_content_source(client, monkeypatch):
    changed = copy.deepcopy(CONTENT)
    changed["pricing"]["price"] = "$24.00 a month for each repository"
    changed["pricing"]["one_time"] = "$8.88 one time"
    changed["pricing"]["pack"] = "$6 one time"
    changed["pricing"]["fix_log"] = "$4 a log"
    changed["pricing"]["price_lines"] = ("$4 a log",)
    monkeypatch.setitem(main.templates.env.globals, "content", changed)

    html = client.get("/pricing").text

    assert "$24.00 a month for each repository" in html
    assert "$8.88 one time" in html
    assert "$6 one time" in html
    assert "$4 a log" in html
    assert "9.77" not in html
    assert "7.77" not in html


def test_pricing_page_is_listed_in_sitemap_and_llms(client):
    assert "/pricing</loc>" in client.get("/sitemap.xml").text
    assert "(/pricing)" in client.get("/llms.txt").text


def test_pricing_page_lists_each_service_with_features_and_next_step(client):
    html = client.get("/pricing").text

    assert CONTENT["service_catalog"]["heading"] in html
    assert CONTENT["service_catalog"]["lead"] in html
    for item in CONTENT["service_catalog"]["items"]:
        assert item["name"] in html, item["name"]
        assert item["summary"] in html, item["name"]
        assert CONTENT["pricing"][item["price_key"]] in html, item["name"]
        assert 'href="%s"' % item["link"] in html, item["name"]
        assert item["link_label"] in html, item["name"]
        for trait in item["traits"]:
            assert trait in html, trait
    assert CONTENT["pricing"]["note"] in html


def test_footer_links_to_pricing_and_the_guides_link_goes_to_guides(client):
    for path in ("/", "/services", "/guides", "/fixes", "/pricing"):
        footer = client.get(path).text.split("<footer>", 1)[1]
        assert 'href="/pricing">Pricing</a>' in footer, path
        assert 'href="/guides">Guides</a>' in footer, path
        assert 'href="/checks">Guides</a>' not in footer, path


def test_guides_and_fix_pages_offer_the_scan_and_show_pricing(client):
    paths = ["/guides", "/fixes", "/fix"]
    paths += ["/guides/" + guide["slug"] for guide in guides.GUIDES]
    paths += ["/fixes/" + fix["slug"] for fix in fixes_data.FIXES]
    paths += ["/fix/" + fix["slug"] for fix in fix_pages.PAGES]
    link = '<a class="button" href="%s">%s</a>' % (
        CONTENT["pricing"]["cta_href"], CONTENT["pricing"]["cta"]
    )

    for path in paths:
        html = client.get(path).text
        assert link in html, path
        assert 'href="/pricing"' in html, path
