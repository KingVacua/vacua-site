"""Tests for the newest customers list on the private owner page."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import main, store

KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "site.db"))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setattr(store, "_now", lambda: datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc))
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client


def login(client):
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    assert answer.status_code == 200
    return answer


def test_owner_page_lists_newest_customers_and_their_state(site, monkeypatch):
    monkeypatch.setattr(
        main,
        "_owner_customers",
        lambda: (
            [
                {
                    "repository": "acme/newest",
                    "state": "ready to send",
                    "updated": "2026-12-16T10:02:00Z",
                },
                {
                    "repository": "acme/waiting",
                    "state": "waiting for a first report",
                    "updated": "2026-12-16T10:01:00Z",
                },
            ],
            False,
        ),
    )

    page = login(site)

    assert "Newest customers" in page.text
    assert "acme/newest — ready to send" in page.text
    assert "acme/waiting — waiting for a first report" in page.text
    assert page.text.index("acme/newest") < page.text.index("acme/waiting")


def test_owner_page_says_when_customer_list_is_unavailable(site, monkeypatch):
    monkeypatch.setattr(main, "_owner_customers", lambda: ([], True))

    page = login(site)

    assert "The customer list is not available right now." in page.text
