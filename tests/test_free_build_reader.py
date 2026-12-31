"""Tests for the free build reader at /read."""

from fastapi.testclient import TestClient

from app import main
from app.content import CONTENT


def _client():
    return TestClient(main.app)


def test_read_page_loads():
    c = _client()
    r = c.get("/read")
    assert r.status_code == 200
    assert "Remove secrets before you paste" in r.text
    assert "Nothing is stored" in r.text


def test_read_empty_box():
    c = _client()
    r = c.post("/read", data={"log": ""})
    assert r.status_code == 200
    assert CONTENT["read"]["empty"] in r.text


def test_read_no_failing_line():
    c = _client()
    r = c.post("/read", data={"log": "All checks passed\nBuild succeeded"})
    assert r.status_code == 200
    assert CONTENT["read"]["no_match"] in r.text
    assert CONTENT["read"]["report_link"] in r.text
    assert CONTENT["read"]["audit_link"] in r.text


def test_read_too_long():
    c = _client()
    r = c.post("/read", data={"log": "x" * 20001})
    assert r.status_code == 400
    assert CONTENT["read"]["too_long"] in r.text


def test_read_secret_string_is_not_echoed():
    marker = "test-marker-do-not-store-12345"
    c = _client()
    r = c.post("/read", data={"log": marker + "\nschedule never runs"})
    assert r.status_code == 200
    assert marker not in r.text


def test_read_html_is_safe():
    c = _client()
    r = c.post("/read", data={"log": "<script>alert(1)</script>\ncache miss on every run"})
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in r.text


def test_read_stores_nothing(monkeypatch):
    calls = {"begin": 0, "refusal": 0}

    def boom_begin(*a, **k):
        calls["begin"] += 1
        raise AssertionError("must not store")

    def boom_refusal(*a, **k):
        calls["refusal"] += 1
        raise AssertionError("must not store")

    monkeypatch.setattr(main.store, "begin", boom_begin)
    monkeypatch.setattr(main.store, "record_form_refusal", boom_refusal)

    marker = "test-marker-unique-98765"
    c = _client()
    r = c.post("/read", data={"log": marker + "\ntimeout on retry"})
    assert r.status_code == 200
    assert marker not in r.text
    assert calls["begin"] == 0
    assert calls["refusal"] == 0
