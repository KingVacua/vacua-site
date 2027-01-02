"""Tests for the read-only opening gate and cutover doc."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import fix_pages, fixes_data, guides, main, store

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


def test_read_only_opening_allows_exact_public_set(site, monkeypatch):
    monkeypatch.setenv("VACUA_CONSTRUCTION", "1")
    monkeypatch.setenv("VACUA_READ_ONLY", "1")
    allowed = ["/", "/fix", "/guides", "/security", "/terms", "/privacy"]
    allowed += ["/fix/" + page["slug"] for page in fix_pages.PAGES]
    allowed += ["/fix/" + page["slug"] for page in fixes_data.FIXES]
    allowed += ["/guides/" + guide["slug"] for guide in guides.GUIDES]
    for path in allowed:
        answer = site.get(path)
        assert answer.status_code == 200, path
        assert "Under construction." not in answer.text, path


def test_read_only_opening_keeps_forms_invoice_status_owner_and_bot_closed(site, monkeypatch):
    monkeypatch.setenv("VACUA_CONSTRUCTION", "1")
    monkeypatch.setenv("VACUA_READ_ONLY", "1")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
    closed_get = (
        "/services",
        "/report",
        "/pack",
        "/pricing",
        "/read",
        "/checks",
        "/contact",
        "/faq",
        "/limits",
        "/sponsor",
        "/fixes",
        "/fixes/missing-permission",
        "/fix-log",
        "/invoice/VAC-2026-0001",
        "/status/example-key",
        "/owner",
        "/owner/export",
        "/owner/bot/run",
        "/robots.txt",
        "/sitemap.xml",
        "/fix/no-such-fix",
        "/guides/no-such-guide",
    )
    for path in closed_get:
        answer = site.get(path, follow_redirects=False)
        assert answer.status_code == 503, path
        assert answer.text.strip() == "Under construction.", path
        assert answer.headers.get("X-Robots-Tag") == "noindex, nofollow", path
        assert answer.headers.get("retry-after") == "3600", path
    closed_post = (
        "/join",
        "/services/request",
        "/csp-report",
        "/owner/bot/run",
        "/leave",
        "/confirm/x",
        "/fix",
        "/",
    )
    for path in closed_post:
        answer = site.post(path, data={}, follow_redirects=False)
        assert answer.status_code == 503, path
        assert answer.text.strip() == "Under construction.", path
        assert answer.headers.get("X-Robots-Tag") == "noindex, nofollow", path


def test_construction_screen_without_read_only_still_closes_pages(site, monkeypatch):
    monkeypatch.setenv("VACUA_CONSTRUCTION", "1")
    monkeypatch.delenv("VACUA_READ_ONLY", raising=False)
    for path in ("/", "/fix", "/terms", "/privacy", "/guides"):
        answer = site.get(path)
        assert answer.status_code == 503, path
        assert answer.headers.get("X-Robots-Tag") == "noindex, nofollow", path
    assert site.get("/security").status_code == 200


def test_cutover_doc_names_routes_worker_paths_and_render_value():
    text = (ROOT / "docs" / "READ_ONLY_OPENING.md").read_text(encoding="utf-8")
    for item in (
        "VACUA_READ_ONLY=1",
        "vacuainterval.com/fix",
        "vacuainterval.com/fix/*",
        "vacuainterval.com/guides",
        "vacuainterval.com/security",
        "vacuainterval.com/terms",
        "vacuainterval.com/privacy",
        "vacuainterval.com/static/*",
        "Cloudflare Worker",
        "Reverse",
    ):
        assert item in text, item
