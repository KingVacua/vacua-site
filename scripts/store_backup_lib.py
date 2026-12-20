"""Shared helpers for JSON backups of the site store.

Only stored rows are copied. Secret or token-only data is left out:
waitlist token columns and the service request status key hash are not read,
and the token-only leave_tokens table is not copied. The backup format has
schema version 1.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sqlite3
import stat
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import store

SCHEMA_VERSION = 1
MAX_BACKUP_BYTES = 10 * 1024 * 1024
MAX_STORE_BYTES = 10 * 1024 * 1024
SQLITE_HEADER = b"SQLite format 3\x00"

BACKUP_TABLES = (
    "waitlist",
    "service_requests",
    "confirmation_mails",
    "request_mails",
    "signup_attempts",
    "request_attempts",
    "address_attempts",
    "form_refusals",
    "mail_sends",
    "audit_runner_state",
)

SKIPPED_TABLES = ("leave_tokens",)
ALL_TABLES = BACKUP_TABLES + SKIPPED_TABLES

SECRET_COLUMNS = frozenset(
    {
        ("waitlist", "token_hash"),
        ("waitlist", "token_expires_at"),
        ("waitlist", "token_sent_at"),
        ("service_requests", "status_key_hash"),
    }
)

SERIAL_COLUMNS = {
    "waitlist": "id",
    "service_requests": "id",
    "form_refusals": "id",
    "mail_sends": "id",
}


class StoreRefusal(Exception):
    """A plain refusal that is safe to show to the user."""


class BackupFormatError(Exception):
    """A plain refusal for a bad backup file."""


class BadArguments(Exception):
    """A plain refusal for bad command line arguments."""


class PlainArgumentParser(argparse.ArgumentParser):
    """Argument parser that never prints usage or raw argument values."""

    def error(self, message):
        if "the following arguments are required" in message:
            raise BadArguments("a path is required.")
        raise BadArguments("bad arguments.")


def document_checksum(schema_version: int, created_at: str, tables) -> str:
    """Return the checksum for the backup document fields."""
    payload = {
        "schema_version": schema_version,
        "created_at": created_at,
        "tables": tables,
    }
    raw = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_checksum_format(document: dict) -> None:
    checksum = document.get("checksum")
    if (
        not isinstance(checksum, str)
        or len(checksum) != 64
        or any(char not in "0123456789abcdef" for char in checksum)
    ):
        raise BackupFormatError("the backup file has a missing or bad checksum.")


def verify_checksum(document: dict) -> None:
    validate_checksum_format(document)
    expected = document_checksum(
        document.get("schema_version"),
        document.get("created_at"),
        document.get("tables"),
    )
    if not hmac.compare_digest(document["checksum"], expected):
        raise BackupFormatError("the backup file checksum does not match.")


def unsafe_path_reason(path_text: str, label: str) -> str | None:
    """Return a plain refusal when a path is a symlink or uses '..'."""
    raw = Path(path_text).expanduser()
    if any(part == ".." for part in raw.parts):
        return "Refused: the %s path is outside the allowed folder." % label
    try:
        absolute = Path(os.path.abspath(str(raw)))
    except OSError:
        return "Refused: the %s path is not valid." % label
    for part in (absolute, *absolute.parents):
        try:
            if part.is_symlink():
                return "Refused: the %s path is a symlink." % label
        except OSError:
            return "Refused: the %s path is not safe." % label
    return None


def _require_store() -> None:
    if not store.enabled():
        raise StoreRefusal("DATABASE_URL is not set, so the store cannot be read.")


def _sqlite_file_path() -> Path | None:
    target = store._sqlite_target()
    if target == ":memory:":
        return None
    return Path(target)


def _store_file_problem(path: Path, allow_missing: bool) -> None:
    raw = str(path)
    if any(part == ".." for part in path.parts):
        raise StoreRefusal("the store file path is outside the allowed folder.")
    if any(part == ".." for part in raw.replace("\\", "/").split("/")):
        raise StoreRefusal("the store file path is outside the allowed folder.")
    try:
        absolute = Path(os.path.abspath(raw))
    except OSError:
        raise StoreRefusal("could not read the store.") from None
    for part in (absolute, *absolute.parents):
        try:
            if part.is_symlink():
                raise StoreRefusal("the store file is a symlink.")
        except OSError:
            raise StoreRefusal("could not read the store.") from None
    try:
        info = absolute.lstat()
    except FileNotFoundError:
        if allow_missing:
            return
        raise StoreRefusal("could not read the store.") from None
    except OSError:
        raise StoreRefusal("could not read the store.") from None
    if not stat.S_ISREG(info.st_mode):
        raise StoreRefusal("could not read the store.")
    if info.st_size <= 0:
        raise StoreRefusal("could not read the store.")
    if info.st_size > MAX_STORE_BYTES:
        raise StoreRefusal("the store file is too large.")
    try:
        with open(absolute, "rb") as handle:
            header = handle.read(len(SQLITE_HEADER))
    except OSError:
        raise StoreRefusal("could not read the store.") from None
    if header != SQLITE_HEADER:
        raise StoreRefusal("could not read the store.")
    try:
        conn = sqlite3.connect(absolute.as_uri() + "?mode=ro", uri=True)
        try:
            result = conn.execute("pragma quick_check").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        raise StoreRefusal("could not read the store.") from None
    if not result or result[0] != "ok":
        raise StoreRefusal("could not read the store.")


def check_store_file(allow_missing: bool) -> None:
    _require_store()
    if not store._is_sqlite():
        return
    path = _sqlite_file_path()
    if path is None:
        return
    _store_file_problem(path, allow_missing=allow_missing)


def _column_info(conn, table: str) -> list[tuple[str, str]]:
    with conn.cursor() as cur:
        if store._is_sqlite():
            cur.execute("pragma table_info('%s')" % table)
            return [(str(row[1]), str(row[2] or "")) for row in cur.fetchall()]
        cur.execute(
            "select column_name, data_type from information_schema.columns"
            " where table_schema = current_schema() and table_name = %s"
            " order by ordinal_position",
            (table,),
        )
        return [(str(row[0]), str(row[1] or "")) for row in cur.fetchall()]


def _backup_columns(conn, table: str) -> list[str]:
    return [
        name
        for name, _kind in _column_info(conn, table)
        if (table, name) not in SECRET_COLUMNS
    ]


def _json_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError("unsupported stored value")


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def build_document(tables, created_at: str | None = None) -> dict:
    """Return one complete backup document for the given tables."""
    stamp = utc_now() if created_at is None else created_at
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at": stamp,
        "tables": tables,
        "checksum": document_checksum(SCHEMA_VERSION, stamp, tables),
    }


def read_tables() -> dict[str, list[dict]]:
    """Return every non-token stored row, grouped by table."""
    _require_store()
    try:
        check_store_file(allow_missing=False)
        tables: dict[str, list[dict]] = {}
        with store._connect() as conn:
            for table in BACKUP_TABLES:
                columns = _backup_columns(conn, table)
                if not columns:
                    raise StoreRefusal("could not read the store.")
                names = ", ".join(columns)
                with conn.cursor() as cur:
                    cur.execute(
                        "select %s from %s order by %s" % (names, table, names)
                    )
                    rows = cur.fetchall()
                tables[table] = [
                    {
                        name: _json_value(value)
                        for name, value in zip(columns, row)
                    }
                    for row in rows
                ]
        return tables
    except StoreRefusal:
        raise
    except Exception:
        raise StoreRefusal("could not read the store.") from None


def validate_tables_document(tables) -> None:
    if not isinstance(tables, dict):
        raise BackupFormatError("the backup file is malformed.")
    unknown = sorted(name for name in tables if name not in BACKUP_TABLES)
    if unknown:
        raise BackupFormatError("the backup file has unknown tables.")
    for rows in tables.values():
        if not isinstance(rows, list):
            raise BackupFormatError("the backup file is malformed.")
        for row in rows:
            if not isinstance(row, dict):
                raise BackupFormatError("the backup file is malformed.")


def _validate_row_fields(tables, expected: dict[str, list[str]]) -> None:
    for table, rows in tables.items():
        allowed = expected[table]
        allowed_set = set(allowed)
        for row in rows:
            keys = set(row)
            unknown = sorted(keys - allowed_set)
            if unknown:
                raise BackupFormatError(
                    "the backup file has unknown fields in %s." % table
                )
            missing = [name for name in allowed if name not in keys]
            if missing:
                raise BackupFormatError(
                    "the backup file is missing fields in %s: %s."
                    % (table, ", ".join(missing))
                )


def _database_value(value, kind: str):
    if value is None:
        return None
    clean_kind = (kind or "").lower()
    if store._is_sqlite():
        if isinstance(value, bool):
            return int(value)
        return value
    if clean_kind == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        if isinstance(value, str):
            text = value.strip().lower()
            if text in ("true", "t", "1"):
                return True
            if text in ("false", "f", "0"):
                return False
        return value
    if clean_kind in ("timestamp with time zone", "timestamp without time zone"):
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            except ValueError:
                return value
        else:
            return value
        if clean_kind == "timestamp with time zone":
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            parsed = parsed.astimezone(timezone.utc)
        return parsed
    if clean_kind in ("bigint", "integer", "smallint"):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, str) and value.lstrip("-").isdigit():
            return int(value)
        return value
    if clean_kind in ("double precision", "real", "numeric"):
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return value
        return value
    return value


def _missing_sqlite_target() -> Path | None:
    if not store._is_sqlite():
        return None
    path = _sqlite_file_path()
    if path is None:
        return None
    try:
        if path.exists() or path.is_symlink():
            return None
    except OSError:
        return None
    return path


def _remove_new_store(path: Path | None) -> None:
    if path is None:
        return
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            Path(str(path) + suffix).unlink()
        except OSError:
            pass


def restore_tables(tables, replace: bool = False, checksum_check=None) -> tuple[int, int]:
    """Load the given tables into an empty store, or replace its rows."""
    validate_tables_document(tables)
    _require_store()
    created_target = _missing_sqlite_target()
    try:
        check_store_file(allow_missing=True)
        store.ensure_table()
    except StoreRefusal:
        _remove_new_store(created_target)
        raise
    except Exception:
        _remove_new_store(created_target)
        raise StoreRefusal("could not read the store.") from None
    try:
        with store._connect() as conn:
            info = {table: _column_info(conn, table) for table in ALL_TABLES}
            expected = {
                table: [
                    name
                    for name, _kind in info[table]
                    if (table, name) not in SECRET_COLUMNS
                ]
                for table in BACKUP_TABLES
            }
            if any(not expected[table] for table in BACKUP_TABLES):
                raise StoreRefusal("could not read the store.")
            _validate_row_fields(tables, expected)
            if checksum_check is not None:
                checksum_check()
            inserted = 0
            with conn.cursor() as cur:
                has_rows = False
                for table in ALL_TABLES:
                    cur.execute("select count(*) from %s" % table)
                    row = cur.fetchone()
                    if row and int(row[0]) > 0:
                        has_rows = True
                if has_rows and not replace:
                    raise StoreRefusal(
                        "the store already has rows. Pass --replace to replace them."
                    )
                if replace:
                    for table in ALL_TABLES:
                        cur.execute("delete from %s" % table)
                for table, rows in tables.items():
                    if not rows:
                        continue
                    columns = expected[table]
                    kinds = dict(info[table])
                    sql = "insert into %s (%s) values (%s)" % (
                        table,
                        ", ".join(columns),
                        ", ".join(["%s"] * len(columns)),
                    )
                    for row in rows:
                        values = [
                            _database_value(row[name], kinds[name])
                            for name in columns
                        ]
                        cur.execute(sql, values)
                        inserted += 1
                if not store._is_sqlite():
                    for table, column in SERIAL_COLUMNS.items():
                        cur.execute(
                            "select setval(pg_get_serial_sequence(%s, %s)::regclass,"
                            " coalesce(max("
                            + column
                            + "), 1), max("
                            + column
                            + ") is not null) from "
                            + table,
                            (table, column),
                        )
        return inserted, len(tables)
    except (StoreRefusal, BackupFormatError):
        _remove_new_store(created_target)
        raise
    except Exception:
        _remove_new_store(created_target)
        raise StoreRefusal("could not write the store.") from None
