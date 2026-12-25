"""Tests for the site request log, the boot log and log safety."""
import logging
import re

import pytest
from fastapi.testclient import TestClient

from app import main, store

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
REQUEST_LINE = re.compile(
    r"^request id=(?P<id>[0-9a-f]{6}-[0-9a-f]{6}) method=GET path=(?P<path>\S+) "
    r"status=\d{3} duration_ms=\d+\.\d$"
)


@pytest.fixture
def site_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "logs.db"))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")


def app_lines(caplog):
    return [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("app")
    ]


def request_lines(caplog):
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "site.request"
    ]


def test_boot_log_names_state_and_never_a_value(site_env, caplog):
    with caplog.at_level(logging.INFO, logger="app"):
        with TestClient(main.app) as client:
            assert client.get("/healthz").status_code == 200
    boot = [line for line in app_lines(caplog) if line.startswith("boot ")]
    assert len(boot) == 1, app_lines(caplog)
    assert boot[0] == (
        "boot settings=ok database=ready owner=enabled base_url=set "
        "email=log intake=off trusted_proxy=off"
    )
    for secret in (KEY, OWNER_TOKEN, "hello@example.com"):
        assert secret not in boot[0]


def test_request_log_has_one_line_with_id_status_and_time(site_env, caplog):
    with caplog.at_level(logging.INFO, logger="site.request"):
        with TestClient(main.app) as client:
            store.ensure_table()
            answer = client.get("/universe")
    assert answer.status_code == 200
    lines = [line for line in request_lines(caplog) if line.startswith("request ")]
    assert len(lines) == 1, lines
    match = REQUEST_LINE.match(lines[0])
    assert match is not None, lines[0]
    assert match.group("id") == answer.headers["x-request-id"]
    assert match.group("path") == "/universe"


def test_request_log_never_shows_a_token_key_or_email(site_env, caplog):
    secret = "status-key-SUPER-SECRET-0123456789"
    query_secret = "confirm-token-SUPER-SECRET-0123456789"
    with caplog.at_level(logging.INFO, logger="site.request"):
        with TestClient(main.app) as client:
            store.ensure_table()
            client.get("/status/" + secret)
            client.get("/confirm?token=" + query_secret)
    lines = [line for line in request_lines(caplog) if line.startswith("request ")]
    text = "\n".join(lines)
    assert secret not in text
    assert query_secret not in text
    assert "path=/status/[redacted]" in text
    assert "path=/confirm " in text
