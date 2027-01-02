"""Tests for the dry-mode Kalshi bot reading the safe report file."""
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import kalshi_bot, main, store

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def bot_site(monkeypatch, tmp_path):
    db_path = tmp_path / "bot.db"
    clock = {"now": START}
    report = tmp_path / "bot_dry_scan.json"
    report.write_text(
        '{"run_time": "2027-01-02T06:00:00+00:00", "markets_scanned": 12, '
        '"picks": {"count": 1, "by_reason": {"edge_size": 1}}, '
        '"near_misses": {"count": 2, "by_reason": {"low_volume": 2}}}',
        encoding="utf-8",
    )
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_BOT_DRY_SCAN_PATH", str(report))
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(kalshi_bot, "_now", lambda: clock["now"])
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, clock, report


def login(client):
    return client.get("/owner", params={"token": OWNER_TOKEN})


def test_dry_scan_reads_report_file_and_writes_one_row(bot_site):
    client, db_path, clock, report = bot_site
    result = kalshi_bot.dry_scan()
    assert result["orders"] == 0
    assert result["result"] == "success"
    assert result["markets"] == 12
    assert result["picks"] == 1
    assert result["near_misses"] == 2
    assert "12 markets scanned" in result["summary"]
    assert len(store.bot_runs()) == 1
    assert store.bot_runs()[0]["record_count"] == 12
    assert kalshi_bot.configured() is True


def test_missing_report_says_no_report_yet(monkeypatch, tmp_path):
    db_path = tmp_path / "bot.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_BOT_DRY_SCAN_PATH", str(tmp_path / "missing.json"))
    store.ensure_table()
    result = kalshi_bot.dry_scan()
    assert result["result"] == "no_report"
    assert result["summary"] == "DRY SCAN: no report yet"
    assert "not set" not in result["error"]
    assert len(store.bot_runs()) == 0
    assert kalshi_bot.last_run_line() == "Bot last run: no report yet"
    assert not kalshi_bot.configured()


def test_stale_last_run_shows_warning(bot_site):
    client, db_path, clock, report = bot_site
    kalshi_bot.dry_scan()
    clock["now"] = START + timedelta(hours=7)
    answer = login(client)
    assert answer.status_code == 200
    assert "Warning: last run is older than 6 hours." in answer.text


def test_request_does_not_wait_on_timer(bot_site):
    client, db_path, clock, report = bot_site
    timer = kalshi_bot.BotTimer(interval=3600, timeout=0.1)
    timer.start()
    started = time.monotonic()
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    elapsed = time.monotonic() - started
    timer.stop()
    assert answer.status_code == 200
    assert elapsed < 2.0


def test_configured_state_reads_report_without_kalshi_key(bot_site, monkeypatch):
    client, db_path, clock, report = bot_site
    monkeypatch.delenv("VACUA_KALSHI_API_KEY", raising=False)
    monkeypatch.delenv("KALSHI_API_KEY", raising=False)
    result = kalshi_bot.dry_scan(markets=[{"ticker": "A"}])
    assert result["ok"] is True
    assert result["result"] == "success"
    assert result["markets"] == 1
    assert len(store.bot_runs()) == 1
    assert store.bot_runs()[0]["result"] == "success"
