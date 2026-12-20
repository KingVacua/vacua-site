"""Tests for the service request intake dispatch."""
import io
import json
import logging
import sqlite3
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import emailer, intake, main, store
from app.content import CONTENT
from form_helpers import with_form

KEY = "test-key-0123456789abcdef"
SENDER = "hello@example.com"
OWNER = "owner@example.com"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
TOKEN = "github_pat_intake_secret_token_123456"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    "email": "sam.reader@example.com",
    "repository": "https://example.org/example-org/sample-app",
    "note": "The test check fails on some changes.",
}


class FakeResponse:
    def __init__(self, status=204):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    emailer.LOG.clear()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", OWNER)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", TOKEN)
    monkeypatch.setenv("VACUA_INTAKE_REPO", "KingVacua/pre-push-audit")
    monkeypatch.setattr(store, "_now", lambda: START)
    with TestClient(main.app) as client:
        yield client, db_path, log_path
    emailer.LOG.clear()


def read_log(path):
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def request_rows(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select id, name, email, repository, note"
                " from service_requests order by id"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


def intake_lines(caplog):
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.intake"
    ]


def test_token_missing_makes_no_call_and_logs_intake_off(
    site, monkeypatch, caplog
):
    client, db_path, log_path = site
    monkeypatch.delenv("VACUA_INTAKE_TOKEN", raising=False)
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        return FakeResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.INFO, logger="app.intake"):
        answer = client.post(
            "/services/request",
            data=with_form(REQUEST, "request"),
            follow_redirects=False,
        )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    assert calls == []
    assert len(request_rows(db_path)) == 1
    assert len(read_log(log_path)) == 3
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert "off" in lines[0].lower()


def test_good_request_sends_one_call_with_allowed_fields_and_header(
    site, monkeypatch, caplog
):
    client, db_path, log_path = site
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        return FakeResponse(204)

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
    assert len(read_log(log_path)) == 3
    assert len(calls) == 1
    request, timeout = calls[0]
    assert timeout == intake.TIMEOUT
    assert request.full_url == (
        "https://api.github.com/repos/KingVacua/pre-push-audit/dispatches"
    )
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer " + TOKEN
    assert request.get_header("Content-type") == "application/json"
    assert TOKEN not in request.full_url
    assert TOKEN not in request.data.decode("utf-8")
    for name, value in request.headers.items():
        if name.lower() != "authorization":
            assert TOKEN not in str(value)
    body = json.loads(request.data.decode("utf-8"))
    assert body == {
        "event_type": "service-request",
        "client_payload": {
            **REQUEST,
            "site_reference_id": str(rows[0][0]),
        },
    }
    assert TOKEN not in caplog.text


def test_extra_form_fields_are_not_sent(site, monkeypatch, caplog):
    client, db_path, _log_path = site
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        return FakeResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    extra = {
        **with_form(REQUEST, "request"),
        "site_reference_id": "attacker-supplied",
        "admin": "yes",
        "unexpected": "drop me",
    }
    with caplog.at_level(logging.DEBUG, logger="app"):
        answer = client.post(
            "/services/request",
            data=extra,
            follow_redirects=False,
        )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    rows = request_rows(db_path)
    assert len(rows) == 1
    assert len(calls) == 1
    request, _timeout = calls[0]
    payload = json.loads(request.data.decode("utf-8"))["client_payload"]
    assert set(payload) == {
        "name",
        "email",
        "repository",
        "note",
        "site_reference_id",
    }
    assert payload["site_reference_id"] == str(rows[0][0])
    assert "admin" not in payload
    assert "unexpected" not in payload
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("status", [500, 403])
def test_github_error_keeps_request_mail_and_answer(
    site, monkeypatch, caplog, status
):
    client, db_path, log_path = site
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        body = ("failure " + TOKEN + " " + REQUEST["note"]).encode("utf-8")
        raise urllib.error.HTTPError(
            request.full_url, status, "Error", {}, io.BytesIO(body)
        )

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.WARNING, logger="app.intake"):
        answer = client.post(
            "/services/request",
            data=with_form(REQUEST, "request"),
            follow_redirects=False,
        )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    assert len(calls) == 1
    assert len(request_rows(db_path)) == 1
    assert len(read_log(log_path)) == 3
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert str(status) in lines[0]
    assert TOKEN not in caplog.text
    assert REQUEST["note"] not in caplog.text
    assert "failure" not in lines[0]


def test_github_timeout_keeps_request_mail_and_answer(site, monkeypatch, caplog):
    client, db_path, log_path = site
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append((request, timeout))
        raise TimeoutError("timed out " + TOKEN + " " + REQUEST["note"])

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.WARNING, logger="app.intake"):
        answer = client.post(
            "/services/request",
            data=with_form(REQUEST, "request"),
            follow_redirects=False,
        )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    assert len(calls) == 1
    assert len(request_rows(db_path)) == 1
    assert len(read_log(log_path)) == 3
    lines = intake_lines(caplog)
    assert len(lines) == 1
    assert "timeout" in lines[0].lower()
    assert TOKEN not in caplog.text
    assert REQUEST["note"] not in caplog.text


def test_repo_setting_defaults_and_can_be_changed(monkeypatch):
    monkeypatch.delenv("VACUA_INTAKE_REPO", raising=False)
    assert intake.repo() == "KingVacua/pre-push-audit"
    assert intake.dispatch_url() == (
        "https://api.github.com/repos/KingVacua/pre-push-audit/dispatches"
    )
    monkeypatch.setenv("VACUA_INTAKE_REPO", "owner/other-repo")
    assert intake.dispatch_url() == (
        "https://api.github.com/repos/owner/other-repo/dispatches"
    )


def intake_row(db_path, request_id=None):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        query = (
            "select id, intake_state, intake_code, intake_attempted_at"
            " from service_requests"
        )
        params = ()
        if request_id is not None:
            query += " where id = ?"
            params = (request_id,)
        query += " order by id desc limit 1"
        row = conn.execute(query, params).fetchone()
    return dict(row) if row is not None else None


def owner_page(client):
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    assert answer.status_code == 200
    return answer


def test_dispatch_on_records_sent_and_owner_page_shows_it(site, monkeypatch):
    client, db_path, _log_path = site

    def fake_urlopen(request, timeout=0):
        return FakeResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    rows = request_rows(db_path)
    assert len(rows) == 1
    row = intake_row(db_path, rows[0][0])
    assert row["intake_state"] == "sent"
    assert row["intake_code"] == ""
    assert row["intake_attempted_at"]
    page = owner_page(client)
    assert "Service request intake is on." in page.text
    assert "Intake: sent at 2026-01-01 12:00 UTC." in page.text
    assert TOKEN not in page.text
    assert TOKEN.encode("utf-8") not in db_path.read_bytes()


def test_dispatch_off_records_off_and_owner_page_shows_off(
    site, monkeypatch
):
    client, db_path, _log_path = site
    monkeypatch.delenv("VACUA_INTAKE_TOKEN", raising=False)
    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(request)
        return FakeResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    assert calls == []
    rows = request_rows(db_path)
    row = intake_row(db_path, rows[0][0])
    assert row["intake_state"] == "off"
    assert row["intake_code"] == ""
    assert row["intake_attempted_at"]
    page = owner_page(client)
    assert "Service request intake is off." in page.text
    assert "Intake: off (token is not set)" in page.text


@pytest.mark.parametrize("status", [500, 403])
def test_failed_http_records_failed_with_code_only_and_no_secret(
    site, monkeypatch, status
):
    marker = "failure body canary 9f3a"
    client, db_path, _log_path = site

    def fake_urlopen(request, timeout=0):
        body = ("failure " + TOKEN + " " + marker).encode("utf-8")
        raise urllib.error.HTTPError(
            request.full_url, status, "Error", {}, io.BytesIO(body)
        )

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    rows = request_rows(db_path)
    row = intake_row(db_path, rows[0][0])
    assert row["intake_state"] == "failed"
    assert row["intake_code"] == str(status)
    assert row["intake_attempted_at"]
    raw_store = db_path.read_bytes()
    assert TOKEN.encode("utf-8") not in raw_store
    assert marker.encode("utf-8") not in raw_store
    page = owner_page(client)
    assert "Service request intake is on." in page.text
    assert "Intake: failed (HTTP %d)" % status in page.text
    assert TOKEN not in page.text
    assert marker not in page.text
    assert "failure " not in page.text


def test_old_service_request_without_intake_fields_still_renders(site):
    client, db_path, _log_path = site
    created = "2026-01-01T12:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        conn.execute("drop table if exists service_requests")
        conn.execute(
            "create table service_requests ("
            " id integer primary key autoincrement,"
            " name text not null,"
            " email text not null,"
            " repository text not null,"
            " note text not null default '',"
            " owner_note text not null default '',"
            " address text not null default '',"
            " handled_at text,"
            " created_at text not null default (datetime('now')),"
            " verified integer not null default 1,"
            " mail_status text not null default ''"
            ")"
        )
        conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at)"
            " values (?, ?, ?, ?, ?)",
            (
                "Old Reader",
                "old@example.com",
                "https://example.org/acme/old-app",
                "Old note.",
                created,
            ),
        )

    page = owner_page(client)

    assert "Old Reader" in page.text
    assert "old@example.com" in page.text
    assert "Old note." in page.text
    assert "Intake: not recorded." in page.text
    assert "Service request intake is on." in page.text


def test_public_pages_show_no_intake_detail(site, monkeypatch):
    client, _db_path, _log_path = site

    def fake_urlopen(request, timeout=0):
        return FakeResponse(204)

    monkeypatch.setattr(intake.urllib.request, "urlopen", fake_urlopen)
    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert answer.status_code == 200

    for path in ("/", "/services", "/services/sample", "/sample-report", "/contact"):
        page = client.get(path)
        assert page.status_code == 200, path
        lowered = page.text.lower()
        assert "intake" not in lowered, path
        assert "pre-push-audit" not in lowered, path
        assert "kingvacua" not in lowered, path
        assert TOKEN.lower() not in lowered, path
