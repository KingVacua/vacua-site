"""Tests for the /checks page."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import checks as checks_module
from app import main
from app.content import CONTENT


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_checks_page_renders(client):
    answer = client.get("/checks")
    assert answer.status_code == 200
    assert "What is broken in your automation." in answer.text


def test_every_check_entry_has_a_name_and_a_sentence():
    for entry in checks_module.CHECKS:
        assert entry.get("name") or entry.get("title")
        sentence = (
            entry.get("catches")
            or entry.get("sentence")
            or entry.get("description")
            or entry.get("text")
        )
        assert sentence


def test_checks_page_carries_the_one_call_to_action(client):
    html = client.get("/checks").text
    assert CONTENT["pricing"]["cta"] in html
    assert CONTENT["pricing"]["cta_href"] in html


def test_checks_route_is_in_the_navigation(client):
    html = client.get("/").text
    assert 'href="/checks"' in html
    assert any(item["href"] == "/checks" for item in CONTENT["site"]["nav"])


def test_checks_page_has_no_price(client):
    html = client.get("/checks").text
    assert CONTENT["pricing"]["price"] not in html
    assert "19.77" not in html
