"""Tests for service request mail: both mails, failures, duplicates and words."""
import importlib.util
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import emailer, limits, main, store
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
WORDS_SCRIPT = ROOT / "scripts" / "public_words_check.py"
KEY = "test-key-0123456789abcdef"
SENDER = "hello@example.com"
OWNER = "owner@example.com"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
REQUEST = {
    "name": "Sam Reader",
    # The owner mail repeats the customer address, so the address must not use a
    # banned word such as example.com: the /contact allow entry is gone now that
    # the placeholder no longer ships, and a real address is not our copy.
    "email": "sam.reader@reader-inbox.test",
    "repository": "https://example.org/example-org/sample-app",
    "note": "The test check fails on some changes.",
}


def load_checker():
    spec = importlib.util.spec_from_file_location("public_words_check", WORDS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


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


def request_rows(db_path):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(
                "select name, email, repository, note from service_requests order by id"
            ).fetchall()
        except sqlite3.OperationalError:
            return []


class TagParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        self.tags.append(tag)
        self.attrs.extend(values.values())

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def html_parts(html):
    parser = TagParser()
    parser.feed(html)
    return parser.tags, parser.attrs


def test_request_sends_owner_and_visitor_mail(site):
    client, db_path, log_path, _clock = site

    answer = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    assert len(request_rows(db_path)) == 1
    records = read_log(log_path)
    assert len(records) == 3
    owner_template = CONTENT["email"]["request_owner"]
    visitor_template = CONTENT["email"]["request_visitor"]
    owner = next(record for record in records if record["to"] == OWNER)
    visitor = next(
        record
        for record in records
        if record["to"] == REQUEST["email"]
        and record["subject"] == visitor_template["subject"].format(**REQUEST)
    )
    status_link = next(
        record
        for record in records
        if record["to"] == REQUEST["email"] and record is not visitor
    )

    assert owner["from"] == SENDER
    assert owner["subject"] == owner_template["subject"].format(**REQUEST)
    assert owner["text"] == owner_template["text"].format(**REQUEST)
    assert owner["html"].startswith("<!doctype html>")
    for value in REQUEST.values():
        assert value in owner["text"]
        assert value in owner["html"]
    assert visitor["subject"] == visitor_template["subject"].format(**REQUEST)
    assert visitor["text"] == visitor_template["text"].format(**REQUEST)
    assert visitor["html"].startswith("<!doctype html>")
    visitor_text = visitor["text"].lower()
    assert "arrived" in visitor_text
    assert "next step" in visitor_text
    assert "stop" in visitor_text
    assert not re.search(
        r"\b(?:within|hour|hours|day|days|week|weeks|minute|minutes)\b",
        visitor_text,
    )
    assert "/status/" in status_link["text"]
    assert "/status/" in status_link["html"]
    assert status_link["subject"].strip()
    for record in records:
        assert record["subject"].strip()
        assert record["text"].strip()
        assert record["html"].strip()


def test_owner_address_comes_from_setting_and_falls_back_to_sender(site, monkeypatch):
    client, _db_path, log_path, clock = site
    second = {**REQUEST, "repository": "https://example.org/example-org/other-app"}

    first = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert first.status_code == 200
    monkeypatch.delenv("VACUA_REQUEST_EMAIL", raising=False)
    clock["now"] = START + timedelta(seconds=61)
    second_answer = client.post(
        "/services/request",
        data=with_form(second, "request"),
        follow_redirects=False,
    )
    assert second_answer.status_code == 200

    records = read_log(log_path)
    assert len(records) == 6
    assert records[0]["to"] == OWNER
    assert records[3]["to"] == SENDER
    assert records[1]["to"] == REQUEST["email"]
    assert records[2]["to"] == REQUEST["email"]
    assert records[4]["to"] == REQUEST["email"]
    assert records[5]["to"] == REQUEST["email"]
    assert "/status/" in records[2]["text"]
    assert "/status/" in records[5]["text"]


def test_mail_failure_keeps_request_and_normal_answer(site, monkeypatch, caplog):
    client, db_path, log_path, _clock = site
    original = emailer.SENDERS["log"]
    visitor_subject = CONTENT["email"]["request_visitor"]["subject"].format(
        **REQUEST
    )

    def fail_visitor(to, message):
        if to == REQUEST["email"] and message.get("subject") == visitor_subject:
            raise OSError("relay refused " + REQUEST["email"])
        return original(to, message)

    monkeypatch.setitem(emailer.SENDERS, "log", fail_visitor)
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        answer = client.post(
            "/services/request",
            data=with_form(REQUEST, "request"),
            follow_redirects=False,
        )

    assert answer.status_code == 200
    assert answer.text == CONTENT["services"]["sent"]
    assert request_rows(db_path) == [
        (
            REQUEST["name"],
            REQUEST["email"],
            REQUEST["repository"],
            REQUEST["note"],
        )
    ]
    records = read_log(log_path)
    assert len(records) == 2
    assert records[0]["to"] == OWNER
    assert records[1]["to"] == REQUEST["email"]
    assert "/status/" in records[1]["text"]
    messages = [record.getMessage() for record in caplog.records]
    failed = [line for line in messages if "mail failed" in line]
    assert len(failed) == 1
    assert "visitor" in failed[0].lower()
    assert "relay refused" in failed[0]
    assert REQUEST["email"] not in failed[0]
    assert "Traceback" not in answer.text
    assert "relay refused" not in answer.text


def test_repeat_same_email_and_repository_sends_one_pair(site):
    client, db_path, log_path, clock = site

    first = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert first.status_code == 200
    assert len(read_log(log_path)) == 3
    assert len(request_rows(db_path)) == 1

    clock["now"] = START + timedelta(minutes=5)
    repeat = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert repeat.status_code == 200
    assert repeat.text == CONTENT["services"]["sent"]
    assert len(request_rows(db_path)) == 2
    assert len(read_log(log_path)) == 4

    clock["now"] = START + timedelta(minutes=5, seconds=1)
    other = {**REQUEST, "repository": "https://example.org/example-org/other-app"}
    different = client.post(
        "/services/request",
        data=with_form(other, "request"),
        follow_redirects=False,
    )
    assert different.status_code == 200
    assert len(request_rows(db_path)) == 3
    assert len(read_log(log_path)) == 7

    clock["now"] = START + timedelta(seconds=limits.REQUEST_MAIL_WINDOW_SECONDS + 1)
    after = client.post(
        "/services/request",
        data=with_form(REQUEST, "request"),
        follow_redirects=False,
    )
    assert after.status_code == 200
    assert len(request_rows(db_path)) == 4
    assert len(read_log(log_path)) == 10


def test_request_messages_have_no_internal_words_or_outside_links():
    messages = emailer.request_messages(
        REQUEST["name"],
        REQUEST["email"],
        REQUEST["repository"],
        REQUEST["note"],
    )
    allow_entries = checker.active_allow_entries()
    for kind in ("owner", "visitor"):
        message = messages[kind]
        combined = "\n".join(
            (message["subject"], message["text"], message["html"])
        )
        assert (
            checker.find_banned_words(combined, allow_entries, "/contact") == []
        ), kind
        tags, attrs = html_parts(message["html"])
        assert "img" not in tags, kind
        assert "script" not in tags, kind
        for value in attrs:
            lowered = value.lower()
            assert not lowered.startswith(("http://", "https://", "//")), (kind, value)
        for match in re.findall(r"https?://[^\s<\"']+", message["html"]):
            assert not match.lower().startswith("http://"), (kind, match)
    assert "<a" not in messages["owner"]["html"].lower()
    assert "<a" not in messages["visitor"]["html"].lower()


def test_log_mailer_works_without_an_api_key(monkeypatch, tmp_path):
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    assert emailer.configured() is True
    assert emailer.request_email() == SENDER
    assert emailer.send_confirmation("reader@example.com", "http://testserver/confirm?token=x") == "sent"
    records = read_log(tmp_path / "mail.log")
    assert len(records) == 1
    assert records[0]["subject"] == CONTENT["email"]["subject"]
