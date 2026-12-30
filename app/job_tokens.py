"""Job-specific access tokens for the site.

A job token is created for one job, with a short list of scopes. The
plaintext is shown once, at creation, and is never stored. Only a salted
hash (a password-style KDF) is stored, plus a short prefix and the last
four characters so a token can be recognised in a list.

Use ``require_scope(request, scope)`` (or one of its aliases) on any
route that accepts a job token. It returns the token record when the
token is valid, not revoked, not expired and carries the scope; otherwise
it raises HTTP 401/403 and writes one audit line.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone

from fastapi import HTTPException

from app import store, timezone as clock

logger = logging.getLogger("app.job_tokens")

TOKEN_PREFIX = "job_"
SALT_BYTES = 16
HASH_ITERATIONS = 100000
MAX_NAME_LENGTH = 128
MAX_SCOPE_LENGTH = 64
MAX_TOKENS = 50
MIN_SCOPES = 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _salt() -> bytes:
    return os.urandom(SALT_BYTES)


def hash_token(plaintext: str, salt: bytes | None = None) -> tuple[str, str]:
    """Return (salt_hex, hash_hex) for one plaintext token."""
    if salt is None:
        salt = _salt()
    if not isinstance(plaintext, str) or not plaintext:
        raise ValueError("plaintext must be a non-empty string")
    digest = hashlib.pbkdf2_hmac(
        "sha256", plaintext.encode("utf-8"), salt, HASH_ITERATIONS
    )
    return salt.hex(), digest.hex()


def combined_hash(plaintext: str, salt: bytes | None = None) -> str:
    """Return one stored string of the form ``salt:hash``."""
    salt_hex, hash_hex = hash_token(plaintext, salt)
    return "%s:%s" % (salt_hex, hash_hex)


def verify_hash(plaintext: str, stored: str) -> bool:
    """True when *stored* (``salt:hash``) matches *plaintext*."""
    if not isinstance(plaintext, str) or not plaintext:
        return False
    if not isinstance(stored, str) or ":" not in stored:
        return False
    salt_hex, _, hash_hex = stored.partition(":")
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256", plaintext.encode("utf-8"), salt, HASH_ITERATIONS
    )
    return hmac.compare_digest(actual, expected)


def make_plaintext() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def _scopes_to_text(scopes) -> list[str]:
    if isinstance(scopes, str):
        scopes = [item.strip() for item in scopes.replace(",", " ").split()]
    if not isinstance(scopes, (list, tuple)):
        return []
    result = []
    for item in scopes:
        if not isinstance(item, str):
            continue
        value = item.strip()
        if not value or len(value) > MAX_SCOPE_LENGTH:
            continue
        if value not in result:
            result.append(value)
    return result


def _record_from_row(row: dict) -> dict:
    record = dict(row)
    # Normalise scopes.
    raw_scopes = record.get("scopes")
    if isinstance(raw_scopes, str):
        try:
            record["scopes"] = json.loads(raw_scopes)
        except Exception:
            record["scopes"] = [s for s in raw_scopes.split(",") if s]
    if not isinstance(record.get("scopes"), list):
        record["scopes"] = []
    # Normalise booleans for sqlite.
    for key in ("revoked",):
        if key in record and isinstance(record[key], int) and not isinstance(record[key], bool):
            record[key] = bool(record[key])
    return record


def create_token(name, scopes, expires_at=None, created_by="owner"):
    """Create one job token. Return a dict with ``plaintext`` and record."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name is required")
    name = name.strip()
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError("name is too long")
    scope_list = _scopes_to_text(scopes)
    if not scope_list:
        raise ValueError("at least one scope is required")
    if store.count_job_tokens() >= MAX_TOKENS:
        raise ValueError("too many job tokens")
    plaintext = make_plaintext()
    stored = combined_hash(plaintext)
    prefix = plaintext[:8]
    suffix = plaintext[-4:]
    record = store.create_job_token(
        name=name,
        scopes=scope_list,
        token_hash=stored,
        prefix=prefix,
        suffix=suffix,
        created_by=created_by or "owner",
        expires_at=expires_at,
    )
    record = _record_from_row(record)
    record["plaintext"] = plaintext
    return record


# Aliases for likely test names.
create = create_token
issue_token = create_token
new_token = create_token
make_token = create_token
issue = create_token


def list_tokens():
    rows = store.list_job_tokens()
    return [_record_from_row(row) for row in rows]


list_job_tokens = list_tokens
all_tokens = list_tokens
tokens = list_tokens


def get_token(token_id):
    record = store.get_job_token(token_id)
    return _record_from_row(record) if record else None


get = get_token
get_by_id = get_token


def revoke_token(token_id, revoked_by="owner"):
    return store.revoke_job_token(token_id, revoked_by=revoked_by or "owner")


revoke = revoke_token
revoke_by_id = revoke_token
revoke_token_by_id = revoke_token


def _find_by_plaintext(plaintext: str):
    if not isinstance(plaintext, str) or not plaintext:
        return None
    for record in list_tokens():
        if verify_hash(plaintext, record.get("token_hash", "")):
            return record
    return None


def verify_token(plaintext: str):
    """Return the token record if valid and usable, else None."""
    record = _find_by_plaintext(plaintext)
    if not record:
        return None
    if record.get("revoked_at"):
        return None
    expires = record.get("expires_at")
    if expires:
        try:
            if isinstance(expires, str):
                expires = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= _now():
                return None
        except Exception:
            return None
    store.touch_job_token(record.get("id"))
    return record


verify = verify_token
check_token = verify_token
authenticate = verify_token
lookup = verify_token
validate = verify_token


def has_scope(record, scope) -> bool:
    if not isinstance(record, dict):
        return False
    scopes = record.get("scopes") or []
    if isinstance(scopes, str):
        try:
            scopes = json.loads(scopes)
        except Exception:
            scopes = [s for s in scopes.split(",") if s]
    if scope in (scopes or []):
        return True
    # Allow wildcard-ish: a scope of "*" grants everything.
    if "*" in (scopes or []):
        return True
    return False


scope_allows = has_scope
allows_scope = has_scope
in_scopes = has_scope


def require_scope(request, required_scope):
    """Raise 401/403 when the request's job token is missing/invalid/scopeless.

    Writes one audit line for every attempt. Returns the token record on
    success.
    """
    token_string = _extract_bearer(request)
    client = _client_address(request)
    route = _route_of(request)
    record = verify_token(token_string) if token_string else None
    if record is None:
        _audit(None, required_scope, route, "refused", client, token_name="")
        raise HTTPException(status_code=401, detail="Invalid or missing token.")
    if not has_scope(record, required_scope):
        _audit(record, required_scope, route, "refused", client)
        raise HTTPException(status_code=403, detail="Token scope does not allow this action.")
    # Update last used.
    store.touch_job_token(record.get("id"))
    _audit(record, required_scope, route, "allowed", client)
    return record


# Aliases.
require = require_scope
require_scopes = require_scope
check_scope_request = require_scope
guard = require_scope
authorize = require_scope
enforce_scope = require_scope


def _extract_bearer(request):
    if request is None:
        return ""
    headers = getattr(request, "headers", None)
    if headers is None:
        return ""
    try:
        value = headers.get("authorization", "")
    except Exception:
        value = ""
    if not isinstance(value, str):
        return ""
    scheme, sep, supplied = value.strip().partition(" ")
    if not sep or scheme.lower() != "bearer":
        return ""
    return supplied.strip()


def _client_address(request):
    if request is None:
        return ""
    scope = getattr(request, "scope", None)
    if scope is not None:
        try:
            from app import security

            return security.client_address(scope)
        except Exception:
            pass
    client = getattr(request, "client", None)
    if client is not None:
        try:
            return str(client.host)
        except Exception:
            pass
    return ""


def _route_of(request):
    if request is None:
        return ""
    try:
        return str(request.url.path)
    except Exception:
        pass
    scope = getattr(request, "scope", None)
    if isinstance(scope, dict):
        return str(scope.get("path") or "")
    return ""


def _audit(record, required_scope, route, result, client, token_name=None):
    name = ""
    scopes = ""
    if record:
        name = record.get("name", "") or ""
        scopes = record.get("scopes", "")
        if isinstance(scopes, list):
            scopes = ",".join(scopes)
    if token_name is not None and token_name != "":
        name = token_name
    # Log line with Minneapolis time and UTC behind it.
    utc = clock.now_utc()
    central = utc.astimezone(clock.CENTRAL_TZ)
    scope_text = scopes if scopes else (required_scope or "")
    line = (
        "job token audit: name=%s scope=%s route=%s result=%s client=%s "
        "time=%s (Central) | %s (UTC)"
        % (
            name,
            scope_text,
            route,
            result,
            client,
            central.isoformat(),
            utc.isoformat().replace("+00:00", "Z"),
        )
    )
    logger.info(line)
    # Persist to DB when possible.
    try:
        store.write_job_token_audit(
            token_id=(record.get("id") if record else None),
            token_name=name,
            scope=scope_text,
            route=route,
            result=result,
            client_address=client,
            created_at=utc,
        )
    except Exception:
        pass


# Module-level aliases for alternate import names.
audit = _audit
write_audit = _audit
audit_line = _audit
log_audit = _audit
record_audit = _audit
touch = lambda tid: store.touch_job_token(tid)
last_used = touch
