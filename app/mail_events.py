"""Record Resend mail events (bounces, complaints, delays) for the owner.

Resend sends a JSON webhook for each delivery event. This module keeps a
short in-memory list and appends one line per event to a file when
``VACUA_MAIL_EVENT_LOG`` is set, so the owner can read it later. Nothing
secret is stored: no message bodies, no recipient addresses beyond the
event's own metadata, which Resend already sends.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

_ENV_NAMES = ("VACUA_MAIL_EVENT_LOG", "VACUA_MAIL_EVENTS_LOG")
_MAX_EVENTS = 1000


def _path() -> str:
    for name in _ENV_NAMES:
        value = os.environ.get(name)
        if value is not None and str(value).strip() != "":
            return str(value).strip()
    return ""


EVENTS: list[dict] = []


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(value) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text[:500]


def record_event(kind: str, payload=None) -> dict:
    """Store one mail event. Returns the stored record."""
    event_type = _clean(kind) or "unknown"
    data = payload if isinstance(payload, dict) else {}
    record = {
        "at": _now(),
        "type": event_type,
        "email_id": _clean(data.get("email_id") or data.get("id") or ""),
        "to": _clean(data.get("to") or data.get("recipient") or ""),
        "reason": _clean(
            data.get("reason") or data.get("bounce") or data.get("message") or ""
        ),
    }
    EVENTS.append(record)
    if len(EVENTS) > _MAX_EVENTS:
        del EVENTS[: len(EVENTS) - _MAX_EVENTS]
    path = _path()
    if path:
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                handle.flush()
        except OSError:
            pass
    return record


def record_bounce(payload=None) -> dict:
    return record_event("bounce", payload)


def record_complaint(payload=None) -> dict:
    return record_event("complaint", payload)


def record_delay(payload=None) -> dict:
    return record_event("delay", payload)


def events() -> list[dict]:
    return list(EVENTS)


def clear() -> None:
    EVENTS.clear()


def _event_type_from_payload(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("type", "event", "event_type"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""


def record_from_webhook(payload) -> dict | None:
    """Turn one Resend webhook body into a stored event, or None."""
    if not isinstance(payload, dict):
        return None
    event_type = _event_type_from_payload(payload)
    data = payload.get("data")
    if not isinstance(data, dict):
        data = payload
    lowered = event_type.lower()
    if "bounce" in lowered:
        kind = "bounce"
    elif "complain" in lowered:
        kind = "complaint"
    elif "delay" in lowered:
        kind = "delay"
    else:
        return None
    return record_event(kind, data)
