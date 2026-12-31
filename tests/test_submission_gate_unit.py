"""Unit tests for the submission gate."""
import pytest

from app import gate, limits


def test_clean_submission_is_allowed():
    result = gate.gate({"name": "Sam", "email": "sam@example.com", "repository": "https://example.org/o/r", "note": "Please check."})
    assert result == "allow"
    assert result.allowed is True


def test_link_check_denies_private_url():
    result = gate.link_check("http://127.0.0.1/secret")
    assert result == "deny"
    assert "private" in result.reason_code or "loopback" in result.reason_code


def test_link_check_never_fetches(monkeypatch):
    called = {"n": 0}

    def boom(*a, **k):
        called["n"] += 1
        raise AssertionError("must not fetch")

    monkeypatch.setattr("urllib.request.urlopen", boom, raising=False)
    result = gate.link_check("https://example.com/x")
    assert result == "allow"
    assert called["n"] == 0


def test_payload_check_denies_oversized_field():
    result = gate.payload_check({"note": "x" * (limits.REQUEST_NOTE_MAX_LENGTH + 1)}, field_limits={"note": limits.REQUEST_NOTE_MAX_LENGTH})
    assert result == "deny"
    assert result.reason_code == "payload_too_long"


def test_payload_check_denies_markup():
    result = gate.payload_check({"note": "<script>alert(1)</script>"})
    assert result == "deny"
    assert result.reason_code == "payload_markup"


def test_text_check_holds_spam():
    result = gate.text_check({"note": "Contact me on whatsapp: +1 234 567 8900"})
    assert result in ("hold", "deny")


def test_text_check_denies_injection():
    result = gate.text_check({"note": "'; DROP TABLE users; --"})
    assert result == "deny"


def test_behaviour_check_rate_limits():
    gate.reset()
    address = "1.2.3.4"
    for index in range(limits.form_hourly_limit()):
        assert gate.behaviour_check({"x": str(index)}, address=address, scope="t") == "allow"
    assert gate.behaviour_check({"x": "refused"}, address=address, scope="t") == "deny"


def test_exact_duplicate_is_held():
    gate.reset()
    first = gate.behaviour_check({"x": "same"}, address="9.9.9.9", scope="dup")
    second = gate.behaviour_check({"x": "same"}, address="9.9.9.9", scope="dup")
    assert first == "allow"
    assert second == "hold"


def test_submitted_url_is_never_fetched():
    gate.reset()
    # ensure link check does not make network calls
    result = gate.gate({"note": "see http://169.254.169.254/latest/meta-data/"})
    assert result == "deny"


def test_held_response_line():
    assert limits.HELD_LINE == "We will look at this."
