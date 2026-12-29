"""Signed, expiring links that confirm one address. No third-party package.

A confirm link is ``<base>/confirm?token=<token>``. The token holds the
address, the expiry time and a signature over both, keyed by
``VACUA_SECRET_KEY``. Change one character of the token and the signature
fails, so a guessed link cannot confirm any address.

The signing key never leaves the server. If it is missing, ``configured()`` is
False: the app does not make links, and the page says the mail is not
connected.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets
import time

PURPOSE = "confirm"
TTL_SECONDS = 48 * 3600
LEAVE_TOKEN_BYTES = 32
STATUS_KEY_BYTES = 32
MAX_TOKEN_LENGTH = 4096


class BadToken(Exception):
    """The token is not one this app signed."""


class ExpiredToken(Exception):
    """The token is ours, but it is out of date."""


def secret() -> bytes:
    return os.environ.get("VACUA_SECRET_KEY", "").strip().encode()


def configured() -> bool:
    """True only when the signing key is long enough to be worth using."""
    return len(secret()) >= 16


def _sign(payload: str) -> str:
    return hmac.new(secret(), payload.encode(), hashlib.sha256).hexdigest()


def make(email: str, now: float | None = None, ttl: int = TTL_SECONDS) -> str:
    """Return one signed token for this address."""
    stamp = int(time.time() if now is None else now)
    payload = "%s|%s|%d" % (PURPOSE, email, stamp + int(ttl))
    raw = payload + "|" + _sign(payload)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def parse(token: str, now: float | None = None) -> tuple[str, int]:
    """Return ``(email, expires)``. Raise BadToken or ExpiredToken."""
    if not configured():
        raise BadToken("no signing key")
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        raise BadToken("not a token")
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.b64decode(
            padded.encode("ascii"), altchars=b"-_", validate=True
        ).decode("ascii")
    except (ValueError, UnicodeError, binascii.Error):
        raise BadToken("not a token") from None
    payload, _, signature = raw.rpartition("|")
    if not payload or not signature:
        raise BadToken("no signature")
    if not hmac.compare_digest(_sign(payload), signature):
        raise BadToken("bad signature")
    bits = payload.split("|")
    if len(bits) < 3 or bits[0] != PURPOSE:
        raise BadToken("not a confirm token")
    email = "|".join(bits[1:-1])
    if not email:
        raise BadToken("not a confirm token")
    try:
        expires = int(bits[-1])
    except ValueError:
        raise BadToken("bad expiry") from None
    if expires <= int(time.time() if now is None else now):
        raise ExpiredToken("out of date")
    return email, expires


def make_leave_token() -> str:
    """Return one long random token for a removal link."""
    return secrets.token_urlsafe(LEAVE_TOKEN_BYTES)


def make_status_key() -> str:
    """Return one long random key for a private audit status page."""
    return secrets.token_urlsafe(STATUS_KEY_BYTES)


def make_signed(purpose: str, value: str, ttl: int = TTL_SECONDS, now=None) -> str:
    """Return one signed, expiring token for any purpose and value."""
    if not isinstance(purpose, str) or not purpose:
        raise BadToken("bad purpose")
    if not isinstance(value, str):
        raise BadToken("bad value")
    stamp = int(time.time() if now is None else now)
    payload = "%s|%s|%d" % (purpose, value, stamp + int(ttl))
    raw = payload + "|" + _sign(payload)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def parse_signed(token: str, purpose: str, now=None) -> tuple[str, int]:
    """Return (value, expires). Raise BadToken or ExpiredToken."""
    if not configured():
        raise BadToken("no signing key")
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        raise BadToken("not a token")
    if not isinstance(purpose, str) or not purpose:
        raise BadToken("bad purpose")
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.b64decode(
            padded.encode("ascii"), altchars=b"-_", validate=True
        ).decode("ascii")
    except (ValueError, UnicodeError, binascii.Error):
        raise BadToken("not a token") from None
    payload, _, signature = raw.rpartition("|")
    if not payload or not signature:
        raise BadToken("no signature")
    if not hmac.compare_digest(_sign(payload), signature):
        raise BadToken("bad signature")
    bits = payload.split("|")
    if len(bits) < 3 or bits[0] != purpose:
        raise BadToken("not a %s token" % purpose)
    value = "|".join(bits[1:-1])
    if not value:
        raise BadToken("not a %s token" % purpose)
    try:
        expires = int(bits[-1])
    except ValueError:
        raise BadToken("bad expiry") from None
    if expires <= int(time.time() if now is None else now):
        raise ExpiredToken("out of date")
    return value, expires


def make_approval_token(value: str, ttl: int = TTL_SECONDS, now=None) -> str:
    return make_signed("approval", value, ttl, now)


def parse_approval_token(token: str, now=None) -> tuple[str, int]:
    return parse_signed(token, "approval", now)


def make_reset_token(value: str, ttl: int = TTL_SECONDS, now=None) -> str:
    return make_signed("reset", value, ttl, now)


def parse_reset_token(token: str, now=None) -> tuple[str, int]:
    return parse_signed(token, "reset", now)


def make_request_token(value: str, ttl: int = TTL_SECONDS, now=None) -> str:
    return make_signed("request", value, ttl, now)


def parse_request_token(token: str, now=None) -> tuple[str, int]:
    return parse_signed(token, "request", now)


def fingerprint(token: str) -> str:
    """What the database stores: a hash, not the token itself."""
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_LENGTH:
        return ""
    try:
        raw = token.encode("utf-8")
    except Exception:
        return ""
    return hashlib.sha256(raw).hexdigest()
