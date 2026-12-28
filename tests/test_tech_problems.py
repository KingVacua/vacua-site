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
