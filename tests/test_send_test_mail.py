"""Tests for the real mail test command and safe provider errors."""
import importlib.util
import io
import json
import logging
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

from app import emailer

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "send_test_mail.py"
SENDER = "hello@example.com"
OWNER = "owner@example.com"
VISITOR = "visitor@example.com"
KEY = "re_secret_key_12345"


def load_script():
    spec = importlib.util.spec_from_file_location("send_test_mail_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load_script()


@pytest.fixture
def mail_env(monkeypatch):
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", OWNER)
    emailer.LOG.clear()
    yield
    emailer.LOG.clear()


class FakeResponse:
    def __init__(self, status=200, body=b'{"id": "msg_test_123"}'):
        self.status = status
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


@pytest.mark.parametrize(
    "drop, expected",
    (
        ("RESEND_API_KEY", "RESEND_API_KEY"),
        ("VACUA_EMAIL_SENDER", "VACUA_EMAIL_SENDER"),
    ),
)
def test_script_refuses_when_a_setting_is_missing(
    mail_env, monkeypatch, capsys, drop, expected
):
    monkeypatch.delenv(drop, raising=False)
    calls = []

    def fake_send(to, message):
        calls.append(to)
        return {"id": "should-not-run", "status_code": 200}

    monkeypatch.setitem(emailer.SENDERS, "resend", fake_send)

    status = script.main([OWNER])

    assert status == 1
    assert capsys.readouterr().out.splitlines() == [
        "Error: missing setting: " + expected
    ]
    assert calls == []


def test_script_command_refuses_missing_key_with_one_line():
    env = {"PATH": os.environ.get("PATH", ""), "VACUA_EMAIL_SENDER": SENDER}
    result = subprocess.run(
        [sys.executable, str(SCRIPT), OWNER],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        "Error: missing setting: RESEND_API_KEY"
    ]
    assert result.stderr == ""


def test_good_provider_answer_prints_id(mail_env, monkeypatch, capsys):
    requests = []

    def fake_urlopen(request, timeout=0):
        requests.append(request)
        return FakeResponse(200, b'{"id": "msg_test_123"}')

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)

    status = script.main([OWNER])

    lines = capsys.readouterr().out.splitlines()
    assert status == 0
    assert lines == [
        "Accepted: yes",
        "Message id: msg_test_123",
        "Status code: 200",
    ]
    assert len(requests) == 1
    assert OWNER not in "\n".join(lines)
    assert KEY not in "\n".join(lines)


def test_provider_refusal_prints_message_and_status(mail_env, monkeypatch, capsys, caplog):
    body = json.dumps(
        {
            "statusCode": 403,
            "name": "validation_error",
            "message": "The sender is not verified for "
            + OWNER
            + " with key "
            + KEY,
        }
    ).encode()

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            request.full_url,
            403,
            "Forbidden",
            {"Content-Type": "application/json"},
            io.BytesIO(body),
        )

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        status = script.main([OWNER])

    lines = capsys.readouterr().out.splitlines()
    text = "\n".join(lines)
    assert status == 1
    assert lines[0] == "Accepted: no"
    assert "The sender is not verified" in text
    assert "[address]" in text
    assert "[key]" in text
    assert "Status code: 403" in lines
    assert OWNER not in text
    assert KEY not in text
    assert OWNER not in caplog.text
    assert KEY not in caplog.text


def test_provider_error_with_address_and_key_is_scrubbed_before_log(
    mail_env, monkeypatch, caplog
):
    body = json.dumps(
        {
            "statusCode": 422,
            "message": "Domain not verified for "
            + OWNER
            + " and "
            + VISITOR
            + " with key "
            + KEY,
        }
    ).encode()

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            request.full_url,
            422,
            "Unprocessable Entity",
            {"Content-Type": "application/json"},
            io.BytesIO(body),
        )

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fake_urlopen)
    with caplog.at_level(logging.WARNING, logger="app.emailer"):
        statuses = emailer.send_request_emails(
            "Sam Reader",
            VISITOR,
            "https://example.org/example-org/sample-app",
            "Note text.",
        )

    text = caplog.text
    assert statuses == {"owner": "failed", "visitor": "failed"}
    assert "Domain not verified" in text
    assert "status 422" in text
    assert "[address]" in text
    assert "[key]" in text
    assert OWNER not in text
    assert VISITOR not in text
    assert SENDER not in text
    assert KEY not in text


def test_failed_send_prints_once_and_does_not_retry(mail_env, monkeypatch, capsys):
    calls = []

    def refuse(to, message):
        calls.append(to)
        raise emailer.MailSendError("Domain is not set up.", 403)

    monkeypatch.setitem(emailer.SENDERS, "resend", refuse)

    status = script.main([OWNER])

    lines = capsys.readouterr().out.splitlines()
    assert status == 1
    assert calls == [OWNER]
    assert lines == [
        "Accepted: no",
        "Message: Domain is not set up.",
        "Status code: 403",
    ]
    assert lines.count("Accepted: no") == 1


def test_repeated_script_run_prints_one_answer_each_time(mail_env, monkeypatch, capsys):
    calls = []

    def accept(to, message):
        calls.append(to)
        return {"id": "msg_once", "status_code": 200}

    monkeypatch.setitem(emailer.SENDERS, "resend", accept)

    for _ in range(2):
        status = script.main([OWNER])
        out = capsys.readouterr().out
        assert status == 0
        assert out.count("Accepted: yes") == 1
        assert out.count("Message id: msg_once") == 1
        assert out.count("Status code: 200") == 1
    assert calls == [OWNER, OWNER]


@pytest.mark.parametrize(
    "args", [[], [""], [OWNER, "second@example.com"]]
)
def test_script_refuses_bad_usage(args, capsys):
    status = script.main(args)

    lines = capsys.readouterr().out.splitlines()
    assert status == 1
    assert len(lines) == 1
    assert lines[0].startswith("Error:")
