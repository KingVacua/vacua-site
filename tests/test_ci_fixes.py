"""Tests for the /fixes CI fix library built from the knowledge notes."""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import ci_fixes, fixes_data, main

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_ci_fixes as builder  # noqa: E402
import public_words_check  # noqa: E402

PLACEHOLDER = re.compile(r"\b(todo|tbd|fixme|lorem|ipsum|placeholder|undefined|none yet|coming soon)\b", re.I)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def _family_urls():
    urls = []
    for key, _label in ci_fixes.FAMILIES:
        page = ci_fixes.family_page(key, "1")
        for number in range(1, page["pages"] + 1):
            url = "/fixes?family=" + key
            if number > 1:
                url += "&page=%d" % number
            urls.append(url)
    return urls


def test_json_matches_the_knowledge_notes():
    assert builder.check() == []
    assert builder.main(["--check"]) == 0


def test_check_fails_when_json_and_markdown_disagree(tmp_path):
    markdown = tmp_path / "ci-causes.md"
    markdown.write_text(builder.MARKDOWN.read_text(encoding="utf-8"), encoding="utf-8")
    output = tmp_path / "ci_fixes.json"
    output.write_text(builder.OUTPUT.read_text(encoding="utf-8"), encoding="utf-8")
    assert builder.check(markdown, output) == []
    output.write_text(output.read_text(encoding="utf-8").replace('"number": 1,', '"number": 9,', 1), encoding="utf-8")
    problems = builder.check(markdown, output)
    assert problems and "ci-causes.md" in problems[0]


def test_every_entry_keeps_its_rule_id_and_has_text():
    entries = ci_fixes.ENTRIES
    assert len(entries) == 180
    expected_families = {"checkout", "caching", "permissions", "scheduled-runs", "hooks", "godot", "pytest", "deploy"}
    assert set(ci_fixes.FAMILY_LABELS) == expected_families
    assert {entry["family"] for entry in entries} <= expected_families
    assert len({entry["anchor"] for entry in entries}) == len(entries)
    assert len({entry["title"] for entry in entries}) == len(entries)
    assert len({entry["id"] for entry in entries}) == len(entries)
    for entry in entries:
        assert re.fullmatch(r"K-\d+", entry["id"])
        assert entry["anchor"] == entry["id"].lower()
        for field in ("title", "symptom", "cause", "fix"):
            assert entry[field].strip(), (entry["id"], field)
            assert not PLACEHOLDER.search(entry[field]), (entry["id"], field)


def test_k182_keeps_the_upstream_concurrency_cause():
    entries = builder.parse_markdown(builder.MARKDOWN.read_text(encoding="utf-8"))
    entry = next(entry for entry in entries if entry["id"] == "K-182")
    assert entry["name"] == "shared proof concurrency group cancelled one queued refusal run"
    assert "shared concurrency group" in entry["cause"]


def test_every_family_entry_renders_with_anchor_and_fix(client):
    seen = {}
    for url in _family_urls():
        answer = client.get(url)
        assert answer.status_code == 200, url
        page_html = answer.text
        plain = html.unescape(page_html)
        for entry in ci_fixes.ENTRIES:
            if 'id="%s"' % entry["anchor"] in page_html:
                seen[entry["anchor"]] = url
                assert entry["title"] in plain
                assert entry["symptom"] in plain
                assert entry["cause"] in plain
                assert entry["fix"] in plain
                assert "#" + entry["anchor"] in page_html
    assert set(seen) == set(ci_fixes.BY_ANCHOR)
    assert "#k-63" in "".join(client.get(url).text for url in _family_urls())


def test_family_pages_report_unknown_family_as_hub(client):
    answer = client.get("/fixes?family=no-such-family")
    assert answer.status_code == 200
    assert fixes_data.INDEX["heading"] in answer.text


def test_fixes_page_builds_without_placeholders_or_extra_scripts(client):
    pages = ["/fixes", "/fixes?family=checkout", "/fixes?family=pytest"] + _family_urls()
    for url in pages:
        answer = client.get(url)
        assert answer.status_code == 200, url
        html = answer.text
        assert not PLACEHOLDER.search(html), url
        assert "{{" not in html and "{%" not in html and "undefined" not in html.lower()
        assert html.count("<script") <= 3, url


def test_fixes_pages_stay_within_html_and_gzip_budgets(client):
    for url in ["/fixes", "/services", "/"] + _family_urls():
        answer = client.get(url, headers={"Accept-Encoding": "gzip"})
        assert answer.status_code == 200, url
        assert len(answer.content) <= 10500, (url, len(answer.content))
        gzip_size = int(answer.headers.get("content-length", "0"))
        assert gzip_size <= 3450, (url, gzip_size)


def test_fixes_family_pages_pass_public_words_check(client):
    allow = [item for item in public_words_check.active_allow_entries() if item["route"] == "/fixes"]
    for url in ["/fixes"] + _family_urls():
        answer = client.get(url)
        found = public_words_check.find_banned_words(answer.text, allow, "http: /fixes", set())
        assert not found, (url, found)


def test_sitemap_and_links_point_to_fixes(client):
    sitemap = client.get("/sitemap.xml").text
    assert "/fixes</loc>" in sitemap
    services = client.get("/services").text
    assert 'href="/fixes"' in services
    home = client.get("/").text
    assert 'href="/fixes"' in home
