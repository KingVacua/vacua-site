"""Flood limits for both public forms and the leave and confirm links.

Each test uses a temporary SQLite file, a fake clock, a trusted proxy header
for distinct client addresses, and a fake confirmation mail sender.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import limits, main, security, store
from app.content import CONTENT
from form_helpers import with_form

START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
KEY = "test-key-0123456789abcdef"
REQUEST = {
    "name": "Sam Reader",
    "email": "sam@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "Please check the build.",
}


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    clock = {"now": START}
    sent = []
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", "owner@example.com")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "yes")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "100")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(
        main.emailer,
        "send_confirmation",
        lambda to, link: sent.append((to, link)) or "sent",
    )
    with TestClient(main.app) as client:
        yield client, db_path, clock, sent


def query(db_path, sql, params=()):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []


def post_join(client, email, address, valid=True):
    data = with_form({"email": email}, "waitlist") if valid else {"email": email}
    return client.post(
        "/join",
        data=data,
        headers={"X-Forwarded-For": address},
        follow_redirects=False,
    )


def post_request(client, email, address, repository=None):
    data = with_form(
        {
            **REQUEST,
            "email": email,
            "repository": repository
            or "https://example.org/example-org/sample-app",
        },
        "request",
    )
    return client.post(
        "/services/request",
        data=data,
        headers={"X-Forwarded-For": address},
        follow_redirects=False,
    )


def seed_request(email, address, index=0):
    status, request_id = store.add_service_request_with_id(
        "Seed Reader",
        email,
        "https://example.org/example-org/seed-%d" % index,
        "",
        verified=True,
        mail_status="",
    )
    assert status == "ok" and request_id is not None
    assert store.set_service_request_address(request_id, address)


def assert_limited(answer, line):
    assert answer.status_code == 429
    assert answer.text == line
    assert "Traceback" not in answer.text
    assert "<html" not in answer.text.lower()
    for name, value in security.SECURITY_HEADERS.items():
        assert answer.headers[name.lower()] == value, name
    assert answer.headers["cache-control"] == security.NO_STORE_CACHE_CONTROL
    assert answer.headers["pragma"] == security.NO_CACHE_PRAGMA


def test_form_address_window_is_independent_and_resets(site, monkeypatch):
    client, db_path, clock, _ = site
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "1")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")
    address_a = "198.51.100.1"
    address_b = "198.51.100.2"

    first = post_join(client, "form-a@example.com", address_a)
    assert first.status_code == 303

    refused = post_join(client, "form-a2@example.com", address_a)
    assert_limited(refused, limits.TOO_MANY_LINE)
    assert refused.headers["retry-after"] == str(limits.FORM_HOUR_SECONDS)

    other = post_join(client, "form-b@example.com", address_b)
    assert other.status_code == 303

    clock["now"] = START + timedelta(seconds=limits.FORM_HOUR_SECONDS + 1)
    after = post_join(client, "form-a3@example.com", address_a)
    assert after.status_code == 303
    assert len(query(db_path, "select email from waitlist")) == 3


def test_request_address_limit_under_at_over_independent_and_resets(site):
    client, db_path, clock, _ = site
    address_a = "198.51.100.10"
    address_b = "198.51.100.11"
    for index in range(limits.REQUEST_ADDRESS_LIMIT - 1):
        answer = post_request(client, "addr-%d@example.com" % index, address_a)
        assert answer.status_code == 200, index

    at_limit = post_request(
        client,
        "addr-%d@example.com" % (limits.REQUEST_ADDRESS_LIMIT - 1),
        address_a,
    )
    assert at_limit.status_code == 200
    assert len(query(db_path, "select email from service_requests")) == (
        limits.REQUEST_ADDRESS_LIMIT
    )

    over = post_request(
        client,
        "addr-%d@example.com" % limits.REQUEST_ADDRESS_LIMIT,
        address_a,
    )
    assert_limited(over, limits.REQUEST_TOO_MANY_LINE)
    assert over.headers["retry-after"] == str(limits.REQUEST_ADDRESS_WINDOW_SECONDS)
    assert len(query(db_path, "select email from service_requests")) == (
        limits.REQUEST_ADDRESS_LIMIT
    )

    other = post_request(client, "addr-other@example.com", address_b)
    assert other.status_code == 200
    assert len(query(db_path, "select email from service_requests")) == (
        limits.REQUEST_ADDRESS_LIMIT + 1
    )

    clock["now"] = START + timedelta(
        seconds=limits.REQUEST_ADDRESS_WINDOW_SECONDS + 1
    )
    after = post_request(client, "addr-after@example.com", address_a)
    assert after.status_code == 200
    assert len(query(db_path, "select email from service_requests")) == (
        limits.REQUEST_ADDRESS_LIMIT + 2
    )


def test_request_email_limit_is_independent_of_address_and_resets(site):
    client, db_path, clock, _ = site
    email = "same-request@example.com"
    for index in range(limits.REQUEST_LIMIT):
        answer = post_request(client, email, "203.0.113.%d" % (index + 1))
        assert answer.status_code == 200, index

    refused = post_request(client, email, "203.0.113.50")
    assert_limited(refused, limits.REQUEST_TOO_MANY_LINE)
    assert refused.headers["retry-after"] == str(limits.REQUEST_WINDOW_SECONDS)
    assert len(query(db_path, "select email from service_requests")) == (
        limits.REQUEST_LIMIT
    )

    other = post_request(client, "other-request@example.com", "203.0.113.51")
    assert other.status_code == 200

    clock["now"] = START + timedelta(seconds=limits.REQUEST_WINDOW_SECONDS + 1)
    after = post_request(client, email, "203.0.113.52")
    assert after.status_code == 200
    assert len(query(db_path, "select email from service_requests")) == (
        limits.REQUEST_LIMIT + 2
    )


def test_request_stored_email_cap_just_under_at_and_over(site):
    client, db_path, _clock, _ = site
    email = "cap-email@example.com"
    for index in range(limits.MAX_REQUESTS_PER_EMAIL - 1):
        seed_request(email, "203.0.114.%d" % (index + 1), index)
    assert len(query(db_path, "select id from service_requests")) == (
        limits.MAX_REQUESTS_PER_EMAIL - 1
    )

    at_limit = post_request(client, email, "198.51.100.40")
    assert at_limit.status_code == 200
    assert len(query(db_path, "select id from service_requests")) == (
        limits.MAX_REQUESTS_PER_EMAIL
    )

    over = post_request(client, email, "198.51.100.41")
    assert_limited(over, limits.REQUEST_TOO_MANY_LINE)
    assert len(query(db_path, "select id from service_requests")) == (
        limits.MAX_REQUESTS_PER_EMAIL
    )


def test_request_stored_address_cap_just_under_at_and_over(site):
    client, db_path, _clock, _ = site
    address = "203.0.115.1"
    for index in range(limits.MAX_REQUESTS_PER_ADDRESS - 1):
        seed_request("seed-addr-%d@example.com" % index, address, index)
    assert len(query(db_path, "select id from service_requests")) == (
        limits.MAX_REQUESTS_PER_ADDRESS - 1
    )

    at_limit = post_request(client, "at-address@example.com", address)
    assert at_limit.status_code == 200
    assert len(query(db_path, "select id from service_requests")) == (
        limits.MAX_REQUESTS_PER_ADDRESS
    )

    over = post_request(client, "over-address@example.com", address)
    assert_limited(over, limits.REQUEST_TOO_MANY_LINE)
    assert len(query(db_path, "select id from service_requests")) == (
        limits.MAX_REQUESTS_PER_ADDRESS
    )

    other = post_request(client, "other-address@example.com", "203.0.115.2")
    assert other.status_code == 200


def test_request_total_cap_stops_flood_and_app_stays_healthy(site, monkeypatch):
    client, db_path, _clock, _ = site
    monkeypatch.setattr(limits, "MAX_STORED_REQUESTS", 4)

    for index in range(4):
        answer = post_request(
            client,
            "total-%d@example.com" % index,
            "198.51.100.%d" % (index + 20),
        )
        assert answer.status_code == 200, index
    assert len(query(db_path, "select id from service_requests")) == 4

    for index in range(20):
        refused = post_request(
            client,
            "flood-%d@example.com" % index,
            "198.51.100.%d" % (index + 40),
        )
        assert_limited(refused, limits.REQUEST_TOO_MANY_LINE)

    assert len(query(db_path, "select id from service_requests")) == 4
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.text.strip() == CONTENT["responses"]["health_ok"]
    for path in ("/", "/services", "/universe", "/static/style.css"):
        page = client.get(path)
        assert page.status_code == 200, path


def test_waitlist_unconfirmed_cap_per_address_and_email(site):
    client, db_path, _clock, sent = site
    address_a = "198.51.100.60"
    address_b = "198.51.100.61"
    cap = limits.MAX_UNCONFIRMED_WAITLIST_PER_ADDRESS

    for index in range(cap - 1):
        answer = post_join(client, "wait-%d@example.com" % index, address_a)
        assert answer.status_code == 303, index
    at_limit = post_join(client, "wait-%d@example.com" % (cap - 1), address_a)
    assert at_limit.status_code == 303
    assert len(query(db_path, "select email from waitlist")) == cap
    assert len(sent) == cap

    over = post_join(client, "wait-over@example.com", address_a)
    assert_limited(over, limits.TOO_MANY_LINE)
    assert len(query(db_path, "select email from waitlist")) == cap
    assert len(sent) == cap

    other = post_join(client, "wait-other@example.com", address_b)
    assert other.status_code == 303
    assert len(query(db_path, "select email from waitlist")) == cap + 1

    repeated = post_join(client, "WAIT-0@example.com", address_b)
    assert repeated.status_code == 303
    assert repeated.headers["location"] == "/?joined=1&mail=pending"
    rows = query(
        db_path,
        "select count(*) from waitlist where email = ?",
        ("wait-0@example.com",),
    )
    assert rows == [(1,)]
    assert len(query(db_path, "select email from waitlist")) == cap + 1


def test_confirmation_mail_limit_stops_second_mail_and_resets(site):
    client, db_path, clock, sent = site
    address_a = "198.51.100.70"
    address_b = "198.51.100.71"
    email = "resend@example.com"

    first = post_join(client, email, address_a)
    assert first.status_code == 303
    assert first.headers["location"] == "/?joined=1&mail=sent"
    assert len(sent) == 1

    independent = post_join(client, "other-resend@example.com", address_b)
    assert independent.status_code == 303
    assert len(sent) == 2

    past = (START - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "update waitlist set token_expires_at = ? where email = ?",
            (past, email),
        )

    refused = post_join(client, email, address_a)
    assert_limited(refused, limits.TOO_MANY_LINE)
    assert refused.headers["retry-after"] == str(limits.CONFIRM_MAIL_WINDOW_SECONDS)
    assert len(sent) == 2
    stored = query(
        db_path,
        "select token_expires_at from waitlist where email = ?",
        (email,),
    )
    assert stored == [(past,)]

    clock["now"] = START + timedelta(seconds=limits.CONFIRM_MAIL_WINDOW_SECONDS + 1)
    after = post_join(client, email, address_a)
    assert after.status_code == 303
    assert after.headers["location"] == "/?joined=1&mail=sent"
    assert len(sent) == 3
    assert len(query(db_path, "select email from waitlist")) == 2


def test_leave_works_and_resigning_same_email_is_mail_limited(site):
    client, db_path, _clock, sent = site
    import re

    answer = post_join(client, "leave-limit@example.com", "198.51.100.80")
    assert answer.status_code == 303
    match = re.search(r'href="/leave\?token=([A-Za-z0-9_-]+)"', answer.text)
    assert match
    assert len(sent) == 1

    left = client.get("/leave", params={"token": match.group(1)})
    assert left.status_code == 200
    assert CONTENT["leave_result"]["removed"]["heading"] in left.text
    assert len(query(db_path, "select email from waitlist")) == 0

    refused = post_join(client, "leave-limit@example.com", "198.51.100.81")
    assert_limited(refused, limits.TOO_MANY_LINE)
    assert len(sent) == 1
    assert len(query(db_path, "select email from waitlist")) == 0


def test_confirm_and_leave_links_work_under_limits(site, monkeypatch):
    client, db_path, _clock, sent = site
    import re
    from urllib.parse import parse_qs, urlsplit

    answer = post_join(client, "links@example.com", "198.51.100.90")
    assert answer.status_code == 303
    leave_match = re.search(r'href="/leave\?token=([A-Za-z0-9_-]+)"', answer.text)
    assert leave_match
    assert len(sent) == 1
    confirm_token = parse_qs(urlsplit(sent[-1][1]).query)["token"][0]

    monkeypatch.setattr(limits, "MAX_STORED_REQUESTS", 1)
    monkeypatch.setattr(limits, "MAX_UNCONFIRMED_WAITLIST_PER_ADDRESS", 1)
    first = post_request(client, "one-request@example.com", "198.51.100.91")
    assert first.status_code == 200
    over_request = post_request(client, "two-request@example.com", "198.51.100.92")
    assert_limited(over_request, limits.REQUEST_TOO_MANY_LINE)
    over_wait = post_join(client, "blocked@example.com", "198.51.100.90")
    assert_limited(over_wait, limits.TOO_MANY_LINE)

    confirm = client.get("/confirm", params={"token": confirm_token}, follow_redirects=False)
    assert confirm.status_code == 303
    assert confirm.headers["location"] == "/?confirmed=1"
    rows = query(
        db_path,
        "select confirmed_at from waitlist where email = ?",
        ("links@example.com",),
    )
    assert rows and rows[0][0] is not None

    left = client.get("/leave", params={"token": leave_match.group(1)})
    assert left.status_code == 200
    assert CONTENT["leave_result"]["removed"]["heading"] in left.text
    assert query(
        db_path,
        "select email from waitlist where email = ?",
        ("links@example.com",),
    ) == []
