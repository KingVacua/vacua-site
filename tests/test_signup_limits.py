"""Limits on the public signup path: attempts per email and body size.

Each test uses a temporary SQLite file and a fake clock for the attempt window.
No database service, network, or real secrets are needed.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import limits, main, store
from form_helpers import with_form

KEY = "test-key-0123456789abcdef"
EMAIL = "reader@example.com"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    clock = {"now": START}
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(
        main.emailer,
        "send_confirmation",
        lambda to, link: "sent",
    )
    with TestClient(main.app) as client:
        yield client, db_path, clock


def read_rows(db_path, query):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(query).fetchall()
        except sqlite3.OperationalError:
            return []


def waitlist_rows(db_path):
    return read_rows(db_path, "select email from waitlist order by email")


def attempt_rows(db_path):
    return read_rows(db_path, "select email, attempted_at from signup_attempts")


def test_a_normal_signup_passes(site):
    client, db_path, _ = site

    answer = client.post(
        "/join", data=with_form({"email": EMAIL}, "waitlist"), follow_redirects=False
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1&mail=sent"
    assert waitlist_rows(db_path) == [(EMAIL,)]
    assert len(attempt_rows(db_path)) == 1


def test_the_sixth_attempt_in_the_window_is_refused(site):
    client, db_path, _ = site

    for _ in range(limits.SIGNUP_LIMIT):
        answer = client.post(
            "/join",
            data=with_form({"email": EMAIL}, "waitlist"),
            follow_redirects=False,
        )
        assert answer.status_code == 303

    refused = client.post(
        "/join", data=with_form({"email": EMAIL}, "waitlist"), follow_redirects=False
    )

    assert refused.status_code == 429
    assert refused.text == limits.TOO_MANY_LINE
    assert waitlist_rows(db_path) == [(EMAIL,)]
    assert len(attempt_rows(db_path)) == limits.SIGNUP_LIMIT


def test_the_limit_resets_after_the_window(site):
    client, db_path, clock = site

    for _ in range(limits.SIGNUP_LIMIT):
        client.post(
            "/join",
            data=with_form({"email": EMAIL}, "waitlist"),
            follow_redirects=False,
        )
    refused = client.post(
        "/join", data=with_form({"email": EMAIL}, "waitlist"), follow_redirects=False
    )
    assert refused.status_code == 429

    clock["now"] = START + timedelta(seconds=limits.SIGNUP_WINDOW_SECONDS + 1)
    answer = client.post(
        "/join", data=with_form({"email": EMAIL}, "waitlist"), follow_redirects=False
    )

    assert answer.status_code == 303
    assert answer.headers["location"].startswith("/?joined=1")
    assert waitlist_rows(db_path) == [(EMAIL,)]
    assert len(attempt_rows(db_path)) == 1


def test_a_rate_limited_request_writes_no_waitlist_row(site):
    client, db_path, clock = site
    store.ensure_table()
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "insert into signup_attempts (email, attempted_at) values (?, ?)",
            [(EMAIL, clock["now"].isoformat())] * limits.SIGNUP_LIMIT,
        )

    answer = client.post(
        "/join", data=with_form({"email": EMAIL}, "waitlist"), follow_redirects=False
    )

    assert answer.status_code == 429
    assert answer.text == limits.TOO_MANY_LINE
    assert waitlist_rows(db_path) == []
    assert len(attempt_rows(db_path)) == limits.SIGNUP_LIMIT


def test_an_oversized_body_is_refused_without_a_row(site):
    client, db_path, _ = site
    too_long = "email=" + ("a" * (limits.MAX_SIGNUP_BODY_BYTES + 100)) + "@example.com"

    answer = client.post(
        "/join",
        content=too_long.encode(),
        headers={"content-type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )

    assert answer.status_code == 413
    assert answer.text == limits.TOO_BIG_LINE
    assert waitlist_rows(db_path) == []
    assert attempt_rows(db_path) == []


def test_a_malformed_form_is_refused_without_a_row(site):
    client, db_path, _ = site

    for content, content_type in (
        (b'{"email": "reader@example.com"}', "application/json"),
        (b"not a multipart body", "multipart/form-data"),
    ):
        answer = client.post(
            "/join",
            content=content,
            headers={"content-type": content_type},
            follow_redirects=False,
        )
        assert answer.status_code == 400
        assert answer.text == limits.BAD_FORM_LINE

    assert waitlist_rows(db_path) == []
    assert attempt_rows(db_path) == []
