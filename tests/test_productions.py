"""Tests for the /productions page and submit flow."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, productions, submission_gate
from app import limits

KEY = "test-key-0123456789abcdef"


@pytest.fixture
def site(monkeypatch, tmp_path):
    productions_file = tmp_path / "productions.json"
    monkeypatch.setenv("VACUA_PRODUCTIONS_FILE", str(productions_file))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "waitlist.db"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "2")
    productions.reset()
    submission_gate.reset()
    # Keep network out of tests.
    monkeypatch.setattr(productions, "is_public_repo", lambda url: "github.com" in url)
    monkeypatch.setattr(productions, "fetch_build_state", lambda url: "pass")
    with TestClient(main.app) as client:
        yield client
    productions.reset()
    submission_gate.reset()


def test_page_renders_with_no_entries(site):
    answer = site.get("/productions")
    assert answer.status_code == 200
    assert "No productions listed yet." in answer.text


def test_bad_link_is_denied(site):
    answer = site.post(
        "/productions/submit",
        data={
            "name": "Demo",
            "link": "https://example.com/not-a-repo",
            "summary": "A demo build",
            "tags": "python",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 400


def test_text_breaking_rules_is_held(site):
    answer = site.post(
        "/productions/submit",
        data={
            "name": "Demo",
            "link": "https://github.com/example/demo",
            "summary": "contact me at 123-456-7890",
            "tags": "python",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 200
    assert answer.text == limits.HELD_LINE


def test_trap_field_filled_is_refused(site):
    answer = site.post(
        "/productions/submit",
        data={
            "name": "Demo",
            "link": "https://github.com/example/demo",
            "summary": "A demo build",
            "tags": "python",
            "website": "http://spam.example",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 400


def test_rate_limit_returns_429(site):
    data = {
        "name": "Demo",
        "link": "https://github.com/example/demo",
        "summary": "A demo build",
        "tags": "python",
    }
    first = site.post("/productions/submit", data=data, follow_redirects=False)
    second = site.post("/productions/submit", data=data, follow_redirects=False)
    third = site.post("/productions/submit", data=data, follow_redirects=False)
    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429


def test_submitted_entry_appears_on_page(site):
    answer = site.post(
        "/productions/submit",
        data={
            "name": "Demo",
            "link": "https://github.com/example/demo",
            "summary": "A demo build",
            "tags": "python",
        },
        follow_redirects=False,
    )
    assert answer.status_code == 200
    page = site.get("/productions")
    assert "Demo" in page.text
    assert "pass" in page.text


def test_scan_fails_when_entry_copy_promises_results(site, monkeypatch):
    productions.add_entry("Magic", "Guaranteed results for you", ["python"], "https://github.com/example/demo", "pass")
    bad = productions.scan_entries()
    assert bad, "expected the scan to flag published entry copy that promises results"
