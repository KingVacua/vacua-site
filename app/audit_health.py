"""Shared health watch for the audit runner.

Three failed calls in a row mark one outage and send Jermont one plain mail.
A later successful call sends one recovery mail. The state lives in the store
so separate poll runs and owner start calls share the same outage.
"""
from __future__ import annotations

from app import audit, emailer, store

FAILURE_THRESHOLD = 3


def record_failure(reason: str) -> str:
    """Record one failed poll or start call and mail once at the threshold."""
    try:
        state = store.record_audit_runner_failure(reason)
    except Exception:
        return ""
    if (
        state.get("failure_count", 0) < FAILURE_THRESHOLD
        or state.get("outage_mailed_at")
    ):
        return "recorded"
    try:
        status = emailer.send_audit_runner_down(
            state.get("last_error", ""), audit.missing_settings()
        )
    except Exception:
        return "outage_not_sent"
    if status != "sent":
        return "outage_not_sent"
    try:
        if store.mark_audit_runner_outage_mailed():
            return "outage_mailed"
    except Exception:
        pass
    return "outage_not_sent"


def record_success() -> str:
    """Reset the failure count and mail one recovery after a known outage."""
    try:
        state = store.record_audit_runner_success()
    except Exception:
        return ""
    if not state.get("outage_mailed_at"):
        return "ok"
    try:
        status = emailer.send_audit_runner_recovered()
    except Exception:
        return "recovery_not_sent"
    if status != "sent":
        return "recovery_not_sent"
    try:
        if store.clear_audit_runner_outage():
            return "recovered"
    except Exception:
        pass
    return "recovery_not_sent"
