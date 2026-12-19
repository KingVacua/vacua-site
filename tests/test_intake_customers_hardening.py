"""Adversarial tests for intake dispatch and the customer index feed."""
from __future__ import annotations

import io
import json
import logging
import math
import sqlite3
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import customers, emailer, intake, limits, main, store
from app.content import CONTENT
from form_helpers import with_form

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
INTAKE_TOKEN = "github_pat_intake_secret_token_1234567890"
INTAKE_REPO = "KingVacua/pre-push-audit"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    "email": "sam.reader@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "The test check fails on some changes.",
}


class FakeResponse:
    def __init__(self, status=204, body=b"", read_grows=False):
        self.status = status
        self.body = body
        self.read_grows = read_grows
        self.read_calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        self.read_calls.append(size)
        if self.read_grows:
            return b"x" * (size if size > 0 else 10)
        return self.body


class NoArgReadResponse:
    """A response like the old customer test fake: read() takes no size."""

    def __init__(self, body):
        self.body = body
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        self.calls += 1
        return self.body


class NoReadResponse:
    """A response that fails the test if its body is read."""

    def __init__(self, status=204):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *args):
        raise AssertionError("response body must not be read")


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    emailer.LOG.clear()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", "owner@example.com")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    monkeypatch.setenv("VACUA_INTAKE_REPO", INTAKE_REPO)
    monkeypatch.setattr(store, "_now", lambda: START)
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, log_path
    emailer.LOG.clear()


def intake_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.intake"]


def request_rows(db_path):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in conn.execute(
                "select * from service_requests order by id"
            ).fetchall()
        ]


def assert_one_line_no_secret(text, secrets):
    assert "\n" not in text and "\r" not in text
    for secret in secrets:
        if secret:
            assert secret not in text


# intake.py: payload and field checks


def test_intake_payload_accepts_exact_caps_and_allowed_fields(monkeypatch):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    payload = intake._payload(
        "n" * limits.REQUEST_NAME_MAX_LENGTH,
        "a" * (limits.REQUEST_EMAIL_MAX_LENGTH - len("@example.com")) + "@example.com",
        "org/" + "r" * (limits.REQUEST_REPOSITORY_MAX_LENGTH - 4),
        "x" * limits.REQUEST_NOTE_MAX_LENGTH,
        site_reference_id=42,
    )
    fields = payload["client_payload"]
    assert payload["event_type"] == "service-request"
    assert set(fields) == {"name", "email", "repository", "note", "site_reference_id"}
    assert fields["site_reference_id"] == "42"
    assert INTAKE_TOKEN not in json.dumps(payload)
    no_ref = intake._payload("Sam", "sam@example.com", "org/repo", "", site_reference_id="")
    assert "site_reference_id" not in no_ref["client_payload"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", None),
        ("name", ""),
        ("name", "   "),
        ("name", 123),
        ("name", ["list"]),
        ("name", b"bytes"),
        ("name", "n" * (limits.REQUEST_NAME_MAX_LENGTH + 1)),
        ("name", "line\nbreak"),
        ("email", None),
        ("email", ""),
        ("email", 123),
        ("email", "not-an-email"),
        ("email", "a b@example.com"),
        ("email", "a" * (limits.REQUEST_EMAIL_MAX_LENGTH - 11) + "@example.com"),
        ("email", "line\nbreak@example.com"),
        ("repository", None),
        ("repository", ""),
        ("repository", 123),
        ("repository", "no-slash"),
        ("repository", "https://example.org/a b"),
        ("repository", "r" * (limits.REQUEST_REPOSITORY_MAX_LENGTH + 1)),
        ("repository", "org/repo\ninject"),
        ("note", None),
        ("note", 123),
        ("note", ["list"]),
        ("note", "x" * (limits.REQUEST_NOTE_MAX_LENGTH + 1)),
        ("note", "bad\x00nul"),
    ],
)
def test_intake_payload_refuses_bad_fields_plainly(field, value):
    data = dict(REQUEST)
    data[field] = value
    with pytest.raises(ValueError) as info:
        intake._payload(
            data["name"],
            data["email"],
            data["repository"],
            data["note"],
            site_reference_id=7,
        )
    text = str(info.value)
    assert_one_line_no_secret(
        text,
        (INTAKE_TOKEN, str(value) if value is not None else "", REQUEST["note"]),
    )


@pytest.mark.parametrize(
    "site_ref",
    [0, -1, True, False, 1.5, [], {}, b"1", "abc", "1/2", "0", "-1", "9" * 40],
)
def test_intake_payload_refuses_bad_site_reference(site_ref):
    with pytest.raises(ValueError) as info:
        intake._payload(
            REQUEST["name"],
            REQUEST["email"],
            REQUEST["repository"],
            REQUEST["note"],
            site_reference_id=site_ref,
        )
    assert "\n" not in str(info.value)


def test_bad_intake_fields_make_no_call_and_log_one_line(monkeypatch, caplog):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(request)
        return FakeResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    bad = [
        ("", REQUEST["email"], REQUEST["repository"], REQUEST["note"], 1),
        ("Sam", "bad", REQUEST["repository"], REQUEST["note"], 1),
        ("Sam", REQUEST["email"], "bad", REQUEST["note"], 1),
        ("Sam", REQUEST["email"], REQUEST["repository"], "x" * 5000, 1),
        ("Sam", REQUEST["email"], REQUEST["repository"], REQUEST["note"], "big" * 100),
    ]
    with caplog.at_level(logging.DEBUG, logger="app"):
        for fields in bad:
            caplog.clear()
            state, code = intake.send_request_outcome(
                fields[0],
                fields[1],
                fields[2],
                fields[3],
                site_reference_id=fields[4],
            )
            assert state == "failed"
            assert code == ""
            lines = intake_lines(caplog)
            assert len(lines) == 1, lines
            assert lines[0] == "service request intake failed: bad request fields"
            assert INTAKE_TOKEN not in lines[0]
    assert calls == []
    assert intake.send_request("", "bad", "bad", "") is False


# intake.py: settings and request construction


@pytest.mark.parametrize(
    "value,expected_state",
    [
        ("", "off"),
        ("   ", "off"),
        ("x" * (intake.MAX_TOKEN_LENGTH + 1), "failed"),
        ("token with space", "failed"),
        ("line\nbreak", "failed"),
        ("tok" + "é" * 40, "failed"),
    ],
)
def test_bad_intake_token_setting_is_refused_without_call(
    monkeypatch, caplog, value, expected_state
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", value)
    calls = []
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: calls.append(request) or FakeResponse(204),
    )
    secret = value.strip() or "placeholder"
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert state == expected_state
    assert code == ""
    assert calls == []
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert_one_line_no_secret(lines[0], (value, secret, INTAKE_TOKEN))


@pytest.mark.parametrize(
    "value",
    [
        "owner",
        "owner/",
        "/repo",
        "owner/repo/extra",
        "../evil",
        "owner/..",
        "owner/repo?x=1",
        "owner/repo#frag",
        "https://evil.example/owner/repo",
        "owner/repo\nx",
        "owner repo",
        "o" * (intake.MAX_REPO_LENGTH + 1),
    ],
)
def test_bad_intake_repo_setting_is_refused_without_call(
    monkeypatch, caplog, value
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    monkeypatch.setenv("VACUA_INTAKE_REPO", value)
    calls = []
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: calls.append(request) or FakeResponse(204),
    )
    assert intake.configured() is False
    url = intake.dispatch_url()
    assert "evil" not in url and "\n" not in url
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert state == "failed"
    assert code == ""
    assert calls == []
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert_one_line_no_secret(lines[0], (value.strip(), INTAKE_TOKEN))


def test_intake_repo_default_and_valid_custom_still_work(monkeypatch):
    monkeypatch.delenv("VACUA_INTAKE_REPO", raising=False)
    assert intake.repo() == "KingVacua/pre-push-audit"
    monkeypatch.setenv("VACUA_INTAKE_REPO", "  owner/other-repo  ")
    assert intake.repo() == "owner/other-repo"
    assert intake.dispatch_url() == (
        "https://api.github.com/repos/owner/other-repo/dispatches"
    )


def test_good_intake_request_headers_body_and_no_body_read(monkeypatch, caplog):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        return NoReadResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.DEBUG, logger="app"):
        state, code = intake.send_request_outcome(
            REQUEST["name"],
            REQUEST["email"],
            REQUEST["repository"],
            REQUEST["note"],
            site_reference_id="17",
        )
    assert (state, code) == ("sent", "")
    assert len(calls) == 1
    request, timeout = calls[0]
    assert timeout == intake.TIMEOUT
    assert request.full_url == (
        "https://api.github.com/repos/%s/dispatches" % INTAKE_REPO
    )
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer " + INTAKE_TOKEN
    assert request.get_header("Content-type") == "application/json"
    body = json.loads(request.data.decode("utf-8"))
    assert body == {
        "event_type": "service-request",
        "client_payload": {**REQUEST, "site_reference_id": "17"},
    }
    for name, value in request.headers.items():
        if name.lower() != "authorization":
            assert INTAKE_TOKEN not in str(value)
            assert "\n" not in str(value) and "\r" not in str(value)
    assert INTAKE_TOKEN not in request.full_url
    assert INTAKE_TOKEN not in request.data.decode("utf-8")
    assert INTAKE_TOKEN not in caplog.text


# intake.py: response handling


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_2xx_intake_response_is_sent_without_reading_body(
    monkeypatch, caplog, status
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: NoReadResponse(status),
    )
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert (state, code) == ("sent", "")
    assert intake_lines(caplog) == []


@pytest.mark.parametrize("status", [0, 99, 199, 300, 302, 403, 500, 599])
def test_non_2xx_intake_response_is_failed_with_code_only(
    monkeypatch, caplog, status
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    marker = "SECRET response body canary"
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: NoReadResponse(status),
    )
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert state == "failed"
    assert code == (str(status) if 100 <= status <= 999 else "")
    lines = intake_lines(caplog)
    assert len(lines) == 1
    if 100 <= status <= 999:
        assert str(status) in lines[0]
    assert marker not in lines[0]
    assert INTAKE_TOKEN not in lines[0]


@pytest.mark.parametrize("status", [None, True, False, -1, 1000, 99999, "abc", "500 extra", "x" * 50, [], {}])
def test_bad_intake_status_is_failed_with_plain_line(
    monkeypatch, caplog, status
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    class BadStatusResponse:
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        pass
    response = BadStatusResponse()
    response.status = status
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: response,
    )
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert state == "failed"
    assert code == ""
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert_one_line_no_secret(lines[0], (INTAKE_TOKEN, str(status)))
    assert "Traceback" not in lines[0]


def test_intake_status_numeric_string_is_read_safely(monkeypatch, caplog):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    class StringStatusResponse:
        status = " 500 "
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
    monkeypatch.setattr(
        intake.urllib.request, "urlopen", lambda request, timeout=0: StringStatusResponse()
    )
    state, code = intake.send_request_outcome(
        REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
    )
    assert (state, code) == ("failed", "500")


@pytest.mark.parametrize("status", [400, 403, 404, 422, 500, 503, 999999, "bad"])
def test_http_error_records_failed_code_only_and_never_reads_body(
    monkeypatch, caplog, status
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    marker = "SECRET error body canary"
    read_called = []

    class Body(io.BytesIO):
        def read(self, *args):
            read_called.append(args)
            return super().read(*args)

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            request.full_url, status, "Error " + marker, {}, Body(marker.encode())
        )

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert state == "failed"
    if isinstance(status, int) and 100 <= status <= 999:
        assert code == str(status)
    else:
        assert code == ""
    assert read_called == []
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert_one_line_no_secret(lines[0], (INTAKE_TOKEN, marker, "bad"))


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("timed out " + INTAKE_TOKEN + " " + REQUEST["note"]),
        urllib.error.URLError(TimeoutError("timed out " + INTAKE_TOKEN)),
        urllib.error.URLError("dns failed " + INTAKE_TOKEN),
        OSError("socket failed " + INTAKE_TOKEN),
        RuntimeError("boom " + INTAKE_TOKEN + " " + REQUEST["note"]),
    ],
)
def test_intake_transport_and_timeout_errors_are_plain_failed_lines(
    monkeypatch, caplog, exc
):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)

    def fake_urlopen(request, timeout=0):
        raise exc

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.DEBUG, logger="app.intake"):
        state, code = intake.send_request_outcome(
            REQUEST["name"], REQUEST["email"], REQUEST["repository"], REQUEST["note"]
        )
    assert state == "failed"
    assert code == ""
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert_one_line_no_secret(
        lines[0], (INTAKE_TOKEN, REQUEST["note"], "timed out", "boom", "dns")
    )


def test_intake_response_context_failures_are_plain_failed(monkeypatch, caplog):
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)

    class BadEnter:
        def __enter__(self):
            raise RuntimeError("enter " + INTAKE_TOKEN)

        def __exit__(self, *exc):
            return False

    class BadExit:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            raise RuntimeError("exit " + INTAKE_TOKEN)

    for response in (BadEnter(), BadExit()):
        caplog.clear()
        monkeypatch.setattr(
            intake.urllib.request, "urlopen", lambda request, timeout=0, r=response: r
        )
        with caplog.at_level(logging.DEBUG, logger="app.intake"):
            state, code = intake.send_request_outcome(
                REQUEST["name"],
                REQUEST["email"],
                REQUEST["repository"],
                REQUEST["note"],
            )
        assert (state, code) == ("failed", "")
        lines = intake_lines(caplog)
        assert len(lines) == 1
        assert_one_line_no_secret(lines[0], (INTAKE_TOKEN, "enter", "exit"))


# Main integration: recording, no secret storage, duplicate limits, atomic writes


def test_intake_failed_record_keeps_row_mail_and_answer_without_secret(
    site, monkeypatch, caplog
):
    client, db_path, _log_path = site
    marker = "response-body-secret-" + INTAKE_TOKEN

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            request.full_url,
            502,
            "Bad",
            {},
            io.BytesIO(marker.encode()),
        )

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.DEBUG, logger="app"):
        answer = client.post(
            "/services/request",
            data=with_form(REQUEST, "request"),
            follow_redirects=False,
        )
    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    rows = request_rows(db_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["intake_state"] == "failed"
    assert row["intake_code"] == "502"
    raw_db = db_path.read_bytes()
    assert INTAKE_TOKEN.encode() not in raw_db
    assert marker.encode() not in raw_db
    assert INTAKE_TOKEN not in answer.text
    assert marker not in answer.text
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert "Intake: failed (HTTP 502)" in page.text
    assert INTAKE_TOKEN not in page.text
    assert marker not in page.text
    app_logs = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith("app.")
    )
    assert_one_line_no_secret(app_logs, (INTAKE_TOKEN, marker))


def test_invalid_intake_settings_record_failed_not_sent(site, monkeypatch, caplog):
    client, db_path, _log_path = site
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", "x" * (intake.MAX_TOKEN_LENGTH + 1))
    calls = []
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: calls.append(request) or NoReadResponse(204),
    )
    with caplog.at_level(logging.DEBUG, logger="app"):
        answer = client.post(
            "/services/request",
            data=with_form(REQUEST, "request"),
            follow_redirects=False,
        )
    assert answer.status_code == 200
    assert calls == []
    row = request_rows(db_path)[0]
    assert row["intake_state"] == "failed"
    assert row["intake_code"] == ""
    assert INTAKE_TOKEN not in caplog.text
    assert "Traceback" not in caplog.text
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert "Intake: failed (no HTTP status)" in page.text
    assert "Service request intake is off." in page.text
    assert INTAKE_TOKEN not in page.text


def test_failed_intake_store_write_keeps_old_fields_and_plain_log(
    site, caplog
):
    _client, db_path, _log_path = site
    status, request_id = store.add_service_request_with_id(
        REQUEST["name"],
        REQUEST["email"],
        REQUEST["repository"],
        REQUEST["note"],
        verified=True,
        mail_status="",
    )
    assert status == "ok" and request_id is not None
    assert store.set_service_request_owner_note(request_id, "Old owner note")
    before = request_rows(db_path)[0]
    assert before["intake_state"] == ""
    assert before["handled_at"] is None
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "create trigger fail_intake before update on service_requests"
            " begin select raise(abort, 'fail secret'); end"
        )
    with caplog.at_level(logging.DEBUG, logger="app"):
        main._send_intake_request(
            REQUEST["name"],
            REQUEST["email"],
            REQUEST["repository"],
            REQUEST["note"],
            request_id,
        )
    after = request_rows(db_path)[0]
    assert after == before
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.name == "app.main"
    ]
    assert lines == ["service request intake record failed"]
    assert INTAKE_TOKEN not in caplog.text
    assert "secret" not in caplog.text


def test_intake_success_update_keeps_other_request_fields(site, monkeypatch):
    _client, db_path, _log_path = site
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: NoReadResponse(204),
    )
    status, request_id = store.add_service_request_with_id(
        REQUEST["name"],
        REQUEST["email"],
        REQUEST["repository"],
        REQUEST["note"],
        verified=True,
        mail_status="",
    )
    assert status == "ok" and request_id is not None
    assert store.mark_service_request_handled(request_id)
    assert store.set_service_request_owner_note(request_id, "Keep me")
    main._send_intake_request(
        REQUEST["name"],
        REQUEST["email"],
        REQUEST["repository"],
        REQUEST["note"],
        request_id,
    )
    row = request_rows(db_path)[0]
    assert row["intake_state"] == "sent"
    assert row["name"] == REQUEST["name"]
    assert row["email"] == REQUEST["email"]
    assert row["repository"] == REQUEST["repository"]
    assert row["note"] == REQUEST["note"]
    assert row["owner_note"] == "Keep me"
    assert row["handled_at"] is not None


def test_duplicate_requests_respect_existing_limits(site, monkeypatch):
    client, db_path, _log_path = site
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", "")
    calls = []
    monkeypatch.setattr(
        intake.urllib.request,
        "urlopen",
        lambda request, timeout=0: calls.append(request) or NoReadResponse(204),
    )
    answers = []
    for _ in range(limits.REQUEST_LIMIT):
        answers.append(
            client.post(
                "/services/request",
                data=with_form(REQUEST, "request"),
                follow_redirects=False,
            )
        )
    assert all(a.status_code == 200 for a in answers)
    assert len(request_rows(db_path)) == limits.REQUEST_LIMIT
    limited = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert limited.status_code == 429
    assert limited.text == limits.REQUEST_TOO_MANY_LINE
    assert len(request_rows(db_path)) == limits.REQUEST_LIMIT
    assert calls == []


def test_owner_page_stored_bad_rows_fail_with_one_plain_line(site):
    client, db_path, _log_path = site
    for value in (b"\xffbad", "x" * 100000):
        with sqlite3.connect(db_path) as conn:
            conn.execute("delete from service_requests")
            conn.execute(
                "insert into service_requests"
                " (name, email, repository, note, owner_note, created_at, verified,"
                " mail_status, address, intake_state, intake_code, intake_attempted_at)"
                " values (?, ?, ?, ?, '', ?, 1, '', '', '', '', NULL)",
                (
                    value,
                    "sam@example.com",
                    "https://example.org/a/b",
                    "note",
                    "2026-01-01T12:00:00+00:00",
                ),
            )
        page = client.get("/owner", params={"token": OWNER_TOKEN})
        assert page.status_code == 200
        assert "The lists are not available right now." in page.text
        assert "Traceback" not in page.text
        if isinstance(value, str) and len(value) > 1000:
            assert value[:50] not in page.text
    # Malformed customer index data must not break the owner page either.
    monkeypatch_invalid_rows = [
        {"repository": 123, "state": "ready to send"},
        {"repository": "acme/ok", "state": ["bad"]},
        {"repository": "acme/huge", "state": "s" * 10000},
    ]
    assert customers.parse_index(json.dumps({"customers": monkeypatch_invalid_rows})) == []


# customers.py: parsing, caps, dedupe and preserved states


def test_customers_parse_missing_empty_wrong_type_and_huge_fail_plainly():
    bad_values = [None, 123, 1.5, [], {}, object(), "", "   ", "\x00"]
    for raw in bad_values:
        with pytest.raises(ValueError) as info:
            customers.parse_index(raw)
        text = str(info.value)
        assert "\n" not in text and "\r" not in text
        assert "Traceback" not in text
    for raw in (
        b"",
        b"not json",
        b"\xff\xfe",
        "{" + "x" * (customers.MAX_INDEX_BYTES + 10),
        "x" * (customers.MAX_INDEX_BYTES + 1),
    ):
        with pytest.raises(ValueError) as info:
            customers.parse_index(raw)
        assert "\n" not in str(info.value)
    for payload in (
        [],
        "text",
        1,
        {},
        {"customers": {}},
        {"customers": "not-list"},
        {"customers": [{"repository": "a/b", "state": "ok"}] * (customers.MAX_INDEX_ROWS + 1)},
    ):
        with pytest.raises(ValueError) as info:
            customers.parse_index(json.dumps(payload))
        assert "\n" not in str(info.value)


def test_customers_parse_skips_bad_or_huge_rows_and_escapes_later():
    raw = json.dumps(
        {
            "customers": [
                {"repository": "acme/good", "state": "ready to send", "updated": "2026-12-16T10:00:00Z"},
                {"repository": "", "state": "empty repo"},
                {"repository": "acme/empty-state", "state": "   "},
                {"repository": 123, "state": "wrong repo type"},
                {"repository": "acme/wrong-state", "state": ["bad"]},
                {"repository": "acme/wrong-updated", "state": "ok", "updated": {"x": 1}},
                {"repository": "r" * (customers.MAX_REPOSITORY_LENGTH + 1), "state": "ok"},
                {"repository": "acme/huge-state", "state": "s" * (customers.MAX_STATE_LENGTH + 1)},
                {"repository": "acme/huge-updated", "state": "ok", "updated": "u" * (customers.MAX_UPDATED_LENGTH + 1)},
                {"repository": "acme/nul", "state": "bad\x00state"},
                [1, 2, "x"],
                1,
                "not a row",
                {"repository": "acme/<script>alert(1)</script>", "state": "<b>removed</b>", "updated": "2026-12-16T09:00:00Z"},
            ]
        }
    )
    rows = customers.parse_index(raw)
    assert [r["repository"] for r in rows] == [
        "acme/good",
        "acme/<script>alert(1)</script>",
    ]
    assert rows[1]["state"] == "<b>removed</b>"


def test_customers_removed_cancelled_states_and_duplicates_keep_newest_once():
    raw = json.dumps(
        {
            "customers": [
                {"repository": "acme/keep", "state": "ready to send", "updated": "2026-12-16T08:00:00Z"},
                {"repository": "acme/removed", "state": "removed", "updated": "2026-12-16T09:00:00Z"},
                {"repository": "acme/cancelled", "state": "cancelled", "updated": "2026-12-16T09:30:00Z"},
                {"repository": "acme/keep", "state": "cancelled", "updated": "2026-12-16T10:00:00Z"},
                {"repository": "acme/removed", "state": "removed", "updated": "2026-12-16T09:00:00Z"},
            ]
        }
    )
    rows = customers.parse_index(raw)
    by_repo = {row["repository"]: row for row in rows}
    assert len(rows) == len(by_repo) == 3
    assert by_repo["acme/keep"]["state"] == "cancelled"
    assert by_repo["acme/removed"]["state"] == "removed"
    assert by_repo["acme/cancelled"]["state"] == "cancelled"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"url": None},
        {"url": 123},
        {"url": ""},
        {"url": "http://example.invalid/index.json"},
        {"url": "file:///etc/passwd"},
        {"url": "https://user:pass@example.invalid/index.json"},
        {"url": "https://example.invalid/index.json\nX: y"},
        {"url": "https://example.invalid/" + "a" * customers.MAX_URL_LENGTH},
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": True},
        {"timeout": "3"},
        {"timeout": math.nan},
        {"timeout": math.inf},
        {"timeout": customers.MAX_TIMEOUT + 1},
        {"limit": -1},
        {"limit": True},
        {"limit": "2"},
        {"limit": 1.5},
        {"opener": None},
        {"opener": "not-callable"},
    ],
)
def test_customers_fetch_bad_args_fail_plainly_without_opening(kwargs):
    called = []
    def opener(request, timeout=3.0):
        called.append((request, timeout))
        return FakeResponse(200, b'{"customers": []}')

    options = {"url": "https://example.invalid/index.json", "opener": opener}
    options.update(kwargs)
    with pytest.raises(ValueError) as info:
        customers.fetch_customers(**options)
    assert called == []
    assert "\n" not in str(info.value)
    assert "Traceback" not in str(info.value)


def test_customers_fetch_limits_large_limit_and_caps_body(monkeypatch):
    raw = json.dumps(
        {
            "customers": [
                {"repository": "acme/%d" % i, "state": "ok", "updated": "2026-12-16T10:%02d:00Z" % (i % 60)}
                for i in range(5)
            ]
        }
    ).encode()
    assert len(customers.fetch_customers(
        url="https://example.invalid/index.json",
        opener=lambda request, timeout=3.0: FakeResponse(200, raw),
        limit=10**9,
    )) == 5
    assert customers.fetch_customers(
        url="https://example.invalid/index.json",
        opener=lambda request, timeout=3.0: NoArgReadResponse(raw),
        limit=2,
    )[0]["repository"].startswith("acme/")
    grows = FakeResponse(200, read_grows=True)
    with pytest.raises(ValueError) as info:
        customers.fetch_customers(
            url="https://example.invalid/index.json",
            opener=lambda request, timeout=3.0: grows,
        )
    assert "\n" not in str(info.value)
    assert grows.read_calls and grows.read_calls[0] == customers.MAX_INDEX_BYTES + 1


@pytest.mark.parametrize("status", [0, 199, 300, 403, 500, "500", None, True, [], {}])
def test_customers_non_2xx_or_bad_status_fails_without_reading(status):
    response = FakeResponse(status, b'{"customers": [{"repository": "acme/x", "state": "ok"}]}')
    with pytest.raises(ValueError) as info:
        customers.fetch_customers(
            url="https://example.invalid/index.json",
            opener=lambda request, timeout=3.0: response,
        )
    assert response.read_calls == []
    assert "\n" not in str(info.value)


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("timed out SECRET-token"),
        urllib.error.URLError("dns SECRET-token"),
        OSError("socket SECRET-token"),
        RuntimeError("boom SECRET-token"),
    ],
)
def test_customers_fetch_transport_errors_fail_plainly(failure):
    def opener(request, timeout=3.0):
        raise failure

    with pytest.raises(ValueError) as info:
        customers.fetch_customers(
            url="https://example.invalid/index.json", opener=opener
        )
    assert "\n" not in str(info.value)
    assert "SECRET" not in str(info.value)


@pytest.mark.parametrize(
    "body",
    [None, 123, {}, [], b"\xff\xfe", "x" * (customers.MAX_INDEX_BYTES + 1), b"{}"],
)
def test_customers_bad_or_huge_body_fails_plainly(body):
    def opener(request, timeout=3.0):
        return FakeResponse(200, body)

    with pytest.raises(ValueError) as info:
        customers.fetch_customers(
            url="https://example.invalid/index.json", opener=opener
        )
    assert "\n" not in str(info.value)


def test_owner_page_escapes_customer_text_and_bad_fetch_shows_one_line(
    site, monkeypatch
):
    client, _db_path, _log_path = site
    hostile = json.dumps(
        {
            "customers": [
                {
                    "repository": 'acme/<script>alert("repo")</script>',
                    "state": '<img src=x onerror="alert(1)">',
                    "updated": "2026-12-16T10:00:00Z",
                }
            ]
        }
    ).encode()
    monkeypatch.setattr(
        customers.urllib.request,
        "urlopen",
        lambda request, timeout=3.0: FakeResponse(200, hostile),
    )
    rows = customers.fetch_customers()
    assert len(rows) == 1
    monkeypatch.setattr(main, "_owner_customers", lambda: (rows, False))
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert '<script>alert("repo")</script>' not in page.text
    assert "&lt;script&gt;alert" in page.text
    assert "&lt;/script&gt;" in page.text
    assert '<img src=x onerror="alert(1)">' not in page.text
    assert "&lt;img src=x onerror=" in page.text
    assert INTAKE_TOKEN not in page.text
