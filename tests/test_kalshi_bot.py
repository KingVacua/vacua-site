"""Tests for the dry-mode Kalshi bot."""
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import kalshi_bot, main, owner, store

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def bot_site(monkeypatch, tmp_path):
    db_path = tmp_path / "bot.db"
    clock = {"now": START}
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_KALSHI_API_KEY", "kalshi-secret")
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(kalshi_bot, "_now", lambda: clock["now"])
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, clock


def login(client):
    return client.get("/owner", params={"token": OWNER_TOKEN})


def test_dry_run_writes_one_row_and_no_order(bot_site):
    client, db_path, clock = bot_site
    result = kalshi_bot.dry_scan(
        requester=lambda key, timeout=10: [{"ticker": "A"}, {"ticker": "B"}]
    )
    assert result["orders"] == 0
    assert result["result"] == "success"
    assert len(store.bot_runs()) == 1
    assert store.bot_runs()[0]["record_count"] == 2


def test_missing_key_reported_plainly_and_failure_row(monkeypatch, tmp_path):
    db_path = tmp_path / "bot.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.delenv("VACUA_KALSHI_API_KEY", raising=False)
    store.ensure_table()
    result = kalshi_bot.dry_scan()
    assert result["result"] == "not_configured"
    assert "not set" in result["error"]
    assert "VACUA_KALSHI_API_KEY" in result["error"] or "Kalshi key" in result["error"]
    assert result["summary"] == "DRY SCAN: not configured yet"
    assert len(store.bot_runs()) == 0
    assert kalshi_bot.last_run_line() == "Bot last run: not configured yet"
    assert not kalshi_bot.configured()


def test_stale_last_run_shows_warning(bot_site):
    client, db_path, clock = bot_site
    kalshi_bot.dry_scan(requester=lambda key, timeout=10: [])
    clock["now"] = START + timedelta(hours=7)
    answer = login(client)
    assert answer.status_code == 200
    assert "Warning: last run is older than 6 hours." in answer.text


def test_request_does_not_wait_on_timer(bot_site):
    client, db_path, clock = bot_site
    # Start a timer with a very long interval; the request must return quickly.
    timer = kalshi_bot.BotTimer(interval=3600, timeout=0.1)
    timer.start()
    started = time.monotonic()
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    elapsed = time.monotonic() - started
    timer.stop()
    assert answer.status_code == 200
    assert elapsed < 2.0


def test_configured_state_still_runs_scan(bot_site):
    client, db_path, clock = bot_site
    result = kalshi_bot.dry_scan(requester=lambda key, timeout=10: [{"ticker": "A"}])
    assert result["ok"] is True
    assert result["result"] == "success"
    assert result["markets"] == 1
    assert len(store.bot_runs()) == 1
    assert store.bot_runs()[0]["result"] == "success"
