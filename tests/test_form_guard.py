"""Tests for form abuse limits, person check, owner counts and mail cap."""
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import emailer, limits, main, store
from app.content import CONTENT
from form_helpers import form_fields, with_form

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    "email": "sam@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "Please check the build.",
}


@pytest.fixture
def guard_env(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    clock = {"now": START}
    emailer.LOG.clear()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", "owner@example.com")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "2")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "20")
    monkeypatch.setenv("VACUA_FORM_MIN_SECONDS", "2")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    yield db_path, log_path, clock
    emailer.LOG.clear()


@pytest.fixture
def guard_site(guard_env):
    with TestClient(main.app) as client:
        yield client, *guard_env


def read_rows(db_path, query, params=()):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(query, params).fetchall()
        except sqlite3.OperationalError:
            return []


def mail_count(log_path):
    if not log_path.exists():
        return 0
    return len([line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()])


def owner_page(client):
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    assert answer.status_code == 200
    return answer.text


def test_third_signup_post_in_an_hour_from_one_address_is_refused(guard_site):
    client, db_path, log_path, _clock = guard_site
    for index in range(2):
        answer = client.post(
            "/join",
            data=with_form({"email": "reader-%d@example.com" % index}, "waitlist"),
            follow_redirects=False,
        )
        assert answer.status_code == 303

    refused = client.post(
        "/join",
        data=with_form({"email": "reader-2@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert refused.status_code == 429
    assert refused.text == limits.TOO_MANY_LINE
    assert refused.headers["retry-after"] == str(limits.FORM_HOUR_SECONDS)
    assert len(read_rows(db_path, "select email from waitlist")) == 2
    assert mail_count(log_path) == 2
    page = owner_page(client)
    assert "Refused posts: 1" in page
    assert "Unverified entries: 0" in page


def test_hourly_limit_clears_with_time(guard_site):
    client, db_path, _log_path, clock = guard_site
    for index in range(2):
        assert client.post(
            "/join",
            data=with_form({"email": "reader-%d@example.com" % index}, "waitlist"),
            follow_redirects=False,
        ).status_code == 303
    refused = client.post(
        "/join",
        data=with_form({"email": "reader-2@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    assert refused.status_code == 429

    clock["now"] = START + timedelta(seconds=limits.FORM_HOUR_SECONDS + 1)
    allowed = client.post(
        "/join",
        data=with_form({"email": "reader-3@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert allowed.status_code == 303
    assert allowed.headers["location"] == "/?joined=1&mail=sent"
    assert len(read_rows(db_path, "select email from waitlist")) == 3


def test_daily_cap_refuses_a_post_after_the_daily_limit(guard_site):
    client, db_path, _log_path, clock = guard_site
    for hour in range(limits.DEFAULT_FORM_DAILY_LIMIT // limits.DEFAULT_FORM_HOURLY_LIMIT):
        for offset in range(limits.DEFAULT_FORM_HOURLY_LIMIT):
            index = hour * limits.DEFAULT_FORM_HOURLY_LIMIT + offset
            answer = client.post(
                "/join",
                data=with_form({"email": "reader-%d@example.com" % index}, "waitlist"),
                follow_redirects=False,
            )
            assert answer.status_code == 303, index
        clock["now"] = START + timedelta(hours=hour + 1, seconds=1)

    refused = client.post(
        "/join",
        data=with_form({"email": "reader-daily@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert refused.status_code == 429
    assert refused.headers["retry-after"] == str(limits.FORM_DAY_SECONDS)
    assert len(read_rows(db_path, "select email from waitlist")) == limits.DEFAULT_FORM_DAILY_LIMIT


def test_each_form_has_its_own_address_limit(guard_site):
    client, _db_path, _log_path, _clock = guard_site
    for index in range(2):
        assert client.post(
            "/join",
            data=with_form({"email": "reader-%d@example.com" % index}, "waitlist"),
            follow_redirects=False,
        ).status_code == 303
    assert client.post(
        "/join",
        data=with_form({"email": "reader-2@example.com"}, "waitlist"),
        follow_redirects=False,
    ).status_code == 429

    request = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert request.status_code == 200
    assert request.text == CONTENT["services"]["sent"]


def test_script_style_signup_is_marked_unverified_and_sends_no_mail(guard_site):
    client, db_path, log_path, _clock = guard_site

    answer = client.post(
        "/join",
        data={"email": "script@example.com"},
        follow_redirects=False,
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1&mail=off"
    rows = read_rows(
        db_path,
        "select email, confirmed_at, token_hash, verified, mail_status from waitlist",
    )
    assert rows == [("script@example.com", None, "", 0, "mail not sent")]
    assert mail_count(log_path) == 0
    page = owner_page(client)
    assert "Unverified entries: 1" in page
    assert "Unverified" in page
    assert "mail not sent" in page


def test_script_style_request_is_saved_unverified_and_sends_no_mail(guard_site):
    client, db_path, log_path, _clock = guard_site

    answer = client.post(
        "/services/request",
        data=REQUEST,
        follow_redirects=False,
    )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    rows = read_rows(
        db_path,
        "select name, email, verified, mail_status from service_requests",
    )
    assert rows == [(REQUEST["name"], REQUEST["email"], 0, "mail not sent")]
    assert mail_count(log_path) == 0
    page = owner_page(client)
    assert "Unverified entries: 1" in page
    assert "Status: Unverified" in page
    assert "Mail: mail not sent" in page


def test_too_fast_or_wrong_answer_is_kept_unverified_without_mail(guard_site):
    client, db_path, log_path, _clock = guard_site
    for index, fields in enumerate(
        (
            form_fields("waitlist", age_seconds=0),
            {**form_fields("waitlist"), "person_check": "red"},
        )
    ):
        email = "fast-%d@example.com" % index
        answer = client.post(
            "/join",
            data={"email": email, **fields},
            follow_redirects=False,
        )
        assert answer.status_code == 303
        assert answer.headers["location"] == "/?joined=1&mail=off"

    rows = read_rows(db_path, "select email, verified from waitlist order by email")
    assert rows == [("fast-0@example.com", 0), ("fast-1@example.com", 0)]
    assert mail_count(log_path) == 0


def test_real_waitlist_post_uses_the_form_and_is_unchanged(guard_site):
    client, db_path, log_path, clock = guard_site
    page = client.get("/")
    assert CONTENT["home"]["signup"]["person_check"] in page.text
    assert CONTENT["home"]["signup"]["found_label"] in page.text
    assert CONTENT["home"]["signup"]["age_label"] in page.text
    for option in CONTENT["home"]["signup"]["found_options"]:
        assert option in page.text
    match = re.search(r'name="form_started" value="([^"]+)"', page.text)
    assert match

    clock["now"] = START + timedelta(seconds=limits.form_min_seconds() + 1)
    answer = client.post(
        "/join",
        data={
            "email": "reader@example.com",
            "form_started": match.group(1),
            "found_via": "Search engine",
            "age": "30",
            "person_check": "yes",
        },
        follow_redirects=False,
    )

    assert answer.status_code == 303
    assert answer.headers["location"] == "/?joined=1&mail=sent"
    rows = read_rows(db_path, "select verified, mail_status, token_hash from waitlist")
    assert rows and rows[0][0] == 1 and rows[0][1] == "" and rows[0][2]
    assert mail_count(log_path) == 1
    assert "Unverified entries: 0" in owner_page(client)


def test_real_service_request_uses_the_form_and_is_unchanged(guard_site):
    client, db_path, log_path, clock = guard_site
    page = client.get("/services")
    match = re.search(r'name="form_started" value="([^"]+)"', page.text)
    assert match

    clock["now"] = START + timedelta(seconds=limits.form_min_seconds() + 1)
    answer = client.post(
        "/services/request",
        data={
            **REQUEST,
            "form_started": match.group(1),
            "person_check": "blue",
        },
        follow_redirects=False,
    )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    rows = read_rows(db_path, "select verified, mail_status from service_requests")
    assert rows == [(1, "")]
    assert mail_count(log_path) == 3
    assert "Unverified entries: 0" in owner_page(client)


def test_mail_cap_keeps_entry_and_marks_mail_not_sent(guard_site, monkeypatch):
    client, db_path, log_path, clock = guard_site
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "2")
    second = {**REQUEST, "email": "second@example.com", "repository": "https://example.org/example-org/other"}
    third = {**REQUEST, "email": "third@example.com", "repository": "https://example.org/example-org/third"}

    first_answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    second_answer = client.post(
        "/services/request",
        data=with_form(second, "request"),
        follow_redirects=False,
    )

    assert first_answer.status_code == 200
    assert second_answer.status_code == 200
    assert second_answer.text == CONTENT["services"]["sent"]
    assert mail_count(log_path) == 2
    rows = read_rows(
        db_path,
        "select email, verified, mail_status from service_requests order by id",
    )
    assert rows == [
        (REQUEST["email"], 1, ""),
        (second["email"], 1, "mail not sent"),
    ]
    page = owner_page(client)
    assert "Mail: mail not sent" in page

    clock["now"] = START + timedelta(seconds=limits.MAIL_HOUR_SECONDS + 1)
    third_answer = client.post(
        "/services/request",
        data=with_form(third, "request"),
        follow_redirects=False,
    )
    assert third_answer.status_code == 200
    assert mail_count(log_path) == 4
    rows = read_rows(
        db_path,
        "select email, mail_status from service_requests order by id",
    )
    assert rows[-1] == (third["email"], "")


def test_mail_cap_keeps_waitlist_entry_and_marks_mail_not_sent(guard_site, monkeypatch):
    client, db_path, log_path, _clock = guard_site
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "1")

    first = client.post(
        "/join",
        data=with_form({"email": "first@example.com"}, "waitlist"),
        follow_redirects=False,
    )
    second = client.post(
        "/join",
        data=with_form({"email": "second@example.com"}, "waitlist"),
        follow_redirects=False,
    )

    assert first.status_code == 303
    assert second.status_code == 303
    assert second.headers["location"] == "/?joined=1&mail=off"
    assert mail_count(log_path) == 1
    rows = read_rows(db_path, "select email, verified, mail_status from waitlist order by email")
    assert rows == [
        ("first@example.com", 1, ""),
        ("second@example.com", 1, "mail not sent"),
    ]
    assert "mail not sent" in owner_page(client)


def test_restart_keeps_address_counts(guard_env):
    db_path, _log_path, _clock = guard_env
    with TestClient(main.app) as first:
        for index in range(2):
            answer = first.post(
                "/join",
                data=with_form({"email": "restart-%d@example.com" % index}, "waitlist"),
                follow_redirects=False,
            )
            assert answer.status_code == 303

    with TestClient(main.app) as second:
        refused = second.post(
            "/join",
            data=with_form({"email": "restart-2@example.com"}, "waitlist"),
            follow_redirects=False,
        )

    assert refused.status_code == 429
    assert refused.text == limits.TOO_MANY_LINE
    assert len(read_rows(db_path, "select email from waitlist")) == 2


def test_refusal_has_no_address_or_details_in_answer_or_logs(guard_site, caplog):
    client, _db_path, _log_path, _clock = guard_site
    email = "private-reader@example.com"
    for _ in range(2):
        client.post(
            "/join",
            data=with_form({"email": "reader@example.com"}, "waitlist"),
            follow_redirects=False,
        )
    with caplog.at_level(logging.DEBUG):
        answer = client.post(
            "/join",
            data=with_form({"email": email}, "waitlist"),
            follow_redirects=False,
        )

    assert answer.status_code == 429
    assert answer.text == limits.TOO_MANY_LINE
    assert email not in answer.text
    assert "reader@example.com" not in answer.text
    assert email not in caplog.text
    assert "10.0.0" not in caplog.text
    assert "person_check" not in answer.text
