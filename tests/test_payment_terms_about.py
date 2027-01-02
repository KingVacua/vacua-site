"""Tests for payment terms copy and the about block logo."""
import re

import pytest
from fastapi.testclient import TestClient

from app import main

OWN_LINE = "Pay only from an account in your own name."
THIRD_PARTY = "A payment from a third party is refunded and the order is cancelled."
MISMATCH = "A paying name that does not match the invoice pauses the order."
REFUND = "Full refund before delivery; no refund after delivery."
REFUND_LOG = "A build log I cannot explain is refunded in full."
REFUND_BUNDLE = "the undelivered reports are refunded in full, not the whole bundle"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_terms_page_has_the_three_payment_lines(client):
    page = client.get("/terms").text
    for line in (OWN_LINE, THIRD_PARTY, MISMATCH):
        assert line in page


def test_terms_page_keeps_all_refund_rules(client):
    page = client.get("/terms").text
    for rule in (REFUND, REFUND_LOG, REFUND_BUNDLE):
        assert rule in page


def test_payment_page_has_the_three_payment_lines_and_refund_rules(client):
    for path in ("/terms", "/pricing", "/pack", "/report", "/services"):
        page = client.get(path).text
        for line in (OWN_LINE, THIRD_PARTY, MISMATCH, REFUND, REFUND_LOG, REFUND_BUNDLE):
            assert line in page, (path, line)


def test_about_block_uses_static_logo_with_alt_text(client):
    for path in ("/", "/services"):
        page = client.get(path).text
        assert re.search(r'/static/logo\.[0-9a-f]+\.svg', page), (path, len(page))
        assert 'aria-label="VacuaInterval logo"' in page
        assert "<img" not in page
        assert "placeholder" not in page.lower()
