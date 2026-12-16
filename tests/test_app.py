"""Tests for the landing page and the waitlist routes. No network, no database."""

from fastapi.testclient import TestClient

from app import main, store


def client(monkeypatch, saved=None, offline=False, begin_status=None):
    calls = []

    def fake_begin(email, token_hash="", expires_at=None, source="landing"):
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


def test_page_shows_the_promise(monkeypatch):
    c, _ = client(monkeypatch)
    r = c.get("/")
    assert r.status_code == 200
    assert "One universe." in r.text
    assert "Rift Wardens" in r.text
    assert 'action="/join"' in r.text


def test_bad_email_is_refused(monkeypatch):
    c, calls = client(monkeypatch)
    r = c.post("/join", data={"email": "not-an-email"}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/?error=bad"
    assert calls == []


def test_good_email_is_saved(monkeypatch):
    c, calls = client(monkeypatch)
    r = c.post("/join", data={"email": "Reader@Example.com "}, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/?joined=1&mail=off"
    assert calls == [("reader@example.com", "landing")]


def test_no_database_says_so(monkeypatch):
    c, _ = client(monkeypatch, offline=True)
    r = c.post("/join", data={"email": "reader@example.com"}, follow_redirects=False)
    assert r.headers["location"] == "/?error=offline"
    page = c.get("/?error=offline")
    assert "The list opens soon. Try again later." in page.text
    assert "not connected" not in page.text


def test_join_confirmation(monkeypatch):
    c, _ = client(monkeypatch, saved=12)
    page = c.get("/?joined=1&mail=sent")
    assert "Check your email." in page.text
    assert "You are on the list." not in page.text
    assert "12 confirmed on the list." in page.text


def test_store_is_offline_without_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert store.enabled() is False
    assert store.add("reader@example.com") == "offline"
    assert store.begin("reader@example.com") == "offline"
    assert store.count() is None
    assert store.count_confirmed() is None
