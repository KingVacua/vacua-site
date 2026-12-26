"""Tests for the /fix-log broken build mail page."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import emailer, main, store

KEY = "test-key-0123456789abcdef"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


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
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(store, "_now", lambda: START)
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, log_path
    emailer.LOG.clear()


def read_log(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_page_returns_200_with_price(site):
    client, db_path, log_path = site
    answer = client.get("/fix-log")
    assert answer.status_code == 200
    assert "$5" in answer.text
    assert "$5 a log" in answer.text
    assert "$5 a log, paid once" not in answer.text


def test_empty_log_refused_400(site):
    client, db_path, log_path = site
    answer = client.post("/fix-log", data={"log": "", "email": ""})
    assert answer.status_code == 400


def test_over_limit_log_refused_400(site):
    client, db_path, log_path = site
    answer = client.post("/fix-log", data={"log": "x" * 20001, "email": ""})
    assert answer.status_code == 400


def test_bad_email_refused_400(site):
    client, db_path, log_path = site
    answer = client.post("/fix-log", data={"log": "some log", "email": "not-an-email"})
    assert answer.status_code == 400


def test_good_submit_returns_invoice_stores_one_and_mails_log(site):
    client, db_path, log_path = site
    log_text = "ERROR: build failed\nline 2"
    answer = client.post("/fix-log", data={"log": log_text, "email": "sam@example.com"})
    assert answer.status_code == 200
    match = re.search(r"VAC-\d{4}-\d{4}", answer.text)
    assert match
    number = match.group(0)
    record = store.service_request_by_invoice_number(number)
    assert record is not None
    mails = read_log(log_path)
    assert len(mails) == 1
    assert number in mails[0]["text"]
    assert log_text in mails[0]["text"]


def test_no_public_page_shows_submitted_log(site):
    client, db_path, log_path = site
    marker = "SECRET_LOG_MARKER_9f3a"
    answer = client.post("/fix-log", data={"log": marker, "email": ""})
    assert answer.status_code == 200
    for path in main.PUBLIC_PAGES:
        page = client.get(path)
        assert marker not in page.text
