"""Tests for reading the newest customers for the owner page."""
import json

import pytest

from app import customers


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_parse_index_keeps_only_complete_rows():
    raw = json.dumps(
        {
            "customers": [
                {"repository": "acme/one", "state": "ready to send", "updated": "2026-12-16T10:00:00Z"},
                {"repository": "", "state": "needs access"},
                {"repository": "acme/two", "state": "waiting for a first report", "updated": "2026-12-16T09:00:00Z"},
            ]
        }
    )
    rows = customers.parse_index(raw)
    assert [row["repository"] for row in rows] == ["acme/one", "acme/two"]


def test_fetch_customers_puts_newest_first_and_limits():
    raw = json.dumps(
        {
            "customers": [
                {"repository": "acme/old", "state": "ready to send", "updated": "2026-12-16T08:00:00Z"},
                {"repository": "acme/new", "state": "ready to send", "updated": "2026-12-16T10:00:00Z"},
                {"repository": "acme/mid", "state": "needs access", "updated": "2026-12-16T09:00:00Z"},
            ]
        }
    ).encode("utf-8")

    rows = customers.fetch_customers(
        url="https://example.invalid/index.json",
        opener=lambda request, timeout=3.0: FakeResponse(raw),
    )
    assert [row["repository"] for row in rows] == ["acme/new", "acme/mid", "acme/old"]

    rows = customers.fetch_customers(
        url="https://example.invalid/index.json",
        opener=lambda request, timeout=3.0: FakeResponse(raw),
        limit=2,
    )
    assert [row["repository"] for row in rows] == ["acme/new", "acme/mid"]


def test_parse_index_refuses_a_bad_payload():
    with pytest.raises(ValueError):
        customers.parse_index("{}")
