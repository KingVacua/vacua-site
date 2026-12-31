"""Tests for the data guard checks."""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import data_guard_check as guard  # noqa: E402


def test_clean_version_chain_passes():
    entries = [
        {"page": "/terms", "date": "2026-12-29", "content_hash": "aaa"},
        {"page": "/privacy", "date": "2026-12-31", "content_hash": "bbb"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        chain_path = Path(tmp) / "chain.json"
        guard.write_version_chain(entries, chain_path)
        assert guard.check_version_history_chain(entries=entries, chain_path=chain_path) == []


def test_edited_past_version_entry_fails_with_position():
    entries = [
        {"page": "/terms", "date": "2026-12-29", "content_hash": "aaa"},
        {"page": "/privacy", "date": "2026-12-31", "content_hash": "bbb"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        chain_path = Path(tmp) / "chain.json"
        guard.write_version_chain(entries, chain_path)
        tampered = [dict(entries[0], content_hash="changed")] + entries[1:]
        errors = guard.check_version_history_chain(entries=tampered, chain_path=chain_path)
        assert errors
        assert "1" in errors[0]
        assert "aaa" in errors[0] or "changed" in errors[0]


def test_removed_version_entry_fails_with_position():
    entries = [
        {"page": "/terms", "date": "2026-12-29", "content_hash": "aaa"},
        {"page": "/privacy", "date": "2026-12-31", "content_hash": "bbb"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        chain_path = Path(tmp) / "chain.json"
        guard.write_version_chain(entries, chain_path)
        errors = guard.check_version_history_chain(entries=entries[:1], chain_path=chain_path)
        assert errors
        assert "2" in errors[0]


def test_reordered_version_entry_fails_with_position():
    entries = [
        {"page": "/terms", "date": "2026-12-29", "content_hash": "aaa"},
        {"page": "/privacy", "date": "2026-12-31", "content_hash": "bbb"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        chain_path = Path(tmp) / "chain.json"
        guard.write_version_chain(entries, chain_path)
        reordered = [entries[1], entries[0]]
        errors = guard.check_version_history_chain(entries=reordered, chain_path=chain_path)
        assert errors
        assert "1" in errors[0]


def test_new_version_entry_at_end_passes():
    entries = [
        {"page": "/terms", "date": "2026-12-29", "content_hash": "aaa"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        chain_path = Path(tmp) / "chain.json"
        guard.write_version_chain(entries, chain_path)
        extended = entries + [{"page": "/privacy", "date": "2027-01-01", "content_hash": "ccc"}]
        assert guard.check_version_history_chain(entries=extended, chain_path=chain_path) == []


def test_stale_feed_fails_with_age():
    now = datetime(2026, 12, 31, tzinfo=timezone.utc)
    old = (now - timedelta(days=20)).isoformat()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "feed.json"
        path.write_text(json.dumps({"last_checked_at": old}), encoding="utf-8")
        errors = guard.check_feed_age(path, max_age_days=14, now=now)
        assert errors
        assert "20" in errors[0]


def test_feed_with_unknown_age_passes():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "feed.json"
        path.write_text(json.dumps({"cards": []}), encoding="utf-8")
        assert guard.check_feed_age(path, max_age_days=14) == []


def test_malformed_sponsor_fails_with_key_or_link():
    bad = {
        "rates": {"header": "$15 a month", "footer": "$10 a month"},
        "slots": {
            "header": {"enabled": True, "name": "Sponsor", "url": "not-a-url", "line": "x", "start": "2026-01-01", "end": "2027-01-01"},
            "footer": {"enabled": True, "name": "Sponsor", "url": "https://ok.test/x", "line": "x", "start": "2026-01-01", "end": "2027-01-01"},
        },
    }
    errors = guard.check_sponsor_shape(bad)
    assert errors
    assert any("url" in error or "duplicate" in error for error in errors)

    missing_key = {"rates": {"header": "x", "footer": "y"}, "slots": {"header": {"enabled": False, "name": "", "url": "", "line": "", "start": "", "end": ""}}}
    errors = guard.check_sponsor_shape(missing_key)
    assert errors
    assert any("footer" in error for error in errors)


def test_repo_guards_pass():
    assert guard.main() == 0

