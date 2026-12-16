"""Simple person check for the two public forms.

Each form carries one signed open time and one question. A post without a
good answer, or one sent too soon after the form opened, is doubtful. The
caller keeps a doubtful entry, marks it unverified, and sends no mail.
"""
from __future__ import annotations

import base64
import hashlib
import hmac

from app import limits, store, tokens

PURPOSE = "form"
ANSWER = "blue"


def _now() -> float:
    return store._now().timestamp()


def _sign(payload: str) -> str:
    return hmac.new(tokens.secret(), payload.encode(), hashlib.sha256).hexdigest()


def form_token(scope: str, now: float | None = None) -> str:
    """Return a signed form-open token for one form scope."""
    stamp = int(_now() if now is None else now)
    payload = "%s|%s|%d" % (PURPOSE, scope, stamp)
    raw = payload + "|" + _sign(payload)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _opened_at(token: str, scope: str) -> int | None:
    if not token:
        return None
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    payload, _, signature = raw.rpartition("|")
    if not payload or not signature:
        return None
    if not hmac.compare_digest(_sign(payload), signature):
        return None
    bits = payload.split("|")
    if len(bits) != 3 or bits[0] != PURPOSE or bits[1] != scope:
        return None
    try:
        return int(bits[2])
    except ValueError:
        return None


def is_human(scope: str, form) -> bool:
    """True only for a good answer sent after the minimum open time."""
    answer = form.get("person_check", "")
    if not isinstance(answer, str) or answer.strip().lower() != ANSWER:
        return False
    raw_token = form.get("form_started", "")
    if not isinstance(raw_token, str):
        return False
    opened = _opened_at(raw_token, scope)
    if opened is None:
        return False
    age = _now() - opened
    return age >= limits.form_min_seconds()
