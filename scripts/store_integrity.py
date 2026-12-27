#!/usr/bin/env python3
"""Prove the store is sound and can be restored, before and after launch.

Modes:

    python scripts/store_integrity.py --rehearsal
    python scripts/store_integrity.py --live

Rehearsal uses two temporary SQLite databases, real sample rows, the real backup
script and the real restore script. It compares every backed-up table, row and
checksum. It needs no live site and no secrets.

Live reads `/owner/export`, checks every row against the schema and value
bounds, compares the newest backup with the live rows, and restores that backup
into a temporary database. It updates one GitHub issue titled `Store integrity`
in place. When the owner key or base URL is missing it prints exactly
`unknown: owner key is not set` and exits 0.

Every refusal is one plain line. Output and issue text never include a secret,
token, password, connection string or customer email, so they are safe to paste
into an issue.
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import stat
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import limits, store

import backup_crypto
import backup_store
import restore_store
import store_backup_lib as backup_lib
import store_roundtrip_check as roundtrip
from launch_files import BadArguments, PlainArgumentParser

ISSUE_TITLE = "Store integrity"
ASSIGNEE = "KingVacua"
MARKER = "<!-- store-integrity -->"
BACKUP_WORKFLOW = "store-backup.yml"
UNKNOWN_LINE = "unknown: owner key is not set"
FRESH_HOURS = 26
TIMEOUT_SECONDS = 15
GITHUB_TIMEOUT_SECONDS = 20
MAX_URL_LENGTH = 2048
MAX_TOKEN_LENGTH = 4096
MAX_RESPONSE_BYTES = 20_000_000
MAX_GITHUB_BYTES = 1_000_000
MAX_ARTIFACT_BYTES = backup_crypto.MAX_ENCRYPTED_BYTES + 1_000_000
MAX_INTEGER = 2**63 - 1

REFUSE_SCHEMA = "Refused: schema does not match the store schema."
REFUSE_CHECKSUM = "Refused: backup checksum does not match."
REFUSE_RESTORE_COUNT = "Refused: restore wrote fewer rows than it read."
REFUSE_TEMP = "Refused: temp folder cannot be written."
REFUSE_BACKUP_PATH = (
    "Refused: backup file is a symlink or sits outside the folder."
)
REFUSE_BACKUP_KEY = "Refused: backup key is missing or not valid."
REFUSE_BACKUP_UNLOCK = "Refused: backup could not be unlocked."
REFUSE_DIFF = "Refused: restored rows differ from the backup."
REFUSE_FALLBACK = "Refused: store integrity check could not finish."

ROW_SCHEMA = "schema"
ROW_INVARIANTS = "row invariants"
ROW_FRESHNESS = "backup freshness"
ROW_RESTORE = "restore round trip"
ROW_REHEARSAL = "rehearsal result"
ROW_ORDER = (
    ROW_SCHEMA,
    ROW_INVARIANTS,
    ROW_FRESHNESS,
    ROW_RESTORE,
    ROW_REHEARSAL,
)

TABLE_COLUMNS = {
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

INTEGER_COLUMNS = frozenset(
    {
        ("waitlist", "id"),
        ("waitlist", "age"),
        ("service_requests", "id"),
        ("form_refusals", "id"),
        ("mail_sends", "id"),
        ("audit_runner_state", "id"),
        ("audit_runner_state", "failure_count"),
    }
)
BOOL_COLUMNS = frozenset(
    {("waitlist", "verified"), ("service_requests", "verified")}
)
TIME_COLUMNS = frozenset(
    {
        ("waitlist", "created_at"),
        ("waitlist", "confirmed_at"),
        ("service_requests", "handled_at"),
        ("service_requests", "created_at"),
        ("service_requests", "intake_attempted_at"),
        ("service_requests", "audit_updated_at"),
        ("service_requests", "audit_report_mailed_at"),
        ("service_requests", "audit_failure_notified_at"),
        ("service_requests", "audit_started_at"),
        ("service_requests", "audit_stuck_at"),
        ("service_requests", "audit_stuck_notified_at"),
        ("service_requests", "status_link_mailed_at"),
        ("service_requests", "invoiced_at"),
        ("service_requests", "invoice_mailed_at"),
        ("confirmation_mails", "sent_at"),
        ("request_mails", "sent_at"),
        ("signup_attempts", "attempted_at"),
        ("request_attempts", "attempted_at"),
        ("address_attempts", "attempted_at"),
        ("form_refusals", "refused_at"),
        ("mail_sends", "sent_at"),
        ("audit_runner_state", "outage_mailed_at"),
        ("audit_runner_state", "updated_at"),
    }
)
NULLABLE_COLUMNS = frozenset(
    {
        ("waitlist", "confirmed_at"),
        ("service_requests", "handled_at"),
        ("service_requests", "intake_attempted_at"),
        ("service_requests", "audit_updated_at"),
        ("service_requests", "audit_report_mailed_at"),
        ("service_requests", "audit_failure_notified_at"),
        ("service_requests", "audit_started_at"),
        ("service_requests", "audit_stuck_at"),
        ("service_requests", "audit_stuck_notified_at"),
        ("service_requests", "status_link_mailed_at"),
        ("service_requests", "invoiced_at"),
        ("service_requests", "invoice_mailed_at"),
        ("audit_runner_state", "outage_mailed_at"),
    }
)


class IntegrityRefusal(Exception):
    """One plain refusal line that is safe to print."""

    def __init__(self, line: str):
        super().__init__(line)
        self.line = line


class FetchResult(NamedTuple):
    outcome: str  # "response", "timeout", "error" or "too_large"
    status: int | None = None
    body: bytes = b""


class CheckOutcome(NamedTuple):
    rows: int
    tables: int
    detail: str


class IssueRow(NamedTuple):
    name: str
    state: str  # "done", "not done" or "unknown"
    detail: str
    source: str


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _valid_text(value, max_length: int, required=False, allow_newlines=False) -> bool:
    if not isinstance(value, str):
        return False
    if len(value) > max_length:
        return False
    if required and not value.strip():
        return False
    for char in value:
        code = ord(char)
        if code == 0 or 0xD800 <= code <= 0xDFFF:
            return False
        if code < 32 or code == 127:
            if allow_newlines and char in "\r\n\t":
                continue
            return False
    return True


def _valid_email(value) -> bool:
    if not _valid_text(value, limits.EMAIL_MAX_LENGTH, required=True):
        return False
    if any(ch.isspace() for ch in value):
        return False
    local, sep, domain = value.partition("@")
    return bool(sep and local and domain and "." in domain)


def _json_type_ok(table: str, column: str, value) -> bool:
    key = (table, column)
    if key in INTEGER_COLUMNS:
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and -MAX_INTEGER <= value <= MAX_INTEGER
        )
    if key in BOOL_COLUMNS:
        return isinstance(value, bool) or (
            isinstance(value, int) and not isinstance(value, bool) and value in (0, 1)
        )
    if key in TIME_COLUMNS:
        if value is None:
            return key in NULLABLE_COLUMNS
        return isinstance(value, str) and len(value) <= 64
    if value is None:
        return key in NULLABLE_COLUMNS
    return isinstance(value, str)


def validate_tables_schema(tables) -> None:
    """Refuse unless tables, columns and value types match the schema."""
    if not isinstance(tables, dict):
        raise IntegrityRefusal(REFUSE_SCHEMA)
    if set(tables) != set(TABLE_COLUMNS):
        raise IntegrityRefusal(REFUSE_SCHEMA)
    for table, columns in TABLE_COLUMNS.items():
        rows = tables.get(table)
        if not isinstance(rows, list):
            raise IntegrityRefusal(REFUSE_SCHEMA)
        allowed = set(columns)
        for row in rows:
            if not isinstance(row, dict):
                raise IntegrityRefusal(REFUSE_SCHEMA)
            if set(row) != allowed:
                raise IntegrityRefusal(REFUSE_SCHEMA)
            for column in columns:
                if not _json_type_ok(table, column, row[column]):
                    raise IntegrityRefusal(REFUSE_SCHEMA)


def parse_document(raw: str, verify_checksum: bool = True) -> dict:
    """Parse and validate one backup or export document safely."""
    if not isinstance(raw, str) or not raw.strip():
        raise IntegrityRefusal(REFUSE_SCHEMA)
    try:
        document = json.loads(raw)
    except (TypeError, ValueError):
        raise IntegrityRefusal(REFUSE_SCHEMA) from None
    if not isinstance(document, dict):
        raise IntegrityRefusal(REFUSE_SCHEMA)
    allowed = {"schema_version", "created_at", "tables", "checksum"}
    if any(key not in allowed for key in document):
        raise IntegrityRefusal(REFUSE_SCHEMA)
    if any(key not in document for key in ("schema_version", "created_at", "tables")):
        raise IntegrityRefusal(REFUSE_SCHEMA)
    version = document.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise IntegrityRefusal(REFUSE_SCHEMA)
    if version != backup_lib.SCHEMA_VERSION:
        raise IntegrityRefusal(REFUSE_SCHEMA)
    created = _parse_time(document.get("created_at"))
    if created is None:
        raise IntegrityRefusal(REFUSE_SCHEMA)
    tables = document.get("tables")
    validate_tables_schema(tables)
    if "checksum" not in document:
        raise IntegrityRefusal(REFUSE_CHECKSUM)
    try:
        backup_lib.validate_checksum_format(document)
        if verify_checksum:
            backup_lib.verify_checksum(document)
    except backup_lib.BackupFormatError:
        raise IntegrityRefusal(REFUSE_CHECKSUM) from None
    return document


def _normalized_tables(tables: dict) -> dict:
    """Return copies with bool columns as 0 or 1 for fair comparisons."""
    normalized = {}
    for table, columns in TABLE_COLUMNS.items():
        rows = []
        for row in tables.get(table, []):
            copy_row = dict(row)
            for column in columns:
                if (table, column) in BOOL_COLUMNS:
                    value = copy_row.get(column)
                    if isinstance(value, bool):
                        copy_row[column] = int(value)
                    elif value is None:
                        copy_row[column] = 0
                    else:
                        copy_row[column] = int(value)
            rows.append(copy_row)
        normalized[table] = rows
    return normalized


def _table_digest(rows) -> str:
    raw = json.dumps(
        rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _all_table_digests(tables: dict) -> dict[str, str]:
    normalized = _normalized_tables(tables)
    return {table: _table_digest(normalized[table]) for table in TABLE_COLUMNS}


def _tables_equal(left: dict, right: dict) -> bool:
    return _normalized_tables(left) == _normalized_tables(right)


def _restored_checksum_matches(document: dict, target_tables: dict) -> bool:
    checksum = backup_lib.document_checksum(
        document["schema_version"], document["created_at"], target_tables
    )
    if checksum == document["checksum"]:
        return True
    original = document["tables"]
    aligned = {}
    for table, columns in TABLE_COLUMNS.items():
        original_rows = original.get(table, [])
        target_rows = target_tables.get(table, [])
        if len(original_rows) != len(target_rows):
            return False
        rows = []
        for original_row, target_row in zip(original_rows, target_rows):
            copy_row = dict(target_row)
            for column in columns:
                if (table, column) not in BOOL_COLUMNS:
                    continue
                value = original_row.get(column)
                restored = copy_row.get(column)
                if isinstance(value, bool):
                    copy_row[column] = bool(restored)
                elif isinstance(value, int) and not isinstance(value, bool):
                    copy_row[column] = int(bool(restored))
            rows.append(copy_row)
        aligned[table] = rows
    return (
        backup_lib.document_checksum(
            document["schema_version"], document["created_at"], aligned
        )
        == document["checksum"]
    )


def _row_invariant_problems(tables: dict) -> list[str]:
    """Return safe labels for rows outside schema value bounds."""
    problems: list[str] = []

    def add(label: str) -> None:
        if label not in problems:
            problems.append(label)

    def check_text(table, row, column, maximum, required=False, allow_newlines=False):
        if not _valid_text(
            row.get(column), maximum, required=required, allow_newlines=allow_newlines
        ):
            add("%s.%s" % (table, column))

    def check_time(table, row, column):
        value = row.get(column)
        if value is None:
            if (table, column) not in NULLABLE_COLUMNS:
                add("%s.%s" % (table, column))
            return
        if _parse_time(value) is None:
            add("%s.%s" % (table, column))

    def check_id(table, row, column="id"):
        value = row.get(column)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            add("%s.%s" % (table, column))

    waitlist_emails: set[str] = set()
    for row in tables["waitlist"]:
        check_id("waitlist", row)
        if not _valid_email(row.get("email")):
            add("waitlist.email")
        else:
            folded = row["email"].strip().lower()
            if folded in waitlist_emails:
                add("waitlist.email duplicate")
            waitlist_emails.add(folded)
        check_text("waitlist", row, "source", limits.SIGNUP_SOURCE_MAX_LENGTH)
        check_text("waitlist", row, "found_via", limits.FOUND_MAX_LENGTH)
        age_value = row.get("age")
        if (
            isinstance(age_value, bool)
            or not isinstance(age_value, int)
            or age_value < 0
            or age_value > limits.SIGNUP_AGE_MAX
        ):
            add("waitlist.age")
        check_text("waitlist", row, "address", 128)
        check_time("waitlist", row, "created_at")
        check_time("waitlist", row, "confirmed_at")
        value = row.get("verified")
        if not (
            isinstance(value, bool)
            or (isinstance(value, int) and not isinstance(value, bool) and value in (0, 1))
        ):
            add("waitlist.verified")
        check_text("waitlist", row, "mail_status", 100)

    for row in tables["service_requests"]:
        check_id("service_requests", row)
        check_text(
            "service_requests", row, "name", limits.REQUEST_NAME_MAX_LENGTH, True
        )
        if not _valid_email(row.get("email")):
            add("service_requests.email")
        check_text(
            "service_requests",
            row,
            "repository",
            limits.REQUEST_REPOSITORY_MAX_LENGTH,
            True,
        )
        check_text(
            "service_requests",
            row,
            "note",
            limits.REQUEST_NOTE_MAX_LENGTH,
            allow_newlines=True,
        )
        check_text(
            "service_requests",
            row,
            "owner_note",
            limits.REQUEST_NOTE_MAX_LENGTH,
            allow_newlines=True,
        )
        check_text("service_requests", row, "address", 128)
        check_time("service_requests", row, "handled_at")
        check_time("service_requests", row, "created_at")
        value = row.get("verified")
        if not (
            isinstance(value, bool)
            or (isinstance(value, int) and not isinstance(value, bool) and value in (0, 1))
        ):
            add("service_requests.verified")
        check_text("service_requests", row, "mail_status", 100)
        check_text("service_requests", row, "invoice_mail_status", 100)
        state = row.get("intake_state")
        if not isinstance(state, str) or len(state) > 16 or state not in (
            "",
            "sent",
            "off",
            "failed",
        ):
            add("service_requests.intake_state")
        code = row.get("intake_code")
        if not isinstance(code, str) or len(code) > 3:
            add("service_requests.intake_code")
        elif code and (not code.isascii() or not code.isdigit()):
            add("service_requests.intake_code")
        check_time("service_requests", row, "intake_attempted_at")
        audit_state = row.get("audit_status")
        if not isinstance(audit_state, str) or len(audit_state) > 16 or audit_state not in (
            "",
            "not_started",
            "queued",
            "running",
            "ready",
            "failed",
        ):
            add("service_requests.audit_status")
        check_time("service_requests", row, "audit_updated_at")
        for column in ("audit_run_url", "audit_report_url"):
            value = row.get(column)
            if not isinstance(value, str) or len(value) > 500:
                add("service_requests.%s" % column)
            elif value and not value.startswith(("https://", "http://")):
                add("service_requests.%s" % column)
        check_text(
            "service_requests",
            row,
            "audit_reason",
            500,
            allow_newlines=True,
        )
        for column in (
            "audit_report_mailed_at",
            "audit_failure_notified_at",
            "audit_started_at",
            "audit_stuck_at",
            "audit_stuck_notified_at",
            "status_link_mailed_at",
            "invoice_mailed_at",
        ):
            check_time("service_requests", row, column)
        customer_state = row.get("customer_status")
        if not isinstance(customer_state, str) or len(customer_state) > 16 or customer_state not in (
            "",
            "new",
            "scanned",
            "invoiced",
            "paid",
            "active",
            "cancelled",
        ):
            add("service_requests.customer_status")
        invoice_number = row.get("invoice_number")
        if not isinstance(invoice_number, str) or len(invoice_number) > 32:
            add("service_requests.invoice_number")
        check_time("service_requests", row, "invoiced_at")

    for row in tables["confirmation_mails"]:
        if not _valid_email(row.get("email")):
            add("confirmation_mails.email")
        check_time("confirmation_mails", row, "sent_at")

    for row in tables["request_mails"]:
        if not _valid_email(row.get("email")):
            add("request_mails.email")
        check_text(
            "request_mails",
            row,
            "repository",
            limits.REQUEST_REPOSITORY_MAX_LENGTH,
            True,
        )
        check_time("request_mails", row, "sent_at")

    for table in ("signup_attempts", "request_attempts"):
        for row in tables[table]:
            if not _valid_email(row.get("email")):
                add("%s.email" % table)
            check_time(table, row, "attempted_at")

    for row in tables["address_attempts"]:
        check_text("address_attempts", row, "scope", 100, True)
        check_text("address_attempts", row, "address", 128, True)
        check_time("address_attempts", row, "attempted_at")

    for row in tables["form_refusals"]:
        check_id("form_refusals", row)
        check_text("form_refusals", row, "form", 100, True)
        check_time("form_refusals", row, "refused_at")

    for row in tables["mail_sends"]:
        check_id("mail_sends", row)
        check_time("mail_sends", row, "sent_at")

    for row in tables["audit_runner_state"]:
        check_id("audit_runner_state", row)
        count = row.get("failure_count")
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or count < 0
            or count > 1_000_000
        ):
            add("audit_runner_state.failure_count")
        check_time("audit_runner_state", row, "outage_mailed_at")
        check_text(
            "audit_runner_state",
            row,
            "last_error",
            500,
            allow_newlines=True,
        )
        check_time("audit_runner_state", row, "updated_at")
    return problems


def _sqlite_columns(path: Path, table: str) -> tuple[str, ...]:
    with sqlite3.connect(str(path)) as conn:
        rows = conn.execute("pragma table_info('%s')" % table).fetchall()
    return tuple(str(row[1]) for row in rows)


def _check_db_schema(path: Path) -> None:
    for table, expected in TABLE_COLUMNS.items():
        actual = tuple(
            name
            for name in _sqlite_columns(path, table)
            if (table, name) not in backup_lib.SECRET_COLUMNS
        )
        if actual != tuple(expected):
            raise IntegrityRefusal(REFUSE_SCHEMA)


def _check_restored_secret_columns(path: Path) -> bool:
    try:
        with sqlite3.connect(str(path)) as conn:
            tokens = conn.execute(
                "select token_hash, token_expires_at, token_sent_at from waitlist"
            ).fetchall()
            leave_count = conn.execute(
                "select count(*) from leave_tokens"
            ).fetchone()[0]
            status_hashes = conn.execute(
                "select status_key_hash from service_requests"
            ).fetchall()
    except sqlite3.Error:
        return False
    if any(value is not None for row in tokens for value in row):
        return False
    if int(leave_count) != 0:
        return False
    if any(value not in (None, "") for row in status_hashes for value in row):
        return False
    return True


def _table_counts(path: Path) -> dict[str, int]:
    counts = {}
    with sqlite3.connect(str(path)) as conn:
        for table in TABLE_COLUMNS:
            row = conn.execute("select count(*) from %s" % table).fetchone()
            counts[table] = int(row[0]) if row else 0
    return counts


@contextmanager
def _database(dsn: str):
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = dsn
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old


def _make_temp_folder(temp_parent: str | None) -> tempfile.TemporaryDirectory:
    try:
        handle = tempfile.TemporaryDirectory(
            prefix="vacua-store-integrity-", dir=temp_parent
        )
    except (OSError, ValueError):
        raise IntegrityRefusal(REFUSE_TEMP) from None
    try:
        probe = Path(handle.name) / "write-probe"
        with open(probe, "wb") as stream:
            stream.write(b"ok")
            stream.flush()
            os.fsync(stream.fileno())
        probe.unlink()
    except OSError:
        handle.cleanup()
        raise IntegrityRefusal(REFUSE_TEMP) from None
    return handle


def run_clean_rehearsal(temp_parent: str | None = None) -> CheckOutcome:
    """Run the real backup and restore in temp databases and compare all."""
    handle = _make_temp_folder(temp_parent)
    try:
        folder = Path(handle.name)
        source = folder / "source.db"
        target = folder / "target.db"
        backup_path = folder / "backup.json"
        with _database("sqlite://" + str(source)):
            store.ensure_table()
            _check_db_schema(source)
            roundtrip.fill_sample_store()
            source_tables = backup_lib.read_tables()
            lines: list[str] = []
            status = backup_store.run(
                str(backup_path), overwrite=False, out=lines.append
            )
            if status != 0:
                raise IntegrityRefusal("Refused: backup script failed.")
        raw_bytes = read_backup_file(folder, backup_path)
        try:
            raw = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise IntegrityRefusal(REFUSE_SCHEMA) from None
        document = parse_document(raw, verify_checksum=True)
        backup_tables = document["tables"]
        validate_tables_schema(backup_tables)
        if not _tables_equal(backup_tables, source_tables):
            raise IntegrityRefusal(REFUSE_DIFF)
        expected_total = sum(len(rows) for rows in backup_tables.values())
        expected_digests = _all_table_digests(backup_tables)

        with _database("sqlite://" + str(target)):
            restore_lines: list[str] = []
            status = restore_store.run(
                str(backup_path), replace=False, out=restore_lines.append
            )
            if status != 0:
                detail = restore_lines[-1] if restore_lines else ""
                if "checksum" in detail:
                    raise IntegrityRefusal(REFUSE_CHECKSUM)
                raise IntegrityRefusal("Refused: restore script failed.")
            _check_db_schema(target)
            counts = _table_counts(target)
            total = sum(counts.values())
            if total < expected_total or any(
                counts[table] < len(backup_tables[table]) for table in TABLE_COLUMNS
            ):
                raise IntegrityRefusal(REFUSE_RESTORE_COUNT)
            if total != expected_total or any(
                counts[table] != len(backup_tables[table]) for table in TABLE_COLUMNS
            ):
                raise IntegrityRefusal(REFUSE_DIFF)
            target_tables = backup_lib.read_tables()
            if _all_table_digests(target_tables) != expected_digests:
                raise IntegrityRefusal(REFUSE_DIFF)
            if not _tables_equal(target_tables, backup_tables):
                raise IntegrityRefusal(REFUSE_DIFF)
            if not _check_restored_secret_columns(target):
                raise IntegrityRefusal(REFUSE_DIFF)
            if not _restored_checksum_matches(document, target_tables):
                raise IntegrityRefusal(REFUSE_CHECKSUM)
        return CheckOutcome(
            rows=expected_total,
            tables=len(TABLE_COLUMNS),
            detail="clean round trip kept %d rows in %d tables"
            % (expected_total, len(TABLE_COLUMNS)),
        )
    except IntegrityRefusal:
        raise
    except backup_lib.BackupFormatError:
        raise IntegrityRefusal(REFUSE_SCHEMA) from None
    except Exception:
        raise IntegrityRefusal(REFUSE_FALLBACK) from None
    finally:
        handle.cleanup()


def _safe_path(path_text) -> str:
    raw = Path(os.path.expanduser(str(path_text)))
    if any(part == ".." for part in raw.parts):
        raise IntegrityRefusal(REFUSE_BACKUP_PATH)
    try:
        absolute = os.path.abspath(str(raw))
    except (OSError, ValueError):
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    for part in (absolute, *Path(absolute).parents):
        try:
            if Path(part).is_symlink():
                raise IntegrityRefusal(REFUSE_BACKUP_PATH)
        except OSError:
            raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    return absolute


def read_backup_file(folder, path) -> bytes:
    """Read one backup file only if it is inside folder and is not a symlink."""
    folder_abs = _safe_path(folder)
    try:
        info = os.lstat(folder_abs)
    except OSError:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    if not stat.S_ISDIR(info.st_mode):
        raise IntegrityRefusal(REFUSE_BACKUP_PATH)
    path_abs = _safe_path(path)
    try:
        if os.path.commonpath([folder_abs, path_abs]) != folder_abs:
            raise IntegrityRefusal(REFUSE_BACKUP_PATH)
    except ValueError:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    if path_abs == folder_abs:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH)
    try:
        info = os.lstat(path_abs)
    except FileNotFoundError:
        raise IntegrityRefusal("Refused: backup file is missing.") from None
    except OSError:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise IntegrityRefusal(REFUSE_BACKUP_PATH)
    if info.st_size <= 0:
        raise IntegrityRefusal("Refused: backup file is empty.")
    if info.st_size > backup_lib.MAX_BACKUP_BYTES:
        raise IntegrityRefusal("Refused: backup file is too large.")
    try:
        with open(path_abs, "rb") as stream:
            payload = stream.read(backup_lib.MAX_BACKUP_BYTES + 1)
    except OSError:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    if len(payload) > backup_lib.MAX_BACKUP_BYTES:
        raise IntegrityRefusal("Refused: backup file is too large.")
    return payload


def _pick_folder_backup(folder) -> bytes | None:
    folder_abs = _safe_path(folder)
    try:
        info = os.lstat(folder_abs)
    except FileNotFoundError:
        return None
    except OSError:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise IntegrityRefusal(REFUSE_BACKUP_PATH)
    candidates = []
    try:
        entries = list(Path(folder_abs).iterdir())
    except OSError:
        raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
    for entry in entries:
        if not entry.name.startswith("vacua-store-backup-"):
            continue
        if entry.suffix.lower() != ".json":
            continue
        try:
            entry_info = entry.lstat()
        except OSError:
            raise IntegrityRefusal(REFUSE_BACKUP_PATH) from None
        if stat.S_ISLNK(entry_info.st_mode):
            raise IntegrityRefusal(REFUSE_BACKUP_PATH)
        if stat.S_ISREG(entry_info.st_mode):
            candidates.append((entry_info.st_mtime_ns, entry.name, entry))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    chosen = candidates[-1][2]
    return read_backup_file(folder_abs, chosen)


def _backup_key(source) -> bytes | None:
    try:
        return backup_crypto.key_from_setting(source)
    except backup_crypto.BackupCryptoError:
        return None


def _extract_backup_zip(payload: bytes, key: bytes | None = None) -> str:
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except (zipfile.BadZipFile, OSError, ValueError):
        raise IntegrityRefusal("Refused: backup file is malformed.") from None
    entries = []
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            mode = info.external_attr >> 16
            if (
                name.startswith("/")
                or any(part == ".." for part in name.split("/"))
                or stat.S_ISLNK(mode)
            ):
                raise IntegrityRefusal(REFUSE_BACKUP_PATH)
            entries.append(info)
        backup_entries = [
            item
            for item in entries
            if item.filename.lower().endswith((".json", ".json.enc"))
        ]
        if len(backup_entries) != 1:
            raise IntegrityRefusal("Refused: backup file is malformed.")
        entry = backup_entries[0]
        limit = (
            backup_crypto.MAX_ENCRYPTED_BYTES
            if entry.filename.lower().endswith(".json.enc")
            else backup_lib.MAX_BACKUP_BYTES
        )
        try:
            raw = archive.read(entry)
        except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
            raise IntegrityRefusal("Refused: backup file is malformed.") from None
    if len(raw) > limit:
        raise IntegrityRefusal("Refused: backup file is too large.")
    if backup_crypto.is_encrypted_bytes(raw):
        if not key:
            raise IntegrityRefusal(REFUSE_BACKUP_KEY)
        try:
            raw = backup_crypto.decrypt_bytes(raw, key)
        except backup_crypto.BackupCryptoError:
            raise IntegrityRefusal(REFUSE_BACKUP_UNLOCK) from None
        if len(raw) > backup_lib.MAX_BACKUP_BYTES:
            raise IntegrityRefusal("Refused: backup file is too large.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise IntegrityRefusal(REFUSE_SCHEMA) from None


def _valid_base_url(value) -> bool:
    if not isinstance(value, str) or not value or len(value) > MAX_URL_LENGTH:
        return False
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        return False
    return True


def _read_setting(source, name: str, limit: int) -> str:
    try:
        value = source.get(name, "")
    except Exception:
        return ""
    if value is None or not isinstance(value, str):
        return ""
    if len(value) > limit:
        return ""
    return value.strip()


def _owner_token_is_set(source) -> bool:
    value = _read_setting(source, "VACUA_OWNER_TOKEN", MAX_TOKEN_LENGTH)
    if len(value) < 32:
        return False
    if not value.isascii():
        return False
    return not any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _read_base_url(source) -> str:
    value = _read_setting(source, "VACUA_BASE_URL", MAX_URL_LENGTH)
    if not _valid_base_url(value):
        return ""
    parts = urlsplit(value)
    return "%s://%s" % (parts.scheme, parts.netloc)


def fetch(url: str, headers: dict | None = None, timeout: float = TIMEOUT_SECONDS) -> FetchResult:
    request_headers = {
        "Accept": "application/json",
        "User-Agent": "vacua-store-integrity/1",
    }
    if headers:
        request_headers.update(headers)
    try:
        request = urllib.request.Request(url, headers=request_headers)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            status = getattr(answer, "status", None)
            if isinstance(status, bool) or not isinstance(status, int):
                return FetchResult("error")
            raw = answer.read(MAX_RESPONSE_BYTES + 1)
            if not isinstance(raw, (bytes, bytearray)):
                return FetchResult("error", status)
            if len(raw) > MAX_RESPONSE_BYTES:
                return FetchResult("too_large", status)
            return FetchResult("response", status, bytes(raw))
    except urllib.error.HTTPError as error:
        code = getattr(error, "code", None)
        if isinstance(code, bool) or not isinstance(code, int):
            return FetchResult("error")
        return FetchResult("response", code, b"")
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            return FetchResult("timeout")
        return FetchResult("error")
    except TimeoutError:
        return FetchResult("timeout")
    except (OSError, http.client.HTTPException, ValueError):
        return FetchResult("error")


def _safe_fetch(http_get, url: str, headers=None, timeout=TIMEOUT_SECONDS) -> FetchResult:
    try:
        result = http_get(url, headers=headers, timeout=timeout)
    except TimeoutError:
        return FetchResult("timeout")
    except Exception:
        return FetchResult("error")
    if isinstance(result, FetchResult):
        return result
    if isinstance(result, (tuple, list)) and len(result) == 3:
        outcome, status, body = result
        if (
            isinstance(outcome, str)
            and (status is None or (isinstance(status, int) and not isinstance(status, bool)))
            and isinstance(body, (bytes, bytearray))
        ):
            return FetchResult(outcome, status, bytes(body))
    return FetchResult("error")


class GitHubError(Exception):
    """A GitHub API failure with a fixed safe reason."""


def _valid_token(value) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value.strip()) <= MAX_TOKEN_LENGTH
        and value.strip().isascii()
        and not any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value.strip()
        )
    )


class _StripCrossHostAuthRedirect(urllib.request.HTTPRedirectHandler):
    """Drop the GitHub token when a download redirects to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_request is None:
            return None
        old_host = (urlsplit(req.full_url).hostname or "").lower()
        new_host = (urlsplit(new_request.full_url).hostname or "").lower()
        if new_host != old_host:
            new_request.remove_header("Authorization")
        return new_request


_GITHUB_OPENER = urllib.request.build_opener(_StripCrossHostAuthRedirect())


class GitHub:
    """Small standard-library GitHub client that never prints its token."""
    def __init__(self, repository: str, token: str, api_url: str = "https://api.github.com"):
        if not isinstance(repository, str) or not repository.count("/") == 1:
            raise GitHubError("GitHub repository is not valid")
        if not _valid_token(token):
            raise GitHubError("GitHub token is not valid")
        if not _valid_base_url(api_url):
            raise GitHubError("GitHub API URL is not valid")
        self.repository = repository
        self.token = token
        self.api_url = api_url.rstrip("/")

    def _request_raw(self, method: str, path: str, payload=None, max_bytes=MAX_GITHUB_BYTES):
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "vacua-store-integrity/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            request = urllib.request.Request(
                self.api_url + path, data=data, headers=headers, method=method
            )
            with _GITHUB_OPENER.open(request, timeout=GITHUB_TIMEOUT_SECONDS) as answer:
                status = getattr(answer, "status", 200)
                if isinstance(status, bool) or not isinstance(status, int):
                    raise GitHubError("GitHub API gave a bad answer")
                if status < 200 or status >= 300:
                    raise GitHubError("GitHub API answered HTTP %s" % status)
                raw = answer.read(max_bytes + 1)
        except GitHubError:
            raise
        except urllib.error.HTTPError as error:
            code = getattr(error, "code", None)
            if isinstance(code, bool) or not isinstance(code, int):
                raise GitHubError("GitHub API gave a bad answer") from None
            raise GitHubError("GitHub API answered HTTP %s" % code) from None
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise GitHubError("GitHub API timed out") from None
            raise GitHubError("GitHub API did not answer") from None
        except TimeoutError:
            raise GitHubError("GitHub API timed out") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise GitHubError("GitHub API did not answer") from None
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > max_bytes:
            raise GitHubError("GitHub API gave a bad answer")
        return bytes(raw)

    def _request(self, method: str, path: str, payload=None):
        raw = self._request_raw(method, path, payload=payload)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise GitHubError("GitHub API gave a bad answer") from None
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            raise GitHubError("GitHub API gave a bad answer") from None

    def find_issue(self, title: str) -> dict | None:
        items = self._request(
            "GET", "/repos/%s/issues?state=all&per_page=100" % self.repository
        )
        if not isinstance(items, list):
            raise GitHubError("GitHub issue call answered a bad issue list")
        found = []
        for item in items:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            if str(item.get("title", "")) != title:
                continue
            number = item.get("number")
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                raise GitHubError("GitHub issue call answered a bad issue number")
            found.append(item)
        found.sort(key=lambda item: item["number"])
        return found[0] if found else None

    def create_issue(self, title: str, body: str) -> dict:
        created = self._request(
            "POST",
            "/repos/%s/issues" % self.repository,
            {"title": title, "body": body, "assignees": [ASSIGNEE]},
        )
        if not isinstance(created, dict):
            raise GitHubError("GitHub issue could not be created")
        number = created.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            raise GitHubError("GitHub issue could not be created")
        return created

    def update_issue(self, number: int, body: str) -> dict:
        updated = self._request(
            "PATCH",
            "/repos/%s/issues/%s" % (self.repository, number),
            {"body": body},
        )
        if not isinstance(updated, dict):
            raise GitHubError("GitHub issue could not be updated")
        updated_number = updated.get("number")
        if (
            isinstance(updated_number, bool)
            or not isinstance(updated_number, int)
            or updated_number != number
        ):
            raise GitHubError("GitHub issue could not be updated")
        return updated

    def latest_backup_artifact(self) -> dict | None:
        data = self._request(
            "GET",
            "/repos/%s/actions/artifacts?per_page=100" % self.repository,
        )
        if not isinstance(data, dict):
            raise GitHubError("GitHub artifact call answered a bad answer")
        artifacts = data.get("artifacts")
        if not isinstance(artifacts, list):
            raise GitHubError("GitHub artifact call answered a bad answer")
        found = []
        for item in artifacts:
            if not isinstance(item, dict) or item.get("expired"):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.startswith("store-backup-"):
                continue
            number = item.get("id")
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                continue
            created = str(item.get("created_at", ""))
            found.append((created, number, item))
        if not found:
            return None
        found.sort(key=lambda entry: (entry[0], entry[1]))
        return found[-1][2]

    def download_artifact(self, artifact_id: int) -> bytes:
        return self._request_raw(
            "GET",
            "/repos/%s/actions/artifacts/%s/zip" % (self.repository, artifact_id),
            max_bytes=MAX_ARTIFACT_BYTES,
        )


def _github_from_env(source) -> GitHub | None:
    repository = _read_setting(source, "GITHUB_REPOSITORY", 200)
    gh_token = _read_setting(source, "GH_TOKEN", MAX_TOKEN_LENGTH)
    github_token = _read_setting(source, "GITHUB_TOKEN", MAX_TOKEN_LENGTH)
    token = gh_token or github_token
    if not repository and not token:
        return None
    if not repository or repository.count("/") != 1:
        raise GitHubError("GitHub repository is not valid")
    if not _valid_token(token):
        raise GitHubError("GitHub token is not valid")
    api_url = _read_setting(source, "GITHUB_API_URL", MAX_URL_LENGTH)
    api_url = api_url or "https://api.github.com"
    if not _valid_base_url(api_url):
        raise GitHubError("GitHub API URL is not valid")
    return GitHub(repository, token, api_url=api_url)


def _load_latest_backup(
    source,
    github,
    backup_dir=None,
    backup_file=None,
) -> tuple[dict | None, str]:
    folder_text = backup_dir
    if folder_text is None:
        folder_text = _read_setting(source, "STORE_INTEGRITY_BACKUP_DIR", 4096)
    if not folder_text:
        folder_text = _read_setting(source, "BACKUP_DIR", 4096)
    if backup_file is not None:
        folder = folder_text or str(Path(backup_file).expanduser().parent)
        raw_bytes = read_backup_file(folder, backup_file)
        try:
            raw = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise IntegrityRefusal(REFUSE_SCHEMA) from None
        return parse_document(raw, verify_checksum=True), "backup file"
    if folder_text:
        raw_bytes = _pick_folder_backup(folder_text)
        if raw_bytes is None:
            return None, "no backup file"
        try:
            raw = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise IntegrityRefusal(REFUSE_SCHEMA) from None
        return parse_document(raw, verify_checksum=True), "newest backup file"
    if github is None:
        return None, "no backup file"
    try:
        artifact = github.latest_backup_artifact()
    except Exception:
        return None, "backup lookup failed"
    if artifact is None:
        return None, "no backup file"
    try:
        payload = github.download_artifact(int(artifact["id"]))
    except Exception:
        return None, "backup download failed"
    raw = _extract_backup_zip(payload, _backup_key(source))
    return parse_document(raw, verify_checksum=True), "GitHub backup artifact"


def _restore_backup_into_temp(
    document: dict,
    temp_parent: str | None,
    live_tables: dict | None,
) -> tuple[str, str]:
    """Restore a validated backup and compare the restored rows to it."""
    handle = _make_temp_folder(temp_parent)
    try:
        folder = Path(handle.name)
        target = folder / "restore.db"
        backup_path = folder / "backup.json"
        try:
            with open(backup_path, "w", encoding="utf-8") as stream:
                json.dump(document, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise IntegrityRefusal(REFUSE_TEMP) from None
        backup_tables = document["tables"]
        expected_total = sum(len(rows) for rows in backup_tables.values())
        expected_digests = _all_table_digests(backup_tables)
        with _database("sqlite://" + str(target)):
            lines: list[str] = []
            status = restore_store.run(
                str(backup_path), replace=False, out=lines.append
            )
            if status != 0:
                detail = lines[-1] if lines else ""
                if "checksum" in detail:
                    raise IntegrityRefusal(REFUSE_CHECKSUM)
                raise IntegrityRefusal("Refused: restore script failed.")
            _check_db_schema(target)
            counts = _table_counts(target)
            total = sum(counts.values())
            if total < expected_total or any(
                counts[table] < len(backup_tables[table]) for table in TABLE_COLUMNS
            ):
                raise IntegrityRefusal(REFUSE_RESTORE_COUNT)
            if total != expected_total or any(
                counts[table] != len(backup_tables[table]) for table in TABLE_COLUMNS
            ):
                return "unknown", "restored row count differs from the backup"
            target_tables = backup_lib.read_tables()
            if _all_table_digests(target_tables) != expected_digests:
                return "not done", "restored rows differ from the backup"
            if not _tables_equal(target_tables, backup_tables):
                return "not done", "restored rows differ from the backup"
            if not _check_restored_secret_columns(target):
                return "not done", "restored rows differ from the backup"
            if not _restored_checksum_matches(document, target_tables):
                raise IntegrityRefusal(REFUSE_CHECKSUM)
        return "done", "newest backup restored every row"
    except IntegrityRefusal:
        raise
    except Exception:
        return "not done", "restore could not finish"
    finally:
        handle.cleanup()


def _issue_rows(
    schema_state: str,
    schema_detail: str,
    invariants_state: str,
    invariants_detail: str,
    freshness_state: str,
    freshness_detail: str,
    restore_state: str,
    restore_detail: str,
    rehearsal: CheckOutcome,
) -> list[IssueRow]:
    return [
        IssueRow(
            ROW_SCHEMA,
            schema_state,
            schema_detail,
            "page GET /owner/export",
        ),
        IssueRow(
            ROW_INVARIANTS,
            invariants_state,
            invariants_detail,
            "page GET /owner/export",
        ),
        IssueRow(
            ROW_FRESHNESS,
            freshness_state,
            freshness_detail,
            "newest store backup file",
        ),
        IssueRow(
            ROW_RESTORE,
            restore_state,
            restore_detail,
            "temp SQLite restore of newest backup",
        ),
        IssueRow(
            ROW_REHEARSAL,
            "done",
            rehearsal.detail,
            "temp SQLite backup and restore",
        ),
    ]


def _clean_cell(value) -> str:
    text = " ".join(str(value).split())
    return text.replace("|", "/")


def issue_body(rows: list[IssueRow], time_text: str) -> str:
    lines = [
        MARKER,
        "Updated: %s" % time_text,
        "",
        "| Check | State | Detail | Checked from |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| %s | %s | %s | %s |"
            % (
                _clean_cell(row.name),
                _clean_cell(row.state),
                _clean_cell(row.detail),
                _clean_cell(row.source),
            )
        )
    return "\n".join(lines) + "\n"


def _write_issue(client, rows: list[IssueRow], time_text: str) -> tuple[str, int]:
    if client is None:
        raise IntegrityRefusal("Refused: GitHub issue settings are not set.")
    body = issue_body(rows, time_text)
    try:
        existing = client.find_issue(ISSUE_TITLE)
        if existing is None:
            created = client.create_issue(ISSUE_TITLE, body)
            number = created.get("number") if isinstance(created, dict) else None
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                raise GitHubError("GitHub issue could not be created")
            return "Opened", number
        number = existing.get("number") if isinstance(existing, dict) else None
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            raise GitHubError("GitHub issue could not be found")
        client.update_issue(number, body)
        return "Updated", number
    except IntegrityRefusal:
        raise
    except GitHubError as error:
        raise IntegrityRefusal("Refused: %s." % error) from None
    except Exception:
        raise IntegrityRefusal("Refused: GitHub issue call failed.") from None


def _freshness(
    backup_tables: dict,
    live_tables: dict,
    created_at: str,
    now_dt: datetime,
) -> tuple[str, str]:
    age = now_dt - _parse_time(created_at)
    if age > timedelta(hours=FRESH_HOURS):
        return "not done", "newest backup is older than %d hours" % FRESH_HOURS
    if age < -timedelta(minutes=5):
        return "not done", "newest backup time is ahead"
    if not _tables_equal(backup_tables, live_tables):
        return "not done", "newest backup differs from live data"
    return "done", "newest backup matches live data"


def run_live(
    env=None,
    out=print,
    github=None,
    http_get=fetch,
    temp_parent: str | None = None,
    backup_dir=None,
    backup_file=None,
    now=None,
) -> int:
    source = os.environ if env is None else env
    try:
        rehearsal = run_clean_rehearsal(temp_parent=temp_parent)
    except IntegrityRefusal as error:
        out(error.line)
        return 1
    if now is None:
        now_dt = datetime.now(timezone.utc)
    elif callable(now):
        now_dt = now()
    else:
        now_dt = now
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc)
    time_text = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    base_url = _read_base_url(source)
    owner_set = _owner_token_is_set(source)
    if not base_url or not owner_set:
        rows = _issue_rows(
            "unknown",
            "owner key or base URL is not set",
            "unknown",
            "owner key or base URL is not set",
            "unknown",
            "owner key or base URL is not set",
            "unknown",
            "owner key or base URL is not set",
            rehearsal,
        )
        client = github
        if client is None:
            try:
                client = _github_from_env(source)
            except GitHubError:
                client = None
        if client is not None:
            try:
                _write_issue(client, rows, time_text)
            except IntegrityRefusal:
                pass
        out(UNKNOWN_LINE)
        return 0

    token = _read_setting(source, "VACUA_OWNER_TOKEN", MAX_TOKEN_LENGTH)
    try:
        client = github
        if client is None:
            client = _github_from_env(source)
        result = _safe_fetch(
            http_get,
            base_url + "/owner/export",
            headers={"Accept": "application/json", "Authorization": "Bearer " + token},
            timeout=TIMEOUT_SECONDS,
        )
        if result.outcome == "timeout":
            rows = _issue_rows(
                "unknown",
                "timed out",
                "unknown",
                "timed out",
                "unknown",
                "timed out",
                "unknown",
                "timed out",
                rehearsal,
            )
        elif result.outcome != "response" or result.status is None:
            detail = "answer too large" if result.outcome == "too_large" else "no answer"
            rows = _issue_rows(
                "unknown",
                detail,
                "unknown",
                detail,
                "unknown",
                detail,
                "unknown",
                detail,
                rehearsal,
            )
        elif result.status in (401, 403, 404):
            detail = "HTTP %s" % result.status
            rows = _issue_rows(
                "not done",
                detail,
                "not done",
                detail,
                "not done",
                detail,
                "not done",
                detail,
                rehearsal,
            )
        elif result.status != 200:
            detail = "HTTP %s" % result.status
            rows = _issue_rows(
                "unknown",
                detail,
                "unknown",
                detail,
                "unknown",
                detail,
                "unknown",
                detail,
                rehearsal,
            )
        else:
            try:
                raw_export = result.body.decode("utf-8")
            except UnicodeDecodeError:
                raise IntegrityRefusal(REFUSE_SCHEMA) from None
            document = parse_document(raw_export, verify_checksum=True)
            live_tables = document["tables"]
            problems = _row_invariant_problems(live_tables)
            if problems:
                invariants_state = "not done"
                invariants_detail = "%d rows outside value bounds" % len(problems)
            else:
                invariants_state = "done"
                invariants_detail = "all rows inside bounds"
            backup_document, backup_label = _load_latest_backup(
                source,
                client,
                backup_dir=backup_dir,
                backup_file=backup_file,
            )
            if backup_document is None:
                freshness_state = "unknown"
                freshness_detail = backup_label
                restore_state = "unknown"
                restore_detail = backup_label
            else:
                backup_tables = backup_document["tables"]
                freshness_state, freshness_detail = _freshness(
                    backup_tables,
                    live_tables,
                    backup_document["created_at"],
                    now_dt,
                )
                restore_state, restore_detail = _restore_backup_into_temp(
                    backup_document, temp_parent, live_tables
                )
            rows = _issue_rows(
                "done",
                "export matches schema",
                invariants_state,
                invariants_detail,
                freshness_state,
                freshness_detail,
                restore_state,
                restore_detail,
                rehearsal,
            )
        action, number = _write_issue(client, rows, time_text)
    except IntegrityRefusal as error:
        out(error.line)
        return 1
    except GitHubError as error:
        out("Refused: %s." % error)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1
    done = sum(1 for row in rows if row.state == "done")
    not_done = sum(1 for row in rows if row.state == "not done")
    unknown = sum(1 for row in rows if row.state == "unknown")
    out(
        "%s issue #%d: %d done, %d not done, %d unknown."
        % (action, number, done, not_done, unknown)
    )
    return 0


def run_rehearsal_main(out=print, temp_parent: str | None = None) -> int:
    try:
        outcome = run_clean_rehearsal(temp_parent=temp_parent)
    except IntegrityRefusal as error:
        out(error.line)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1
    out("PASS: rehearsal %s; every table, row and checksum matched." % outcome.detail)
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Prove the store is sound and can be restored."
    )
    parser.add_argument("--rehearsal", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--temp-dir", default=None)
    parser.add_argument("--backup-dir", default=None)
    parser.add_argument("--backup-file", default=None)
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    if args.rehearsal == args.live:
        out("Error: choose --rehearsal or --live.")
        return 1
    try:
        if args.rehearsal:
            return run_rehearsal_main(out=out, temp_parent=args.temp_dir)
        return run_live(
            out=out,
            temp_parent=args.temp_dir,
            backup_dir=args.backup_dir,
            backup_file=args.backup_file,
        )
    except IntegrityRefusal as error:
        out(error.line)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
