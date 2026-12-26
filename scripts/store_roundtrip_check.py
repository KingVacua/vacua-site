#!/usr/bin/env python3
"""Check that a backup and restore keeps every stored row and field.

Run with:

    python scripts/store_roundtrip_check.py

The check makes two temporary SQLite stores. It fills the first with sample
rows in every backed-up table, runs the backup script, restores into the second
empty store and compares the rows field by field. It also checks that token
data is absent from the backup and is not put back into the store.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _path in (str(SCRIPTS), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import store

import backup_store
import restore_store
import store_backup_lib as backup_lib


def _stamp(day: int, hour: int) -> datetime:
    return datetime(2026, 1, day, hour, 0, 0, tzinfo=timezone.utc)


SAMPLE_ROWS = {
    "waitlist": [
        {
            "id": 7,
            "email": "roundtrip-waitlist@example.com",
            "source": "roundtrip-source",
            "found_via": "Search engine",
            "age": 34,
            "address": "192.0.2.44",
            "created_at": _stamp(2, 3),
            "confirmed_at": _stamp(2, 4),
            "token_hash": "roundtrip-secret-token-hash",
            "token_expires_at": _stamp(3, 5),
            "token_sent_at": _stamp(2, 3),
            "verified": False,
            "mail_status": "mail not sent",
        }
    ],
    "service_requests": [
        {
            "id": 11,
            "name": "Roundtrip Reader",
            "email": "roundtrip-request@example.com",
            "repository": "https://github.com/example/roundtrip",
            "note": "keep this request note",
            "owner_note": "keep this owner note",
            "address": "192.0.2.45",
            "handled_at": _stamp(2, 5),
            "created_at": _stamp(2, 6),
            "verified": False,
            "mail_status": "mail not sent",
            "intake_state": "failed",
            "intake_code": "500",
            "intake_attempted_at": _stamp(2, 5),
            "audit_status": "ready",
            "audit_updated_at": _stamp(2, 6),
            "audit_run_url": "https://audit.example/runs/11",
            "audit_report_url": "https://audit.example/reports/11",
            "audit_reason": "",
            "audit_report_mailed_at": _stamp(2, 7),
            "audit_failure_notified_at": None,
            "audit_started_at": _stamp(2, 5),
            "audit_stuck_at": None,
            "audit_stuck_notified_at": None,
            "status_key_hash": "roundtrip-secret-status-hash",
            "status_link_mailed_at": _stamp(2, 7),
            "customer_status": "invoiced",
            "invoice_number": "VAC-2026-0011",
            "invoiced_at": _stamp(2, 7),
            "invoice_mailed_at": _stamp(2, 8),
            "invoice_mail_status": "sent",
            "plan": "monthly",
        }
    ],
    "confirmation_mails": [
        {
            "email": "roundtrip-waitlist@example.com",
            "sent_at": _stamp(2, 7),
        }
    ],
    "request_mails": [
        {
            "email": "roundtrip-request@example.com",
            "repository": "https://github.com/example/roundtrip",
            "sent_at": _stamp(2, 8),
        }
    ],
    "signup_attempts": [
        {"email": "roundtrip-waitlist@example.com", "attempted_at": _stamp(2, 9)}
    ],
    "request_attempts": [
        {"email": "roundtrip-request@example.com", "attempted_at": _stamp(2, 10)}
    ],
    "address_attempts": [
        {
            "scope": "roundtrip-scope",
            "address": "192.0.2.46",
            "attempted_at": _stamp(2, 11),
        }
    ],
    "form_refusals": [
        {"id": 5, "form": "roundtrip-form", "refused_at": _stamp(2, 12)}
    ],
    "mail_sends": [{"id": 6, "sent_at": _stamp(2, 13)}],
    "audit_runner_state": [
        {
            "id": 1,
            "failure_count": 2,
            "outage_mailed_at": None,
            "last_error": "intake answered HTTP 503",
            "updated_at": _stamp(2, 14),
        }
    ],
    "leave_tokens": [
        {
            "token_hash": "roundtrip-secret-leave-hash",
            "email": "roundtrip-waitlist@example.com",
        }
    ],
}

COMPARE_COLUMNS = {
    "waitlist": (
        "id",
        "email",
        "source",
        "found_via",
        "age",
        "address",
        "created_at",
        "confirmed_at",
        "verified",
        "mail_status",
    ),
    "service_requests": (
        "id",
        "name",
        "email",
        "repository",
        "note",
        "owner_note",
        "address",
        "handled_at",
        "created_at",
        "verified",
        "mail_status",
        "plan",
        "intake_state",
        "intake_code",
        "intake_attempted_at",
        "audit_status",
        "audit_updated_at",
        "audit_run_url",
        "audit_report_url",
        "audit_reason",
        "audit_report_mailed_at",
        "audit_failure_notified_at",
        "audit_started_at",
        "audit_stuck_at",
        "audit_stuck_notified_at",
        "status_link_mailed_at",
        "customer_status",
        "invoice_number",
        "invoiced_at",
        "invoice_mailed_at",
        "invoice_mail_status",
    ),
    "confirmation_mails": ("email", "sent_at"),
    "request_mails": ("email", "repository", "sent_at"),
    "signup_attempts": ("email", "attempted_at"),
    "request_attempts": ("email", "attempted_at"),
    "address_attempts": ("scope", "address", "attempted_at"),
    "form_refusals": ("id", "form", "refused_at"),
    "mail_sends": ("id", "sent_at"),
    "audit_runner_state": (
        "id",
        "failure_count",
        "outage_mailed_at",
        "last_error",
        "updated_at",
    ),
}

SECRET_TEXT = (
    "roundtrip-secret-token-hash",
    "roundtrip-secret-leave-hash",
    "roundtrip-secret-status-hash",
    "token_hash",
    "token_expires_at",
    "token_sent_at",
    "status_key_hash",
    "leave_tokens",
)


class CheckFailed(Exception):
    """A plain failure from the roundtrip check."""


def fill_sample_store() -> None:
    """Fill every stored table in the current store with sample rows."""
    store.ensure_table()
    with store._connect() as conn:
        with conn.cursor() as cur:
            for table, rows in SAMPLE_ROWS.items():
                for row in rows:
                    columns = list(row)
                    cur.execute(
                        "insert into %s (%s) values (%s)"
                        % (
                            table,
                            ", ".join(columns),
                            ", ".join(["%s"] * len(columns)),
                        ),
                        [row[name] for name in columns],
                    )


def _sqlite_columns(path: Path, table: str) -> list[str]:
    with sqlite3.connect(str(path)) as conn:
        return [
            str(row[1])
            for row in conn.execute("pragma table_info('%s')" % table).fetchall()
        ]


def _sqlite_rows(path: Path, table: str, columns) -> list[tuple]:
    names = ", ".join(columns)
    with sqlite3.connect(str(path)) as conn:
        rows = conn.execute(
            "select %s from %s" % (names, table)
        ).fetchall()
    return sorted(rows, key=repr)


def _check_schema(source: Path) -> None:
    for table, expected in COMPARE_COLUMNS.items():
        actual = [
            name
            for name in _sqlite_columns(source, table)
            if (table, name) not in backup_lib.SECRET_COLUMNS
        ]
        if tuple(actual) != tuple(expected):
            raise CheckFailed(
                "table %s columns changed; update the roundtrip sample" % table
            )


def _check_backup_document(backup_path: Path) -> None:
    try:
        raw = backup_path.read_text(encoding="utf-8")
        document = json.loads(raw)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        raise CheckFailed("the backup file could not be read as JSON") from None
    if not isinstance(document, dict):
        raise CheckFailed("the backup file is not a JSON object")
    if document.get("schema_version") != backup_lib.SCHEMA_VERSION:
        raise CheckFailed("the backup file has the wrong schema version")
    stamp = document.get("created_at")
    if not isinstance(stamp, str):
        raise CheckFailed("the backup file has no UTC timestamp")
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        raise CheckFailed("the backup file timestamp is not valid") from None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise CheckFailed("the backup file timestamp is not UTC")
    tables = document.get("tables")
    if not isinstance(tables, dict):
        raise CheckFailed("the backup file has no tables")
    if set(tables) != set(COMPARE_COLUMNS):
        raise CheckFailed("the backup file does not hold exactly the stored tables")
    for forbidden in SECRET_TEXT:
        if forbidden in raw:
            raise CheckFailed("the backup file contains token data")
    for table, columns in COMPARE_COLUMNS.items():
        rows = tables.get(table, [])
        if not isinstance(rows, list):
            raise CheckFailed("the backup file has a bad row list for %s" % table)
        for row in rows:
            if not isinstance(row, dict) or tuple(row) != tuple(columns):
                raise CheckFailed("the backup file has a bad field list for %s" % table)
    try:
        backup_lib.verify_checksum(document)
    except backup_lib.BackupFormatError as error:
        raise CheckFailed(str(error)) from None


def _check_restored_tokens(target: Path) -> None:
    with sqlite3.connect(str(target)) as conn:
        token_rows = conn.execute(
            "select token_hash, token_expires_at, token_sent_at from waitlist"
        ).fetchall()
        leave_count = conn.execute("select count(*) from leave_tokens").fetchone()[0]
        status_hashes = conn.execute(
            "select status_key_hash from service_requests"
        ).fetchall()
    if any(value is not None for row in token_rows for value in row):
        raise CheckFailed("the restore put token fields back into waitlist")
    if int(leave_count) != 0:
        raise CheckFailed("the restore put rows into leave_tokens")
    if any(value not in (None, "") for row in status_hashes for value in row):
        raise CheckFailed("the restore put status key hashes into service_requests")


def check(temp_parent: str | None = None) -> str:
    with tempfile.TemporaryDirectory(
        prefix="vacua-store-roundtrip-", dir=temp_parent
    ) as temp_name:
        folder = Path(temp_name)
        source = folder / "source.db"
        target = folder / "target.db"
        backup_path = folder / "backup.json"
        old_url = os.environ.get("DATABASE_URL")
        try:
            os.environ["DATABASE_URL"] = "sqlite://" + str(source)
            fill_sample_store()
            _check_schema(source)
            backup_lines: list[str] = []
            status = backup_store.run(
                str(backup_path), overwrite=False, out=backup_lines.append
            )
            if status != 0:
                detail = backup_lines[-1] if backup_lines else "no output"
                raise CheckFailed("backup failed: %s" % detail)
            _check_backup_document(backup_path)
            os.environ["DATABASE_URL"] = "sqlite://" + str(target)
            restore_lines: list[str] = []
            status = restore_store.run(
                str(backup_path), replace=False, out=restore_lines.append
            )
            if status != 0:
                detail = restore_lines[-1] if restore_lines else "no output"
                raise CheckFailed("restore failed: %s" % detail)
            total = 0
            for table, columns in COMPARE_COLUMNS.items():
                source_rows = _sqlite_rows(source, table, columns)
                target_rows = _sqlite_rows(target, table, columns)
                if source_rows != target_rows:
                    raise CheckFailed(
                        "table %s did not roundtrip row by row" % table
                    )
                total += len(source_rows)
            _check_restored_tokens(target)
            return "kept %d rows in %d tables" % (total, len(COMPARE_COLUMNS))
        finally:
            if old_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = old_url


def run(out=print, temp_parent: str | None = None) -> int:
    try:
        detail = check(temp_parent=temp_parent)
    except CheckFailed as error:
        out("FAIL: %s" % error)
        return 1
    except Exception:
        out("FAIL: store roundtrip check could not finish.")
        return 1
    out("PASS: store roundtrip %s." % detail)
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: store_roundtrip_check takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())
