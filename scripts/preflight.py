#!/usr/bin/env python3
"""Check the server settings before launch.

Run with:

    python scripts/preflight.py

The script reads the environment, prints one plain line per setting, and
checks the database connection. It never prints a setting value. It exits
non-zero when a required setting is missing, a set value fails its rule, or
the database does not answer.
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import emailer, security, store

import launch_files

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
DATABASE_PREFIXES = ("postgresql://", "postgres://", "sqlite://")
SECRET_KEY_MIN_LENGTH = 16
OWNER_TOKEN_MIN_LENGTH = 32


@dataclass(frozen=True)
class SettingRule:
    key: str
    required: bool
    rule: str
    accepts: Callable[[str], bool]


def _is_email(value: str) -> bool:
    return bool(EMAIL_RE.match(value))


def _is_database_url(value: str) -> bool:
    return any(
        value.startswith(prefix) and len(value) > len(prefix)
        for prefix in DATABASE_PREFIXES
    )


def _is_provider(value: str) -> bool:
    return value in emailer.SENDERS


def _is_base_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    if not parts.hostname or parts.username or parts.password:
        return False
    if parts.query or parts.fragment:
        return False
    return parts.path in ("", "/")


def _is_trusted_proxy(value: str) -> bool:
    try:
        security.parse_trusted_proxy(value)
    except ValueError:
        return False
    return True


def _is_positive_whole_number(value: str) -> bool:
    return value.isdigit() and int(value) > 0


def _is_text(value: str) -> bool:
    return bool(value)


def _is_placeholder(value: str) -> bool:
    lower = value.strip().lower()
    if not lower:
        return False
    if lower in {
        "changeme",
        "change-me",
        "change_me",
        "placeholder",
        "replace-me",
        "replace_me",
        "replaceme",
        "todo",
        "fixme",
        "not-set",
        "not_set",
        "unset",
        "none",
        "null",
        "n/a",
        "...",
        "xxx",
    }:
        return True
    if lower.startswith("<") and lower.endswith(">"):
        return True
    if lower.startswith("[") and lower.endswith("]"):
        return True
    for marker in (
        "changeme",
        "change-me",
        "change_me",
        "placeholder",
        "replace-me",
        "replace_me",
        "replaceme",
        "replace-with",
        "replace_with",
        "fill-me",
        "fill_me",
        "set-me",
        "set_me",
        "your-secret",
        "your-key",
        "your-token",
        "your-password",
        "your-domain",
    ):
        if marker in lower:
            return True
    if set(lower) <= {"x", "*", ".", "_", "-"}:
        return True
    if lower in {
        "you@example.com",
        "your@example.com",
        "name@example.com",
        "email@example.com",
        "user@example.com",
    }:
        return True
    return False


def _is_placeholder_database(value: str) -> bool:
    lower = value.strip().lower()
    return any(
        marker in lower
        for marker in (
            "://user:password@",
            "://username:password@",
            "://user:pass@",
            "://username:pass@",
        )
    )


SETTINGS = (
    SettingRule(
        "DATABASE_URL",
        True,
        "Postgres or SQLite address",
        _is_database_url,
    ),
    SettingRule(
        "VACUA_SECRET_KEY",
        True,
        "16 or more characters",
        lambda value: len(value) >= SECRET_KEY_MIN_LENGTH,
    ),
    SettingRule(
        "VACUA_EMAIL_SENDER",
        True,
        "email address",
        _is_email,
    ),
    SettingRule(
        "RESEND_API_KEY",
        True,
        "mail provider key, not empty",
        _is_text,
    ),
    SettingRule(
        "VACUA_EMAIL_PROVIDER",
        False,
        "resend or log",
        _is_provider,
    ),
    SettingRule(
        "VACUA_BASE_URL",
        False,
        "http:// or https:// address with a host, no path or query",
        _is_base_url,
    ),
    SettingRule(
        "VACUA_REQUEST_EMAIL",
        False,
        "email address",
        _is_email,
    ),
    SettingRule(
        "VACUA_OWNER_TOKEN",
        True,
        "32 or more characters",
        lambda value: len(value) >= OWNER_TOKEN_MIN_LENGTH,
    ),
    SettingRule(
        "VACUA_TRUSTED_PROXY",
        False,
        "yes, no, or a proxy address",
        _is_trusted_proxy,
    ),
    SettingRule(
        "VACUA_EMAIL_LOG",
        False,
        "file path for logged mail",
        _is_text,
    ),
    SettingRule(
        "VACUA_FORM_HOURLY_LIMIT",
        False,
        "positive whole number",
        _is_positive_whole_number,
    ),
    SettingRule(
        "VACUA_FORM_DAILY_LIMIT",
        False,
        "positive whole number",
        _is_positive_whole_number,
    ),
    SettingRule(
        "VACUA_MAIL_HOURLY_LIMIT",
        False,
        "positive whole number",
        _is_positive_whole_number,
    ),
    SettingRule(
        "VACUA_FORM_MIN_SECONDS",
        False,
        "positive whole number",
        _is_positive_whole_number,
    ),
)


def _value(env, key: str) -> str:
    raw = env.get(key, "")
    if not isinstance(raw, str):
        raw = "" if raw is None else str(raw)
    return raw.strip()


def check_settings(env=None) -> tuple[list[str], list[str]]:
    """Return the setting lines and the keys that failed a rule or are required."""
    source = os.environ if env is None else env
    lines: list[str] = []
    failed: list[str] = []
    for setting in SETTINGS:
        value = _value(source, setting.key)
        if not value:
            lines.append("%s: missing" % setting.key)
            if setting.required:
                failed.append(setting.key)
            continue
        if _is_placeholder(value) or (
            setting.key == "DATABASE_URL" and _is_placeholder_database(value)
        ):
            lines.append(
                "%s: set, placeholder value, %s" % (setting.key, setting.rule)
            )
            failed.append(setting.key)
            continue
        if setting.accepts(value):
            lines.append("%s: set, %s" % (setting.key, setting.rule))
        else:
            lines.append(
                "%s: set, fails rule, %s" % (setting.key, setting.rule)
            )
            failed.append(setting.key)
    return lines, failed


def _ping_database(url: str) -> bool:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        if store._is_sqlite():
            target = store._sqlite_target()
            if target == ":memory:":
                return bool(store.ping())
            path = Path(target)
            try:
                if path.is_symlink():
                    return False
                if not path.exists():
                    return path.parent.is_dir()
                if not path.is_file() or path.stat().st_size <= 0:
                    return False
                conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
                try:
                    row = conn.execute("select 1").fetchone()
                finally:
                    conn.close()
                return row is not None
            except (OSError, sqlite3.Error):
                return False
        return bool(store.ping())
    except Exception:
        return False
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def check_database(env=None, ping=None) -> tuple[str, bool]:
    """Return one plain database line and whether the check passed."""
    source = os.environ if env is None else env
    url = _value(source, "DATABASE_URL")
    if not url:
        return (
            "Database connection: not checked, DATABASE_URL is missing",
            False,
        )
    if _is_placeholder(url) or _is_placeholder_database(url):
        return (
            "Database connection: not checked, DATABASE_URL is a placeholder",
            False,
        )
    if not _is_database_url(url):
        return (
            "Database connection: not checked, DATABASE_URL fails its rule",
            False,
        )
    probe = _ping_database if ping is None else ping
    try:
        ok = bool(probe(url))
    except Exception:
        ok = False
    return ("Database connection: %s" % ("ok" if ok else "failed"), ok)


def run(env=None, out=print, ping=None) -> int:
    lines, failed = check_settings(env)
    for line in lines:
        out(line)
    database_line, database_ok = check_database(env, ping=ping)
    out(database_line)
    return 1 if failed or not database_ok else 0


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: preflight takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())
