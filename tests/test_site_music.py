"""Tests for the /music page."""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app import main, music_data


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def test_music_page_returns_200_and_holds_grasp_and_band_name(client):
    answer = client.get("/music")
    assert answer.status_code == 200
    assert "Grasp" in answer.text
    assert ".WannaApocalypse." in answer.text


def test_music_spotify_link_equals_data_url(client):
    answer = client.get("/music")
    url = music_data.RELEASES[0]["links"]["Spotify"]
    assert f'href="{url}"' in answer.text


def test_music_has_no_other_release(client):
    answer = client.get("/music")
    assert answer.text.count("Grasp") == 1


def test_music_has_no_placeholder_text(client):
    answer = client.get("/music")
    lowered = answer.text.lower()
    assert "coming soon" not in lowered
    assert "todo" not in lowered
