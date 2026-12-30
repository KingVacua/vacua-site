"""Tests for invoice mail and the owner digest (S54b)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import emailer, main, store

KEY = "test-key-0123456789abcdef"
SENDER = "hello@example.com"
OWNER = "powellmonty13@gmail.com"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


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
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", "owner@example.com")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, log_path, clock
    emailer.LOG.clear()


def create_request(db_path, email="sam.reader@example.com"):
    status, rid = store.add_service_request_with_id(
        "Sam Reader", email, "https://github.com/example-org/sample-app", ""
    )
    assert status == "ok"
    return rid


def read_log(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_invoice_mail_contains_number_and_link(site):
    client, db_path, log_path, clock = site
    rid = create_request(db_path)
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    number = store.service_request_invoice_number(rid)
    record = store.service_request_by_invoice_number(number)
    status = emailer.send_invoice(record["email"], record)
    assert status == "sent"
    records = read_log(log_path)
    assert len(records) == 1
    mail = records[0]
    assert number in mail["text"]
    assert "https://vacuainterval.com/invoice/" + number in mail["text"]
    assert number in mail["html"]
    assert "https://vacuainterval.com/invoice/" + number in mail["html"]


def test_no_email_skips_and_records_reason(site):
    client, db_path, log_path, clock = site
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into service_requests (name, email, repository, created_at) values (?, ?, ?, ?)",
            ("Sam Reader", "", "https://github.com/example-org/sample-app", START.isoformat()),
        )
        rid = conn.execute("select last_insert_rowid()").fetchone()[0]
        conn.commit()
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    number = store.service_request_invoice_number(rid)
    record = store.service_request_by_invoice_number(number)
    status = emailer.send_invoice(record.get("email", ""), record)
    assert status == "skipped"
    assert read_log(log_path) == []
    row = store.service_request_invoice_mailed_at(rid)
    assert row is None
    # recorded skip reason
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "select invoice_mail_status, mail_status from service_requests where id = ?",
            (rid,),
        ).fetchone()
    assert "skipped" in (row["invoice_mail_status"] or "").lower()


def test_same_invoice_never_mails_twice(site):
    client, db_path, log_path, clock = site
    rid = create_request(db_path)
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    number = store.service_request_invoice_number(rid)
    record = store.service_request_by_invoice_number(number)
    first = emailer.send_invoice(record["email"], record)
    second = emailer.send_invoice(record["email"], record)
    assert first == "sent"
    assert second == "skipped"
    assert len(read_log(log_path)) == 1


def test_send_failure_keeps_number_and_marks_record(site, monkeypatch):
    client, db_path, log_path, clock = site
    original = emailer.SENDERS["log"]

    def fail(to, message):
        raise OSError("relay refused")

    monkeypatch.setitem(emailer.SENDERS, "log", fail)
    rid = create_request(db_path)
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    number = store.service_request_invoice_number(rid)
    record = store.service_request_by_invoice_number(number)
    status = emailer.send_invoice(record["email"], record)
    assert status == "failed"
    assert store.service_request_invoice_number(rid) == number
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "select invoice_mail_status from service_requests where id = ?", (rid,)
        ).fetchone()
    assert "mail failed" in (row["invoice_mail_status"] or "").lower()


def test_digest_groups_by_status_and_marks_unpaid_three_day(site, monkeypatch):
    client, db_path, log_path, clock = site
    # old unpaid record
    rid_old = create_request(db_path)
    store.set_service_request_customer_status(rid_old, "scanned")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "update service_requests set created_at = ? where id = ?",
            ((START - timedelta(days=3)).isoformat(), rid_old),
        )
        conn.commit()
    # new invoiced record
    rid_new = create_request(db_path)
    store.set_service_request_customer_status(rid_new, "invoiced")
    clock["now"] = START
    status = emailer.send_owner_digest()
    assert status == "sent"
    records = read_log(log_path)
    digest = next(r for r in records if r["to"] == OWNER)
    text = digest["text"]
    assert "Scanned" in text
    assert "Invoiced" in text
    assert "needs a reminder" in text


def test_digest_includes_invoice_details_and_mail_failed(site, monkeypatch):
    client, db_path, log_path, clock = site
    original = emailer.SENDERS["log"]

    def fail(to, message):
        if to != "powellmonty13@gmail.com":
            raise OSError("relay refused")
        return original(to, message)

    monkeypatch.setitem(emailer.SENDERS, "log", fail)
    rid = create_request(db_path)
    store.set_service_request_customer_status(rid, "invoiced")
    number = store.service_request_invoice_number(rid)
    record = store.service_request_by_invoice_number(number)
    emailer.send_invoice(record["email"], record)  # fail? provider log replaced fails all? Actually fail all non-digest
    # make digest send succeed by restoring
    monkeypatch.setitem(emailer.SENDERS, "log", original)
    # mark failed manually
    store.set_service_request_invoice_mail_status(rid, "mail failed")
    status = emailer.send_owner_digest()
    assert status == "sent"
    digest = next(r for r in read_log(log_path) if r["to"] == OWNER)
    assert number in digest["text"]
    assert "$9.77" in digest["text"] or "9.77" in digest["text"]
    assert "mail failed" in digest["text"]


def test_digest_line_for_hard_problem_request(site, monkeypatch):
    client, db_path, log_path, clock = site
    status, rid = store.add_service_request_with_id(
        "Sam Reader", "sam.reader@example.com",
        "https://github.com/example-org/sample-app", "", plan="hard_problem",
    )
    assert status == "ok"

    status = emailer.send_owner_digest()
    assert status == "sent"

    digest = next(record for record in read_log(log_path) if record["to"] == OWNER)
    assert "Hard problem solving request: price to be agreed in writing, numbered invoice before any work starts" in digest["text"]
