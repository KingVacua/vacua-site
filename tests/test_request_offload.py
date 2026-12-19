"""Guards for request offload and one-time schema checks."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import main, store
from form_helpers import with_form


def set_site_env(monkeypatch, tmp_path, db_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "100")


def test_join_request_handler_runs_blocking_database_calls_off_event_loop(
    monkeypatch, tmp_path
):
    set_site_env(monkeypatch, tmp_path, tmp_path / "waitlist.db")
    with TestClient(main.app) as client:
        calls = []
        real_connect = store._connect

        def spy_connect():
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                on_loop = False
            else:
                on_loop = True
            calls.append(on_loop)
            return real_connect()

        monkeypatch.setattr(store, "_connect", spy_connect)

        answer = client.post(
            "/join",
            data=with_form({"email": "offload@example.com"}, "waitlist"),
            follow_redirects=False,
        )
        assert answer.status_code == 303
        assert answer.headers["location"].startswith("/?joined=1")
        assert calls, "the request did not use the store"
        assert not any(calls), "a blocking database call ran on the event loop"

        calls.clear()
        refused = client.post(
            "/join",
            data=with_form({"email": "not-an-email"}, "waitlist"),
            follow_redirects=False,
        )
        assert refused.status_code == 303
        assert refused.headers["location"] == "/?error=bad"
        assert calls, "the refusal path did not use the store"
        assert not any(calls), "a blocking refusal write ran on the event loop"


def test_schema_check_runs_once_per_target_not_on_every_store_call(
    monkeypatch, tmp_path
):
    set_site_env(monkeypatch, tmp_path, tmp_path / "first.db")
    checks = []
    real_ensure = store.ensure_table

    def counting_ensure():
        checks.append(store.dsn())
        return real_ensure()

    monkeypatch.setattr(store, "ensure_table", counting_ensure)

    assert store.add("first@example.com") == "ok"
    assert store.begin(
        "second@example.com",
        "a" * 64,
        datetime.now(timezone.utc) + timedelta(hours=1),
    ) == "new"
    assert store.count() == 2
    assert store.allow_signup_attempt(
        "third@example.com", 5, 600
    ) is True
    assert len(checks) == 1

    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "second.db"))
    assert store.add("other@example.com") == "ok"
    assert store.count() == 1
    assert len(checks) == 2
