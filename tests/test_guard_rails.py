from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import guard, limits, main, security, store
from app.content import CONTENT

KEY = "test-key-0123456789abcdef"


@pytest.fixture
def client(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    guard.reset()
    store.ensure_table()
    with TestClient(main.app) as c:
        yield c, db_path


def test_csp_header_present(client):
    c, _ = client
    for path in ("/", "/services", "/pricing", "/book"):
        answer = c.get(path)
        assert "Content-Security-Policy" in answer.headers
    answer = c.get("/structured-data.json")
    assert "Content-Security-Policy" in answer.headers


def test_limiter_limit_hit_returns_429(client):
    c, _ = client
    guard.reset()
    for _ in range(guard.DEFAULT_ROUTE_LIMIT):
        c.post("/owner", data={})
    answer = c.post("/owner", data={})
    assert answer.status_code == 429
    assert "Retry-After" in answer.headers


def test_limiter_headers_correct():
    guard.reset()
    allowed, retry = guard.check_rate_limit("/route", "ip", limit=1, window=5)
    assert allowed is True
    allowed, retry = guard.check_rate_limit("/route", "ip", limit=1, window=5)
    assert allowed is False
    assert int(retry) >= 1


def test_limiter_body_cap_returns_413(client):
    c, _ = client
    answer = c.post(
        "/join",
        content=b"x" * 10000,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert answer.status_code == 413


def test_limiter_limits_are_per_route():
    guard.reset()
    for _ in range(3):
        guard.check_rate_limit("/a", "ip", limit=3, window=60)
    allowed_a, _ = guard.check_rate_limit("/a", "ip", limit=3, window=60)
    assert allowed_a is False
    allowed_b, _ = guard.check_rate_limit("/b", "ip", limit=3, window=60)
    assert allowed_b is True


def test_waitlist_bot_trap_drops_honeypot(client):
    c, db_path = client
    page = c.get("/")
    match = re.search(r'name="form_started" value="([^"]+)"', page.text)
    assert match
    token = match.group(1)
    answer = c.post(
        "/join",
        data={
            "email": "bot@example.com",
            "form_started": token,
            "found_via": "Search engine",
            "age": "30",
            "person_check": "yes",
            "website": "http://spam.example",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("select count(*) from waitlist").fetchone()[0]
    assert rows == 0


def test_waitlist_person_accepted(client):
    c, db_path = client
    page = c.get("/")
    match = re.search(r'name="form_started" value="([^"]+)"', page.text)
    token = match.group(1)
    answer = c.post(
        "/join",
        data={
            "email": "person@example.com",
            "form_started": token,
            "found_via": "Search engine",
            "age": "30",
            "person_check": "yes",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 303


def test_validation_helpers():
    assert guard.validate_email("good@example.com") == "good@example.com"
    assert guard.validate_email("bad") is None
    assert guard.validate_email("a" * 300 + "@example.com") is None

    assert guard.validate_name("Sam Reader") == "Sam Reader"
    assert guard.validate_name("") is None
    assert guard.validate_name("x" * 200) is None

    assert guard.validate_repository("owner/repo") == "owner/repo"
    assert guard.validate_repository("bad repo") is None
    assert guard.validate_repository("x" * 400) is None

    assert guard.validate_note("hello") == "hello"
    assert guard.validate_note("x" * 600) is None

    assert guard.validate_age("30") == 30
    assert guard.validate_age("0") is None
    assert guard.validate_age("abc") is None

    assert guard.validate_plan("monthly") == "monthly"
    assert guard.validate_plan("nope") is None


def test_escaping_breakout():
    value = "</script><img onerror=alert(1)>"
    jsonld = guard.escape_jsonld(value)
    assert "</script>" not in jsonld
    meta = guard.escape_meta(value)
    assert "<" not in meta
