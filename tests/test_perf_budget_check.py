import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts import perf_budget_check as check


def test_perf_budget_check_retries_transient_502_or_503(monkeypatch):
    statuses = [503, 502, 200]

    def fake_once(url, timeout=check.TIMEOUT_SECONDS if hasattr(check, "TIMEOUT_SECONDS") else 30.0):
        status = statuses.pop(0)
        return (status, b"ok", 0.1)

    monkeypatch.setattr(check, "_fetch_once", fake_once)
    sleeps = []
    result = check._fetch("http://example.com/", retries=3, sleep=sleeps.append)
    assert result[0] == 200
    assert len(sleeps) == 2


def test_perf_budget_check_does_not_retry_under_construction_503(monkeypatch):
    calls = {"count": 0}

    def fake_once(url, timeout=30.0):
        calls["count"] += 1
        return (503, b"Under construction | VacuaInterval", 0.1)

    monkeypatch.setattr(check, "_fetch_once", fake_once)
    sleeps = []
    result = check._fetch(
        "http://example.com/",
        retries=3,
        sleep=lambda delay: sleeps.append(delay) or (_ for _ in ()).throw(AssertionError("slept")),
    )
    assert result[0] == 503
    assert calls["count"] == 1
    assert sleeps == []


def test_perf_budget_check_reports_construction_skip():
    body = b"Under construction | VacuaInterval"
    config = {"pages": ["/", "/read"], "max_html_bytes": 100000, "max_seconds": 3.0}
    code, lines = check.check_budget(
        config,
        base_url="http://example.com",
        fetcher=lambda url, timeout: (503, body, 0.1),
    )
    assert code == 0
    assert lines == ["SKIP perf budget: site is under construction"]


def test_perf_budget_check_fails_on_oversized_page():
    body = b"x" * 100001
    config = {"pages": ["/"], "max_html_bytes": 100000, "max_seconds": 3.0}
    code, lines = check.check_budget(
        config,
        base_url="http://example.com",
        fetcher=lambda url, timeout: (200, body, 0.1),
    )
    assert code == 1
    assert "FAIL perf budget /: 100001 bytes over 100000" in lines


def test_perf_budget_check_passes_in_budget_page():
    body = b"x" * 1000
    config = {"pages": ["/"], "max_html_bytes": 100000, "max_seconds": 3.0}
    code, lines = check.check_budget(
        config,
        base_url="http://example.com",
        fetcher=lambda url, timeout: (200, body, 0.1),
    )
    assert code == 0
    assert "PASS perf budget /: 1000 bytes in 0.10s" in lines
    assert lines[-1] == "PASS perf budget: all pages within budget"


def test_perf_budget_check_skips_when_construction_flag_set(monkeypatch, capsys):
    monkeypatch.setenv("VACUA_BASE_URL", "http://example.com")
    monkeypatch.setenv("VACUA_CONSTRUCTION", "1")
    assert check.main([]) == 0
    captured = capsys.readouterr()
    assert "SKIP perf budget: site is under construction" in captured.out


def test_perf_budget_check_runs_real_check_when_construction_flag_off(monkeypatch, capsys):
    monkeypatch.setenv("VACUA_BASE_URL", "http://example.com")
    monkeypatch.delenv("VACUA_CONSTRUCTION", raising=False)
    monkeypatch.setattr(
        check, "_fetch", lambda url, timeout=30.0: (200, b"x" * 1000, 0.1)
    )
    assert check.main([]) == 0
    captured = capsys.readouterr()
    assert "PASS perf budget" in captured.out


def test_perf_budget_check_skips_when_root_returns_construction_503(monkeypatch, capsys):
    monkeypatch.setenv("VACUA_BASE_URL", "http://example.com")
    monkeypatch.delenv("VACUA_CONSTRUCTION", raising=False)
    monkeypatch.setattr(
        check, "_fetch", lambda url, timeout=30.0: (503, b"Under construction | VacuaInterval", 0.1)
    )
    assert check.main([]) == 0
    captured = capsys.readouterr()
    assert "SKIP perf budget: site is under construction" in captured.out


def test_perf_budget_check_runs_real_check_when_root_returns_200(monkeypatch, capsys):
    monkeypatch.setenv("VACUA_BASE_URL", "http://example.com")
    monkeypatch.delenv("VACUA_CONSTRUCTION", raising=False)
    monkeypatch.setattr(
        check, "_fetch", lambda url, timeout=30.0: (200, b"x" * 1000, 0.1)
    )
    assert check.main([]) == 0
    captured = capsys.readouterr()
    assert "PASS perf budget" in captured.out


def test_perf_budget_check_fails_when_root_returns_500(monkeypatch, capsys):
    monkeypatch.setenv("VACUA_BASE_URL", "http://example.com")
    monkeypatch.delenv("VACUA_CONSTRUCTION", raising=False)
    monkeypatch.setattr(
        check, "_fetch", lambda url, timeout=30.0: (500, b"error", 0.1)
    )
    assert check.main([]) == 1
    captured = capsys.readouterr()
    assert "FAIL perf budget" in captured.out
