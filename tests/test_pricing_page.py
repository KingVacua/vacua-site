"""Tests for the /pricing page route."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import main
from app.content import CONTENT


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_pricing_page_returns_200_and_shows_the_audit_price(client):
    answer = client.get("/pricing")

    assert answer.status_code == 200
    assert "<title>Pricing — VacuaInterval</title>" in answer.text
    assert CONTENT["pricing"]["price"] in answer.text
    assert "$9.77 a month" in answer.text
    assert 'class="pricing"' in answer.text


def test_pricing_page_is_listed_in_sitemap_and_llms(client):
    assert "/pricing</loc>" in client.get("/sitemap.xml").text
    assert "(/pricing)" in client.get("/llms.txt").text
