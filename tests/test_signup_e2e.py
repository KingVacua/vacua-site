"""End-to-end signup tests with a temporary SQLite file.

These tests start the FastAPI app, post the waitlist form, and read the saved
row from the local database. They need no database service, no network, and no
real secrets.
"""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import main

KEY = "test-key-0123456789abcdef"
EMAIL = "reader@example.com"


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    sent = []
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setattr(
        main.emailer,
        "send_confirmation",
        lambda to, link: sent.append((to, link)) or "sent",
    )
    return TestClient(main.app), db_path, sent


def rows(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select email, source, confirmed_at, token_hash from waitlist order by email"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


def test_valid_signup_stores_a_row_and_shows_success(site):
    client, db_path, sent = site

    answer = client.post(
        "/join", data={"email": " Reader@Example.com "}, follow_redirects=False
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1&mail=sent"
    page = client.get(answer.headers["location"])
    assert page.status_code == 200
    assert "Check your email." in page.text
    assert "You are on the list." not in page.text

    stored = rows(db_path)
    assert len(stored) == 1
    email, source, confirmed_at, token_hash = stored[0]
    assert email == EMAIL
    assert source == "landing"
    assert confirmed_at is None
    assert token_hash
    assert len(sent) == 1
    assert sent[0][0] == EMAIL
    assert "/confirm?token=" in sent[0][1]


def test_duplicate_email_keeps_one_row_and_shows_pending(site):
    client, db_path, sent = site

    first = client.post("/join", data={"email": EMAIL}, follow_redirects=False)
    assert first.status_code == 303
    assert first.headers["location"] == "/?joined=1&mail=sent"

    second = client.post(
        "/join", data={"email": "READER@example.com"}, follow_redirects=False
    )
    assert second.status_code == 303
    assert second.headers["location"] == "/?joined=1&mail=pending"

    page = client.get(second.headers["location"])
    assert page.status_code == 200
    assert "Check your email." in page.text
    assert "mail I sent earlier" in page.text
    assert len(rows(db_path)) == 1
    assert len(sent) == 1


def test_signup_without_mail_settings_still_saves_the_row(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    client = TestClient(main.app)

    answer = client.post(
        "/join", data={"email": EMAIL}, follow_redirects=False
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1&mail=off"
    page = client.get(answer.headers["location"])
    assert page.status_code == 200
    assert "Saved, not confirmed." in page.text
    assert len(rows(db_path)) == 1


def assert_refused(site, data):
    client, db_path, sent = site

    answer = client.post("/join", data=data, follow_redirects=False)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?error=bad"
    page = client.get(answer.headers["location"])
    assert page.status_code == 200
    assert "That email looks wrong." in page.text
    assert rows(db_path) == []
    assert sent == []


def test_bad_email_is_refused_without_a_crash(site):
    assert_refused(site, {"email": "not-an-email"})


def test_empty_email_is_refused_without_a_crash(site):
    assert_refused(site, {"email": ""})


def test_whitespace_email_is_refused_without_a_crash(site):
    assert_refused(site, {"email": "   "})


def test_missing_email_field_is_refused_without_a_crash(site):
    assert_refused(site, {"source": "landing"})
