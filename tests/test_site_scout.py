"""Tests for the growth scout's outside-demand parsing and strict rules."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import yaml  # noqa: E402

import site_scout  # noqa: E402


def test_parse_outside_candidates_from_fixture():
    fixture = ROOT / "data" / "outside-demand.yml"
    candidates = site_scout.parse_outside_candidates(fixture)
    assert len(candidates) == 2
    assert candidates[0]["topic"].startswith("GitHub Actions")
    assert candidates[0]["evidence_url"]
    assert candidates[0]["evidence_quote"]


def test_strict_rules_reject_duplicate_intent():
    fixture = ROOT / "data" / "outside-demand.yml"
    candidates = site_scout.parse_outside_candidates(fixture)
    paths, intents, adds = site_scout._register_index()
    accepted, rejected = site_scout.evaluate_outside_candidates(
        candidates, paths, intents, adds
    )
    assert len(accepted) == 0
    assert len(rejected) == 2
    assert all("duplicate intent" in r[1] for r in rejected)


def test_strict_rules_reject_missing_evidence(tmp_path):
    fixture = tmp_path / "outside.yml"
    fixture.write_text(
        "candidates:\n"
        "  - topic: Missing evidence\n"
        "    suggested_path: /checks/missing\n"
        "    intent: missing-evidence\n"
        "    why: a real user need the site answers nowhere else\n"
        "    adds: Adds a missing-evidence page.\n"
        "    closest_page: /checks\n",
        encoding="utf-8",
    )
    candidates = site_scout.parse_outside_candidates(fixture)
    assert len(candidates) == 1
    paths, intents, adds = site_scout._register_index()
    accepted, rejected = site_scout.evaluate_outside_candidates(
        candidates, paths, intents, adds
    )
    assert accepted == []
    assert rejected
    assert "evidence" in rejected[0][1].lower()


def test_strict_rules_reject_missing_mentions(tmp_path):
    fixture = tmp_path / "outside.yml"
    fixture.write_text(
        "candidates:\n"
        "  - topic: No mentions\n"
        "    suggested_path: /checks/no-mentions\n"
        "    intent: no-mentions\n"
        "    why: a real user need the site answers nowhere else\n"
        "    adds: Adds a no-mentions page.\n"
        "    evidence_url: https://example.com\n"
        "    evidence_quote: quote\n"
        "    closest_page: /checks\n",
        encoding="utf-8",
    )
    candidates = site_scout.parse_outside_candidates(fixture)
    assert len(candidates) == 1
    paths, intents, adds = site_scout._register_index()
    accepted, rejected = site_scout.evaluate_outside_candidates(
        candidates, paths, intents, adds
    )
    assert accepted == []
    assert rejected
    assert "mentions" in rejected[0][1].lower()


def test_strict_rules_reject_unknown_rule(tmp_path):
    fixture = tmp_path / "outside.yml"
    fixture.write_text(
        "candidates:\n"
        "  - topic: Unknown rule\n"
        "    suggested_path: /checks/unknown\n"
        "    intent: unknown-rule\n"
        "    why: because it is popular\n"
        "    adds: Adds an unknown-rule page.\n"
        "    evidence_url: https://example.com\n"
        "    evidence_quote: quote\n"
        "    closest_page: /checks\n",
        encoding="utf-8",
    )
    candidates = site_scout.parse_outside_candidates(fixture)
    paths, intents, adds = site_scout._register_index()
    accepted, rejected = site_scout.evaluate_outside_candidates(
        candidates, paths, intents, adds
    )
    assert accepted == []
    assert "growth rule" in rejected[0][1]


def test_main_writes_outside_sections(tmp_path, monkeypatch):
    fixture = ROOT / "data" / "outside-demand.yml"
    out = tmp_path / "growth-scout.md"
    monkeypatch.setattr(site_scout, "OUTPUT", out)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    # Force store disabled by pointing to an invalid path handled by store.
    rc = site_scout.main(["--outside-fixture", str(fixture)])
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    assert "Outside demand candidates" in text
    assert "Rejected outside candidates" in text
    assert "GitHub Actions workflow failures" in text
