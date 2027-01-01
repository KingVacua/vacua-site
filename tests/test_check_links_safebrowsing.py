"""Tests for the Safe Browsing link scan."""
import os

import pytest

from scripts import check_links_safebrowsing as check


def test_safebrowsing_clean_response_passes():
    code, lines = check.check_urls(
        ["https://example.com"],
        api_key="test-key",
        requester=lambda urls, key: {},
    )
    assert code == 0
    assert any("SAFE BROWSING:" in line and "0 hits" in line for line in lines)
    assert lines[-1] == "SAFE BROWSING: 1 links, 1 batches, 0 hits, key present"


def test_safebrowsing_hit_fails_and_names_url():
    hit = {
        "matches": [
            {"threatType": "MALWARE", "threat": {"url": "https://evil.example"}}
        ]
    }
    code, lines = check.check_urls(
        ["https://evil.example"],
        api_key="test-key",
        requester=lambda urls, key: hit,
    )
    assert code == 1
    hit_line = "FAIL SAFE BROWSING: url=https://evil.example threat=MALWARE"
    assert any(line == hit_line for line in lines)
    assert any("MALWARE" in line for line in lines)


def test_safebrowsing_missing_key_fails():
    code, lines = check.check_urls(["https://example.com"], api_key="")
    assert code == 1
    assert any("VACUA_SAFEBROWSING_KEY" in line or "key" in line.lower() for line in lines)


def test_safebrowsing_http_500_fails():
    def boom(urls, key):
        raise RuntimeError("HTTP 500")

    code, lines = check.check_urls(
        ["https://example.com"],
        api_key="test-key",
        requester=boom,
    )
    assert code == 1
    assert any("500" in line or "request failed" in line.lower() for line in lines)


def test_safebrowsing_bad_json_fails():
    def bad(urls, key):
        raise ValueError("response is not valid JSON")

    code, lines = check.check_urls(
        ["https://example.com"],
        api_key="test-key",
        requester=bad,
    )
    assert code == 1
    assert any("JSON" in line for line in lines)


def test_safebrowsing_run_prints_summary(capsys):
    code = check.run(
        urls=["https://example.com"],
        api_key="test-key",
        requester=lambda urls, key: {},
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "SAFE BROWSING: 1 links, 1 batches, 0 hits, key present" in captured.out


def test_break_missing_key_cannot_pass():
    """Break test: a clean requester cannot pass when the key is missing."""
    code, lines = check.check_urls(
        ["https://example.com"],
        api_key="",
        requester=lambda urls, key: {},
    )
    assert code == 1


def test_break_hit_cannot_be_ignored():
    """Break test: a hit cannot be turned into a pass."""
    hit = {
        "matches": [
            {"threatType": "SOCIAL_ENGINEERING", "threat": {"url": "https://evil.example"}}
        ]
    }
    code, lines = check.check_urls(
        ["https://evil.example"],
        api_key="test-key",
        requester=lambda urls, key: hit,
    )
    assert code != 0


def test_break_bad_json_cannot_pass():
    """Break test: unparseable body cannot be treated as clean."""
    def bad(urls, key):
        return "not json"

    # requester returns a string that is not JSON
    code, lines = check.check_urls(
        ["https://example.com"],
        api_key="test-key",
        requester=lambda urls, key: "not json",
    )
    assert code == 1
    assert any("JSON" in line for line in lines)


def test_safebrowsing_batches_over_500():
    urls = ["https://example.com/%d" % i for i in range(600)]
    calls = {"count": 0}

    def fake(urls_batch, key):
        calls["count"] += 1
        return {}

    code, lines = check.check_urls(urls, api_key="test-key", requester=fake)
    assert code == 0
    assert calls["count"] == 2
    assert "2 batches" in lines[-1]
