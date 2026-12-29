"""Startup checks for host settings, with one plain error line and no values.

The app reads settings once at import, before uvicorn binds a port. Missing
required settings, values that cannot work, and hostile control text stop
start-up with one Error line naming only the setting. Optional settings that
are absent keep their documented reduced mode: no owner token turns the owner
page off, and no base URL uses the request address.
"""
from __future__ import annotations

import os
import stat
from urllib.parse import urlsplit

import psycopg

from app import audit, emailer, owner

REQUIRED_SETTINGS = (
    "DATABASE_URL",
    "VACUA_EMAIL_SENDER",
    "RESEND_API_KEY",
    "VACUA_SECRET_KEY",
)

# CI checks match this fixed all-caps marker, never the human Error sentence.
SETTING_ERROR_MARKER = "STARTUP SETTING ERROR"

MAX_ENV_LENGTHS = {
    "DATABASE_URL": 2048,
    "VACUA_SECRET_KEY": 4096,
    "VACUA_EMAIL_SENDER": 254,
    "RESEND_API_KEY": 512,
    "VACUA_BASE_URL": 2048,
    "VACUA_OWNER_TOKEN": 4096,
    "VACUA_EMAIL_PROVIDER": 64,
    "VACUA_REQUEST_EMAIL": 254,
    "VACUA_EMAIL_LOG": 4096,
    "VACUA_TRUSTED_PROXY": 128,
    "VACUA_FORM_HOURLY_LIMIT": 64,
    "VACUA_FORM_DAILY_LIMIT": 64,
    "VACUA_MAIL_HOURLY_LIMIT": 64,
    "VACUA_FORM_MIN_SECONDS": 64,
    "VACUA_INTAKE_URL": 2048,
    "VACUA_INTAKE_TOKEN": 4096,
    "VACUA_INTAKE_REPO": 512,
    "VACUA_PAYPAL_LINK": 500,
    "VACUA_SQUARE_LINK": 500,
}

# All known keys are checked for hostile text, but only the values below have
# a rule beyond their text and length.
KNOWN_KEYS = tuple(MAX_ENV_LENGTHS)


def _source(env=None):
    return os.environ if env is None else env


def _raw(env, key):
    return env.get(key, "")


def _text_problem(value, max_length: int) -> bool:
    if not isinstance(value, str):
        return True
    if len(value) > max_length:
        return True
    for char in value:
        code = ord(char)
        if code == 0 or 0xD800 <= code <= 0xDFFF:
            return True
        if code < 32 or code == 127:
            return True
        if code in (0x85, 0x2028, 0x2029):
            return True
    return False


def _directory_writable(path: str) -> bool:
    try:
        info = os.stat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    if not (info.st_mode & 0o222):
        return False
    return os.access(path, os.W_OK | os.X_OK)


def _file_writable(path: str, mode: int) -> bool:
    if not stat.S_ISREG(mode):
        return False
    if not (mode & 0o222):
        return False
    return os.access(path, os.W_OK)


def _valid_sqlite_path(value: str) -> bool:
    target = value[len("sqlite://") :]
    if target in (":memory:", "/:memory:"):
        return True
    while target.startswith("//"):
        target = target[1:]
    if not target or "\x00" in target:
        return False
    raw = target.replace("\\", "/")
    if any(part == ".." for part in raw.split("/")):
        return False
    try:
        absolute = os.path.abspath(target)
    except (OSError, ValueError):
        return False
    current = absolute
    while True:
        try:
            if os.path.islink(current):
                return False
        except OSError:
            return False
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    parent = os.path.dirname(absolute)
    if not parent or not _directory_writable(parent):
        return False
    try:
        info = os.lstat(absolute)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return _file_writable(absolute, info.st_mode)


def _valid_postgres_url(value: str) -> bool:
    if not (
        value.startswith("postgresql://") or value.startswith("postgres://")
    ):
        return False
    if any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
        parsed = psycopg.conninfo.conninfo_to_dict(value)
    except Exception:
        return False
    if parts.scheme not in ("postgres", "postgresql"):
        return False
    if not parts.hostname:
        return False
    if parts.port is not None and parts.port <= 0:
        return False
    return isinstance(parsed, dict)


def _valid_database_url(value: str) -> bool:
    if value.startswith("sqlite://"):
        return _valid_sqlite_path(value)
    return _valid_postgres_url(value)


def _valid_base_url(value: str) -> bool:
    if any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    if not parts.hostname or parts.username is not None or parts.password is not None:
        return False
    if parts.query or parts.fragment:
        return False
    return parts.path in ("", "/")


def _valid_payment_link(value: str) -> bool:
    if any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    if parts.scheme.lower() != "https":
        return False
    if not parts.hostname or parts.username is not None or parts.password is not None:
        return False
    return True


def _invalid_settings(env) -> list[str]:
    invalid: list[str] = []
    for key in KNOWN_KEYS:
        value = _raw(env, key)
        if value is None or value == "":
            continue
        if _text_problem(value, MAX_ENV_LENGTHS[key]):
            invalid.append(key)
            continue
        text = value.strip()
        if not text:
            continue
        if key == "DATABASE_URL" and not _valid_database_url(text):
            invalid.append(key)
        elif key == "VACUA_BASE_URL" and not _valid_base_url(text):
            invalid.append(key)
        elif key == "VACUA_INTAKE_URL" and not audit.valid_url(text):
            invalid.append(key)
        elif key in ("VACUA_PAYPAL_LINK", "VACUA_SQUARE_LINK"):
            if not _valid_payment_link(text):
                invalid.append(key)
        elif key == "VACUA_OWNER_TOKEN":
            if (
                len(text) < owner.TOKEN_MIN_LENGTH
                or len(text) > owner.MAX_TOKEN_LENGTH
                or not text.isascii()
            ):
                invalid.append(key)
        elif key == "VACUA_REQUEST_EMAIL":
            if not emailer._valid_address(text, emailer.MAX_RECIPIENT_LENGTH):
                invalid.append(key)
    return invalid


def missing_settings(env=None, required=REQUIRED_SETTINGS) -> list[str]:
    """Names of required settings that are missing or fail their own rule."""
    source = _source(env)
    missing = []
    for name in required:
        value = _raw(source, name)
        if not isinstance(value, str) or not value.strip():
            missing.append(name)
    if "VACUA_SECRET_KEY" not in missing:
        value = _raw(source, "VACUA_SECRET_KEY")
        if not isinstance(value, str) or len(value.strip()) < 16:
            missing.append("VACUA_SECRET_KEY")

    provider_raw = _raw(source, "VACUA_EMAIL_PROVIDER")
    provider = (
        provider_raw.strip() if isinstance(provider_raw, str) else ""
    ) or "resend"
    sender_raw = _raw(source, "VACUA_EMAIL_SENDER")
    sender = sender_raw.strip() if isinstance(sender_raw, str) else ""
    key_raw = _raw(source, "RESEND_API_KEY")
    key = key_raw.strip() if isinstance(key_raw, str) else ""
    mail_missing = []
    if provider not in emailer.SENDERS:
        mail_missing.append("VACUA_EMAIL_PROVIDER")
    if not emailer._valid_sender(sender):
        mail_missing.append("VACUA_EMAIL_SENDER")
    if provider != "log":
        if not emailer._valid_key(key):
            mail_missing.append("RESEND_API_KEY")
    elif key and not emailer._valid_key(key):
        mail_missing.append("RESEND_API_KEY")
    for name in mail_missing:
        if name not in missing:
            missing.append(name)
    return missing


def settings_error(env=None, required=REQUIRED_SETTINGS) -> str | None:
    """Return one plain Error line, or None when start-up can continue."""
    source = _source(env)
    invalid = _invalid_settings(source)
    if invalid:
        if len(invalid) == 1:
            return "Error: invalid setting: %s" % invalid[0]
        return "Error: invalid settings: %s" % ", ".join(invalid)
    missing = missing_settings(source, required)
    if missing:
        if len(missing) == 1:
            return "Error: missing required setting: %s" % missing[0]
        return "Error: missing required settings: %s" % ", ".join(missing)
    return None
