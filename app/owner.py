"""Private owner page access: one long token from the environment."""
from __future__ import annotations

import hmac
import os

TOKEN_MIN_LENGTH = 32
COOKIE_NAME = "vacua_owner"
COOKIE_MAX_AGE = 30 * 24 * 60 * 60
MAX_ROWS = 100

DONE_LINES = {
    "handled": "Request marked handled.",
    "note": "Note saved.",
}


def token() -> str:
    """Return the owner token only when it is long enough to use."""
    value = os.environ.get("VACUA_OWNER_TOKEN", "").strip()
    return value if len(value) >= TOKEN_MIN_LENGTH else ""


def configured() -> bool:
    return bool(token())


def authorized(supplied: str) -> bool:
    expected = token()
    if not expected or not supplied:
        return False
    return hmac.compare_digest(expected, supplied)
