"""Tests for the private owner page and its single-field request actions."""
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import limits, main, owner, security, store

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
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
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


def cookie_pair(answer):
    header = answer.headers.get("set-cookie", "")
    first = header.split(";", 1)[0]
    assert first.startswith("vacua_owner="), header
    return first


def form_token_from(html):
    match = re.search(r'name="owner_form" value="([0-9a-f]{64})"', html)
    assert match, "owner form token not found"
    return match.group(1)


def fake_request(scheme="http", host="10.0.0.2", headers=None):
    raw_headers = [
        (name.lower().encode("latin1"), value.encode("latin1"))
        for name, value in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": scheme,
        "path": "/owner",
        "raw_path": b"/owner",
        "query_string": b"",
        "headers": raw_headers,
        "client": (host, 12345),
        "server": ("testserver", 80),
    }
    return Request(scope)


def test_missing_or_wrong_token_looks_like_unknown_path(owner_site, caplog):
    client, _db_path, _clock = owner_site
    unknown = client.get("/no-such-page")

    for path, params in (("/owner", {}), ("/owner", {"token": "wrong-token"})):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="app.main"):
            answer = client.get(path, params=params)

        assert answer.status_code == 404
        assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)
        assert answer.headers["content-type"] == unknown.headers["content-type"]
        assert answer.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
        assert answer.headers.get("x-robots-tag") == security.OWNER_ROBOTS_HEADER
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
    assert "/owner/requests/%d/start-audit" % request_id in first.text
    assert "/owner/requests/%d/handled" % request_id in first.text
    assert "/owner/requests/%d/note" % request_id in first.text
    assert first.text.count('name="owner_form"') == 4
    cookie = first.headers.get("set-cookie", "")
    assert "vacua_owner=" in cookie
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert "path=/owner" in cookie.lower()
    assert "max-age=%d" % owner.COOKIE_MAX_AGE in cookie.lower()
    assert "secure" not in cookie.lower()

    second = client.get("/owner")

    assert second.status_code == 200
    assert "Sam Reader" in second.text
    assert "early@example.com" in second.text
    assert "set-cookie" not in second.headers


def test_owner_cookie_on_direct_https_is_secure_and_works_next(owner_site):
    _client, _db_path, _clock = owner_site

    with TestClient(main.app, base_url="https://testserver") as client:
        answer = login(client)

        assert answer.status_code == 200
        cookie = answer.headers.get("set-cookie", "").lower()
        assert "vacua_owner=" in cookie
        assert "secure" in cookie
        assert "httponly" in cookie
        assert "samesite=lax" in cookie
        assert "path=/owner" in cookie
        assert "max-age=%d" % owner.COOKIE_MAX_AGE in cookie

        second = client.get("/owner")
        assert second.status_code == 200
        assert "set-cookie" not in second.headers


def test_owner_cookie_behind_trusted_proxy_matches_https(owner_site, monkeypatch):
    _client, _db_path, _clock = owner_site
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")

    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.1", 50000)
    ) as client:
        answer = client.get(
            "/owner",
            params={"token": OWNER_TOKEN},
            headers={"X-Forwarded-Proto": "https"},
        )

        assert answer.status_code == 200
        cookie = answer.headers.get("set-cookie", "").lower()
        assert "vacua_owner=" in cookie
        assert "secure" in cookie
        assert "httponly" in cookie
        assert "samesite=lax" in cookie
        assert "path=/owner" in cookie
        assert "max-age=%d" % owner.COOKIE_MAX_AGE in cookie

        second = client.get(
            "/owner",
            headers={
                "X-Forwarded-Proto": "https",
                "Cookie": cookie_pair(answer),
            },
        )
        assert second.status_code == 200
        assert "set-cookie" not in second.headers


def test_owner_cookie_ignores_forwarded_header_from_unnamed_proxy(
    owner_site, monkeypatch
):
    _client, _db_path, _clock = owner_site
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")

    with TestClient(
        main.app, base_url="http://testserver", client=("10.0.0.2", 50000)
    ) as client:
        answer = client.get(
            "/owner",
            params={"token": OWNER_TOKEN},
            headers={"X-Forwarded-Proto": "https"},
        )

        assert answer.status_code == 200
        cookie = answer.headers.get("set-cookie", "").lower()
        assert "vacua_owner=" in cookie
        assert "secure" not in cookie
        assert "path=/owner" in cookie


def test_owner_cookie_ignores_forwarded_header_when_proxy_is_not_trusted(
    owner_site,
):
    client, _db_path, _clock = owner_site

    answer = client.get(
        "/owner",
        params={"token": OWNER_TOKEN},
        headers={"X-Forwarded-Proto": "https"},
    )

    assert answer.status_code == 200
    cookie = answer.headers.get("set-cookie", "").lower()
    assert "vacua_owner=" in cookie
    assert "secure" not in cookie
    assert "path=/owner" in cookie


def test_request_is_secure_reads_only_a_named_proxy_header(monkeypatch):
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    assert security.request_is_secure(fake_request(scheme="https")) is True
    assert (
        security.request_is_secure(
            fake_request(scheme="http", headers={"x-forwarded-proto": "https"})
        )
        is False
    )

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "10.0.0.1")
    assert (
        security.request_is_secure(
            fake_request(
                host="10.0.0.1", headers={"x-forwarded-proto": "https"}
            )
        )
        is True
    )
    assert (
        security.request_is_secure(
            fake_request(
                host="10.0.0.2", headers={"x-forwarded-proto": "https"}
            )
        )
        is False
    )
    assert (
        security.request_is_secure(
            fake_request(
                host="10.0.0.1", headers={"forwarded": "for=1.2.3.4;proto=https"}
            )
        )
        is True
    )

    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "yes")
    assert (
        security.request_is_secure(
            fake_request(
                host="10.0.0.2", headers={"x-forwarded-proto": "https"}
            )
        )
        is True
    )
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "not a proxy")
    assert (
        security.request_is_secure(
            fake_request(
                host="10.0.0.2", headers={"x-forwarded-proto": "https"}
            )
        )
        is False
    )


def test_owner_cookie_works_next_visit_and_fails_after_lifetime(
    owner_site, monkeypatch, caplog
):
    client, _db_path, clock = owner_site
    monkeypatch.setattr(main.owner, "_now", lambda: clock["now"].timestamp())

    first = login(client)
    assert first.status_code == 200
    second = client.get("/owner")
    assert second.status_code == 200

    clock["now"] = clock["now"] + timedelta(seconds=owner.COOKIE_MAX_AGE + 1)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.main"):
        expired = client.get("/owner")

    assert expired.status_code == 404
    unknown = client.get("/no-such-page")
    assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', expired.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)
    lines = [record.getMessage() for record in caplog.records]
    assert sum("owner" in line and "refused" in line for line in lines) == 1
    assert OWNER_TOKEN not in caplog.text


def test_marking_handled_changes_one_field_and_nothing_else(owner_site):
    client, db_path, _clock = owner_site
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    token = form_token_from(login(client).text)
    before = row_dict(db_path, "service_requests", request_id)

    answer = client.post(
        "/owner/requests/%d/handled" % request_id,
        data={"owner_form": token},
        follow_redirects=False,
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
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    token = form_token_from(login(client).text)
    before = row_dict(db_path, "service_requests", request_id)

    answer = client.post(
        "/owner/requests/%d/note" % request_id,
        data={"note": "Call Sam on Monday.", "owner_form": token},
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
    assert page.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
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


def test_bad_owner_token_tries_are_limited_per_address_with_one_wait_line(
    owner_site,
):
    client, _db_path, clock = owner_site
    unknown = client.get("/no-such-page")
    bad_params = ({}, {"token": "short"}, {"token": "wrong-token"})

    for index in range(limits.OWNER_TRY_LIMIT):
        answer = client.get("/owner", params=bad_params[index % len(bad_params)])
        assert answer.status_code == 404
        assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)
        assert answer.headers["content-type"] == unknown.headers["content-type"]

    wait_lines = []
    for params in bad_params:
        answer = client.get("/owner", params=params)
        assert answer.status_code == 429
        assert answer.headers["retry-after"] == str(limits.OWNER_TRY_WINDOW_SECONDS)
        assert answer.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
        assert "noindex" in answer.headers.get("x-robots-tag", "").lower()
        assert OWNER_TOKEN not in answer.text
        supplied = params.get("token", "")
        if supplied:
            assert supplied not in answer.text
        wait_lines.append(answer.text)
    assert wait_lines == [limits.OWNER_WAIT_LINE] * 3

    blocked = client.get("/owner", params={"token": OWNER_TOKEN})
    assert blocked.status_code == 429
    assert blocked.text == limits.OWNER_WAIT_LINE

    with TestClient(main.app, client=("10.0.0.9", 50000)) as other:
        allowed = other.get("/owner", params={"token": OWNER_TOKEN})
        assert allowed.status_code == 200

    clock["now"] = START + timedelta(seconds=limits.OWNER_TRY_WINDOW_SECONDS + 1)
    later = client.get("/owner", params={"token": OWNER_TOKEN})
    assert later.status_code == 200


def test_owner_action_forms_need_session_bound_token_and_same_origin(
    owner_site, monkeypatch
):
    client, db_path, _clock = owner_site
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    before = row_dict(db_path, "service_requests", request_id)
    handled_url = "/owner/requests/%d/handled" % request_id
    note_url = "/owner/requests/%d/note" % request_id
    page = login(client)
    token = form_token_from(page.text)

    with TestClient(main.app, client=("10.0.0.13", 50000)) as anonymous:
        no_session = anonymous.post(
            handled_url, data={"owner_form": token}, follow_redirects=False
        )
        assert no_session.status_code == 404
        query_only = anonymous.post(
            handled_url,
            params={"token": OWNER_TOKEN},
            data={"owner_form": token},
            follow_redirects=False,
        )
        assert query_only.status_code == 404

    missing = client.post(handled_url, follow_redirects=False)
    assert missing.status_code == 404
    wrong = client.post(
        handled_url, data={"owner_form": "0" * 64}, follow_redirects=False
    )
    assert wrong.status_code == 404
    cross_site = client.post(
        handled_url,
        data={"owner_form": token},
        headers={"Origin": "https://evil.example"},
        follow_redirects=False,
    )
    assert cross_site.status_code == 404
    cross_referer = client.post(
        handled_url,
        data={"owner_form": token},
        headers={"Referer": "https://evil.example/page"},
        follow_redirects=False,
    )
    assert cross_referer.status_code == 404
    assert row_dict(db_path, "service_requests", request_id) == before

    first_client = TestClient(main.app, client=("10.0.0.11", 50000))
    second_client = TestClient(main.app, client=("10.0.0.12", 50000))
    with first_client as one, second_client as two:
        monkeypatch.setattr(main.owner, "_now", lambda: START.timestamp())
        page_one = one.get("/owner", params={"token": OWNER_TOKEN})
        token_one = form_token_from(page_one.text)
        monkeypatch.setattr(main.owner, "_now", lambda: START.timestamp() + 1)
        page_two = two.get("/owner", params={"token": OWNER_TOKEN})
        assert cookie_pair(page_one) != cookie_pair(page_two)
        other_session = two.post(
            handled_url, data={"owner_form": token_one}, follow_redirects=False
        )
        assert other_session.status_code == 404
        wrong_note = one.post(
            note_url,
            data={"note": "Call Sam.", "owner_form": "0" * 64},
            follow_redirects=False,
        )
        assert wrong_note.status_code == 404
        evil_note = one.post(
            note_url,
            data={"note": "Call Sam.", "owner_form": token_one},
            headers={"Origin": "https://evil.example"},
            follow_redirects=False,
        )
        assert evil_note.status_code == 404
        handled = one.post(
            handled_url,
            data={"owner_form": token_one},
            headers={"Origin": "http://testserver"},
            follow_redirects=False,
        )
        assert handled.status_code == 303
        saved = one.post(
            note_url,
            data={"note": "Call Sam Monday.", "owner_form": token_one},
            headers={"Referer": "http://testserver/owner"},
            follow_redirects=False,
        )
        assert saved.status_code == 303

    after = row_dict(db_path, "service_requests", request_id)
    assert after["handled_at"] is not None
    assert after["owner_note"] == "Call Sam Monday."


def test_owner_responses_are_no_store_and_noindex(owner_site):
    client, db_path, _clock = owner_site
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    page = login(client)
    token = form_token_from(page.text)
    redirect = client.post(
        "/owner/requests/%d/handled" % request_id,
        data={"owner_form": token},
        follow_redirects=False,
    )
    refused = client.get("/owner", params={"token": "wrong-token"})
    unknown_owner = client.get("/owner/anything")
    public = client.get("/universe")

    for answer in (page, redirect, refused, unknown_owner):
        assert answer.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
        assert answer.headers["pragma"] == security.NO_CACHE_PRAGMA
        assert answer.headers["x-robots-tag"] == security.OWNER_ROBOTS_HEADER
    assert public.headers["cache-control"] == security.PAGE_CACHE_CONTROL
    for name, value in security.SECURITY_HEADERS.items():
        assert page.headers.get(name) == value


def test_owner_action_form_refusals_count_toward_the_try_limit(owner_site):
    client, db_path, _clock = owner_site
    request_id = seed_request(
        db_path,
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    before = row_dict(db_path, "service_requests", request_id)
    page = login(client)
    token = form_token_from(page.text)
    handled_url = "/owner/requests/%d/handled" % request_id

    for _ in range(limits.OWNER_TRY_LIMIT):
        refused = client.post(
            handled_url,
            data={"owner_form": "0" * 64},
            follow_redirects=False,
        )
        assert refused.status_code == 404

    waited = client.post(
        handled_url,
        data={"owner_form": token},
        follow_redirects=False,
    )

    assert waited.status_code == 429
    assert waited.text == limits.OWNER_WAIT_LINE
    assert waited.headers["retry-after"] == str(limits.OWNER_TRY_WINDOW_SECONDS)
    assert waited.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert waited.headers.get("x-robots-tag") == security.OWNER_ROBOTS_HEADER
    assert row_dict(db_path, "service_requests", request_id) == before
    assert OWNER_TOKEN not in waited.text


def test_owner_flows_log_no_email_addresses_or_tokens(owner_site, caplog):
    client, db_path, _clock = owner_site
    waitlist_email = "private-reader@example.com"
    request_email = "sam.private@example.com"
    seed_waitlist(db_path, waitlist_email, START)
    request_id = seed_request(
        db_path,
        "Sam Reader",
        request_email,
        "https://example.org/acme/widgets",
        "Visitor note.",
        START,
    )
    wrong_token = "wrong-owner-token-value"

    with caplog.at_level(logging.DEBUG, logger="app"):
        bad = client.get("/owner", params={"token": wrong_token})
        assert bad.status_code == 404
        page = login(client)
        form_token = form_token_from(page.text)
        session = cookie_pair(page).split("=", 1)[1]
        handled = client.post(
            "/owner/requests/%d/handled" % request_id,
            data={"owner_form": form_token},
            follow_redirects=False,
        )
        assert handled.status_code == 303
        note = client.post(
            "/owner/requests/%d/note" % request_id,
            data={"note": "Call Sam.", "owner_form": form_token},
            follow_redirects=False,
        )
        assert note.status_code == 303

    logged = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("app.")
    )
    assert "owner visit refused" in logged
    for secret in (
        OWNER_TOKEN,
        wrong_token,
        form_token,
        session,
        waitlist_email,
        request_email,
    ):
            assert secret not in logged


def test_access_log_scrubs_tokens_and_email_addresses(caplog):
    access_log = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        access_log.info(
            '%s - "%s %s HTTP/%s" %d',
            "10.0.0.5:5000",
            "GET",
            "/owner?token=secret-owner-token-value",
            "1.1",
            200,
        )
        access_log.info(
            '%s - "%s %s HTTP/%s" %d',
            "10.0.0.5:5000",
            "GET",
            "/leave?email=reader@example.com",
            "1.1",
            200,
        )
        access_log.info(
            '%s - "%s %s HTTP/%s" %d',
            "10.0.0.5:5000",
            "GET",
            "/healthz",
            "1.1",
            200,
        )

    logged = caplog.text
    assert "secret-owner-token-value" not in logged
    assert "reader@example.com" not in logged
    assert "/owner?token=[redacted]" in logged
    assert "/leave?email=[redacted]" in logged
    assert "/healthz" in logged
