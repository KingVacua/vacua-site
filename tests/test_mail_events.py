"""Tests for the Resend mail event log."""
from __future__ import annotations


import pytest
from fastapi.testclient import TestClient

from app import main
from app import mail_events


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    mail_events.clear()
    return TestClient(main.app)


def test_bounce_event_is_stored(client):
    payload = {
        "type": "email.bounced",
        "data": {"email_id": "abc123", "to": "x@example.com", "reason": "hard bounce"},
    }
    answer = client.post("/resend/webhook", json=payload)
    assert answer.status_code in (200, 202, 204), answer.status_code
    stored = mail_events.events()
    assert len(stored) == 1, stored
    assert stored[0]["type"] == "bounce", stored
    assert stored[0]["email_id"] == "abc123", stored


def test_complaint_and_delay_events_are_stored(client):
    client.post("/webhooks/resend", json={"type": "email.complained", "data": {"email_id": "c1"}})
    client.post("/webhook/resend", json={"type": "email.delayed", "data": {"email_id": "d1"}})
    types = [event["type"] for event in mail_events.events()]
    assert "complaint" in types
    assert "delay" in types


def test_unknown_event_is_not_stored(client):
    client.post("/resend/webhook", json={"type": "email.sent", "data": {"email_id": "s1"}})
    assert mail_events.events() == []
