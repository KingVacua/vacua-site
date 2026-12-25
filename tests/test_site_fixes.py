"""Tests for the /fixes library page."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import fixes_data, main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_fixes_page_returns_200_and_holds_all_ten_titles(client):
    answer = client.get("/fixes")
    assert answer.status_code == 200
    for entry in fixes_data.FIXES:
        assert entry["title"] in answer.text


def test_fixes_known_slug_returns_200_and_holds_its_fix_line(client):
    entry = fixes_data.FIXES[0]
    answer = client.get("/fixes/" + entry["slug"])
    assert answer.status_code == 200
    assert entry["fix"] in answer.text


def test_fixes_unknown_slug_returns_404(client):
    answer = client.get("/fixes/no-such-slug")
    assert answer.status_code == 404
