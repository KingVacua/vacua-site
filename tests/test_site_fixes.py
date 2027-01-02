"""Tests for the /fixes library page."""
from __future__ import annotations

from html import unescape

import pytest
from fastapi.testclient import TestClient

from app import fix_pages, fixes_data, main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_fixes_page_returns_200_and_holds_all_ten_titles(client):
    answer = client.get("/fixes")
    assert answer.status_code == 200
    for entry in fixes_data.FIXES:
        assert entry["title"] in answer.text


def test_fixes_known_slug_returns_200_and_holds_its_fix_line(client):
    entry = fixes_data.FIXES[0]
    answer = client.get("/fixes/" + entry["slug"])
    assert answer.status_code == 200
    assert entry["fix"] in answer.text


def test_legacy_detail_routes_redirect_to_canonical_pages(client):
    for entry in fixes_data.FIXES:
        slug = entry["slug"]
        response = client.get("/fixes/" + slug, follow_redirects=False)
        assert response.status_code == 301
        assert response.headers["location"] == "/fix/" + slug
        canonical = client.get(response.headers["location"])
        assert canonical.status_code == 200
        assert entry["fix"] in unescape(canonical.text)
        assert 'rel="canonical" href="https://vacuainterval.com/fix/' + slug + '"' in canonical.text
    response = client.get("/fixes/no-such-slug", follow_redirects=False)
    assert response.status_code == 301
    assert response.headers["location"] == "/fix/no-such-slug"
    assert client.get(response.headers["location"]).status_code == 404
    for entry in fix_pages.PAGES:
        response = client.get("/fixes/" + entry["slug"], follow_redirects=False)
        assert response.status_code == 301
        assert response.headers["location"] == "/fix/" + entry["slug"]
        assert client.get(response.headers["location"]).status_code == 200


def test_legacy_slugs_are_not_advertised_to_crawlers(client):
    sitemap = client.get("/sitemap.xml").text
    robots = client.get("/robots.txt").text
    for entry in fixes_data.FIXES:
        assert "/fix/" + entry["slug"] in sitemap
        assert "/fix/" + entry["slug"] in robots
        assert "/fixes/" + entry["slug"] not in sitemap
        assert "/fixes/" + entry["slug"] not in robots


def test_monitoring_uses_canonical_public_fix_paths():
    from scripts import launch_rehearsal, live_watch, smoke_live

    for entry in fixes_data.FIXES:
        canonical = "/fix/" + entry["slug"]
        legacy = "/fixes/" + entry["slug"]
        for paths in (launch_rehearsal.PUBLIC_PATHS, live_watch.PUBLIC_PATHS, smoke_live.PUBLIC_PATHS):
            assert canonical in paths
            assert legacy not in paths
    assert launch_rehearsal.PUBLIC_PATHS == main.PUBLIC_PAGES
    assert smoke_live.PUBLIC_PATHS == main.PUBLIC_PAGES


def test_filtered_family_pages_are_noindex(client):
    from app import ci_fixes

    assert 'name="robots" content="noindex' not in client.get("/fixes").text
    for key, _ in ci_fixes.FAMILIES:
        for suffix in ("", "&page=2", "&page=invalid"):
            html = client.get("/fixes?family=" + key + suffix).text
            assert 'name="robots" content="noindex, nofollow"' in html


def test_fixes_unknown_slug_returns_404(client):
    answer = client.get("/fixes/no-such-slug")
    assert answer.status_code == 404
