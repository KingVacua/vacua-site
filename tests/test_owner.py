"""Tests for the private owner page and its single-field request actions."""
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import main, security, store

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def owner_site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    clock = {"now": START}
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, clock


def seed_waitlist(db_path, email, created_at, confirmed=False):
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into waitlist (email, source, created_at, confirmed_at)"
            " values (?, 'landing', ?, ?)",
            (email, created_at.isoformat(), created_at.isoformat() if confirmed else None),
        )


def seed_request(
    db_path,
    name,
    email,
    repository,
    note,
    created_at,
    owner_note="",
    handled_at=None,
):
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, owner_note, handled_at, created_at)"
            " values (?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                email,
                repository,
                note,
                owner_note,
                handled_at.isoformat() if handled_at else None,
                created_at.isoformat(),
            ),
        )
        return cur.lastrowid


def row_dict(db_path, table, row_id):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("select * from %s where id = ?" % table, (row_id,)).fetchone()
    return dict(row) if row is not None else None


def login(client):
    return client.get("/owner", params={"token": OWNER_TOKEN})


def test_missing_or_wrong_token_looks_like_unknown_path(owner_site, caplog):
    client, _db_path, _clock = owner_site
    unknown = client.get("/no-such-page")

    for path, params in (("/owner", {}), ("/owner", {"token": "wrong-token"})):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="app.main"):
            answer = client.get(path, params=params)

        assert answer.status_code == 404
        assert answer.text == unknown.text
        assert answer.headers["content-type"] == unknown.headers["content-type"]
        lines = [record.getMessage() for record in caplog.records]
        assert sum("owner" in line and "refused" in line for line in lines) == 1
        assert OWNER_TOKEN not in caplog.text
        assert "wrong-token" not in caplog.text
        assert OWNER_TOKEN not in answer.text


def test_good_token_shows_page_and_sets_cookie_that_works_next(owner_site):
    client, db_path, _clock = owner_site
    seed_waitlist(db_path, "early@example.com", START, confirmed=True)
    seed_waitlist(db_path, "late@example.com", START + timedelta(minutes=1))
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Please check the build.",
        START + timedelta(minutes=2),
    )

    first = login(client)

    assert first.status_code == 200
    assert "Waitlist signups (2)" in first.text
    assert "Service requests (1)" in first.text
    assert "Showing the newest 100." in first.text
    assert "early@example.com" in first.text
    assert "2026-01-01" in first.text
    assert "Confirmed" in first.text
    assert "Not confirmed" in first.text
    assert "Sam Reader" in first.text
    assert "sam@example.com" in first.text
    assert "https://example.org/acme/widgets" in first.text
    assert "Please check the build." in first.text
    assert "/owner/requests/%d/handled" % request_id in first.text
    assert "/owner/requests/%d/note" % request_id in first.text
    cookie = first.headers.get("set-cookie", "")
    assert "vacua_owner=" in cookie
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert "path=/" in cookie.lower()
    assert "secure" not in cookie.lower()

    second = client.get("/owner")

    assert second.status_code == 200
    assert "Sam Reader" in second.text
    assert "early@example.com" in second.text
    assert "set-cookie" not in second.headers


def test_owner_cookie_is_secure_on_https(owner_site, monkeypatch):
    client, _db_path, _clock = owner_site
    monkeypatch.setenv("VACUA_BASE_URL", "https://vacua.example")

    answer = login(client)

    assert answer.status_code == 200
    cookie = answer.headers.get("set-cookie", "").lower()
    assert "vacua_owner=" in cookie
    assert "secure" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie


def test_marking_handled_changes_one_field_and_nothing_else(owner_site):
    client, db_path, _clock = owner_site
    login(client)
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    before = row_dict(db_path, "service_requests", request_id)

    answer = client.post(
        "/owner/requests/%d/handled" % request_id, follow_redirects=False
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/owner?done=handled"
    after = row_dict(db_path, "service_requests", request_id)
    changed = [key for key in before if before[key] != after[key]]
    assert changed == ["handled_at"]
    page = client.get("/owner?done=handled")
    assert page.status_code == 200
    assert "Request marked handled." in page.text
    assert "Status: Handled" in page.text


def test_adding_note_changes_only_owner_note(owner_site):
    client, db_path, _clock = owner_site
    login(client)
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    before = row_dict(db_path, "service_requests", request_id)

    answer = client.post(
        "/owner/requests/%d/note" % request_id,
        data={"note": "Call Sam on Monday."},
        follow_redirects=False,
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/owner?done=note"
    after = row_dict(db_path, "service_requests", request_id)
    changed = [key for key in before if before[key] != after[key]]
    assert changed == ["owner_note"]
    assert after["owner_note"] == "Call Sam on Monday."
    assert after["note"] == "Visitor note."
    page = client.get("/owner?done=note")
    assert page.status_code == 200
    assert "Note saved." in page.text
    assert "Call Sam on Monday." in page.text


def test_owner_page_is_noindex_and_absent_from_sitemap_and_robots_allow(owner_site):
    client, _db_path, _clock = owner_site
    page = login(client)

    assert page.status_code == 200
    assert '<meta name="robots" content="noindex, nofollow">' in page.text
    assert "noindex" in page.headers.get("x-robots-tag", "").lower()
    for name, value in security.SECURITY_HEADERS.items():
        assert page.headers.get(name) == value
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    paths = [
        node.text
        for node in ElementTree.fromstring(sitemap.text).iter(
            "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"
        )
    ]
    assert not any((path or "").rstrip("/").endswith("/owner") for path in paths)
    robots = client.get("/robots.txt").text
    assert "Allow: /owner" not in robots


def test_long_lists_show_newest_100_and_say_so(owner_site):
    client, db_path, _clock = owner_site
    for index in range(105):
        stamp = START + timedelta(minutes=index)
        seed_waitlist(db_path, "reader-%03d@example.com" % index, stamp, confirmed=index % 2 == 0)
        seed_request(
            db_path,
            "Reader %03d" % index,
            "request-%03d@example.com" % index,
            "https://example.org/acme/app-%03d" % index,
            "Note %03d" % index,
            stamp,
        )

    page = login(client)

    assert page.status_code == 200
    assert page.text.count("Showing the newest 100.") == 2
    assert "Waitlist signups (105)" in page.text
    assert "Service requests (105)" in page.text
    for index in range(105):
        email = "reader-%03d@example.com" % index
        name = "Reader %03d" % index
        if index < 5:
            assert email not in page.text
            assert name not in page.text
        else:
            assert email in page.text
            assert name in page.text
    assert page.text.index("reader-104@example.com") < page.text.index("reader-005@example.com")
    assert page.text.index("Reader 104") < page.text.index("Reader 005")


def test_owner_page_has_no_token_key_or_database_text(owner_site):
    client, db_path, clock = owner_site
    seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        clock["now"],
    )

    page = login(client)

    assert page.status_code == 200
    lowered = page.text.lower()
    assert OWNER_TOKEN not in page.text
    assert KEY not in page.text
    assert str(db_path) not in page.text
    assert "VACUA_OWNER_TOKEN" not in page.text
    assert "RESEND_API_KEY" not in page.text
    assert "database" not in lowered
    assert "secret" not in lowered
    assert "postgres" not in lowered
