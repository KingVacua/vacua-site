"""Tests for the landing page and the waitlist routes. No network, no database."""

from html import unescape

from fastapi.testclient import TestClient

from app import main, store
from app.content import CONTENT
from form_helpers import with_form


def client(monkeypatch, saved=None, offline=False, begin_status=None):
    calls = []

    def fake_begin(
        email,
        token_hash="",
        expires_at=None,
        source="landing",
        verified=True,
        address="",
        found_via="",
        age=0,
    ):
        calls.append((email, source))
        return "offline" if offline else (begin_status or "new")

    monkeypatch.setattr(main.store, "begin", fake_begin)
    monkeypatch.setattr(main.store, "forget_token", lambda email: None)
    monkeypatch.setattr(main.store, "count_confirmed", lambda: saved)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app), calls


def test_health(monkeypatch):
    c, _ = client(monkeypatch)
    r = c.get("/healthz")
    assert r.status_code == 200
    assert r.text.strip() == "ok"


def test_health_down_says_one_plain_line_without_internal_words(monkeypatch):
    c, _ = client(monkeypatch)
    monkeypatch.setattr(main.store, "ping", lambda: False)

    r = c.get("/healthz")

    assert r.status_code == 503
    assert r.text.strip() == CONTENT["responses"]["health_down"]
    assert "database" not in r.text.lower()
    assert "postgres" not in r.text.lower()


def test_page_shows_under_construction_and_signup(monkeypatch):
    c, _ = client(monkeypatch)
    r = c.get("/")
    assert r.status_code == 200
    assert CONTENT["home"]["heading"] in r.text
    assert 'src="/static/uo-logo.jpg?v=' in r.text
    assert CONTENT["home"]["logo_alt"] in unescape(r.text)
    assert 'href="/game/play/"' in r.text
    assert 'href="/services"' in r.text
    assert 'action="/join"' in r.text
    assert CONTENT["home"]["signup"]["found_label"] in r.text
    for option in CONTENT["home"]["signup"]["found_options"]:
        assert option in r.text
    assert CONTENT["home"]["signup"]["age_label"] in r.text
    assert 'name="age"' in r.text
    assert CONTENT["home"]["signup"]["person_check"] in r.text
    assert 'name="person_check" type="checkbox"' in r.text
    assert CONTENT["forms"]["person_check"] not in r.text


def test_bad_email_is_refused(monkeypatch):
    c, calls = client(monkeypatch)
    r = c.post("/join", data={"email": "not-an-email"}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/?error=bad"
    assert calls == []


def test_join_rejects_bad_found_and_age(monkeypatch):
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    c, calls = client(monkeypatch)
    for field, value, error in (
        ("found_via", "", "found"),
        ("found_via", "A place that is not an option", "found"),
        ("age", "", "age"),
        ("age", "0", "age"),
        ("age", "121", "age"),
        ("age", "abc", "age"),
        ("age", "-3", "age"),
    ):
        data = with_form({"email": "reader@example.com"}, "waitlist")
        data[field] = value
        r = c.post("/join", data=data, follow_redirects=False)
        assert r.status_code == 303, (field, value)
        assert r.headers["location"] == "/?error=" + error, (field, value)
    assert calls == []


def test_good_email_is_saved(monkeypatch):
    c, calls = client(monkeypatch)
    r = c.post(
        "/join",
        data=with_form({"email": "Reader@Example.com "}, "waitlist"),
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/?joined=1&mail=off"
    assert calls == [("reader@example.com", "landing")]


def test_no_database_says_so(monkeypatch):
    c, _ = client(monkeypatch, offline=True)
    r = c.post(
        "/join",
        data=with_form({"email": "reader@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert r.headers["location"] == "/?error=offline"
    page = c.get("/?error=offline")
    assert CONTENT["home"]["errors"]["offline"] in page.text
    assert "not connected" not in page.text


def test_join_confirmation(monkeypatch):
    c, _ = client(monkeypatch, saved=12)
    page = c.get("/?joined=1&mail=sent")
    assert CONTENT["home"]["states"]["check"]["heading"] in page.text
    assert CONTENT["home"]["states"]["already"]["heading"] not in page.text
    assert CONTENT["home"]["count_line"].format(count=12) in page.text


def test_store_is_offline_without_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert store.enabled() is False
    assert store.add("reader@example.com") == "offline"
    assert store.begin("reader@example.com") == "offline"
    assert store.count() is None
    assert store.count_confirmed() is None
