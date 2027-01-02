"""Tests for the off-by-default address guard."""
import logging
import os

import pytest
from fastapi.testclient import TestClient

from app import address_guard, main


@pytest.fixture
def address_guard_env(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_ADDRESS_GUARD", "on")
    yield db_path


@pytest.fixture
def address_guard_site(address_guard_env):
    with TestClient(main.app) as client:
        yield client


def test_address_guard_flags_forged_header(address_guard_site, caplog):
    with caplog.at_level(logging.WARNING, logger="app.address_guard"):
        response = address_guard_site.get("/", headers={"X-Forwarded-For": "1.2.3.4"})
    assert response.status_code == 200
    assert any("ADDRESS GUARD" in record.message for record in caplog.records)
    assert any("X-Forwarded-For" in record.message for record in caplog.records)


def test_address_guard_does_not_flag_normal_request(address_guard_site, caplog):
    with caplog.at_level(logging.WARNING, logger="app.address_guard"):
        response = address_guard_site.get("/")
    assert response.status_code == 200
    assert not any("ADDRESS GUARD" in record.message for record in caplog.records)


def test_address_guard_off_flags_nothing(monkeypatch, tmp_path, caplog):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_ADDRESS_GUARD", "off")
    address_guard.set_enabled(False)
    with TestClient(main.app) as client:
        with caplog.at_level(logging.WARNING, logger="app.address_guard"):
            response = client.get("/", headers={"X-Forwarded-For": "1.2.3.4"})
    assert response.status_code == 200
    assert not any("ADDRESS GUARD" in record.message for record in caplog.records)
    address_guard.set_enabled(None)


def test_break_address_guard_forged_header_cannot_be_ignored(address_guard_site, caplog):
    address_guard.set_enabled(True)
    # Break test: if the guard stops flagging a forged header, this fails.
    with caplog.at_level(logging.WARNING, logger="app.address_guard"):
        response = address_guard_site.get("/", headers={"X-Forwarded-For": "1.2.3.4"})
    assert response.status_code == 200
    assert any("ADDRESS GUARD" in record.message for record in caplog.records)


def test_break_address_guard_off_cannot_flag(monkeypatch, tmp_path, caplog):
    # Break test: with the guard off, nothing may be flagged.
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_ADDRESS_GUARD", "off")
    address_guard.set_enabled(False)
    with TestClient(main.app) as client:
        with caplog.at_level(logging.WARNING, logger="app.address_guard"):
            response = client.get("/", headers={"X-Forwarded-For": "1.2.3.4"})
    assert response.status_code == 200
    assert not any("ADDRESS GUARD" in record.message for record in caplog.records)
    address_guard.set_enabled(None)