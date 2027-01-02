"""Private owner page access: one long token from the environment."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import time

TOKEN_MIN_LENGTH = 32
MAX_TOKEN_LENGTH = 4096
MAX_FORM_TOKEN_LENGTH = 256
COOKIE_NAME = "vacua_owner"
COOKIE_PATH = "/owner"
COOKIE_MAX_AGE = 12 * 60 * 60
MAX_ROWS = 100
FORM_FIELD = "owner_form"

DONE_LINES = {
    "handled": "Request marked handled.",
    "note": "Note saved.",
    "audit_started": "Audit started.",
    "audit_unset": "The audit runner is not set up yet",
    "bot_started": "Bot dry run started.",
}


def token() -> str:
    """Return the owner token only when its length is in the safe range."""
    value = os.environ.get("VACUA_OWNER_TOKEN", "").strip()
    if len(value) < TOKEN_MIN_LENGTH or len(value) > MAX_TOKEN_LENGTH:
        return ""
    return value


def configured() -> bool:
    return bool(token())


def authorized(supplied: str) -> bool:
    expected = token()
    if not expected or not isinstance(supplied, str) or not supplied:
        return False
    if len(supplied) > MAX_TOKEN_LENGTH or not supplied.isascii():
        return False
    return hmac.compare_digest(expected, supplied)


def _now() -> float:
    return time.time()


def _sign(payload: str) -> str:
    return hmac.new(token().encode(), payload.encode(), hashlib.sha256).hexdigest()


def cookie_value(now: float | None = None) -> str:
    """Return one signed, short-lived owner cookie value."""
    if not configured():
        return ""
    try:
        expires = int(_now() if now is None else now) + COOKIE_MAX_AGE
    except (TypeError, ValueError, OverflowError):
        return ""
    payload = "owner|%d" % expires
    raw = payload + "|" + _sign(payload)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def form_token(cookie_value: str) -> str:
    """Return one form token tied to this valid owner session cookie."""
    if not configured() or not valid_cookie(cookie_value):
        return ""
    payload = "owner-form|" + cookie_value
    return hmac.new(token().encode(), payload.encode(), hashlib.sha256).hexdigest()


def valid_form_token(cookie_value: str, supplied: str) -> bool:
    """True only for the form token that matches this session cookie."""
    expected = form_token(cookie_value)
    if not expected or not isinstance(supplied, str) or not supplied:
        return False
    if len(supplied) > MAX_FORM_TOKEN_LENGTH or not supplied.isascii():
        return False
    return hmac.compare_digest(expected, supplied)


def valid_cookie(value: str, now: float | None = None) -> bool:
    """True only for one of our owner cookies that has not expired."""
    if not configured() or not isinstance(value, str) or not value:
        return False
    if len(value) > MAX_TOKEN_LENGTH:
        return False
    try:
        padded = value + "=" * (-len(value) % 4)
        raw = base64.b64decode(
            padded.encode("ascii"), altchars=b"-_", validate=True
        ).decode("ascii")
    except (ValueError, UnicodeError, binascii.Error):
        return False
    payload, _, signature = raw.rpartition("|")
    if not payload or not signature:
        return False
    if not hmac.compare_digest(_sign(payload), signature):
        return False
    bits = payload.split("|")
    if len(bits) != 2 or bits[0] != "owner":
        return False
    try:
        expires = int(bits[1])
    except ValueError:
        return False
    try:
        current = int(_now() if now is None else now)
    except (TypeError, ValueError, OverflowError):
        return False
    return expires > current
