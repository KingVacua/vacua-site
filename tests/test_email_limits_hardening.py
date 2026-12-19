"""Adversarial tests for app/emailer.py, app/limits.py and the limit store.

All mail transports are fake, all stores are temporary SQLite files and no
real secret is used.
"""
from __future__ import annotations

import io
import json
import logging
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
from fastapi.testclient import TestClient

from app import emailer, limits, main, security, store
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
SENDER = "hello@example.com"
KEY = "re_secret_key_12345"
OWNER = "owner@example.com"
VISITOR = "visitor@example.com"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    "email": "sam@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "Please check the build.",
}
SQLITE_HEADER = b"SQLite format 3\x00"


class FakeResponse:
    def __init__(self, status=200, body=b'{"id": "msg_1"}'):
        self.status = status
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            return self.body
        return self.body[:size]


@pytest.fixture
def mail_env(monkeypatch):
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", OWNER)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    emailer.LOG.clear()
    yield
    emailer.LOG.clear()


def no_sender(monkeypatch):
    calls = []

    def fake_send(to, message):
        calls.append((to, message))
        return {"id": "msg_should_not_run", "status_code": 200}

    monkeypatch.setitem(emailer.SENDERS, "resend", fake_send)
    return calls


def query(path, sql, params=()):
    if not path.exists() or not path.is_file():
        return []
    try:
        with sqlite3.connect(path) as conn:
            return conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []


def limit_site(monkeypatch, tmp_path, proxy="no"):
    db_path = tmp_path / "limits.db"
    clock = {"now": START}
    sent = []
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", OWNER)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", proxy)
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "1")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "10")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "100")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(
        main.emailer,
        "send_confirmation",
        lambda to, link: sent.append((to, link)) or "sent",
    )
    return db_path, clock, sent


# Mail settings and secret handling ---------------------------------------


@pytest.mark.parametrize(
    "sender",
    [
        "",
        "   ",
        "bad sender",
        "not-an-email",
        "hello@example.com\nBcc: x@example.com",
        "placeholder@example.com",
        "your-name@example.com",
        "you@example.com",
        "user@example.com",
        "your-key@example.com",
        "a" * 400 + "@example.com",
        42,
    ],
)
def test_bad_sender_fails_plainly_and_never_sends(
    mail_env, monkeypatch, caplog, sender
):
    if isinstance(sender, str):
        monkeypatch.setenv("VACUA_EMAIL_SENDER", sender)
    else:
        monkeypatch.setattr(emailer, "sender", lambda: sender)
    calls = no_sender(monkeypatch)

    assert emailer.configured() is False
    assert "VACUA_EMAIL_SENDER" in emailer.missing_settings()
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        assert emailer.send_test_mail(OWNER)["status"] != "sent"
        assert (
            emailer.send_confirmation(
                OWNER, "http://testserver/confirm?token=x"
            )
            != "sent"
        )
        statuses = emailer.send_request_emails(
            REQUEST["name"], VISITOR, REQUEST["repository"], REQUEST["note"]
        )
    assert statuses["owner"] != "sent"
    assert statuses["visitor"] != "sent"
    assert calls == []
    text = caplog.text
    assert KEY not in text
    assert "Traceback" not in text
    if isinstance(sender, str) and sender.strip():
        assert sender not in text
    assert OWNER not in text


@pytest.mark.parametrize(
    "key",
    [
        "",
        "   ",
        "placeholder",
        "re_placeholder_key",
        "re_replace_me",
        "re_your_api_key",
        "notre_secret_key",
        "re_key with space",
        "re_test\nX: y",
        "re_" + "a" * 800,
        42,
    ],
)
def test_bad_key_fails_plainly_and_never_sends(mail_env, monkeypatch, caplog, key):
    if isinstance(key, str):
        monkeypatch.setenv("RESEND_API_KEY", key)
    else:
        monkeypatch.setattr(emailer, "api_key", lambda: key)
    calls = no_sender(monkeypatch)

    assert emailer.configured() is False
    assert "RESEND_API_KEY" in emailer.missing_settings()
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        assert emailer.send_test_mail(OWNER)["status"] != "sent"
        statuses = emailer.send_request_emails(
            REQUEST["name"], VISITOR, REQUEST["repository"], REQUEST["note"]
        )
    assert statuses["owner"] != "sent"
    assert statuses["visitor"] != "sent"
    assert calls == []
    text = caplog.text
    assert "Traceback" not in text
    if isinstance(key, str) and key.strip():
        assert key not in text


def test_script_bad_settings_print_one_line_without_secret(mail_env):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "VACUA_EMAIL_SENDER": SENDER,
        "VACUA_EMAIL_PROVIDER": "resend",
        "RESEND_API_KEY": "re_placeholder_secret_value",
    }
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "send_test_mail.py"), OWNER],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 1
    assert result.stderr == ""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:")
    assert "RESEND_API_KEY" in lines[0]
    assert "placeholder" not in lines[0].lower()
    assert KEY not in lines[0]


def test_main_startup_names_the_bad_mail_setting(mail_env, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", "placeholder")
    assert main.missing_settings() == ["RESEND_API_KEY"]
    assert main._startup_line(main.missing_settings()) == (
        "missing required setting: RESEND_API_KEY"
    )

    monkeypatch.setenv("VACUA_EMAIL_SENDER", "placeholder@example.com")
    monkeypatch.setenv("RESEND_API_KEY", KEY)
    assert main.missing_settings() == ["VACUA_EMAIL_SENDER"]
    assert main._startup_line(main.missing_settings()) == (
        "missing required setting: VACUA_EMAIL_SENDER"
    )


def test_key_and_recipient_never_logged_and_odd_settings_do_not_crash(
    mail_env, monkeypatch, caplog
):
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        emailer.log_failure("request", f"refused {OWNER} with {KEY}")
    assert KEY not in caplog.text
    assert OWNER not in caplog.text
    assert "[key]" in caplog.text
    assert "[address]" in caplog.text

    monkeypatch.setattr(emailer, "api_key", lambda: 42)
    monkeypatch.setattr(emailer, "sender", lambda: 99)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        emailer.log_failure("request", "plain failure")
    assert "plain failure" in caplog.text
    assert "Traceback" not in caplog.text


# Recipient, subject, body, injection and HTML escaping --------------------


@pytest.mark.parametrize(
    "to",
    [
        "",
        "   ",
        None,
        123,
        "not-an-email",
        "a@b",
        "a" * 300 + "@example.com",
        "victim@example.com\nBcc: x@example.com",
        "victim@example.com\r\nBcc: x@example.com",
        "victim@example.com\n",
        "bad\x00@example.com",
        "<script>@example.com",
    ],
)
def test_bad_recipient_refused_before_send(mail_env, monkeypatch, to):
    calls = no_sender(monkeypatch)
    status, info = emailer._deliver(
        to, {"subject": "Hello", "text": "Body", "html": ""}
    )

    assert status == "failed"
    assert "sent" not in status
    assert calls == []
    assert "Traceback" not in str(info)
    if isinstance(to, str) and to.strip():
        assert to not in info.get("error", "")


@pytest.mark.parametrize(
    "message",
    [
        {"subject": "", "text": "Body", "html": ""},
        {"subject": "   ", "text": "Body", "html": ""},
        {"subject": 123, "text": "Body", "html": ""},
        {"subject": "Hello\r\nBcc: x@example.com", "text": "Body", "html": ""},
        {"subject": "Hello\nX: y", "text": "Body", "html": ""},
        {"subject": "Hello\x00", "text": "Body", "html": ""},
        {
            "subject": "x" * (emailer.MAX_SUBJECT_LENGTH + 1),
            "text": "Body",
            "html": "",
        },
        {"subject": "Hello", "text": "", "html": ""},
        {"subject": "Hello", "text": None, "html": ""},
        {"subject": "Hello", "text": "x" * (emailer.MAX_TEXT_LENGTH + 1), "html": ""},
        {"subject": "Hello", "text": "Body", "html": 123},
        {
            "subject": "Hello",
            "text": "Body",
            "html": "x" * (emailer.MAX_HTML_LENGTH + 1),
        },
        None,
        "not a message",
    ],
)
def test_bad_subject_or_body_refused_before_send(mail_env, monkeypatch, message):
    calls = no_sender(monkeypatch)
    status, info = emailer._deliver(OWNER, message)

    assert status == "failed"
    assert calls == []
    assert "Traceback" not in str(info)


@pytest.mark.parametrize(
    "field, value",
    [
        ("name", ""),
        ("name", "Sam\r\nBcc: x@example.com"),
        ("name", "Sam\nX: y"),
        ("name", 123),
        ("name", "n" * (limits.REQUEST_NAME_MAX_LENGTH + 1)),
        ("email", "sam@example.com\nBcc: x@example.com"),
        ("email", "not-an-email"),
        ("email", 123),
        ("email", "a" * (limits.REQUEST_EMAIL_MAX_LENGTH + 1) + "@example.com"),
        ("repository", "https://example.org/a/b\r\nX: y"),
        ("repository", 123),
        ("repository", "r" * (limits.REQUEST_REPOSITORY_MAX_LENGTH + 1)),
        ("note", "n" * (limits.REQUEST_NOTE_MAX_LENGTH + 1)),
        ("note", None),
        ("note", "bad\x00note"),
    ],
)
def test_request_fields_checked_and_header_injection_refused(
    mail_env, monkeypatch, caplog, field, value
):
    values = dict(REQUEST)
    values[field] = value
    calls = no_sender(monkeypatch)

    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        statuses = emailer.send_request_emails(
            values["name"],
            values["email"],
            values["repository"],
            values["note"],
        )

    assert statuses == {"owner": "failed", "visitor": "failed"}
    assert calls == []
    assert "Traceback" not in caplog.text
    for line in caplog.text.splitlines():
        assert "Bcc:" not in line
        assert "X: y" not in line


def test_request_fields_have_caps_and_note_html_is_escaped(mail_env):
    hostile_name = "Sam <b>Reader</b>"
    hostile_note = '<script>alert("x")</script> & <img src=x onerror=alert(1)>'
    messages = emailer.request_messages(
        hostile_name,
        "sam@example.com",
        "https://example.org/example-org/sample-app",
        hostile_note,
    )

    for kind in ("owner", "visitor"):
        html = messages[kind]["html"]
        assert "<script" not in html.lower()
        assert "<img" not in html.lower()
        assert "&lt;b&gt;Reader&lt;/b&gt;" in html
        assert messages[kind]["subject"].strip()
        assert len(messages[kind]["subject"]) <= emailer.MAX_SUBJECT_LENGTH
        assert len(messages[kind]["text"]) <= emailer.MAX_TEXT_LENGTH
        assert len(html) <= emailer.MAX_HTML_LENGTH
    owner_html = messages["owner"]["html"]
    assert "&lt;script&gt;" in owner_html
    assert "&lt;img src=x onerror=alert(1)&gt;" in owner_html
    assert hostile_note in messages["owner"]["text"]

    ok = emailer.request_messages(
        "n" * limits.REQUEST_NAME_MAX_LENGTH,
        "a" * (limits.REQUEST_EMAIL_MAX_LENGTH - len("@example.com"))
        + "@example.com",
        "https://example.org/" + "r" * (limits.REQUEST_REPOSITORY_MAX_LENGTH - 20),
        "x" * limits.REQUEST_NOTE_MAX_LENGTH,
    )
    for kind in ("owner", "visitor"):
        assert ok[kind]["subject"].strip()
        assert len(ok[kind]["subject"]) <= emailer.MAX_SUBJECT_LENGTH
        assert len(ok[kind]["text"]) <= emailer.MAX_TEXT_LENGTH
        assert len(ok[kind]["html"]) <= emailer.MAX_HTML_LENGTH


# Resend failures, response bodies and retry limits ------------------------


@pytest.mark.parametrize(
    "error, phrase",
    [
        (TimeoutError("SECRET timeout"), "timed out"),
        (URLError(TimeoutError("SECRET timeout")), "timed out"),
        (URLError("refused SECRET"), "did not answer"),
        (ConnectionRefusedError("SECRET refused"), "did not answer"),
        (OSError("failed SECRET"), "did not answer"),
    ],
)
def test_resend_timeout_and_network_errors_fail_plain(
    mail_env, monkeypatch, error, phrase
):
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(timeout)
        raise error

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    result = emailer.send_test_mail(OWNER)

    assert result["status"] == "failed"
    assert result.get("id") in (None, "")
    assert phrase in result["error"].lower()
    assert "SECRET" not in json.dumps(result)
    assert calls == [emailer.TIMEOUT]
    assert key_set(result) == {"status", "error", "status_code"}


def key_set(result):
    return set(result)


@pytest.mark.parametrize("status", [201, 204, 301, 400, 401, 403, 404, 429, 500, 503])
def test_resend_non_200_answers_fail_and_never_retry(
    mail_env, monkeypatch, status
):
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(timeout)
        return FakeResponse(status, b'{"id": "msg_1"}')

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    result = emailer.send_test_mail(OWNER)

    assert result["status"] == "failed"
    assert result.get("id") in (None, "")
    assert str(status) in result["error"]
    assert result["status_code"] == status
    assert calls == [emailer.TIMEOUT]


@pytest.mark.parametrize("status", [403, 422, 429, 500])
def test_resend_rate_limit_or_error_body_scrubbed_and_not_stored(
    mail_env, monkeypatch, caplog, status
):
    body = json.dumps(
        {
            "message": f"Refused for {OWNER} with key {KEY}",
            "extra": "BODY-CANARY-secret-body",
        }
    ).encode()
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(timeout)
        raise HTTPError(
            request.full_url,
            status,
            "Error",
            {"Content-Type": "application/json"},
            io.BytesIO(body),
        )

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        statuses = emailer.send_request_emails(
            REQUEST["name"], VISITOR, REQUEST["repository"], REQUEST["note"]
        )

    assert statuses == {"owner": "failed", "visitor": "failed"}
    assert len(calls) == 2
    text = caplog.text
    assert "Refused" in text
    assert f"status {status}" in text
    assert KEY not in text
    assert VISITOR not in text
    assert OWNER not in text
    assert "BODY-CANARY" not in text
    assert emailer.LOG == []


@pytest.mark.parametrize(
    "body, expect",
    [
        (b"", "empty"),
        (b"{broken", "bad answer"),
        (b"[]", "bad answer"),
        (b'"text"', "bad answer"),
        (b"{}", "bad answer"),
        (b'{"id": ""}', "bad answer"),
        (b'{"id": 123}', "bad answer"),
        (b'{"id": "msg\\nX: y"}', "bad answer"),
        (b"BODY-CANARY-not-json", "bad answer"),
    ],
)
def test_resend_bad_json_or_bad_answer_fails_plain(
    mail_env, monkeypatch, body, expect
):
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(timeout)
        return FakeResponse(200, body)

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    result = emailer.send_test_mail(OWNER)

    assert result["status"] == "failed"
    assert result.get("id") in (None, "")
    assert expect in result["error"].lower()
    assert "BODY-CANARY" not in json.dumps(result)
    assert calls == [emailer.TIMEOUT]


def test_resend_huge_answers_fail_plain_without_retry(mail_env, monkeypatch):
    limit = emailer.MAX_PROVIDER_BYTES
    huge = b"{" + b" " * (limit + 10) + b"}"
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(timeout)
        return FakeResponse(200, huge)

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    result = emailer.send_test_mail(OWNER)

    assert result["status"] == "failed"
    assert "large" in result["error"].lower()
    assert calls == [emailer.TIMEOUT]

    def fail(request, timeout=0):
        calls.append(timeout)
        raise HTTPError(
            request.full_url, 403, "Forbidden", {}, io.BytesIO(huge)
        )

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fail)
    result = emailer.send_test_mail(OWNER)
    assert result["status"] == "failed"
    assert result["status_code"] == 403
    assert "large" in result["error"].lower()
    assert len(calls) == 2


def test_custom_sender_http_error_body_is_capped(mail_env, monkeypatch):
    limit = emailer.MAX_PROVIDER_BYTES
    huge = b"{" + b" " * (limit + 10) + b"}"

    def refuse(to, message):
        raise HTTPError(
            "https://api.resend.com/emails",
            429,
            "Too Many Requests",
            {},
            io.BytesIO(huge),
        )

    monkeypatch.setitem(emailer.SENDERS, "resend", refuse)
    status, info = emailer._deliver(
        OWNER, {"subject": "Hello", "text": "Body", "html": ""}
    )

    assert status == "failed"
    assert info["status_code"] == 429
    assert "large" in info["error"].lower()
    assert "BODY-CANARY" not in json.dumps(info)


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"id": ""},
        {"id": "   "},
        {"id": 123},
        {"id": "msg\nX: y"},
        {"id": "a" * (emailer.MAX_MESSAGE_ID_LENGTH + 1)},
        {"id": "msg_1", "status_code": "200"},
        {"id": "msg_1", "status_code": 201},
        {"id": "msg_1", "status_code": True},
        None,
        "not a dict",
    ],
)
def test_bad_sender_success_answer_is_failed_not_sent(
    mail_env, monkeypatch, response
):
    calls = []

    def fake_send(to, message):
        calls.append(to)
        return response

    monkeypatch.setitem(emailer.SENDERS, "resend", fake_send)
    status, info = emailer._deliver(
        OWNER, {"subject": "Hello", "text": "Body", "html": ""}
    )

    assert status == "failed"
    assert calls == [OWNER]
    assert "Traceback" not in str(info)


def test_one_send_pair_never_retries_and_bad_message_id_not_sent(mail_env, monkeypatch):
    calls = []

    def refuse(to, message):
        calls.append(to)
        raise emailer.MailSendError("Domain is not set up.", 403)

    monkeypatch.setitem(emailer.SENDERS, "resend", refuse)
    statuses = emailer.send_request_emails(
        REQUEST["name"], VISITOR, REQUEST["repository"], REQUEST["note"]
    )

    assert statuses == {"owner": "failed", "visitor": "failed"}
    assert calls == [OWNER, VISITOR]

    calls.clear()

    def accept(to, message):
        calls.append(to)
        return {"id": "msg_1", "status_code": 200}

    monkeypatch.setitem(emailer.SENDERS, "resend", accept)
    assert (
        emailer.send_confirmation(OWNER, "http://testserver/confirm?token=x")
        == "sent"
    )
    assert calls == [OWNER]


def test_reserve_refuses_bad_types_and_huge_counts_without_store_call(
    monkeypatch,
):
    calls = []
    monkeypatch.setattr(
        emailer.store,
        "claim_mail_slots",
        lambda count, limit, window: calls.append(count) or True,
    )

    for count in (0, -1, True, "2", None, 10**6):
        assert emailer._reserve(count) is False
    assert calls == []
    assert emailer._reserve(2) is True
    assert calls == [2]


# Limit settings -----------------------------------------------------------


@pytest.mark.parametrize(
    "key, getter, default",
    [
        ("VACUA_FORM_HOURLY_LIMIT", limits.form_hourly_limit, limits.DEFAULT_FORM_HOURLY_LIMIT),
        ("VACUA_FORM_DAILY_LIMIT", limits.form_daily_limit, limits.DEFAULT_FORM_DAILY_LIMIT),
        ("VACUA_MAIL_HOURLY_LIMIT", limits.mail_hourly_limit, limits.DEFAULT_MAIL_HOURLY_LIMIT),
        ("VACUA_FORM_MIN_SECONDS", limits.form_min_seconds, limits.DEFAULT_FORM_MIN_SECONDS),
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "0",
        "-5",
        "ten",
        "2.5",
        "١٢",
        "1" + "0" * 30,
        "9" * 5000,
        "+5",
    ],
)
def test_bad_or_huge_limit_settings_use_safe_default(
    monkeypatch, key, getter, default, value
):
    monkeypatch.setenv(key, value)
    assert getter() == default


def test_limit_settings_accept_whole_positive_numbers(monkeypatch):
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", " 3 ")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "12")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "7")
    monkeypatch.setenv("VACUA_FORM_MIN_SECONDS", "4")
    assert limits.form_hourly_limit() == 3
    assert limits.form_daily_limit() == 12
    assert limits.mail_hourly_limit() == 7
    assert limits.form_min_seconds() == 4
    assert limits._positive(42, 2) == 2
    assert limits._positive(None, 2) == 2


# Limit store files, windows, sharing and bad rows -------------------------


def sqlite_limit_env(monkeypatch, db_path):
    clock = {"now": START}
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    return clock


def limit_calls():
    return {
        "form": store.allow_form_post("waitlist", "198.51.100.1", 2, 10),
        "signup": store.allow_signup_attempt("reader@example.com", 5, 600),
        "request": store.allow_request_attempt("reader@example.com", 5, 600),
        "request_address": store.allow_request_address_attempt(
            "198.51.100.1", 5, 600
        ),
        "confirmation": store.allow_confirmation_mail("reader@example.com", 1, 600),
        "mail": store.claim_mail_slots(1, 20, 3600),
    }


def test_limit_store_missing_file_is_created_and_works(tmp_path, monkeypatch):
    db_path = tmp_path / "new" / "limits.db"
    db_path.parent.mkdir()
    sqlite_limit_env(monkeypatch, db_path)

    assert store.allow_form_post("waitlist", "198.51.100.1", 1, 10) == "ok"
    assert store.allow_form_post("waitlist", "198.51.100.1", 1, 10) == "hourly"
    assert db_path.exists()
    assert query(db_path, "select count(*) from address_attempts") == [(1,)]


@pytest.mark.parametrize(
    "kind", ["corrupt", "empty", "truncated", "folder", "symlink", "huge", "missing_parent"]
)
def test_limit_store_refuses_bad_files_without_crash_or_pass(
    tmp_path, monkeypatch, kind
):
    db_path = tmp_path / "store.db"
    real_path = tmp_path / "real.db"
    if kind == "corrupt":
        db_path.write_bytes(b"this is not a sqlite store" * 40)
        before = db_path.read_bytes()
    elif kind == "empty":
        db_path.write_bytes(b"")
        before = b""
    elif kind == "truncated":
        sqlite_limit_env(monkeypatch, db_path)
        store.ensure_table()
        original = db_path.read_bytes()
        db_path.write_bytes(original[:100])
        before = original[:100]
    elif kind == "folder":
        db_path.mkdir()
        before = None
    elif kind == "symlink":
        sqlite_limit_env(monkeypatch, real_path)
        store.ensure_table()
        db_path.symlink_to(real_path)
        before = real_path.read_bytes()
    elif kind == "huge":
        with open(db_path, "wb") as handle:
            handle.write(SQLITE_HEADER)
            handle.truncate(50 * 1024 * 1024)
        before = None
    else:
        db_path = tmp_path / "missing" / "store.db"
        before = None
    if kind != "truncated":
        if kind == "missing_parent":
            monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
            monkeypatch.setattr(store, "_now", lambda: START)
        else:
            sqlite_limit_env(monkeypatch, db_path)

    results = limit_calls()
    owner_result = store.owner_try_limited("198.51.100.1", 10, 900)
    capacity_waitlist = store.waitlist_capacity_allows(
        "capacity@example.com", "198.51.100.1", 1, 1
    )
    capacity_request = store.request_capacity_allows(
        "capacity@example.com", "198.51.100.1", 1, 1, 10
    )

    assert results["form"] != "ok"
    assert results["signup"] is False
    assert results["request"] is False
    assert results["request_address"] is False
    assert results["confirmation"] is False
    assert results["mail"] is False
    assert capacity_waitlist is False
    assert capacity_request is False
    assert isinstance(owner_result, bool)
    assert "Traceback" not in str(results)
    if before is not None:
        assert db_path.read_bytes() == before if kind != "symlink" else real_path.read_bytes() == before


def test_request_form_refuses_control_characters_in_header_fields(
    tmp_path, monkeypatch
):
    db_path, _clock, _sent = limit_site(monkeypatch, tmp_path)
    hostile = {
        **REQUEST,
        "name": "Sam\r\nBcc: x@example.com",
        "repository": "https://example.org/example-org/sample-app\nX: y",
    }
    with TestClient(main.app) as client:
        answer = client.post(
            "/services/request",
            data=with_form(hostile, "request"),
            follow_redirects=False,
        )

    assert answer.status_code == 400
    assert answer.text == limits.REQUEST_BAD_FORM_LINE
    assert query(db_path, "select count(*) from service_requests") == [(0,)]
    assert not (tmp_path / "mail.log").exists()


def test_corrupt_limit_store_makes_form_post_refuse_plainly(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "corrupt.db"
    db_path.write_bytes(b"not a database" * 100)
    before = db_path.read_bytes()
    limit_site(monkeypatch, tmp_path)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))

    with TestClient(main.app) as client:
        answer = client.post(
            "/join",
            data=with_form({"email": "reader@example.com"}, "waitlist"),
            follow_redirects=False,
        )

    assert answer.status_code == 429
    assert answer.text == limits.TOO_MANY_LINE
    assert "Traceback" not in answer.text
    assert db_path.read_bytes() == before


def test_limit_windows_reset_at_the_exact_boundary(tmp_path, monkeypatch):
    db_path = tmp_path / "limits.db"
    clock = sqlite_limit_env(monkeypatch, db_path)

    assert store.allow_signup_attempt("window@example.com", 1, 600) is True
    assert store.allow_signup_attempt("window@example.com", 1, 600) is False
    clock["now"] = START + timedelta(seconds=600)
    assert store.allow_signup_attempt("window@example.com", 1, 600) is True

    assert store.allow_confirmation_mail("confirm@example.com", 1, 600) is True
    assert store.allow_confirmation_mail("confirm@example.com", 1, 600) is False
    clock["now"] = START + timedelta(seconds=1200)
    assert store.allow_confirmation_mail("confirm@example.com", 1, 600) is True

    assert store.allow_request_attempt("request@example.com", 1, 600) is True
    assert store.allow_request_attempt("request@example.com", 1, 600) is False
    clock["now"] = START + timedelta(seconds=1800)
    assert store.allow_request_attempt("request@example.com", 1, 600) is True

    assert store.allow_request_address_attempt("203.0.113.7", 1, 600) is True
    assert store.allow_request_address_attempt("203.0.113.7", 1, 600) is False
    clock["now"] = START + timedelta(seconds=2400)
    assert store.allow_request_address_attempt("203.0.113.7", 1, 600) is True

    assert store.allow_form_post("waitlist", "203.0.113.8", 1, 10) == "ok"
    assert store.allow_form_post("waitlist", "203.0.113.8", 1, 10) == "hourly"
    clock["now"] = START + timedelta(seconds=2400 + 3600)
    assert store.allow_form_post("waitlist", "203.0.113.8", 1, 10) == "ok"

    assert store.allow_form_post("waitlist", "203.0.113.9", 100, 1) == "ok"
    assert store.allow_form_post("waitlist", "203.0.113.9", 100, 1) == "daily"
    clock["now"] = START + timedelta(seconds=2400 + 3600 + 86400)
    assert store.allow_form_post("waitlist", "203.0.113.9", 100, 1) == "ok"

    assert store.claim_mail_slots(2, 2, 3600) is True
    assert store.claim_mail_slots(1, 2, 3600) is False
    clock["now"] = START + timedelta(seconds=2400 + 3600 + 86400 + 3600)
    assert store.claim_mail_slots(1, 2, 3600) is True


def test_limit_store_is_shared_per_client_and_per_form(tmp_path, monkeypatch):
    db_path = tmp_path / "limits.db"
    sqlite_limit_env(monkeypatch, db_path)

    assert store.allow_form_post("waitlist", "198.51.100.20", 1, 10) == "ok"
    assert store.allow_form_post("waitlist", "198.51.100.20", 1, 10) == "hourly"
    assert store.allow_form_post("request", "198.51.100.20", 1, 10) == "ok"
    assert store.allow_form_post("waitlist", "198.51.100.21", 1, 10) == "ok"

    assert store.allow_signup_attempt("same@example.com", 1, 600) is True
    assert store.allow_signup_attempt("same@example.com", 1, 600) is False
    assert store.allow_signup_attempt("other@example.com", 1, 600) is True


def test_bad_limit_rows_block_gates_and_do_not_crash(tmp_path, monkeypatch):
    db_path = tmp_path / "limits.db"
    sqlite_limit_env(monkeypatch, db_path)
    store.ensure_table()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into signup_attempts (email, attempted_at) values (?, ?)",
            ("bad-signup@example.com", sqlite3.Binary(b"bad")),
        )
        conn.execute(
            "insert into request_attempts (email, attempted_at) values (?, ?)",
            ("bad-request@example.com", "not-a-time"),
        )
        conn.execute(
            "insert into confirmation_mails (email, sent_at) values (?, ?)",
            ("bad-confirm@example.com", sqlite3.Binary(b"bad")),
        )
        conn.execute(
            "insert into address_attempts (scope, address, attempted_at)"
            " values (?, ?, ?)",
            ("request_address", "203.0.113.20", sqlite3.Binary(b"bad")),
        )
        conn.execute(
            "insert into address_attempts (scope, address, attempted_at)"
            " values (?, ?, ?)",
            ("waitlist", "203.0.113.21", "not-a-time"),
        )
        conn.execute(
            "insert into address_attempts (scope, address, attempted_at)"
            " values (?, ?, ?)",
            ("owner", "203.0.113.22", "not-a-time"),
        )
        conn.execute(
            "insert into mail_sends (sent_at) values (?)",
            (sqlite3.Binary(b"bad"),),
        )
        conn.execute(
            "insert into request_mails (email, repository, sent_at)"
            " values (?, ?, ?)",
            ("bad-mail@example.com", "https://example.org/a/b", b"bad"),
        )

    assert store.allow_signup_attempt("bad-signup@example.com", 5, 600) is False
    assert store.allow_request_attempt("bad-request@example.com", 5, 600) is False
    assert store.allow_confirmation_mail("bad-confirm@example.com", 1, 600) is False
    assert store.allow_request_address_attempt("203.0.113.20", 5, 600) is False
    assert store.allow_form_post("waitlist", "203.0.113.21", 5, 10) != "ok"
    assert store.owner_try_limited("203.0.113.22", 10, 900) is True
    assert store.claim_mail_slots(1, 20, 3600) is False
    assert store.request_recently_mailed(
        "bad-mail@example.com", "https://example.org/a/b", 600
    ) is True
    assert store.allow_signup_attempt("clean@example.com", 1, 600) is True
    assert store.waitlist_capacity_allows(
        "bad@example.com", "203.0.113.23", 1, 1
    ) is True
    assert store.request_capacity_allows(
        "bad@example.com", "203.0.113.23", 1, 1, 10
    ) is True


@pytest.mark.parametrize(
    "call",
    [
        lambda: store.allow_signup_attempt("", 5, 600),
        lambda: store.allow_signup_attempt("a@example.com", 0, 600),
        lambda: store.allow_signup_attempt("a@example.com", True, 600),
        lambda: store.allow_signup_attempt("a@example.com", "5", 600),
        lambda: store.allow_signup_attempt("a@example.com", 5, 0),
        lambda: store.allow_request_attempt("a@example.com", 5, "600"),
        lambda: store.allow_confirmation_mail(None, 1, 600),
        lambda: store.allow_request_address_attempt("198.51.100.1", -1, 600),
        lambda: store.allow_form_post("waitlist", "198.51.100.1", 0, 10),
        lambda: store.allow_form_post("waitlist", "198.51.100.1", 2, "10"),
        lambda: store.allow_form_post(None, "198.51.100.1", 2, 10),
        lambda: store.claim_mail_slots(-1, 20, 3600),
        lambda: store.claim_mail_slots(True, 20, 3600),
        lambda: store.claim_mail_slots(10**6, 20, 3600),
        lambda: store.claim_mail_slots(1, 0, 3600),
        lambda: store.claim_mail_slots(1, 20, -5),
    ],
)
def test_bad_limit_arguments_fail_closed(tmp_path, monkeypatch, call):
    db_path = tmp_path / "limits.db"
    sqlite_limit_env(monkeypatch, db_path)
    store.ensure_table()

    outcome = call()

    assert outcome in (False, "hourly")
    assert query(db_path, "select count(*) from mail_sends") == [(0,)]


# Spoofed client headers ---------------------------------------------------


def post_join(client, email, address=None):
    headers = {} if address is None else {"X-Forwarded-For": address}
    return client.post(
        "/join",
        data=with_form({"email": email}, "waitlist"),
        headers=headers,
        follow_redirects=False,
    )


def test_spoofed_forwarded_header_from_untrusted_peer_cannot_bypass_limit(
    tmp_path, monkeypatch
):
    limit_site(monkeypatch, tmp_path, proxy="10.0.0.1")
    with TestClient(main.app, client=("10.0.0.2", 50000)) as client:
        first = post_join(client, "one@example.com", "198.51.100.1")
        second = post_join(client, "two@example.com", "198.51.100.2")
        third = post_join(client, "three@example.com", "198.51.100.3")

    assert first.status_code == 303
    assert second.status_code == 429
    assert second.text == limits.TOO_MANY_LINE
    assert third.status_code == 429


def test_invalid_forwarded_value_from_trusted_proxy_does_not_make_new_bucket(
    tmp_path, monkeypatch
):
    limit_site(monkeypatch, tmp_path, proxy="10.0.0.1")
    with TestClient(main.app, client=("10.0.0.1", 50000)) as client:
        first = post_join(client, "one@example.com", "not-an-ip")
        second = post_join(client, "two@example.com", "also bad")
        third = post_join(client, "three@example.com", "198.51.100.4")

    assert first.status_code == 303
    assert second.status_code == 429
    assert third.status_code == 303


def test_trusted_proxy_supplies_distinct_real_clients(tmp_path, monkeypatch):
    limit_site(monkeypatch, tmp_path, proxy="10.0.0.1")
    with TestClient(main.app, client=("10.0.0.1", 50000)) as client:
        first = post_join(client, "one@example.com", "198.51.100.5")
        second = post_join(client, "two@example.com", "198.51.100.6")
        repeat = post_join(client, "three@example.com", "198.51.100.5")

    assert first.status_code == 303
    assert second.status_code == 303
    assert repeat.status_code == 429


def test_forwarded_header_ignored_when_proxy_is_not_trusted(tmp_path, monkeypatch):
    limit_site(monkeypatch, tmp_path, proxy="no")
    with TestClient(main.app) as client:
        first = post_join(client, "one@example.com", "198.51.100.7")
        second = post_join(client, "two@example.com", "198.51.100.8")

    assert first.status_code == 303
    assert second.status_code == 429
    assert security.client_address(
        {
            "headers": [(b"x-forwarded-for", b"198.51.100.9")],
            "client": ("10.0.0.2", 50000),
        }
    ) == "10.0.0.2"
