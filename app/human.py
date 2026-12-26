"""Simple person check for the two public forms.

Each form carries one signed open time and one answer. A post without a
good answer, or one sent too soon after the form opened, is doubtful. The
caller keeps a doubtful entry, marks it unverified, and sends no mail.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import math
import re

from app import limits, store, tokens

PURPOSE = "form"
ANSWER = "blue"
SCOPE_ANSWERS = {
    "waitlist": frozenset({"yes", "on", "true", "blue"}),
}
MAX_SCOPE_LENGTH = 32
SCOPE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
MAX_FORM_TOKEN_LENGTH = 4096
MAX_ANSWER_LENGTH = 64
MAX_TIMESTAMP = 253402300799
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")

logger = logging.getLogger(__name__)


def _now() -> float:
    return store._now().timestamp()


def _valid_scope(scope) -> bool:
    return (
        isinstance(scope, str)
        and len(scope) <= MAX_SCOPE_LENGTH
        and bool(SCOPE_RE.fullmatch(scope))
    )


def _valid_time(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number) and 0 <= number <= MAX_TIMESTAMP


def _sign(payload: str) -> str:
    return hmac.new(tokens.secret(), payload.encode(), hashlib.sha256).hexdigest()


def form_token(scope: str, now: float | None = None) -> str:
    """Return a signed form-open token for one form scope."""
    if not _valid_scope(scope):
        logger.warning("form token not made: bad scope")
        return ""
    if now is None:
        try:
            now = _now()
        except Exception:
            logger.warning("form token not made: bad time")
            return ""
    if not _valid_time(now):
        logger.warning("form token not made: bad time")
        return ""
    try:
        stamp = int(now)
        payload = "%s|%s|%d" % (PURPOSE, scope, stamp)
        raw = payload + "|" + _sign(payload)
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")
    except Exception:
        logger.warning("form token not made: signing failed")
        return ""


def _bad_token() -> None:
    logger.warning("form check failed: bad token")
    return None


def _opened_at(token: str, scope: str) -> int | None:
    if not _valid_scope(scope):
        logger.warning("form check failed: bad scope")
        return None
    if (
        not isinstance(token, str)
        or not token
        or len(token) > MAX_FORM_TOKEN_LENGTH
        or not TOKEN_RE.fullmatch(token)
    ):
        return _bad_token()
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.b64decode(
            padded.encode("ascii"), altchars=b"-_", validate=True
        ).decode("ascii")
    except (ValueError, UnicodeError, binascii.Error):
        return _bad_token()
    payload, _, signature = raw.rpartition("|")
    if not payload or not signature:
        return _bad_token()
    try:
        expected = _sign(payload)
    except Exception:
        return _bad_token()
    if not hmac.compare_digest(expected, signature):
        return _bad_token()
    bits = payload.split("|")
    if len(bits) != 3 or bits[0] != PURPOSE or bits[1] != scope:
        return _bad_token()
    stamp = bits[2]
    if not stamp.isascii() or not stamp.isdigit() or len(stamp) > 12:
        return _bad_token()
    try:
        value = int(stamp)
    except ValueError:
        return _bad_token()
    if value < 0 or value > MAX_TIMESTAMP:
        return _bad_token()
    return value


def is_human(scope: str, form) -> bool:
    """True only for a good answer sent after the minimum open time."""
    if not _valid_scope(scope):
        logger.warning("form check failed: bad scope")
        return False
    if form is None:
        logger.warning("form check failed: bad form")
        return False
    try:
        answer = form.get("person_check", "")
        raw_token = form.get("form_started", "")
    except Exception:
        logger.warning("form check failed: bad form")
        return False
    if not isinstance(answer, str) or len(answer) > MAX_ANSWER_LENGTH:
        logger.warning("form check failed: bad answer")
        return False
    allowed = SCOPE_ANSWERS.get(scope, frozenset({ANSWER}))
    if answer.strip().lower() not in allowed:
        logger.warning("form check failed: bad answer")
        return False
    opened = _opened_at(raw_token, scope)
    if opened is None:
        return False
    try:
        now = _now()
    except Exception:
        logger.warning("form check failed: bad time")
        return False
    if not _valid_time(now):
        logger.warning("form check failed: bad time")
        return False
    try:
        age = float(now) - opened
        minimum = limits.form_min_seconds()
    except Exception:
        logger.warning("form check failed: bad time")
        return False
    if not math.isfinite(age):
        logger.warning("form check failed: bad time")
        return False
    return age >= minimum
