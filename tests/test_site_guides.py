"""Tests for the three guide pages."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import guides as guides_module, main
from app.content import CONTENT

GUIDES = guides_module.GUIDES


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_each_guide_page_keeps_its_title_answer_yaml_and_links(client):
    for guide in GUIDES:
        path = "/guides/" + guide["slug"]
        html = client.get(path).text
        assert guide["title"] in html, (path, "title")
        assert guide["answer"] in html, (path, "answer")
        for line in guide["yaml"].splitlines():
            if line.strip():
                assert line in html, (path, "yaml", line)
        assert 'href="/checks"' in html, (path, "checks link")
        assert 'href="/fix"' in html, (path, "fix link")


def test_checks_page_keeps_its_guides_section(client):
    html = client.get("/checks").text
    assert 'id="guides"' in html
    for guide in GUIDES:
        assert '/guides/' + guide["slug"] in html
