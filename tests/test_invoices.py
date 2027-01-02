"""Tests for numbered invoices (S54a)."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest
import re
from fastapi.testclient import TestClient

from app import main, store
from app.content import CONTENT

START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
KEY = "test-key-0123456789abcdef"


def run_concurrent(functions):
    barrier = threading.Barrier(len(functions))
    results = [None] * len(functions)
    errors = []

    def worker(index, function):
        try:
            barrier.wait(timeout=10)
            results[index] = function()
        except BaseException as error:
            errors.append((index, repr(error)))
            try:
                barrier.abort()
            except Exception:
                pass

    threads = [threading.Thread(target=worker, args=(i, f)) for i, f in enumerate(functions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert all(not t.is_alive() for t in threads)
    return results


@pytest.fixture
def site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setattr(store, "_now", lambda: START)
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path


def create_request(db_path):
    status, rid = store.add_service_request_with_id(
        "Sam Reader",
        "sam.reader@example.com",
        "https://github.com/example-org/sample-app",
        "Private visitor note 9f3a.",
    )
    assert status == "ok"
    return rid


def test_numbering_starts_and_counts_up(site):
    client, db_path = site
    r1 = create_request(db_path)
    r2 = create_request(db_path)
    assert store.set_service_request_customer_status(r1, "invoiced") is True
    assert store.set_service_request_customer_status(r2, "invoiced") is True
    assert store.service_request_invoice_number(r1) == "VAC-2026-0001"
    assert store.service_request_invoice_number(r2) == "VAC-2026-0002"
    n1 = store.allocate_invoice_number(2026)
    assert n1 == "VAC-2026-0003"


def test_concurrent_creation_never_repeats(site):
    client, db_path = site

    def make_one():
        status, rid = store.add_service_request_with_id(
            "Sam Reader",
            "sam.reader@example.com",
            "https://github.com/example-org/sample-app",
            "",
        )
        assert status == "ok"
        assert store.set_service_request_customer_status(rid, "invoiced") is True
        return store.service_request_invoice_number(rid)

    numbers = run_concurrent([make_one for _ in range(8)])
    assert len(set(numbers)) == 8
    assert all(n.startswith("VAC-2026-") for n in numbers)


def test_status_change_does_not_change_number(site):
    client, db_path = site
    rid = create_request(db_path)
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    number = store.service_request_invoice_number(rid)
    assert number == "VAC-2026-0001"
    for status in ("paid", "active", "scanned", "cancelled", "new"):
        assert store.set_service_request_customer_status(rid, status) is True
    assert store.service_request_invoice_number(rid) == number
    # moving back to invoiced keeps the number
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    assert store.service_request_invoice_number(rid) == number


def test_missing_number_gives_404(site):
    client, db_path = site
    unknown = client.get("/no-such-page")
    answer = client.get("/invoice/VAC-2026-9999")
    assert answer.status_code == 404
    assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)


def test_page_shows_price_and_both_payment_links(site, monkeypatch):
    client, db_path = site
    paypal_link = "https://www.paypal.com/ncp/payment/SAMPLE123"
    square_link = "https://square.link/u/SAMPLE456"
    monkeypatch.setenv("VACUA_PAYPAL_LINK", paypal_link)
    monkeypatch.setenv("VACUA_SQUARE_LINK", square_link)
    rid = create_request(db_path)
    assert store.set_service_request_customer_status(rid, "invoiced") is True
    number = store.service_request_invoice_number(rid)
    page = client.get("/invoice/" + number)
    assert page.status_code == 200
    assert "$9.77" in page.text
    assert 'href="%s"' % paypal_link in page.text
    assert 'href="%s"' % square_link in page.text
    assert "Jermontpowell" not in page.text
    assert "paypal.com/ncp/payment/SAMPLE123" in page.text
    assert "square.link/u/SAMPLE456" in page.text
    assert CONTENT["payments"]["invoice_note"] in page.text
    # no email or private note
    assert "sam.reader@example.com" not in page.text
    assert "Private visitor note" not in page.text


def test_no_status_reads_as_new(site):
    client, db_path = site
    rid = create_request(db_path)
    assert store.service_request_customer_status(rid) == "new"
