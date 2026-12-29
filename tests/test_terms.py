"""Tests for the terms of service page."""
import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_terms_page_returns_200(client):
    answer = client.get("/terms")
    assert answer.status_code == 200


def test_terms_page_shows_every_section_heading(client):
    answer = client.get("/terms")
    for heading in (
        "Who we are and how to reach us",
        "The services",
        "How buying works",
        "What we do and do not promise",
        "Customer responsibilities",
        "Limits of liability",
        "Acceptable use",
        "Intellectual property and trademarks",
        "Changes to the terms",
        "Governing law",
    ):
        assert heading in answer.text


def test_terms_page_has_trademarks_note(client):
    answer = client.get("/terms")
    assert "VacuaInterval, VacuaInterval.com, Unacceptable Online and .WannaApocalypse. are trademarks of Jermont Arthur Powell." in answer.text


def test_terms_page_has_ip_details(client):
    answer = client.get("/terms")
    assert "owned by Jermont Arthur Powell. All rights reserved." in answer.text
    assert "Nobody may use them without his written permission." in answer.text
    assert "Nobody may copy, scrape, republish or resell" in answer.text
    assert "He claims nothing in a customer's code." in answer.text
    assert "hello@vacuainterval.com" in answer.text


def test_home_page_footer_links_to_terms(client):
    answer = client.get("/")
    assert 'href="/terms"' in answer.text


def test_terms_page_links_to_privacy(client):
    answer = client.get("/terms")
    assert 'href="/privacy"' in answer.text


def test_no_legal_entity_placeholder_on_site(client):
    for path in main.PUBLIC_PAGES:
        answer = client.get(path)
        assert "[LEGAL ENTITY NAME]" not in answer.text, path


def test_footer_copyright_names_jermont(client):
    answer = client.get("/")
    assert "© 2026 Jermont Arthur Powell" in answer.text
