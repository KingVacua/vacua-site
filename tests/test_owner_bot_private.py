"""Tests that bot data stays owner-only and owner routes refuse visitors."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, store

ROOT = Path(__file__).resolve().parent.parent
KEY = "test-key-0123456789abcdef"
START = datetime(2026, 1, 1, 12, 0)


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setattr(store, "_now", lambda: START)
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client


def test_public_pages_sitemap_and_robots_expose_no_bot_data(site):
    markers = ("kalshi", "bot_runs", "bot last run", "dry scan", "run bot dry scan")
    for path in main.PUBLIC_PAGES:
        html = site.get(path).text
        for marker in markers:
            assert marker not in html.lower(), (path, marker)
    for path in ("/robots.txt", "/sitemap.xml", "/llms.txt"):
        text = site.get(path).text.lower()
        for marker in markers:
            assert marker not in text, (path, marker)
        assert "/owner" not in text and "/owner/bot/run" not in text


def test_owner_and_bot_routes_refuse_visitor_without_owner_cookie(site, monkeypatch):
    monkeypatch.setenv("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
    before = len(store.bot_runs())
    for method, path in (
        ("GET", "/owner"),
        ("GET", "/owner/bot/run"),
        ("POST", "/owner/bot/run"),
        ("GET", "/owner/export"),
    ):
        answer = site.request(method, path, follow_redirects=False)
        assert answer.status_code in (401, 403, 404, 405), (method, path)
        assert "Requests and signups" not in answer.text
        assert "Run bot dry scan" not in answer.text
    assert len(store.bot_runs()) == before
    owner_template = (ROOT / "app/templates/owner.html").read_text()
    assert "bot_last_run" in owner_template
    assert "Warning: last run is older than 6 hours." in owner_template
    assert 'action="/owner/bot/run"' in owner_template


def test_public_data_routes_expose_no_bot_data(site):
    markers = ("kalshi", "bot_runs", "bot last run", "dry scan", "run bot dry scan")
    for path in ("/structured-data.json", "/feed.xml", "/llms.txt", "/robots.txt", "/sitemap.xml"):
        answer = site.get(path)
        assert answer.status_code == 200, path
        text = answer.text.lower()
        for marker in markers:
            assert marker not in text, (path, marker)
        assert "/owner" not in text and "/owner/bot/run" not in text
