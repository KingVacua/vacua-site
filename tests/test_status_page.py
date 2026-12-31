"""Tests for the private audit status page and its one-time link mail."""
from __future__ import annotations

import importlib.util
import json
import logging
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import emailer, main, status, store, tokens
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
POLL_SCRIPT = ROOT / "scripts" / "audit_poll.py"
KEY = "test-key-0123456789abcdef"
SENDER = "hello@example.com"
OWNER = "owner@example.com"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
RUN_URL = "https://audit.example/runs/12"
REPORT_URL = "https://audit.example/reports/12"
REQUEST = {
    "name": "Sam Reader",
    "email": "sam.reader@example.com",
    "repository": "https://github.com/example-org/sample-app",
    "note": "Private visitor note 9f3a.",
}
LINK_RE = re.compile(r"http://testserver/status/([A-Za-z0-9_-]+)")


def load_poll():
    if "audit_poll" in sys.modules:
        return sys.modules["audit_poll"]
    spec = importlib.util.spec_from_file_location("audit_poll", POLL_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


poll = load_poll()


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    clock = {"now": START}
    emailer.LOG.clear()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", OWNER)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "100")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    with TestClient(main.app) as client:
        yield client, db_path, log_path, clock
    emailer.LOG.clear()


def read_log(path):
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def create_request(client, **overrides):
    data = {**REQUEST, **overrides}
    answer = client.post(
        "/services/request",
        data=with_form(data, "request"),
        follow_redirects=False,
    )
    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    return answer


def last_request_id(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(
            "select id from service_requests order by id desc limit 1"
        ).fetchone()[0]


def status_mails(log_path, email=None):
    return [
        record
        for record in read_log(log_path)
        if "/status/" in record.get("text", "")
        and (email is None or record.get("to") == email)
    ]


def key_from_log(log_path, email=REQUEST["email"]):
    mails = status_mails(log_path, email)
    assert len(mails) == 1
    match = LINK_RE.search(mails[0]["text"])
    assert match, mails[0]["text"]
    link = match.group(0)
    assert link in mails[0]["html"]
    return match.group(1), link


def row_dict(db_path, request_id):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "select * from service_requests where id = ?", (request_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def test_good_key_shows_only_repo_name_status_word_and_day(site):
    client, db_path, log_path, _clock = site
    answer = create_request(client)
    request_id = last_request_id(db_path)
    key, _link = key_from_log(log_path)

    page = client.get("/status/" + key)

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["x-robots-tag"] == "noindex, nofollow"
    assert "sample-app" in page.text
    assert "example-org" not in page.text
    assert REQUEST["email"] not in page.text
    assert REQUEST["name"] not in page.text
    assert REQUEST["note"] not in page.text
    assert "Not started" in page.text
    assert "Last changed: 2026-01-01" in page.text
    assert key not in page.text
    assert "/status/" not in page.text
    page_check = re.sub(
        r'<script\b[^>]*src\s*=\s*["\']?/static/theme\.[0-9a-f]{6}\.js["\']?[^>]*>.*?</script>|<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>.*?</script>',
        "",
        page.text.lower(),
        flags=re.S,
    )
    assert "<script" not in page_check
    assert "http://" not in page.text
    assert "https://" not in page.text
    assert 'href="/static/style.' in page.text
    row = row_dict(db_path, request_id)
    assert row["status_link_mailed_at"] is not None
    assert row["status_key_hash"] == tokens.fingerprint(key)
    assert key != row["status_key_hash"]
    assert key.encode("utf-8") not in db_path.read_bytes()


def test_each_request_gets_a_long_unique_key_and_its_own_one_link_mail(site):
    client, db_path, log_path, clock = site
    create_request(client)
    first_key, _ = key_from_log(log_path)
    clock["now"] = START + timedelta(seconds=61)
    second = {
        **REQUEST,
        "email": "second.reader@example.com",
        "repository": "https://github.com/example-org/other-app",
    }
    create_request(client, **second)
    second_key, _ = key_from_log(log_path, "second.reader@example.com")

    assert len(first_key) >= 43
    assert len(second_key) >= 43
    assert first_key != second_key
    assert len(status_mails(log_path)) == 2
    with sqlite3.connect(db_path) as conn:
        hashes = [
            row[0]
            for row in conn.execute(
                "select status_key_hash from service_requests order by id"
            )
        ]
    assert len(hashes) == 2
    assert len(set(hashes)) == 2
    assert all(len(value) == 64 for value in hashes)
    assert first_key not in hashes and second_key not in hashes


def test_wrong_missing_old_revoked_and_unknown_keys_share_the_not_found_page(site):
    client, db_path, log_path, _clock = site
    unknown = client.get("/no-such-page")
    create_request(client)
    request_id = last_request_id(db_path)
    good_key, _ = key_from_log(log_path)
    deleted = {
        **REQUEST,
        "email": "deleted.reader@example.com",
        "repository": "https://github.com/example-org/deleted-app",
    }
    create_request(client, **deleted)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "update service_requests set status_key_hash = ? where id = ?",
            (tokens.fingerprint("revoked-replacement-key"), request_id),
        )
    old_key = "old-request-key-never-stored"
    paths = (
        "/status/not-the-right-key",
        "/status/not-the-right-key/",
        "/status/not-the-right-key/extra",
        "/status",
        "/status/",
        "/status/" + good_key,
        "/status/" + good_key + "/",
        "/status/" + old_key,
        "/status/" + tokens.make_status_key(),
    )
    for path in paths:
        answer = client.get(path)
        assert answer.status_code == 404, path
        assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text), path
        assert answer.headers["content-type"] == unknown.headers["content-type"]
        assert answer.headers["cache-control"] == "no-store"
        assert answer.headers["x-robots-tag"] == "noindex, nofollow"
        for hint in ("status_key", "revoked", "request", good_key):
            assert hint not in answer.text, (path, hint)

    # A deleted request is an unknown request too.
    deleted_key, _ = key_from_log(log_path, "deleted.reader@example.com")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "delete from service_requests where email = ?",
            ("deleted.reader@example.com",),
        )
    deleted = client.get("/status/" + deleted_key)
    assert deleted.status_code == 404
    assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', deleted.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)


def test_old_store_row_with_no_key_stays_not_found_and_poll_does_not_invent_one(
    site, monkeypatch
):
    client, db_path, log_path, _clock = site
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
                START.isoformat(),
            ),
        )
    unknown = client.get("/no-such-page")
    old_answer = client.get("/status/" + "old-key-with-no-row")
    assert old_answer.status_code == 404
    assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', old_answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "select id, status_key_hash, status_link_mailed_at"
            " from service_requests"
        ).fetchone()
        assert row[1] == "" and row[2] is None
        request_id = row[0]
        conn.execute(
            "update service_requests set audit_status = 'queued' where id = ?",
            (request_id,),
        )

    monkeypatch.setattr(poll.audit, "configured", lambda: True)
    monkeypatch.setattr(
        poll.audit,
        "fetch_status",
        lambda request_id, repository: (
            True,
            "ready",
            RUN_URL,
            REPORT_URL,
            "",
            False,
        ),
    )
    lines = []
    assert poll.run(out=lines.append) == 0

    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "ready"
    assert row["status_key_hash"] == ""
    assert row["status_link_mailed_at"] is None
    mails = read_log(log_path)
    assert len(mails) == 1
    assert REPORT_URL in mails[0]["text"]
    assert status_mails(log_path) == []
    assert client.get("/status/" + "old-key-with-no-row").status_code == 404


def test_ready_state_shows_report_link_and_no_internals(site):
    client, db_path, log_path, clock = site
    create_request(client)
    request_id = last_request_id(db_path)
    key, _ = key_from_log(log_path)
    assert store.set_service_request_owner_note(
        request_id, "Private owner note 7b2c."
    )
    clock["now"] = START + timedelta(days=2)
    assert store.set_service_request_audit_outcome(
        request_id,
        "ready",
        run_url=RUN_URL,
        report_url=REPORT_URL,
    )
    other = {
        **REQUEST,
        "email": "other.reader@example.com",
        "repository": "https://github.com/other-org/secret-app",
    }
    create_request(client, **other)
    other_key, _ = key_from_log(log_path, "other.reader@example.com")

    page = client.get("/status/" + key)

    assert page.status_code == 200
    assert "sample-app" in page.text
    assert "Ready" in page.text
    assert "2026-01-03" in page.text
    assert 'href="%s"' % REPORT_URL in page.text
    assert RUN_URL not in page.text
    assert "Private owner note" not in page.text
    assert "secret-app" not in page.text
    assert other_key not in page.text
    assert REQUEST["email"] not in page.text
    assert "example-org" not in page.text


def test_one_status_link_mail_per_request_ever(site, monkeypatch):
    client, db_path, log_path, _clock = site
    create_request(client)
    request_id = last_request_id(db_path)
    key, link = key_from_log(log_path)
    before = len(read_log(log_path))
    assert status.send_link_once(request_id, key, link) == "skipped"
    assert len(read_log(log_path)) == before
    assert len(status_mails(log_path)) == 1
    assert row_dict(db_path, request_id)["status_link_mailed_at"] is not None

    assert store.set_service_request_audit_outcome(
        request_id, "ready", run_url=RUN_URL, report_url=REPORT_URL
    )
    monkeypatch.setattr(poll.audit, "configured", lambda: True)
    lines = []
    assert poll.run(out=lines.append) == 0
    mails = read_log(log_path)
    assert len(mails) == before + 1
    assert REPORT_URL in mails[-1]["text"]
    assert len(status_mails(log_path)) == 1


def test_status_key_never_appears_in_application_or_access_logs(
    site, monkeypatch, caplog
):
    client, db_path, log_path, _clock = site
    with caplog.at_level(logging.DEBUG):
        create_request(client)
        key, link = key_from_log(log_path)
        assert client.get("/status/" + key).status_code == 200
        access_log = logging.getLogger("uvicorn.access")
        access_log.info(
            '%s - "%s %s HTTP/%s" %d',
            "10.0.0.5:5000",
            "GET",
            "/status/" + key,
            "1.1",
            200,
        )
        cleaned = emailer._scrub("provider refused " + link)
        assert key not in cleaned
        assert "[redacted]" in cleaned or "[path]" in cleaned
        emailer.log_failure("status link", "provider refused " + link)

    logged = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(("app.", "uvicorn."))
    )
    assert key not in logged
    assert "/status/[redacted]" in logged
    assert key not in main.scrub_access_line("GET /status/" + key + " HTTP/1.1")


def test_status_key_never_appears_in_public_pages_or_form_answer(site):
    client, _db_path, log_path, _clock = site
    answer = create_request(client)
    key, _ = key_from_log(log_path)

    assert key not in answer.text
    assert "/status/" not in answer.text
    for path in main.PUBLIC_PAGES + (
        "/robots.txt",
        "/sitemap.xml",
        "/.well-known/security.txt",
    ):
        page = client.get(path)
        assert page.status_code == 200, path
        assert key not in page.text, path
        assert "/status/" not in page.text, path


@pytest.mark.parametrize("failure", ["raises", "slow", "bad row"])
def test_slow_or_down_store_shows_plain_not_found_page_with_no_stack(
    site, monkeypatch, caplog, failure
):
    client, db_path, log_path, _clock = site
    create_request(client)
    key, _ = key_from_log(log_path)
    unknown = client.get("/no-such-page")

    def fail_lookup(*args, **kwargs):
        if failure == "slow":
            time.sleep(0.1)
        raise RuntimeError("secret failure /tmp/private.py " + key)

    if failure == "bad row":
        monkeypatch.setattr(
            store,
            "service_request_by_status_key",
            lambda *args, **kwargs: {
                "repository": "https://example.org/a/b",
                "audit_status": "surprise",
                "changed_day": "2026-01-01",
                "report_url": "",
            },
        )
    else:
        monkeypatch.setattr(store, "service_request_by_status_key", fail_lookup)

    with caplog.at_level(logging.DEBUG, logger="app"):
        answer = client.get("/status/" + key)

    assert answer.status_code == 404
    assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)
    for detail in (
        "secret failure",
        "RuntimeError",
        "Traceback",
        ".py",
        "private.py",
        key,
    ):
        assert detail not in answer.text
    assert key not in caplog.text
    assert "Traceback" not in caplog.text


def test_status_link_mail_rejects_bad_links_and_needs_configured_mailer(
    site, monkeypatch, caplog
):
    _client, _db_path, _log_path, _clock = site
    key = tokens.make_status_key()
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        assert emailer.send_status_link(
            REQUEST["email"], REQUEST["repository"], "https://example.test/elsewhere/" + key
        ) == "failed"
    assert key not in caplog.text
    assert "bad status link" in caplog.text

    good_link = "http://testserver/status/" + key
    assert emailer.send_status_link(
        REQUEST["email"], REQUEST["repository"], good_link
    ) == "sent"
    records = status_mails(site[2])
    assert len(records) == 1
    assert records[0]["to"] == REQUEST["email"]
    assert REQUEST["repository"] in records[0]["text"]
    assert good_link in records[0]["text"]
    assert good_link in records[0]["html"]
