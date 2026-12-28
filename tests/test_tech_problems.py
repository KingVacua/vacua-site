"""Offline tests for the tech problem collector."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "tech_problems.py"


def load_module():
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("tech_problems", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tech_problems = load_module()

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def test_empty_state_writes_empty_valid_file(tmp_path):
    feeds = {name: [] for name in tech_problems.SOURCE_NAMES}
    output = tmp_path / "tech_problems.json"

    data = tech_problems.collect(feeds=feeds, output=output, now=NOW)

    assert data["cards"] == []
    assert json.loads(output.read_text(encoding="utf-8"))["cards"] == []
    assert output.read_text(encoding="utf-8").strip().startswith("{")


def test_one_source_item_is_dropped(tmp_path):
    feeds = {
        tech_problems.SOURCE_NAMES[0]: [
            {
                "title": "GitHub Actions cache is slow",
                "link": "https://example.com/one",
                "date": NOW.date().isoformat(),
            }
        ],
        tech_problems.SOURCE_NAMES[1]: [],
    }
    output = tmp_path / "tech_problems.json"

    data = tech_problems.collect(feeds=feeds, output=output, now=NOW)

    assert data["cards"] == []


def test_two_source_item_is_kept(tmp_path):
    feeds = {
        tech_problems.SOURCE_NAMES[0]: [
            {
                "title": "GitHub Actions cache is slow",
                "link": "https://example.com/one",
                "date": NOW.date().isoformat(),
            }
        ],
        tech_problems.SOURCE_NAMES[1]: [
            {
                "title": "Actions cache failures affect runners",
                "link": "https://example.com/two",
                "date": NOW.date().isoformat(),
            }
        ],
    }
    output = tmp_path / "tech_problems.json"

    data = tech_problems.collect(feeds=feeds, output=output, now=NOW)

    assert len(data["cards"]) == 1
    card = data["cards"][0]
    assert card["source_count"] == 2
    assert len(card["sources"]) >= 2
    assert card["id"]
    assert card["first_seen"] == NOW.date().isoformat()


def test_stale_card_hidden_at_15_days_and_kept_at_13_days():
    old_date = (NOW.date() - timedelta(days=15)).isoformat()
    recent_date = (NOW.date() - timedelta(days=13)).isoformat()
    cards = [
        {"first_seen": old_date, "title": "old"},
        {"first_seen": recent_date, "title": "recent"},
    ]

    visible = tech_problems.visible_cards(cards, now=NOW)

    assert len(visible) == 1
    assert visible[0]["title"] == "recent"
    assert tech_problems.is_fresh(old_date, NOW) is False
    assert tech_problems.is_fresh(recent_date, NOW) is True


@pytest.fixture
def site_client(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    from app import main
    from fastapi.testclient import TestClient

    with TestClient(main.app) as client:
        yield client


def _card(title, first_seen, stale=False):
    return {
        "title": title,
        "what_happened": "Happened " + title,
        "who_it_hurts": "Hurts " + title,
        "the_fix": "Fix " + title,
        "first_seen": first_seen,
        "source_names": [tech_problems.SOURCE_NAMES[0]],
        "source_links": ["https://example.org/" + title.replace(" ", "-")],
    }


def test_services_page_renders_section_with_two_cards(site_client, monkeypatch):
    from app import tech_problems as app_tech_problems

    today = datetime.now(timezone.utc).date()
    cards = [
        _card("Card one", today.isoformat()),
        _card("Card two", (today - timedelta(days=1)).isoformat()),
    ]
    monkeypatch.setattr(app_tech_problems, "CARDS", tuple(cards), raising=False)
    monkeypatch.setattr(app_tech_problems, "_ALL_CARDS", list(cards), raising=False)
    monkeypatch.setattr(app_tech_problems, "LAST_CHECKED", "09:41", raising=False)
    monkeypatch.setattr(app_tech_problems, "SOURCE_COUNT", 4, raising=False)

    answer = site_client.get("/services")

    assert answer.status_code == 200
    assert "Card one" in answer.text
    assert "Happened Card one" in answer.text
    assert "Hurts Card one" in answer.text
    assert "Fix Card one" in answer.text
    assert "Card two" in answer.text
    assert "watching 4 sources, last checked 09:41" in answer.text


def test_services_page_renders_empty_sentence_with_no_cards(site_client, monkeypatch):
    from app import tech_problems as app_tech_problems

    monkeypatch.setattr(app_tech_problems, "CARDS", (), raising=False)
    monkeypatch.setattr(app_tech_problems, "_ALL_CARDS", [], raising=False)
    monkeypatch.setattr(app_tech_problems, "LAST_CHECKED", "09:41", raising=False)
    monkeypatch.setattr(app_tech_problems, "SOURCE_COUNT", 4, raising=False)

    answer = site_client.get("/services")

    assert answer.status_code == 200
    assert "The list is clear right now." in answer.text


def test_services_page_does_not_render_stale_card(site_client, monkeypatch):
    from app import tech_problems as app_tech_problems

    today = datetime.now(timezone.utc).date()
    stale_date = (today - timedelta(days=15)).isoformat()
    card = _card("Stale card", stale_date)
    monkeypatch.setattr(app_tech_problems, "CARDS", (card,), raising=False)
    monkeypatch.setattr(app_tech_problems, "_ALL_CARDS", [card], raising=False)
    monkeypatch.setattr(app_tech_problems, "LAST_CHECKED", "09:41", raising=False)
    monkeypatch.setattr(app_tech_problems, "SOURCE_COUNT", 4, raising=False)

    answer = site_client.get("/services")

    assert answer.status_code == 200
    assert "Stale card" not in answer.text


def test_services_page_watching_line_shows_count_and_time(site_client, monkeypatch):
    from app import tech_problems as app_tech_problems

    monkeypatch.setattr(app_tech_problems, "CARDS", (), raising=False)
    monkeypatch.setattr(app_tech_problems, "_ALL_CARDS", [], raising=False)
    monkeypatch.setattr(app_tech_problems, "LAST_CHECKED", "12:34", raising=False)
    monkeypatch.setattr(app_tech_problems, "SOURCE_COUNT", 7, raising=False)

    answer = site_client.get("/services")

    assert answer.status_code == 200
    assert "watching 7 sources, last checked 12:34" in answer.text
