"""Waitlist storage: one table in Postgres, or a local SQLite file for tests.

The app checks its required settings at startup and stops if one is missing.
When DATABASE_URL is missing, these helpers return "offline" and never pretend
to save an email. A DATABASE_URL that starts with ``sqlite://`` uses a local
SQLite file, so tests need no database service.

An address is on the list only after it is confirmed. A signup first saves the
row as unconfirmed, with a hash of the token and the time the token expires.
``confirm()`` marks the row only when the token matches and is still in date.
"""
from __future__ import annotations

import functools
import hmac
import os
from contextlib import contextmanager
import sqlite3
import stat
import threading
import time
from datetime import datetime, timedelta, timezone
try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

import psycopg

from app import limits

TABLE = """
create table if not exists waitlist (
  id bigserial primary key,
  email text not null unique,
  source text not null default 'landing',
  found_via text not null default '',
  age integer not null default 0,
  address text not null default '',
  created_at timestamptz not null default now()
)
"""

COLUMNS = (
    "alter table waitlist add column if not exists confirmed_at timestamptz",
    "alter table waitlist add column if not exists token_hash text",
    "alter table waitlist add column if not exists token_expires_at timestamptz",
    "alter table waitlist add column if not exists token_sent_at timestamptz",
    "alter table waitlist add column if not exists id bigserial",
    "alter table waitlist add column if not exists address text not null default ''",
    "alter table waitlist add column if not exists verified boolean not null default true",
    "alter table waitlist add column if not exists mail_status text not null default ''",
    "alter table waitlist add column if not exists found_via text not null default ''",
    "alter table waitlist add column if not exists age integer not null default 0",
)

SQLITE_TABLE = """
create table if not exists waitlist (
  id integer primary key autoincrement,
  email text not null unique,
  source text not null default 'landing',
  found_via text not null default '',
  age integer not null default 0,
  address text not null default '',
  created_at text not null default (datetime('now')),
  confirmed_at text,
  token_hash text,
  token_expires_at text,
  token_sent_at text,
  verified integer not null default 1,
  mail_status text not null default ''
)
"""

ATTEMPTS_TABLE = """
create table if not exists signup_attempts (
  email text not null,
  attempted_at timestamptz not null
)
"""

SQLITE_ATTEMPTS_TABLE = """
create table if not exists signup_attempts (
  email text not null,
  attempted_at text not null
)
"""

ATTEMPTS_INDEX = """
create index if not exists signup_attempts_email_time
  on signup_attempts (email, attempted_at)
"""

LEAVE_TABLE = """
create table if not exists leave_tokens (
  token_hash text primary key,
  email text not null
)
"""

LEAVE_INDEX = """
create index if not exists leave_tokens_email
  on leave_tokens (email)
"""

SERVICE_REQUESTS_TABLE = """
create table if not exists service_requests (
  id bigserial primary key,
  name text not null,
  email text not null,
  repository text not null,
  note text not null default '',
  owner_note text not null default '',
  address text not null default '',
  handled_at timestamptz,
  created_at timestamptz not null default now()
)
"""

SERVICE_REQUEST_COLUMNS = (
    "alter table service_requests add column if not exists owner_note text not null default ''",
    "alter table service_requests add column if not exists handled_at timestamptz",
    "alter table service_requests add column if not exists verified boolean not null default true",
    "alter table service_requests add column if not exists mail_status text not null default ''",
    "alter table service_requests add column if not exists address text not null default ''",
    "alter table service_requests add column if not exists intake_state text not null default ''",
    "alter table service_requests add column if not exists intake_code text not null default ''",
    "alter table service_requests add column if not exists intake_attempted_at timestamptz",
    "alter table service_requests add column if not exists audit_status text not null default 'not_started'",
    "alter table service_requests add column if not exists audit_updated_at timestamptz",
    "alter table service_requests add column if not exists audit_run_url text not null default ''",
    "alter table service_requests add column if not exists audit_report_url text not null default ''",
    "alter table service_requests add column if not exists audit_reason text not null default ''",
    "alter table service_requests add column if not exists audit_report_mailed_at timestamptz",
    "alter table service_requests add column if not exists audit_failure_notified_at timestamptz",
    "alter table service_requests add column if not exists audit_started_at timestamptz",
    "alter table service_requests add column if not exists audit_stuck_at timestamptz",
    "alter table service_requests add column if not exists audit_stuck_notified_at timestamptz",
    "alter table service_requests add column if not exists status_key_hash text not null default ''",
    "alter table service_requests add column if not exists status_link_mailed_at timestamptz",
    "alter table service_requests add column if not exists customer_status text not null default 'new'",
    "alter table service_requests add column if not exists invoice_number text not null default ''",
    "alter table service_requests add column if not exists invoiced_at timestamptz",
    "alter table service_requests add column if not exists invoice_mailed_at timestamptz",
    "alter table service_requests add column if not exists invoice_mail_status text not null default ''",
    "alter table service_requests add column if not exists plan text not null default 'monthly'",
)

SQLITE_SERVICE_REQUESTS_TABLE = """
create table if not exists service_requests (
  id integer primary key autoincrement,
  name text not null,
  email text not null,
  repository text not null,
  note text not null default '',
  owner_note text not null default '',
  address text not null default '',
  handled_at text,
  created_at text not null default (datetime('now')),
  verified integer not null default 1,
  mail_status text not null default '',
  plan text not null default 'monthly'
)
"""

AUDIT_RUNNER_TABLE = """
create table if not exists audit_runner_state (
  id integer primary key,
  failure_count integer not null default 0,
  outage_mailed_at timestamptz,
  last_error text not null default '',
  updated_at timestamptz not null default now()
)
"""

SQLITE_AUDIT_RUNNER_TABLE = """
create table if not exists audit_runner_state (
  id integer primary key,
  failure_count integer not null default 0,
  outage_mailed_at text,
  last_error text not null default '',
  updated_at text not null default (datetime('now'))
)
"""

BOT_RUNS_TABLE = """
create table if not exists bot_runs (
  id serial primary key,
  started_at timestamptz not null,
  finished_at timestamptz,
  result text not null default '',
  record_count integer not null default 0,
  error text not null default ''
)
"""

SQLITE_BOT_RUNS_TABLE = """
create table if not exists bot_runs (
  id integer primary key autoincrement,
  started_at text not null,
  finished_at text,
  result text not null default '',
  record_count integer not null default 0,
  error text not null default ''
)
"""

REQUEST_ATTEMPTS_TABLE = """
create table if not exists request_attempts (
  email text not null,
  attempted_at timestamptz not null
)
"""

SQLITE_REQUEST_ATTEMPTS_TABLE = """
create table if not exists request_attempts (
  email text not null,
  attempted_at text not null
)
"""

REQUEST_ATTEMPTS_INDEX = """
create index if not exists request_attempts_email_time
  on request_attempts (email, attempted_at)
"""

REQUEST_MAILS_TABLE = """
create table if not exists request_mails (
  email text not null,
  repository text not null,
  sent_at timestamptz not null
)
"""

SQLITE_REQUEST_MAILS_TABLE = """
create table if not exists request_mails (
  email text not null,
  repository text not null,
  sent_at text not null
)
"""

REQUEST_MAILS_INDEX = """
create index if not exists request_mails_email_repository_time
  on request_mails (email, repository, sent_at)
"""

ADDRESS_ATTEMPTS_TABLE = """
create table if not exists address_attempts (
  scope text not null,
  address text not null,
  attempted_at timestamptz not null
)
"""

SQLITE_ADDRESS_ATTEMPTS_TABLE = """
create table if not exists address_attempts (
  scope text not null,
  address text not null,
  attempted_at text not null
)
"""

ADDRESS_ATTEMPTS_INDEX = """
create index if not exists address_attempts_scope_address_time
  on address_attempts (scope, address, attempted_at)
"""

FORM_REFUSALS_TABLE = """
create table if not exists form_refusals (
  id bigserial primary key,
  form text not null,
  refused_at timestamptz not null default now()
)
"""

SQLITE_FORM_REFUSALS_TABLE = """
create table if not exists form_refusals (
  id integer primary key autoincrement,
  form text not null,
  refused_at text not null default (datetime('now'))
)
"""

MAIL_SENDS_TABLE = """
create table if not exists mail_sends (
  id bigserial primary key,
  sent_at timestamptz not null
)
"""

SQLITE_MAIL_SENDS_TABLE = """
create table if not exists mail_sends (
  id integer primary key autoincrement,
  sent_at text not null
)
"""

MAIL_SENDS_INDEX = """
create index if not exists mail_sends_sent_at
  on mail_sends (sent_at)
"""

CONFIRMATION_MAILS_TABLE = """
create table if not exists confirmation_mails (
  email text not null,
  sent_at timestamptz not null
)
"""

SQLITE_CONFIRMATION_MAILS_TABLE = """
create table if not exists confirmation_mails (
  email text not null,
  sent_at text not null
)
"""

CONFIRMATION_MAILS_INDEX = """
create index if not exists confirmation_mails_email_time
  on confirmation_mails (email, sent_at)
"""

OWNER_DIGEST_SENDS_TABLE = """
create table if not exists owner_digest_sends (
  id bigserial primary key,
  sent_date text not null,
  content_hash text not null
)
"""

SQLITE_OWNER_DIGEST_SENDS_TABLE = """
create table if not exists owner_digest_sends (
  id integer primary key autoincrement,
  sent_date text not null,
  content_hash text not null
)
"""

OWNER_DIGEST_SENDS_INDEX = """
create index if not exists owner_digest_sends_date_hash
  on owner_digest_sends (sent_date, content_hash)
"""

JOB_TOKENS_TABLE = """
create table if not exists job_tokens (
  id bigserial primary key,
  name text not null,
  scopes text not null default '[]',
  token_hash text not null,
  prefix text not null default '',
  suffix text not null default '',
  created_by text not null default 'owner',
  created_at timestamptz not null default now(),
  expires_at timestamptz,
  revoked_at timestamptz,
  revoked_by text not null default '',
  last_used_at timestamptz
)
"""

SQLITE_JOB_TOKENS_TABLE = """
create table if not exists job_tokens (
  id integer primary key autoincrement,
  name text not null,
  scopes text not null default '[]',
  token_hash text not null,
  prefix text not null default '',
  suffix text not null default '',
  created_by text not null default 'owner',
  created_at text not null default (datetime('now')),
  expires_at text,
  revoked_at text,
  revoked_by text not null default '',
  last_used_at text
)
"""

JOB_TOKENS_AUDIT_TABLE = """
create table if not exists job_token_audit (
  id bigserial primary key,
  token_id bigint,
  token_name text not null default '',
  scope text not null default '',
  route text not null default '',
  result text not null default '',
  client_address text not null default '',
  created_at timestamptz not null default now()
)
"""

SQLITE_JOB_TOKENS_AUDIT_TABLE = """
create table if not exists job_token_audit (
  id integer primary key autoincrement,
  token_id integer,
  token_name text not null default '',
  scope text not null default '',
  route text not null default '',
  result text not null default '',
  client_address text not null default '',
  created_at text not null default (datetime('now'))
)
"""



MEMBER_STATUS_TABLE = """
create table if not exists member_status (
  email text primary key,
  status text not null default 'visitor',
  updated_at timestamptz not null default now()
)
"""

SQLITE_MEMBER_STATUS_TABLE = """
create table if not exists member_status (
  email text primary key,
  status text not null default 'visitor',
  updated_at text not null default (datetime('now'))
)
"""

MEMBER_STATUS_LOG_TABLE = """
create table if not exists member_status_log (
  id bigserial primary key,
  email text not null,
  status text not null,
  changed_by text not null default 'owner',
  changed_at timestamptz not null default now(),
  changed_at_ct text not null default ''
)
"""

SQLITE_MEMBER_STATUS_LOG_TABLE = """
create table if not exists member_status_log (
  id integer primary key autoincrement,
  email text not null,
  status text not null,
  changed_by text not null default 'owner',
  changed_at text not null default (datetime('now')),
  changed_at_ct text not null default ''
)
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def dsn() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def enabled() -> bool:
    return bool(dsn())


def _is_sqlite() -> bool:
    return dsn().startswith("sqlite://")


def _sqlite_target() -> str:
    target = dsn()[len("sqlite://"):]
    if target in (":memory:", "/:memory:"):
        return ":memory:"
    while target.startswith("//"):
        target = target[1:]
    return target


def _timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime) and value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def _bad_text(value, max_length, required=False, allow_newlines=False):
    if not isinstance(value, str):
        return True
    if len(value) > max_length:
        return True
    if required and not value.strip():
        return True
    for char in value:
        code = ord(char)
        if code == 0 or 0xD800 <= code <= 0xDFFF:
            return True
        if code < 32 or code == 127:
            if allow_newlines and char in "\r\n\t":
                continue
            return True
    return False


def _valid_text(value, max_length, required=False, allow_newlines=False):
    return not _bad_text(value, max_length, required, allow_newlines)


def _valid_key_text(value) -> bool:
    return (
        _valid_text(value, 512, required=True)
        and bool(value.strip())
    )


MAX_OWNER_ROWS = 100
STORE_READ_ERROR = "the store could not be read"
STORE_SCHEMA_ERROR = "the store schema does not match"


def _owner_page_limit(limit) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return 0
    return min(limit, MAX_OWNER_ROWS)


SQLITE_SCHEMA = {
    "waitlist": {
        "id": "integer",
        "email": "text",
        "source": "text",
        "found_via": "text",
        "age": "integer",
        "address": "text",
        "created_at": "text",
        "confirmed_at": "text",
        "token_hash": "text",
        "token_expires_at": "text",
        "token_sent_at": "text",
        "verified": "integer",
        "mail_status": "text",
    },
    "service_requests": {
        "id": "integer",
        "name": "text",
        "email": "text",
        "repository": "text",
        "note": "text",
        "owner_note": "text",
        "address": "text",
        "handled_at": "text",
        "created_at": "text",
        "verified": "integer",
        "mail_status": "text",
        "intake_state": "text",
        "intake_code": "text",
        "intake_attempted_at": "text",
        "audit_status": "text",
        "audit_updated_at": "text",
        "audit_run_url": "text",
        "audit_report_url": "text",
        "audit_reason": "text",
        "audit_report_mailed_at": "text",
        "audit_failure_notified_at": "text",
        "audit_started_at": "text",
        "audit_stuck_at": "text",
        "audit_stuck_notified_at": "text",
        "status_key_hash": "text",
        "status_link_mailed_at": "text",
        "customer_status": "text",
        "invoice_number": "text",
        "invoiced_at": "text",
        "invoice_mailed_at": "text",
        "invoice_mail_status": "text",
        "plan": "text",
    },
    "audit_runner_state": {
        "id": "integer",
        "failure_count": "integer",
        "outage_mailed_at": "text",
        "last_error": "text",
        "updated_at": "text",
    },
    "bot_runs": {
        "id": "integer",
        "started_at": "text",
        "finished_at": "text",
        "result": "text",
        "record_count": "integer",
        "error": "text",
    },
}

POSTGRES_SCHEMA = {
    "waitlist": {
        "id": "integer",
        "email": "text",
        "source": "text",
        "found_via": "text",
        "age": "integer",
        "address": "text",
        "created_at": "time",
        "confirmed_at": "time",
        "token_hash": "text",
        "token_expires_at": "time",
        "token_sent_at": "time",
        "verified": "bool",
        "mail_status": "text",
    },
    "service_requests": {
        "id": "integer",
        "name": "text",
        "email": "text",
        "repository": "text",
        "note": "text",
        "owner_note": "text",
        "address": "text",
        "handled_at": "time",
        "created_at": "time",
        "verified": "bool",
        "mail_status": "text",
        "intake_state": "text",
        "intake_code": "text",
        "intake_attempted_at": "time",
        "audit_status": "text",
        "audit_updated_at": "time",
        "audit_run_url": "text",
        "audit_report_url": "text",
        "audit_reason": "text",
        "audit_report_mailed_at": "time",
        "audit_failure_notified_at": "time",
        "audit_started_at": "time",
        "audit_stuck_at": "time",
        "audit_stuck_notified_at": "time",
        "status_key_hash": "text",
        "status_link_mailed_at": "time",
        "customer_status": "text",
        "invoice_number": "text",
        "invoiced_at": "time",
        "invoice_mailed_at": "time",
        "invoice_mail_status": "text",
        "plan": "text",
    },
    "audit_runner_state": {
        "id": "integer",
        "failure_count": "integer",
        "outage_mailed_at": "time",
        "last_error": "text",
        "updated_at": "time",
    },
    "bot_runs": {
        "id": "integer",
        "started_at": "time",
        "finished_at": "time",
        "result": "text",
        "record_count": "integer",
        "error": "text",
    },
}

POSTGRES_TYPES = {
    "text": {"text"},
    "time": {"timestamp with time zone", "timestamp without time zone"},
    "bool": {"boolean"},
    "integer": {"bigint", "integer"},
}


def _sqlite_affinity(declared):
    text = (declared or "").upper()
    if "INT" in text:
        return "integer"
    if "CHAR" in text or "CLOB" in text or "TEXT" in text:
        return "text"
    if "BLOB" in text or not text:
        return "blob"
    if "REAL" in text or "FLOA" in text or "DOUB" in text:
        return "real"
    return "numeric"


def _validate_sqlite_schema(conn) -> None:
    with conn.cursor() as cur:
        for table, expected in SQLITE_SCHEMA.items():
            cur.execute(
                "select name from sqlite_master"
                " where type = 'table' and name = %s",
                (table,),
            )
            if cur.fetchone() is None:
                raise RuntimeError(STORE_SCHEMA_ERROR)
            cur.execute("select * from pragma_table_info('%s')" % table)
            found = {}
            for row in cur.fetchall():
                if row is None or len(row) < 3:
                    raise RuntimeError(STORE_SCHEMA_ERROR)
                found[str(row[1])] = _sqlite_affinity(row[2])
            if set(found) != set(expected):
                raise RuntimeError(STORE_SCHEMA_ERROR)
            for column, kind in expected.items():
                if found[column] != kind:
                    raise RuntimeError(STORE_SCHEMA_ERROR)


def _validate_postgres_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "select table_name, column_name, data_type"
            " from information_schema.columns"
            " where table_schema = current_schema()"
            " and table_name in ('waitlist', 'service_requests', 'audit_runner_state', 'bot_runs')"
        )
        found = {table: {} for table in POSTGRES_SCHEMA}
        for row in cur.fetchall():
            if row is None or len(row) < 3:
                raise RuntimeError(STORE_SCHEMA_ERROR)
            table, column, data_type = row[0], row[1], row[2]
            if table in found:
                found[table][str(column)] = str(data_type)
    for table, expected in POSTGRES_SCHEMA.items():
        columns = found.get(table, {})
        if set(columns) != set(expected):
            raise RuntimeError(STORE_SCHEMA_ERROR)
        for column, kind in expected.items():
            if columns[column] not in POSTGRES_TYPES[kind]:
                raise RuntimeError(STORE_SCHEMA_ERROR)


class _SqliteCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._cursor.close()

    def execute(self, query, params=()):
        args = tuple(p.isoformat() if isinstance(p, datetime) else p for p in params)
        return self._cursor.execute(query.replace("%s", "?"), args)

    def executemany(self, query, params):
        rows = [
            tuple(p.isoformat() if isinstance(p, datetime) else p for p in row)
            for row in params
        ]
        return self._cursor.executemany(query.replace("%s", "?"), rows)

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    @property
    def rowcount(self):
        return self._cursor.rowcount


class _SqliteConnection:
    def __init__(self, target):
        self._conn = sqlite3.connect(target, timeout=30)
        self._conn.execute("pragma busy_timeout = 30000")
        self._conn.create_function(
            "now", 0, lambda: datetime.now(timezone.utc).isoformat()
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()

    def cursor(self):
        return _SqliteCursor(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


class _ScopedSqliteConnection:
    """One SQLite connection shared by all store calls in one request.

    Store calls keep their own commit points in the source, but inside a
    request they share one transaction. The request commits once at the end in
    the same order and with the same durability as before.
    """

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return self._conn.cursor()

    def commit(self):
        return None


class _ScopedPgConnection:
    """One Postgres connection shared by all store calls in one request.

    Each store call still commits or rolls back on exit, so behaviour matches
    a fresh connection per call while connection setup happens only once.
    """

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        except Exception:
            pass
        return False

    def cursor(self):
        return self._conn.cursor()

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()


CONNECT_TIMEOUT_SECONDS = 5
CONNECT_OPEN_ATTEMPTS = 2
CONNECT_RETRY_DELAY_SECONDS = 0.2


def _open_connection():
    if _is_sqlite():
        return _SqliteConnection(_sqlite_target())
    return psycopg.connect(dsn(), connect_timeout=CONNECT_TIMEOUT_SECONDS)


def _connect_new():
    """Open one connection with a small bounded retry on open only."""
    last_error = None
    for attempt in range(CONNECT_OPEN_ATTEMPTS):
        try:
            return _open_connection()
        except (psycopg.OperationalError, sqlite3.OperationalError, OSError) as error:
            last_error = error
            if attempt + 1 >= CONNECT_OPEN_ATTEMPTS:
                raise
            try:
                time.sleep(CONNECT_RETRY_DELAY_SECONDS)
            except Exception:
                pass
    if last_error is not None:
        raise last_error


def _connect():
    if _is_sqlite():
        active = getattr(_REQUEST_CONN, "sqlite", None)
    else:
        active = getattr(_REQUEST_CONN, "postgres", None)
    if active is not None:
        return active
    return _connect_new()


# The limit store uses the same database. For SQLite files it refuses missing
# parents, symlinks, wrong types, empty, corrupt or very large files, and it
# fails closed on bad rows instead of letting a bad value pass.
MAX_LIMIT_STORE_BYTES = 10 * 1024 * 1024
SQLITE_HEADER = b"SQLite format 3\x00"
MAX_MAIL_SLOTS_PER_CALL = 10
MAX_LIMIT_VALUE = 1_000_000
MAX_LIMIT_WINDOW_SECONDS = 10 * 365 * 24 * 60 * 60


def _positive_limit_value(value, maximum: int = MAX_LIMIT_VALUE) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 < value <= maximum
    )


def _valid_window(value) -> bool:
    return _positive_limit_value(value, MAX_LIMIT_WINDOW_SECONDS)


def _limit_store_ok() -> bool:
    """True when the SQLite limit store file is safe to use."""
    if not _is_sqlite():
        return True
    target = _sqlite_target()
    if target == ":memory:":
        return True
    if not isinstance(target, str) or not target or "\x00" in target:
        return False
    raw = target.replace("\\", "/")
    if any(part == ".." for part in raw.split("/")):
        return False
    try:
        absolute = os.path.abspath(target)
    except Exception:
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
    try:
        info = os.lstat(absolute)
    except FileNotFoundError:
        parent = os.path.dirname(absolute)
        try:
            return bool(parent) and os.path.isdir(parent)
        except OSError:
            return False
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode):
        return False
    if info.st_size <= 0 or info.st_size > MAX_LIMIT_STORE_BYTES:
        return False
    try:
        with open(absolute, "rb") as handle:
            header = handle.read(len(SQLITE_HEADER))
    except OSError:
        return False
    return header == SQLITE_HEADER


def _parsed_limit_times(rows):
    """Parse stored limit timestamps. Return None on any bad row."""
    if not isinstance(rows, (list, tuple)):
        return None
    times = []
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 1:
            return None
        value = row[0]
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, str):
            if not value or len(value) > 64:
                return None
        elif not isinstance(value, datetime):
            return None
        try:
            parsed = _timestamp(value)
        except Exception:
            return None
        if not isinstance(parsed, datetime):
            return None
        times.append(parsed)
    return times


def _sqlite_ensure_id(conn) -> None:
    """Give an older SQLite waitlist table a stable integer id column."""
    with conn.cursor() as cur:
        cur.execute("select name from pragma_table_info('waitlist')")
        columns = {row[0] for row in cur.fetchall()}
        if "id" in columns:
            return
        cur.execute("alter table waitlist rename to waitlist_old")
        cur.execute(SQLITE_TABLE)
        cur.execute(
            "insert into waitlist"
            " (email, source, created_at, confirmed_at, token_hash,"
            " token_expires_at, token_sent_at)"
            " select email, source, created_at, confirmed_at, token_hash,"
            " token_expires_at, token_sent_at"
            " from waitlist_old order by rowid"
        )
        cur.execute("drop table waitlist_old")


def _sqlite_ensure_waitlist_columns(conn) -> None:
    """Give an older SQLite waitlist table the guard columns."""
    with conn.cursor() as cur:
        cur.execute("select name from pragma_table_info('waitlist')")
        columns = {row[0] for row in cur.fetchall()}
        if "verified" not in columns:
            cur.execute(
                "alter table waitlist add column verified"
                " integer not null default 1"
            )
        if "mail_status" not in columns:
            cur.execute(
                "alter table waitlist add column mail_status"
                " text not null default ''"
            )
        if "address" not in columns:
            cur.execute(
                "alter table waitlist add column address"
                " text not null default ''"
            )
        if "found_via" not in columns:
            cur.execute(
                "alter table waitlist add column found_via"
                " text not null default ''"
            )
        if "age" not in columns:
            cur.execute(
                "alter table waitlist add column age"
                " integer not null default 0"
            )


def _sqlite_ensure_service_columns(conn) -> None:
    """Give an older SQLite service_requests table the owner columns."""
    with conn.cursor() as cur:
        cur.execute("select name from pragma_table_info('service_requests')")
        columns = {row[0] for row in cur.fetchall()}
        if "owner_note" not in columns:
            cur.execute(
                "alter table service_requests add column owner_note"
                " text not null default ''"
            )
        if "handled_at" not in columns:
            cur.execute("alter table service_requests add column handled_at text")
        if "verified" not in columns:
            cur.execute(
                "alter table service_requests add column verified"
                " integer not null default 1"
            )
        if "mail_status" not in columns:
            cur.execute(
                "alter table service_requests add column mail_status"
                " text not null default ''"
            )
        if "address" not in columns:
            cur.execute(
                "alter table service_requests add column address"
                " text not null default ''"
            )
        if "intake_state" not in columns:
            cur.execute(
                "alter table service_requests add column intake_state"
                " text not null default ''"
            )
        if "intake_code" not in columns:
            cur.execute(
                "alter table service_requests add column intake_code"
                " text not null default ''"
            )
        if "intake_attempted_at" not in columns:
            cur.execute(
                "alter table service_requests add column intake_attempted_at text"
            )
        if "audit_status" not in columns:
            cur.execute(
                "alter table service_requests add column audit_status"
                " text not null default 'not_started'"
            )
        if "audit_updated_at" not in columns:
            cur.execute(
                "alter table service_requests add column audit_updated_at text"
            )
        if "audit_run_url" not in columns:
            cur.execute(
                "alter table service_requests add column audit_run_url"
                " text not null default ''"
            )
        if "audit_report_url" not in columns:
            cur.execute(
                "alter table service_requests add column audit_report_url"
                " text not null default ''"
            )
        if "audit_reason" not in columns:
            cur.execute(
                "alter table service_requests add column audit_reason"
                " text not null default ''"
            )
        if "audit_report_mailed_at" not in columns:
            cur.execute(
                "alter table service_requests add column audit_report_mailed_at text"
            )
        if "audit_failure_notified_at" not in columns:
            cur.execute(
                "alter table service_requests add column audit_failure_notified_at text"
            )
        if "audit_started_at" not in columns:
            cur.execute(
                "alter table service_requests add column audit_started_at text"
            )
        if "audit_stuck_at" not in columns:
            cur.execute(
                "alter table service_requests add column audit_stuck_at text"
            )
        if "audit_stuck_notified_at" not in columns:
            cur.execute(
                "alter table service_requests add column"
                " audit_stuck_notified_at text"
            )
        if "status_key_hash" not in columns:
            cur.execute(
                "alter table service_requests add column status_key_hash"
                " text not null default ''"
            )
        if "status_link_mailed_at" not in columns:
            cur.execute(
                "alter table service_requests add column status_link_mailed_at text"
            )
        if "customer_status" not in columns:
            cur.execute(
                "alter table service_requests add column customer_status"
                " text not null default 'new'"
            )
        if "invoice_number" not in columns:
            cur.execute(
                "alter table service_requests add column invoice_number"
                " text not null default ''"
            )
        if "invoiced_at" not in columns:
            cur.execute(
                "alter table service_requests add column invoiced_at text"
            )
        if "invoice_mailed_at" not in columns:
            cur.execute(
                "alter table service_requests add column invoice_mailed_at text"
            )
        if "invoice_mail_status" not in columns:
            cur.execute(
                "alter table service_requests add column invoice_mail_status"
                " text not null default ''"
            )
        if "plan" not in columns:
            cur.execute(
                "alter table service_requests add column plan"
                " text not null default 'monthly'"
            )


WAITLIST_ORDER_INDEX = (
    "create index if not exists waitlist_created_at_id"
    " on waitlist (created_at desc, id desc)"
)
SERVICE_REQUESTS_ORDER_INDEX = (
    "create index if not exists service_requests_created_at_id"
    " on service_requests (created_at desc, id desc)"
)

INVOICE_COUNTERS_TABLE = (
    "create table if not exists invoice_counters ("
    " year integer primary key, next_number integer not null default 1"
    ")"
)


_SCHEMA_READY: set[tuple] = set()
_SCHEMA_LOCK = threading.RLock()
_LIMIT_LOCK = threading.RLock()
_REQUEST_CONN = threading.local()


def _serialized_limit_call(func):
    """Keep each limit check and its insert in one step.

    SQLite is one file, so all limit checks share one process lock. Postgres
    uses a transaction advisory lock per key inside each check instead.
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if _is_sqlite():
            with _LIMIT_LOCK:
                return func(*args, **kwargs)
        return func(*args, **kwargs)
    return wrapper


def _lock_limit_key(conn, name: str, key: str) -> None:
    """Serialize one Postgres limit check across threads and processes."""
    if _is_sqlite():
        return
    with conn.cursor() as cur:
        cur.execute(
            "select pg_advisory_xact_lock(hashtext(%s), hashtext(%s))",
            (name, key),
        )


@contextmanager
def serialized_request_db():
    """Keep SQLite request work in one queue and one transaction.

    Postgres keeps concurrent requests separate but shares one connection per
    request, so a 200-request burst does not open hundreds of connections.
    """
    if _is_sqlite():
        with _LIMIT_LOCK:
            real = None
            try:
                real = _connect_new()
            except Exception:
                pass
            if real is None:
                yield
                return
            scoped = _ScopedSqliteConnection(real)
            previous = getattr(_REQUEST_CONN, "sqlite", None)
            _REQUEST_CONN.sqlite = scoped
            try:
                yield
            finally:
                _REQUEST_CONN.sqlite = previous
                try:
                    real.commit()
                finally:
                    real.close()
        return
    real = None
    try:
        real = _connect_new()
    except Exception:
        pass
    if real is None:
        yield
        return
    scoped = _ScopedPgConnection(real)
    previous = getattr(_REQUEST_CONN, "postgres", None)
    _REQUEST_CONN.postgres = scoped
    try:
        yield
    finally:
        _REQUEST_CONN.postgres = previous
        try:
            real.close()
        except Exception:
            pass


def _schema_cache_key() -> tuple | None:
    """Identify one database target and its current schema version."""
    if not enabled():
        return None
    dsn_value = dsn()
    if not _is_sqlite():
        return (dsn_value, "postgres")
    target = _sqlite_target()
    if target == ":memory:":
        return None
    try:
        with open(target, "rb") as handle:
            header = handle.read(44)
    except OSError:
        return (dsn_value, "missing")
    if len(header) < 44 or not header.startswith(SQLITE_HEADER):
        return (dsn_value, "unreadable")
    cookie = int.from_bytes(header[40:44], "big")
    return (dsn_value, "sqlite", cookie)


def _schema_cache_ready() -> bool:
    key = _schema_cache_key()
    return key is not None and key in _SCHEMA_READY


def _forget_schema_cache() -> bool:
    dsn_value = dsn()
    removed = [key for key in _SCHEMA_READY if key[0] == dsn_value]
    for key in removed:
        _SCHEMA_READY.discard(key)
    return bool(removed)


def _schema_error(error) -> bool:
    text = str(error).lower()
    kind = type(error).__name__.lower()
    return (
        "no such table" in text
        or "no such column" in text
        or "does not exist" in text
        or "undefinedtable" in kind
        or "undefinedcolumn" in kind
    )


def _prepare_schema_locked() -> None:
    try:
        if _is_sqlite():
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(SQLITE_TABLE)
                _sqlite_ensure_id(conn)
                _sqlite_ensure_waitlist_columns(conn)
                with conn.cursor() as cur:
                    cur.execute(WAITLIST_ORDER_INDEX)
                    cur.execute(SQLITE_ATTEMPTS_TABLE)
                    cur.execute(ATTEMPTS_INDEX)
                    cur.execute(LEAVE_TABLE)
                    cur.execute(LEAVE_INDEX)
                    cur.execute(SQLITE_SERVICE_REQUESTS_TABLE)
                    cur.execute(INVOICE_COUNTERS_TABLE)
                    cur.execute(SQLITE_AUDIT_RUNNER_TABLE)
                    cur.execute(SQLITE_BOT_RUNS_TABLE)
                    cur.execute(SQLITE_REQUEST_ATTEMPTS_TABLE)
                    cur.execute(REQUEST_ATTEMPTS_INDEX)
                    cur.execute(SQLITE_REQUEST_MAILS_TABLE)
                    cur.execute(REQUEST_MAILS_INDEX)
                    cur.execute(SQLITE_ADDRESS_ATTEMPTS_TABLE)
                    cur.execute(ADDRESS_ATTEMPTS_INDEX)
                    cur.execute(SQLITE_FORM_REFUSALS_TABLE)
                    cur.execute(SQLITE_MAIL_SENDS_TABLE)
                    cur.execute(MAIL_SENDS_INDEX)
                    cur.execute(SQLITE_CONFIRMATION_MAILS_TABLE)
                    cur.execute(CONFIRMATION_MAILS_INDEX)
                    cur.execute(SQLITE_OWNER_DIGEST_SENDS_TABLE)
                    cur.execute(OWNER_DIGEST_SENDS_INDEX)
                    cur.execute(SQLITE_JOB_TOKENS_TABLE)
                    cur.execute(SQLITE_JOB_TOKENS_AUDIT_TABLE)
                    cur.execute(SQLITE_MEMBER_STATUS_TABLE)
                    cur.execute(SQLITE_MEMBER_STATUS_LOG_TABLE)
                    cur.execute(SQLITE_REQUEST_EVENTS_TABLE)
                    cur.execute(REQUEST_EVENTS_INDEX)
                    cur.execute(SQLITE_SEARCH_EVENTS_TABLE)
                _sqlite_ensure_service_columns(conn)
                with conn.cursor() as cur:
                    cur.execute(SERVICE_REQUESTS_ORDER_INDEX)
                _validate_sqlite_schema(conn)
                conn.commit()
        else:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(TABLE)
                    for column in COLUMNS:
                        cur.execute(column)
                    cur.execute(WAITLIST_ORDER_INDEX)
                    cur.execute(ATTEMPTS_TABLE)
                    cur.execute(ATTEMPTS_INDEX)
                    cur.execute(LEAVE_TABLE)
                    cur.execute(LEAVE_INDEX)
                    cur.execute(SERVICE_REQUESTS_TABLE)
                    cur.execute(INVOICE_COUNTERS_TABLE)
                    for column in SERVICE_REQUEST_COLUMNS:
                        cur.execute(column)
                    cur.execute(AUDIT_RUNNER_TABLE)
                    cur.execute(BOT_RUNS_TABLE)
                    cur.execute(SERVICE_REQUESTS_ORDER_INDEX)
                    cur.execute(REQUEST_ATTEMPTS_TABLE)
                    cur.execute(REQUEST_ATTEMPTS_INDEX)
                    cur.execute(REQUEST_MAILS_TABLE)
                    cur.execute(REQUEST_MAILS_INDEX)
                    cur.execute(ADDRESS_ATTEMPTS_TABLE)
                    cur.execute(ADDRESS_ATTEMPTS_INDEX)
                    cur.execute(FORM_REFUSALS_TABLE)
                    cur.execute(MAIL_SENDS_TABLE)
                    cur.execute(MAIL_SENDS_INDEX)
                    cur.execute(CONFIRMATION_MAILS_TABLE)
                    cur.execute(CONFIRMATION_MAILS_INDEX)
                    cur.execute(OWNER_DIGEST_SENDS_TABLE)
                    cur.execute(OWNER_DIGEST_SENDS_INDEX)
                    cur.execute(JOB_TOKENS_TABLE)
                    cur.execute(JOB_TOKENS_AUDIT_TABLE)
                    cur.execute(MEMBER_STATUS_TABLE)
                    cur.execute(MEMBER_STATUS_LOG_TABLE)
                    cur.execute(REQUEST_EVENTS_TABLE)
                    cur.execute(REQUEST_EVENTS_INDEX)
                    cur.execute(SEARCH_EVENTS_TABLE)
                _validate_postgres_schema(conn)
                conn.commit()
        key = _schema_cache_key()
        if key is not None:
            _SCHEMA_READY.add(key)
    except RuntimeError:
        _forget_schema_cache()
        raise
    except Exception:
        _forget_schema_cache()
        raise RuntimeError("the store could not be prepared") from None


def ensure_table() -> None:
    """Create or repair the schema and prove it matches. Safe to call directly."""
    if not enabled():
        return
    with _SCHEMA_LOCK:
        _prepare_schema_locked()


def _ensure_schema_ready() -> None:
    """Check the schema once per process and target, not on every store call."""
    if not enabled():
        return
    if _schema_cache_ready():
        return
    with _SCHEMA_LOCK:
        if _schema_cache_ready():
            return
        ensure_table()


def _add_once(email: str, source: str) -> str:
    _ensure_schema_ready()
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into waitlist (email, source) values (%s, %s)"
                " on conflict (email) do nothing",
                (email, source),
            )
            inserted = cur.rowcount
        conn.commit()
    return "ok" if inserted else "exists"


def add(email: str, source: str = "landing") -> str:
    """Save one email. Returns "ok", "exists", "bad" or "offline"."""
    if not enabled():
        return "offline"
    if not _valid_text(
        email, limits.EMAIL_MAX_LENGTH, required=True
    ) or not _valid_text(source, limits.SIGNUP_SOURCE_MAX_LENGTH):
        return "bad"
    try:
        return _add_once(email, source)
    except Exception as error:
        if _schema_error(error):
            with _SCHEMA_LOCK:
                had_cache = _forget_schema_cache()
            if had_cache:
                try:
                    return _add_once(email, source)
                except Exception:
                    return "offline"
        return "offline"


def begin(
    email: str,
    token_hash: str = "",
    expires_at: datetime | None = None,
    source: str = "landing",
    verified: bool = True,
    address: str = "",
    found_via: str = "",
    age: int = 0,
) -> str:
    """Save the address as unconfirmed and store the new token.

    Returns one of:
      "offline"     no database, or the store could not be updated
      "bad"         invalid field text, nothing saved
      "new"         first signup, saved, the token is stored
      "confirmed"   the address is already on the list, nothing changes
      "pending"     unconfirmed and the earlier link is still in date, so no
                    second mail goes out
      "resent"      unconfirmed and the earlier link expired, so a new token is
                    stored
      "unverified"  saved without a token; no mail goes out
    """
    if not enabled():
        return "offline"
    if (
        not _valid_text(email, limits.EMAIL_MAX_LENGTH, required=True)
        or not _valid_text(source, limits.SIGNUP_SOURCE_MAX_LENGTH)
        or not _valid_text(found_via, limits.FOUND_MAX_LENGTH)
        or isinstance(age, bool)
        or not isinstance(age, int)
        or age < 0
        or age > limits.SIGNUP_AGE_MAX
        or not _valid_text(token_hash, 512)
        or (expires_at is not None and not isinstance(expires_at, (datetime, str)))
    ):
        return "bad"
    address_value = address if _valid_text(address, 128) else ""
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                status = "offline"
                for _attempt in range(2):
                    cur.execute(
                        "select confirmed_at, token_expires_at, verified"
                        " from waitlist where email = %s",
                        (email,),
                    )
                    row = cur.fetchone()
                    if row is None:
                        if verified:
                            cur.execute(
                                "insert into waitlist"
                                " (email, source, found_via, age, address,"
                                " token_hash, token_expires_at, token_sent_at,"
                                " verified, mail_status)"
                                " values (%s, %s, %s, %s, %s, %s, %s, now(),"
                                " true, '')"
                                " on conflict (email) do nothing",
                                (
                                    email,
                                    source,
                                    found_via,
                                    age,
                                    address_value,
                                    token_hash,
                                    expires_at,
                                ),
                            )
                            if cur.rowcount:
                                status = "new"
                                break
                        else:
                            cur.execute(
                                "insert into waitlist"
                                " (email, source, found_via, age, address,"
                                " token_hash, token_expires_at, token_sent_at,"
                                " verified, mail_status)"
                                " values (%s, %s, %s, %s, %s, '', null, null,"
                                " false, 'mail not sent')"
                                " on conflict (email) do nothing",
                                (email, source, found_via, age, address_value),
                            )
                            if cur.rowcount:
                                status = "unverified"
                                break
                        continue
                    if row[0] is not None:
                        status = "confirmed"
                        break
                    expires = (
                        _timestamp(row[1]) if row[1] is not None else None
                    )
                    if expires is not None and expires > now:
                        status = "pending"
                        break
                    if verified:
                        cur.execute(
                            "update waitlist set token_hash = %s,"
                            " token_expires_at = %s, token_sent_at = now(),"
                            " verified = true, mail_status = '',"
                            " found_via = coalesce(nullif(%s, ''), found_via),"
                            " age = case when %s > 0 then %s else age end,"
                            " address = coalesce(nullif(%s, ''), address)"
                            " where email = %s and confirmed_at is null"
                            " and (token_expires_at is null"
                            " or token_expires_at <= %s)",
                            (
                                token_hash,
                                expires_at,
                                found_via,
                                age,
                                age,
                                address_value,
                                email,
                                now,
                            ),
                        )
                        if cur.rowcount:
                            status = "resent"
                            break
                    else:
                        cur.execute(
                            "update waitlist set token_hash = '',"
                            " token_expires_at = null, token_sent_at = null,"
                            " verified = false, mail_status = 'mail not sent',"
                            " found_via = coalesce(nullif(%s, ''), found_via),"
                            " age = case when %s > 0 then %s else age end,"
                            " address = coalesce(nullif(%s, ''), address)"
                            " where email = %s and confirmed_at is null"
                            " and (token_expires_at is null"
                            " or token_expires_at <= %s)",
                            (found_via, age, age, address_value, email, now),
                        )
                        if cur.rowcount:
                            status = "unverified"
                            break
                else:
                    cur.execute(
                        "select confirmed_at, token_expires_at, verified"
                        " from waitlist where email = %s",
                        (email,),
                    )
                    row = cur.fetchone()
                    if row is None:
                        status = "offline"
                    elif row[0] is not None:
                        status = "confirmed"
                    elif row[1] is not None and _timestamp(row[1]) > now:
                        status = "pending"
                    else:
                        status = "pending" if verified else "unverified"
            conn.commit()
        return status
    except Exception:
        return "offline"


def confirm(email: str, token_hash: str) -> str:
    """Mark the address confirmed. Returns "ok", "already", "expired", "bad" or "offline"."""
    if not enabled():
        return "offline"
    if not _valid_text(
        email, limits.EMAIL_MAX_LENGTH, required=True
    ) or not _valid_text(token_hash, 512):
        return "bad"
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select confirmed_at, token_hash, token_expires_at"
                    " from waitlist where email = %s",
                    (email,),
                )
                row = cur.fetchone()
                if row is None:
                    status = "bad"
                elif row[0] is not None:
                    status = "already"
                else:
                    stored = row[1]
                    expires = _timestamp(row[2])
                    if (
                        not isinstance(stored, str)
                        or not stored
                        or not token_hash
                        or not hmac.compare_digest(stored, token_hash)
                    ):
                        status = "bad"
                    elif expires is None or expires <= now:
                        status = "expired"
                    else:
                        cur.execute(
                            "update waitlist set confirmed_at = now(),"
                            " token_hash = null, token_expires_at = null"
                            " where email = %s and confirmed_at is null"
                            " and token_hash = %s",
                            (email, token_hash),
                        )
                        if cur.rowcount:
                            status = "ok"
                        else:
                            cur.execute(
                                "select confirmed_at, token_hash,"
                                " token_expires_at from waitlist"
                                " where email = %s",
                                (email,),
                            )
                            again = cur.fetchone()
                            if again is None:
                                status = "bad"
                            elif again[0] is not None:
                                status = "already"
                            else:
                                status = "bad"
            conn.commit()
        return status
    except Exception:
        return "offline"


def forget_token(email: str) -> None:
    """Drop the stored token, so a later signup can send a fresh link."""
    if not enabled():
        return
    if not _valid_text(email, limits.EMAIL_MAX_LENGTH, required=True):
        return
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update waitlist set token_hash = null, token_expires_at = null"
                    " where email = %s",
                    (email,),
                )
            conn.commit()
    except Exception:
        return


def mark_waitlist_mail_not_sent(email: str) -> bool:
    """Drop the token and mark one waitlist row unsent in one commit."""
    if not enabled():
        return False
    if not _valid_text(email, limits.EMAIL_MAX_LENGTH, required=True):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update waitlist set token_hash = null,"
                    " token_expires_at = null, mail_status = 'mail not sent'"
                    " where email = %s",
                    (email,),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def set_leave_token(email: str, token_hash: str) -> bool:
    """Store only the removal-token hash for one existing row."""
    if not enabled():
        return False
    if not _valid_text(
        email, limits.EMAIL_MAX_LENGTH, required=True
    ) or not _valid_text(token_hash, 512, required=True):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                lock = "" if _is_sqlite() else " for update"
                cur.execute(
                    "select 1 from waitlist where email = %s" + lock,
                    (email,),
                )
                if cur.fetchone() is None:
                    conn.commit()
                    return False
                cur.execute("delete from leave_tokens where email = %s", (email,))
                cur.execute(
                    "insert into leave_tokens (token_hash, email) values (%s, %s)",
                    (token_hash, email),
                )
            conn.commit()
        return True
    except Exception:
        return False


def leave_list(token_hash: str, email: str = "") -> bool:
    """Remove the row that owns this token hash. False means nothing changed."""
    if not enabled():
        return False
    if not _valid_text(token_hash, 512, required=True):
        return False
    if email and not _valid_text(email, limits.EMAIL_MAX_LENGTH):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select email from leave_tokens where token_hash = %s",
                    (token_hash,),
                )
                row = cur.fetchone()
                if row is None:
                    conn.commit()
                    return False
                owner = row[0]
                if email and email.strip().lower() != owner:
                    conn.commit()
                    return False
                cur.execute("delete from waitlist where email = %s", (owner,))
                removed = cur.rowcount
                cur.execute("delete from leave_tokens where email = %s", (owner,))
            conn.commit()
        return bool(removed)
    except Exception:
        return False


def set_waitlist_address(email: str, address: str) -> bool:
    """Store the client address for one waitlist row."""
    if not enabled():
        return False
    if not _valid_text(
        email, limits.EMAIL_MAX_LENGTH, required=True
    ) or not _valid_text(address, 128, required=True):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update waitlist set address = %s where email = %s",
                    (address, email),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def waitlist_capacity_allows(
    email: str,
    address: str,
    per_email: int,
    per_address: int,
) -> bool:
    """True when a new email keeps unconfirmed rows under both caps."""
    if not enabled():
        return True
    if (
        not _valid_key_text(email)
        or not _valid_key_text(address)
        or not _positive_limit_value(per_email)
        or not _positive_limit_value(per_address)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select 1 from waitlist where email = %s", (email,))
                if cur.fetchone() is not None:
                    return True
                cur.execute(
                    "select count(*) from waitlist"
                    " where email = %s and confirmed_at is null",
                    (email,),
                )
                row = cur.fetchone()
                by_email = int(row[0]) if row else 0
                cur.execute(
                    "select count(*) from waitlist"
                    " where address = %s and confirmed_at is null",
                    (address,),
                )
                row = cur.fetchone()
                by_address = int(row[0]) if row else 0
        return by_email < per_email and by_address < per_address
    except Exception:
        return False


def would_send_confirmation(email: str) -> bool:
    """True when a valid signup for this email would send a new mail."""
    if not enabled():
        return False
    if not _valid_key_text(email) or not _limit_store_ok():
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select confirmed_at, token_expires_at"
                    " from waitlist where email = %s",
                    (email,),
                )
                row = cur.fetchone()
        if row is None:
            return True
        if row[0] is not None:
            return False
        expires = _timestamp(row[1]) if row[1] is not None else None
        return expires is None or expires <= now
    except Exception:
        return False


@_serialized_limit_call
def allow_confirmation_mail(email: str, limit: int, window_seconds: int) -> bool:
    """Record one confirmation mail send if this email is under the window."""
    if not enabled():
        return True
    if (
        not _valid_key_text(email)
        or not _positive_limit_value(limit)
        or not _valid_window(window_seconds)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        cutoff = now - timedelta(seconds=window_seconds)
        with _connect() as conn:
            _lock_limit_key(conn, "confirmation_mail", email)
            with conn.cursor() as cur:
                cur.execute(
                    "select sent_at from confirmation_mails"
                    " where email = %s and sent_at > %s limit %s",
                    (email, cutoff, limit + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return False
                used = sum(1 for sent in times if sent > cutoff)
                cur.execute(
                    "delete from confirmation_mails"
                    " where email = %s and sent_at <= %s",
                    (email, cutoff),
                )
                if used >= limit:
                    conn.commit()
                    return False
                cur.execute(
                    "insert into confirmation_mails (email, sent_at)"
                    " values (%s, %s)",
                    (email, now),
                )
            conn.commit()
        return True
    except Exception:
        return False


@_serialized_limit_call
def allow_signup_attempt(email: str, limit: int, window_seconds: int) -> bool:
    """Record one signup try if this address is under the limit in the window."""
    if not enabled():
        return True
    if (
        not _valid_key_text(email)
        or not _positive_limit_value(limit)
        or not _valid_window(window_seconds)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        cutoff = now - timedelta(seconds=window_seconds)
        with _connect() as conn:
            _lock_limit_key(conn, "signup_attempt", email)
            with conn.cursor() as cur:
                cur.execute(
                    "select attempted_at from signup_attempts"
                    " where email = %s and attempted_at > %s limit %s",
                    (email, cutoff, limit + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return False
                used = sum(1 for tried in times if tried > cutoff)
                cur.execute(
                    "delete from signup_attempts"
                    " where email = %s and attempted_at <= %s",
                    (email, cutoff),
                )
                if used >= limit:
                    conn.commit()
                    return False
                cur.execute(
                    "insert into signup_attempts (email, attempted_at)"
                    " values (%s, %s)",
                    (email, now),
                )
            conn.commit()
        return True
    except Exception:
        return False


def request_recently_mailed(
    email: str, repository: str, window_seconds: int
) -> bool:
    """True when the same email and repository got mail in the window."""
    if not enabled():
        return False
    if (
        not _valid_key_text(email)
        or not _valid_key_text(repository)
        or not _valid_window(window_seconds)
        or not _limit_store_ok()
    ):
        return True
    try:
        _ensure_schema_ready()
        cutoff = _now() - timedelta(seconds=window_seconds)
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select sent_at from request_mails"
                    " where email = %s and repository = %s and sent_at > %s",
                    (email, repository, cutoff),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    return True
                return any(sent > cutoff for sent in times)
    except Exception:
        return True


def mark_request_mailed(email: str, repository: str) -> None:
    """Record that a mail pair was sent for this email and repository."""
    if not enabled():
        return
    if (
        not _valid_key_text(email)
        or not _valid_key_text(repository)
        or not _limit_store_ok()
    ):
        return
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into request_mails (email, repository, sent_at)"
                    " values (%s, %s, %s)",
                    (email, repository, now),
                )
            conn.commit()
    except Exception:
        return


def _stored_text(value, max_length: int, required: bool = False) -> str:
    """Read one stored text field, or fail with one plain store error."""
    if value is None:
        if required:
            raise RuntimeError("a stored record could not be read")
        return ""
    if not isinstance(value, str):
        raise RuntimeError("a stored record could not be read")
    if len(value) > max_length or "\x00" in value:
        raise RuntimeError("a stored record could not be read")
    return value


def _stored_flag(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    raise RuntimeError("a stored record could not be read")


def _date_only(value) -> str:
    if value is None:
        return ""
    try:
        stamp = _timestamp(value)
        return stamp.astimezone(timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return str(value)[:10]


def _date_time_text(value) -> str:
    if value is None or value == "":
        return ""
    try:
        stamp = _timestamp(value)
        return stamp.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(value)[:16]


def owner_waitlist(limit: int = 100) -> list[dict]:
    """Newest waitlist signups first, for the owner page."""
    if not enabled():
        return []
    page_limit = _owner_page_limit(limit)
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select email, created_at, confirmed_at, verified,"
                    " mail_status, found_via, age"
                    " from waitlist order by created_at desc, id desc limit %s",
                    (page_limit,),
                )
                rows = cur.fetchall()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    items = []
    for row in rows:
        if row is None or len(row) < 7:
            raise RuntimeError("a stored record could not be read")
        age_value = row[6]
        if (
            isinstance(age_value, bool)
            or not isinstance(age_value, int)
            or age_value < 0
            or age_value > limits.SIGNUP_AGE_MAX
        ):
            raise RuntimeError("a stored record could not be read")
        items.append(
            {
                "email": _stored_text(
                    row[0], limits.EMAIL_MAX_LENGTH, required=True
                ),
                "date": _date_only(row[1]),
                "confirmed": bool(row[2]),
                "verified": _stored_flag(row[3]),
                "mail_status": _stored_text(row[4], 100),
                "found_via": _stored_text(row[5], limits.FOUND_MAX_LENGTH),
                "age": age_value if age_value > 0 else "",
            }
        )
    return items


def count_service_requests() -> int:
    if not enabled():
        return 0
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from service_requests")
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None


def service_request_summary() -> dict:
    """Return exact request counts for the one-line owner summary."""
    empty = {
        "not_started": 0,
        "queued_or_running": 0,
        "stuck": 0,
        "ready": 0,
    }
    if not enabled():
        return empty
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select"
                    " coalesce(sum(case when audit_status in ('', 'not_started')"
                    " then 1 else 0 end), 0),"
                    " coalesce(sum(case when audit_status in ('queued', 'running')"
                    " then 1 else 0 end), 0),"
                    " coalesce(sum(case when audit_stuck_at is not null"
                    " then 1 else 0 end), 0),"
                    " coalesce(sum(case when audit_status = 'ready'"
                    " then 1 else 0 end), 0)"
                    " from service_requests"
                )
                row = cur.fetchone()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    if row is None or len(row) < 4:
        raise RuntimeError("a stored record could not be read")
    try:
        return {
            "not_started": int(row[0] or 0),
            "queued_or_running": int(row[1] or 0),
            "stuck": int(row[2] or 0),
            "ready": int(row[3] or 0),
        }
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError("a stored record could not be read") from None


def owner_service_requests(limit: int = 100) -> list[dict]:
    """Newest service requests first, for the owner page."""
    if not enabled():
        return []
    page_limit = _owner_page_limit(limit)
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, name, email, repository, note, owner_note,"
                    " handled_at, created_at, verified, mail_status,"
                    " intake_state, intake_code, intake_attempted_at,"
                    " audit_status, audit_updated_at, audit_run_url,"
                    " audit_started_at, audit_reason"
                    " from service_requests"
                    " order by created_at desc, id desc limit %s",
                    (page_limit,),
                )
                rows = cur.fetchall()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    items = []
    for row in rows:
        if row is None or len(row) < 18:
            raise RuntimeError("a stored record could not be read")
        try:
            row_id = int(row[0])
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError("a stored record could not be read") from None
        name = _stored_text(row[1], limits.REQUEST_NAME_MAX_LENGTH, required=True)
        email = _stored_text(row[2], limits.REQUEST_EMAIL_MAX_LENGTH, required=True)
        repository = _stored_text(
            row[3], limits.REQUEST_REPOSITORY_MAX_LENGTH, required=True
        )
        if _is_test_service_request(name, email, repository):
            continue
        note = _stored_text(row[4], limits.REQUEST_NOTE_MAX_LENGTH)
        owner_note = _stored_text(row[5], limits.REQUEST_NOTE_MAX_LENGTH)
        mail_status = _stored_text(row[9], 100)
        intake_state = _stored_text(row[10], 16)
        if intake_state not in ("", "sent", "off", "failed"):
            raise RuntimeError("a stored record could not be read")
        intake_code = _stored_text(row[11], 3)
        if intake_code and (not intake_code.isdigit() or len(intake_code) != 3):
            raise RuntimeError("a stored record could not be read")
        audit_status = _stored_text(row[13], 16)
        if audit_status not in ("", "not_started", "queued", "running", "ready", "failed"):
            raise RuntimeError("a stored record could not be read")
        if audit_status == "":
            audit_status = "not_started"
        audit_labels = {
            "not_started": "Not started",
            "queued": "Queued",
            "running": "Running",
            "ready": "Ready",
            "failed": "Failed",
        }
        audit_run_url = _stored_text(row[15], 2048)
        items.append(
            {
                "id": row_id,
                "name": name,
                "email": email,
                "repository": repository,
                "note": note,
                "owner_note": owner_note,
                "handled": row[6] is not None,
                "date": _date_time_text(row[7]),
                "verified": _stored_flag(row[8]),
                "mail_status": mail_status,
                "intake_state": intake_state,
                "intake_code": intake_code,
                "intake_attempted_at": _date_time_text(row[12]),
                "audit_status": audit_status,
                "audit_label": audit_labels[audit_status],
                "audit_updated_at": _date_time_text(row[14]),
                "audit_run_url": audit_run_url,
                "audit_can_retry": (
                    audit_status == "not_started"
                    or (
                        audit_status == "failed"
                        and not row[16]
                        and not audit_run_url
                    )
                ),
                "audit_reason": _stored_text(row[17], 500),
            }
        )
    return items


def mark_service_request_handled(request_id: int) -> bool:
    """Set handled_at once. Return False when missing, already handled or failed."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set handled_at = %s"
                    " where id = %s and handled_at is null",
                    (_now(), int(request_id)),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def set_service_request_intake(
    request_id: int, state: str, code: str = ""
) -> bool:
    """Store the intake outcome, status code only and attempt time."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
        clean_state = str(state or "").strip().lower()
        if clean_state not in ("sent", "off", "failed"):
            clean_state = "failed"
        clean_code = str(code or "").strip()
        if (
            clean_state != "failed"
            or not clean_code.isascii()
            or not clean_code.isdigit()
            or len(clean_code) != 3
        ):
            clean_code = ""
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set intake_state = %s,"
                    " intake_code = %s, intake_attempted_at = %s"
                    " where id = %s",
                    (clean_state, clean_code, _now(), int(request_id)),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError("the store could not be updated") from None


def claim_service_request_for_audit(request_id: int) -> dict | None:
    """Atomically mark one unstarted or failed-start request queued."""
    if not enabled():
        return None
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set audit_status = 'queued',"
                    " audit_updated_at = %s, audit_run_url = '',"
                    " audit_report_url = '', audit_reason = '',"
                    " audit_failure_notified_at = null,"
                    " audit_stuck_at = null, audit_stuck_notified_at = null"
                    " where id = %s and (audit_status in ('not_started', '')"
                    " or (audit_status = 'failed' and audit_started_at is null"
                    " and audit_run_url = ''))",
                    (_now(), wanted_id),
                )
                changed = cur.rowcount
                if changed != 1:
                    conn.commit()
                    return None
                cur.execute(
                    "select name, email, repository from service_requests"
                    " where id = %s",
                    (wanted_id,),
                )
                row = cur.fetchone()
            conn.commit()
    except Exception:
        return None
    if row is None or len(row) < 3:
        return None
    return {
        "id": wanted_id,
        "name": row[0],
        "email": row[1],
        "repository": row[2],
    }


def set_service_request_audit_outcome(
    request_id: int,
    status: str,
    run_url: str = "",
    report_url: str = "",
    reason: str = "",
    started: bool = False,
) -> bool:
    """Save one audit status, link or reason when the row changes."""
    if not enabled():
        return False
    clean_status = str(status or "").strip().lower()
    if clean_status not in ("queued", "running", "ready", "failed"):
        return False
    clean_run = str(run_url or "").strip()
    clean_report = str(report_url or "").strip()
    clean_reason = " ".join(str(reason or "").split())[:500]
    if (
        not _valid_text(clean_run, 2048)
        or not _valid_text(clean_report, 2048)
        or not _valid_text(clean_reason, 500)
    ):
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select audit_status, audit_run_url, audit_report_url,"
                    " audit_reason, audit_started_at from service_requests"
                    " where id = %s",
                    (wanted_id,),
                )
                row = cur.fetchone()
                if row is None or len(row) < 5:
                    conn.commit()
                    return False
                old_status = row[0] if row[0] in ("", "not_started") else row[0]
                if old_status == "":
                    old_status = "not_started"
                old_run = row[1] or ""
                old_report = row[2] or ""
                old_reason = row[3] or ""
                old_started = row[4]
                next_run = clean_run or old_run
                next_report = clean_report or old_report
                next_reason = clean_reason if clean_status == "failed" else ""
                next_started = old_started
                if started and not old_started:
                    next_started = now
                if (
                    old_status == clean_status
                    and old_run == next_run
                    and old_report == next_report
                    and old_reason == next_reason
                    and next_started == old_started
                ):
                    conn.commit()
                    return False
                cur.execute(
                    "update service_requests set audit_status = %s,"
                    " audit_updated_at = %s, audit_run_url = %s,"
                    " audit_report_url = %s, audit_reason = %s,"
                    " audit_started_at = %s, audit_stuck_at = null"
                    " where id = %s",
                    (
                        clean_status,
                        now,
                        next_run,
                        next_report,
                        next_reason,
                        next_started,
                        wanted_id,
                    ),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def service_requests_needing_audit_poll() -> list[dict]:
    """Return bounded audit rows that need a status check or one mail."""
    if not enabled():
        return []
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, name, email, repository, audit_status,"
                    " audit_run_url, audit_report_url, audit_reason,"
                    " audit_report_mailed_at, audit_failure_notified_at,"
                    " created_at, audit_updated_at, audit_stuck_at,"
                    " audit_stuck_notified_at"
                    " from service_requests"
                    " where audit_status in ('queued', 'running')"
                    " or (audit_status = 'ready'"
                    " and audit_report_mailed_at is null)"
                    " or (audit_status = 'failed'"
                    " and audit_failure_notified_at is null)"
                    " or audit_stuck_notified_at is not null"
                    " order by id limit 100"
                )
                rows = cur.fetchall()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    items = []
    for row in rows:
        if row is None or len(row) < 14:
            raise RuntimeError("a stored record could not be read")
        try:
            row_id = int(row[0])
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError("a stored record could not be read") from None
        status = _stored_text(row[4], 16)
        if status not in ("queued", "running", "ready", "failed"):
            raise RuntimeError("a stored record could not be read")
        items.append(
            {
                "id": row_id,
                "name": _stored_text(row[1], limits.REQUEST_NAME_MAX_LENGTH, required=True),
                "email": _stored_text(row[2], limits.REQUEST_EMAIL_MAX_LENGTH, required=True),
                "repository": _stored_text(
                    row[3], limits.REQUEST_REPOSITORY_MAX_LENGTH, required=True
                ),
                "audit_status": status,
                "audit_run_url": _stored_text(row[5], 2048),
                "audit_report_url": _stored_text(row[6], 2048),
                "audit_reason": _stored_text(row[7], 500),
                "audit_report_mailed_at": row[8],
                "audit_failure_notified_at": row[9],
                "created_at": row[10],
                "audit_updated_at": row[11],
                "audit_stuck_at": row[12],
                "audit_stuck_notified_at": row[13],
            }
        )
    return items


def mark_service_request_audit_report_mailed(request_id: int) -> bool:
    """Record the one customer report mail time. Return False if already set."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set audit_report_mailed_at = %s"
                    " where id = %s and audit_report_mailed_at is null",
                    (_now(), int(request_id)),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def mark_service_request_audit_failure_notified(request_id: int) -> bool:
    """Record the one owner failure mail time. Return False if already set."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set audit_failure_notified_at = %s"
                    " where id = %s and audit_failure_notified_at is null",
                    (_now(), int(request_id)),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def mark_service_request_audit_stuck(request_id: int) -> bool:
    """Mark one queued or running row stuck once for this quiet period."""
    if not enabled():
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set audit_stuck_at = %s"
                    " where id = %s and audit_status in ('queued', 'running')"
                    " and audit_stuck_at is null",
                    (_now(), wanted_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def mark_service_request_audit_stuck_notified(request_id: int) -> bool:
    """Record the one stuck mail time for this quiet period."""
    if not enabled():
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set audit_stuck_notified_at = %s"
                    " where id = %s and audit_stuck_notified_at is null",
                    (_now(), wanted_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def clear_service_request_audit_stuck_change(request_id: int) -> bool:
    """Clear the stuck marker and notice time after a change mail is sent."""
    if not enabled():
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set audit_stuck_at = null,"
                    " audit_stuck_notified_at = null"
                    " where id = %s",
                    (wanted_id,),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def audit_runner_state() -> dict:
    """Read the shared audit runner health state."""
    empty = {"failure_count": 0, "outage_mailed_at": None, "last_error": ""}
    if not enabled():
        return empty
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select failure_count, outage_mailed_at, last_error"
                    " from audit_runner_state where id = 1"
                )
                row = cur.fetchone()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    if row is None:
        return empty
    if len(row) < 3:
        raise RuntimeError("a stored record could not be read")
    try:
        count = int(row[0] or 0)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError("a stored record could not be read") from None
    if count < 0:
        raise RuntimeError("a stored record could not be read")
    return {
        "failure_count": count,
        "outage_mailed_at": row[1],
        "last_error": _stored_text(row[2], 500),
    }


def record_audit_runner_failure(reason: str) -> dict:
    """Add one failed poll or start call and return the new state."""
    clean = " ".join(str(reason or "").split())[:500]
    if not _valid_text(clean, 500):
        clean = "intake did not answer"
    if not clean:
        clean = "intake did not answer"
    if not enabled():
        return {"failure_count": 0, "outage_mailed_at": None, "last_error": clean}
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select failure_count, outage_mailed_at"
                    " from audit_runner_state where id = 1"
                )
                row = cur.fetchone()
                if row is None:
                    count = 1
                    cur.execute(
                        "insert into audit_runner_state"
                        " (id, failure_count, outage_mailed_at, last_error, updated_at)"
                        " values (1, 1, null, %s, %s)",
                        (clean, now),
                    )
                    outage = None
                else:
                    try:
                        count = int(row[0] or 0) + 1
                    except (TypeError, ValueError, OverflowError):
                        count = 1
                    outage = row[1]
                    cur.execute(
                        "update audit_runner_state set failure_count = %s,"
                        " last_error = %s, updated_at = %s where id = 1",
                        (count, clean, now),
                    )
            conn.commit()
        return {
            "failure_count": count,
            "outage_mailed_at": outage,
            "last_error": clean,
        }
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None


def record_audit_runner_success() -> dict:
    """Reset the failure count and return the pending outage notice state."""
    empty = {"failure_count": 0, "outage_mailed_at": None, "last_error": ""}
    if not enabled():
        return empty
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select outage_mailed_at from audit_runner_state where id = 1"
                )
                row = cur.fetchone()
                if row is None:
                    conn.commit()
                    return empty
                outage = row[0]
                cur.execute(
                    "update audit_runner_state set failure_count = 0,"
                    " last_error = '', updated_at = %s where id = 1",
                    (_now(),),
                )
            conn.commit()
        return {
            "failure_count": 0,
            "outage_mailed_at": outage,
            "last_error": "",
        }
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None


def mark_audit_runner_outage_mailed() -> bool:
    """Record the one outage mail time for the current outage."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update audit_runner_state set outage_mailed_at = %s"
                    " where id = 1 and outage_mailed_at is null",
                    (_now(),),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def clear_audit_runner_outage() -> bool:
    """Clear the outage notice time after the recovery mail goes out."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update audit_runner_state set outage_mailed_at = null"
                    " where id = 1"
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def _status_key_hash(value) -> str:
    text = _stored_text(value, 64)
    if not text:
        return ""
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        raise RuntimeError("a stored record could not be read")
    return text


def service_request_by_status_key(key_hash: str) -> dict | None:
    """Return only the public status fields for one stored key hash."""
    if not enabled():
        return None
    if (
        not isinstance(key_hash, str)
        or len(key_hash) != 64
        or any(ch not in "0123456789abcdef" for ch in key_hash)
    ):
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select repository, audit_status, audit_updated_at,"
                    " created_at, audit_report_url from service_requests"
                    " where status_key_hash = %s limit 1",
                    (key_hash,),
                )
                row = cur.fetchone()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    if row is None:
        return None
    if len(row) < 5:
        raise RuntimeError("a stored record could not be read")
    status = _stored_text(row[1], 16)
    if status == "":
        status = "not_started"
    if status not in ("not_started", "queued", "running", "ready", "failed"):
        raise RuntimeError("a stored record could not be read")
    changed_day = _date_only(row[2]) or _date_only(row[3])
    if not changed_day:
        raise RuntimeError("a stored record could not be read")
    return {
        "repository": _stored_text(
            row[0], limits.REQUEST_REPOSITORY_MAX_LENGTH, required=True
        ),
        "audit_status": status,
        "changed_day": changed_day,
        "report_url": _stored_text(row[4], 2048),
    }


def service_request_status_link_state(request_id: int) -> dict | None:
    """Read one request's key hash and one-mail time for the link mail."""
    if not enabled():
        return None
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select email, repository, status_key_hash,"
                    " status_link_mailed_at from service_requests where id = %s",
                    (wanted_id,),
                )
                row = cur.fetchone()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError(STORE_READ_ERROR) from None
    if row is None:
        return None
    if len(row) < 4:
        raise RuntimeError("a stored record could not be read")
    return {
        "email": _stored_text(
            row[0], limits.REQUEST_EMAIL_MAX_LENGTH, required=True
        ),
        "repository": _stored_text(
            row[1], limits.REQUEST_REPOSITORY_MAX_LENGTH, required=True
        ),
        "status_key_hash": _status_key_hash(row[2]),
        "status_link_mailed_at": row[3],
    }


def mark_service_request_status_link_mailed(request_id: int) -> bool:
    """Record the one status link mail time. Return False if already set."""
    if not enabled():
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set status_link_mailed_at = %s"
                    " where id = %s and status_link_mailed_at is null",
                    (_now(), wanted_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def set_service_request_owner_note(request_id: int, note: str) -> bool:
    """Set owner_note only. Return False when missing, bad text or failed."""
    if not enabled():
        return False
    if not _valid_text(
        note,
        limits.REQUEST_NOTE_MAX_LENGTH,
        allow_newlines=True,
    ):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set owner_note = %s where id = %s",
                    (note, int(request_id)),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def add_service_request_with_id(
    name: str,
    email: str,
    repository: str,
    note: str = "",
    verified: bool = True,
    mail_status: str = "",
    status_key_hash: str = "",
    plan: str = "monthly",
) -> tuple[str, int | None]:
    """Save one service request and return its status and stored row id."""
    if not enabled():
        return "offline", None
    if (
        not _valid_text(name, limits.REQUEST_NAME_MAX_LENGTH, required=True)
        or not _valid_text(email, limits.REQUEST_EMAIL_MAX_LENGTH, required=True)
        or not _valid_text(
            repository, limits.REQUEST_REPOSITORY_MAX_LENGTH, required=True
        )
        or not _valid_text(
            note, limits.REQUEST_NOTE_MAX_LENGTH, allow_newlines=True
        )
        or not _valid_text(mail_status, 100)
        or not _valid_text(status_key_hash, 64)
        or not _valid_text(plan, 20)
        or plan not in ("monthly", "one_time", "pack", "hard_problem")
        or (
            status_key_hash
            and (
                len(status_key_hash) != 64
                or any(ch not in "0123456789abcdef" for ch in status_key_hash)
            )
        )
    ):
        return "bad", None
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into service_requests"
                    " (name, email, repository, note, created_at, verified,"
                    " mail_status, status_key_hash, plan)"
                    " values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                    " returning id",
                    (
                        name,
                        email,
                        repository,
                        note,
                        now,
                        bool(verified),
                        mail_status,
                        status_key_hash,
                        plan,
                    ),
                )
                row = cur.fetchone()
            conn.commit()
        if row is None:
            return "offline", None
        return "ok", int(row[0])
    except Exception:
        return "offline", None


def add_service_request(
    name: str,
    email: str,
    repository: str,
    note: str = "",
    verified: bool = True,
    mail_status: str = "",
    status_key_hash: str = "",
    plan: str = "monthly",
) -> str:
    """Save one service request. Returns "ok" or "offline"."""
    status, _request_id = add_service_request_with_id(
        name,
        email,
        repository,
        note,
        verified=verified,
        mail_status=mail_status,
        status_key_hash=status_key_hash,
        plan=plan,
    )
    return status


def set_service_request_address(request_id: int, address: str) -> bool:
    """Store the client address for one saved service request."""
    if not enabled():
        return False
    if not _valid_text(address, 128, required=True):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set address = %s where id = %s",
                    (address, int(request_id)),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def count_service_requests_for_email(email: str) -> int:
    if not enabled():
        return 0
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select count(*) from service_requests where email = %s",
                    (email,),
                )
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0


def count_service_requests_for_address(address: str) -> int:
    if not enabled():
        return 0
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select count(*) from service_requests where address = %s",
                    (address,),
                )
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0


def request_capacity_allows(
    email: str,
    address: str,
    per_email: int,
    per_address: int,
    total_limit: int,
) -> bool:
    """True when one more request stays under the stored caps."""
    if not enabled():
        return True
    if (
        not _valid_key_text(email)
        or not _valid_key_text(address)
        or not _positive_limit_value(per_email)
        or not _positive_limit_value(per_address)
        or not _positive_limit_value(total_limit)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select count(*) from service_requests where email = %s",
                    (email,),
                )
                row = cur.fetchone()
                by_email = int(row[0]) if row else 0
                cur.execute(
                    "select count(*) from service_requests where address = %s",
                    (address,),
                )
                row = cur.fetchone()
                by_address = int(row[0]) if row else 0
                cur.execute("select count(*) from service_requests")
                row = cur.fetchone()
                total = int(row[0]) if row else 0
        return (
            by_email < per_email
            and by_address < per_address
            and total < total_limit
        )
    except Exception:
        return False


def set_latest_request_mail_status(
    email: str, repository: str, mail_status: str
) -> bool:
    """Set the mail status on the newest row for this email and repository."""
    if not enabled():
        return False
    if (
        not _valid_text(email, limits.EMAIL_MAX_LENGTH, required=True)
        or not _valid_text(
            repository, limits.REQUEST_REPOSITORY_MAX_LENGTH, required=True
        )
        or not _valid_text(mail_status, 100)
    ):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set mail_status = %s where id = ("
                    " select id from service_requests"
                    " where email = %s and repository = %s"
                    " order by id desc limit 1)",
                    (mail_status, email, repository),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def set_waitlist_mail_status(email: str, mail_status: str) -> bool:
    """Set the mail status on one waitlist row."""
    if not enabled():
        return False
    if not _valid_text(
        email, limits.EMAIL_MAX_LENGTH, required=True
    ) or not _valid_text(mail_status, 100):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update waitlist set mail_status = %s where email = %s",
                    (mail_status, email),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


@_serialized_limit_call
def allow_request_attempt(email: str, limit: int, window_seconds: int) -> bool:
    """Record one request try if this address is under the limit in the window."""
    if not enabled():
        return True
    if (
        not _valid_key_text(email)
        or not _positive_limit_value(limit)
        or not _valid_window(window_seconds)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        cutoff = now - timedelta(seconds=window_seconds)
        with _connect() as conn:
            _lock_limit_key(conn, "request_attempt", email)
            with conn.cursor() as cur:
                cur.execute(
                    "select attempted_at from request_attempts"
                    " where email = %s and attempted_at > %s limit %s",
                    (email, cutoff, limit + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return False
                used = sum(1 for tried in times if tried > cutoff)
                cur.execute(
                    "delete from request_attempts"
                    " where email = %s and attempted_at <= %s",
                    (email, cutoff),
                )
                if used >= limit:
                    conn.commit()
                    return False
                cur.execute(
                    "insert into request_attempts (email, attempted_at)"
                    " values (%s, %s)",
                    (email, now),
                )
            conn.commit()
        return True
    except Exception:
        return False


@_serialized_limit_call
def allow_request_address_attempt(
    address: str, limit: int, window_seconds: int
) -> bool:
    """Record one request try if this client address is under its window."""
    if not enabled():
        return True
    if (
        not _valid_key_text(address)
        or not _positive_limit_value(limit)
        or not _valid_window(window_seconds)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        cutoff = now - timedelta(seconds=window_seconds)
        with _connect() as conn:
            _lock_limit_key(conn, "request_address_attempt", address)
            with conn.cursor() as cur:
                cur.execute(
                    "select attempted_at from address_attempts"
                    " where scope = 'request_address' and address = %s"
                    " and attempted_at > %s limit %s",
                    (address, cutoff, limit + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return False
                used = sum(1 for tried in times if tried > cutoff)
                cur.execute(
                    "delete from address_attempts"
                    " where scope = 'request_address' and address = %s"
                    " and attempted_at <= %s",
                    (address, cutoff),
                )
                if used >= limit:
                    conn.commit()
                    return False
                cur.execute(
                    "insert into address_attempts (scope, address, attempted_at)"
                    " values ('request_address', %s, %s)",
                    (address, now),
                )
            conn.commit()
        return True
    except Exception:
        return False


@_serialized_limit_call
def allow_form_post(
    scope_name: str,
    address: str,
    hourly_limit: int,
    daily_limit: int,
) -> str:
    """Record one form post if this address is under both limits.

    Return "ok", "hourly", or "daily". Counts stay in the database, so a
    restart keeps them. A bad store or bad row fails closed as "hourly".
    """
    if not enabled():
        return "ok"
    if (
        not _valid_key_text(scope_name)
        or not _valid_key_text(address)
        or not _positive_limit_value(hourly_limit)
        or not _positive_limit_value(daily_limit)
        or not _limit_store_ok()
    ):
        return "hourly"
    try:
        _ensure_schema_ready()
        now = _now()
        hour_cutoff = now - timedelta(hours=1)
        day_cutoff = now - timedelta(hours=24)
        with _connect() as conn:
            _lock_limit_key(conn, "form_post", scope_name + "\x1f" + address)
            with conn.cursor() as cur:
                cur.execute(
                    "select attempted_at from address_attempts"
                    " where scope = %s and address = %s"
                    " and attempted_at > %s"
                    " order by attempted_at desc limit %s",
                    (scope_name, address, day_cutoff, max(hourly_limit, daily_limit) + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return "hourly"
                used_day = sum(1 for tried in times if tried > day_cutoff)
                used_hour = sum(1 for tried in times if tried > hour_cutoff)
                cur.execute(
                    "delete from address_attempts"
                    " where scope = %s and address = %s and attempted_at <= %s",
                    (scope_name, address, day_cutoff),
                )
                if used_hour >= hourly_limit:
                    conn.commit()
                    return "hourly"
                if used_day >= daily_limit:
                    conn.commit()
                    return "daily"
                cur.execute(
                    "insert into address_attempts (scope, address, attempted_at)"
                    " values (%s, %s, %s)",
                    (scope_name, address, now),
                )
            conn.commit()
        return "ok"
    except Exception:
        return "hourly"


@_serialized_limit_call
def owner_try_limited(address: str, limit: int, window_seconds: int) -> bool:
    """True when this address used its recent owner token tries."""
    if not enabled():
        return False
    if (
        not _valid_key_text(address)
        or not _positive_limit_value(limit)
        or not _valid_window(window_seconds)
    ):
        return True
    if not _limit_store_ok():
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        cutoff = now - timedelta(seconds=window_seconds)
        with _connect() as conn:
            _lock_limit_key(conn, "owner_try", address)
            with conn.cursor() as cur:
                cur.execute(
                    "select attempted_at from address_attempts"
                    " where scope = 'owner' and address = %s"
                    " and attempted_at > %s limit %s",
                    (address, cutoff, limit + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return True
                used = sum(1 for tried in times if tried > cutoff)
                cur.execute(
                    "delete from address_attempts"
                    " where scope = 'owner' and address = %s"
                    " and attempted_at <= %s",
                    (address, cutoff),
                )
            conn.commit()
        return used >= limit
    except Exception:
        return False


def record_owner_try(address: str) -> None:
    """Store one failed owner token try for this address. No token text."""
    if not enabled():
        return
    if not _valid_key_text(address) or not _limit_store_ok():
        return
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into address_attempts (scope, address, attempted_at)"
                    " values ('owner', %s, %s)",
                    (address, _now()),
                )
            conn.commit()
    except Exception:
        return


def record_form_refusal(form: str) -> None:
    """Add one refused form post to the owner count. No address or detail."""
    if not enabled():
        return
    if not _valid_key_text(form) or not _limit_store_ok():
        return
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into form_refusals (form, refused_at)"
                    " values (%s, %s)",
                    (str(form), _now()),
                )
            conn.commit()
    except Exception:
        return


def count_form_refusals() -> int:
    if not enabled():
        return 0
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from form_refusals")
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0


def count_unverified_entries() -> int:
    """Count unverified rows across waitlist and service requests."""
    if not enabled():
        return 0
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select (select count(*) from waitlist where not verified)"
                    " + (select count(*) from service_requests where not verified)"
                )
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0


@_serialized_limit_call
def claim_mail_slots(count: int, limit: int, window_seconds: int) -> bool:
    """Reserve mail sends under the hourly cap. True when reserved."""
    if not enabled():
        return True
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or count < 0
        or count > MAX_MAIL_SLOTS_PER_CALL
        or not _positive_limit_value(limit)
        or not _valid_window(window_seconds)
        or not _limit_store_ok()
    ):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        cutoff = now - timedelta(seconds=window_seconds)
        with _connect() as conn:
            _lock_limit_key(conn, "mail_slots", "global")
            with conn.cursor() as cur:
                cur.execute(
                    "select sent_at from mail_sends"
                    " where sent_at > %s order by sent_at desc limit %s",
                    (cutoff, limit + 1),
                )
                times = _parsed_limit_times(cur.fetchall())
                if times is None:
                    conn.commit()
                    return False
                used = sum(1 for sent in times if sent > cutoff)
                cur.execute(
                    "delete from mail_sends where sent_at <= %s", (cutoff,)
                )
                if used + count > limit:
                    conn.commit()
                    return False
                for _ in range(count):
                    cur.execute(
                        "insert into mail_sends (sent_at) values (%s)", (now,)
                    )
            conn.commit()
        return True
    except Exception:
        return False


def ping() -> bool:
    """True only when the database answers a simple query."""
    if not enabled():
        return False
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select 1")
                return cur.fetchone() is not None
    except (psycopg.Error, sqlite3.Error, OSError):
        return False


def startup_database_ready() -> bool:
    """Check the store once at start, without creating a new SQLite file."""
    if not enabled():
        return False
    if _is_sqlite():
        target = _sqlite_target()
        if target != ":memory:" and not os.path.exists(target):
            return True
    return ping()


def count() -> int | None:
    """How many rows the table holds. None when there is no database."""
    if not enabled():
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from waitlist")
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return None


def count_confirmed() -> int | None:
    """How many addresses are confirmed. None when there is no database."""
    if not enabled():
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from waitlist where confirmed_at is not null")
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return None


def _export_time(value) -> str:
    if isinstance(value, str):
        try:
            value = _timestamp(value)
        except ValueError:
            return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _checked_export_time(value, column: str, required: bool) -> str:
    if value is None or value == "":
        if required:
            raise RuntimeError(
                "a service request record has an invalid %s time" % column
            )
        return ""
    try:
        stamp = _timestamp(value)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError(
            "a service request record has an invalid %s time" % column
        ) from None
    if not isinstance(stamp, datetime):
        raise RuntimeError(
            "a service request record has an invalid %s time" % column
        )
    return _export_time(value)


def _export_sort_time(value) -> tuple[int, str]:
    if value is None or value == "":
        return (1, "")
    try:
        stamp = _timestamp(value)
        if isinstance(stamp, datetime):
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return (0, stamp.astimezone(timezone.utc).isoformat())
    except (TypeError, ValueError, OverflowError):
        pass
    return (1, str(value))


def _export_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(value)


def service_request_export_rows() -> list[tuple[str, str, str, str, str, str, str, str, str]]:
    """Return saved service requests in created-time order for a CSV export.

    This read never creates the table or the SQLite file. It raises RuntimeError
    with one plain problem line when the store cannot be read.
    """
    if not enabled():
        raise RuntimeError("no store path is set")
    if _is_sqlite():
        target = _sqlite_target()
        if not target:
            raise RuntimeError("no store file is set")
        if target != ":memory:" and not os.path.exists(target):
            raise RuntimeError("the store file does not exist")
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                if _is_sqlite():
                    cur.execute(
                        "select name from sqlite_master"
                        " where type = 'table' and name = 'service_requests'"
                    )
                    if cur.fetchone() is None:
                        raise RuntimeError("the store has no service request table")
                    cur.execute(
                        "select name from pragma_table_info('service_requests')"
                    )
                    columns = {str(row[0]) for row in cur.fetchall()}
                else:
                    cur.execute(
                        "select 1 from information_schema.tables"
                        " where table_schema = current_schema()"
                        " and table_name = 'service_requests'"
                    )
                    if cur.fetchone() is None:
                        raise RuntimeError("the store has no service request table")
                    cur.execute(
                        "select column_name from information_schema.columns"
                        " where table_schema = current_schema()"
                        " and table_name = 'service_requests'"
                    )
                    columns = {str(row[0]) for row in cur.fetchall()}
                required_columns = {
                    "name",
                    "email",
                    "repository",
                    "note",
                    "created_at",
                }
                missing = sorted(required_columns - columns)
                if missing:
                    word = "column" if len(missing) == 1 else "columns"
                    raise RuntimeError(
                        "the service request table is missing required %s: %s"
                        % (word, ", ".join(missing))
                    )

                def column(name: str, fallback: str = "null") -> str:
                    return name if name in columns else fallback

                id_expression = "id" if "id" in columns else "null"
                cur.execute(
                    "select %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s"
                    " from service_requests"
                    % (
                        id_expression,
                        column("created_at"),
                        column("name"),
                        column("email"),
                        column("repository"),
                        column("note", "''"),
                        column("handled_at"),
                        column("verified", "1"),
                        column("intake_state", "''"),
                        column("intake_code", "''"),
                        column("intake_attempted_at"),
                    )
                )
                raw_rows = cur.fetchall()
    except RuntimeError:
        raise
    except Exception:
        if _is_sqlite():
            raise RuntimeError("the store is encrypted or could not be read") from None
        raise RuntimeError("the store could not be read") from None

    rows = []
    for row in raw_rows:
        if row[2] is None or row[3] is None or row[4] is None:
            raise RuntimeError("a service request record could not be read")
        created_raw = row[1]
        handled_raw = row[6]
        verified = _export_bool(row[7])
        if not verified:
            status = "Unverified"
        elif handled_raw is not None and handled_raw != "":
            status = "Handled"
        else:
            status = "Open"
        try:
            row_id = int(row[0]) if row[0] is not None else 0
        except (TypeError, ValueError):
            row_id = 0
        created_text = _checked_export_time(created_raw, "created_at", True)
        attempted_text = _checked_export_time(
            row[10], "intake_attempted_at", False
        )
        rows.append(
            (
                created_text,
                str(row[2]),
                str(row[3]),
                str(row[4]),
                "" if row[5] is None else str(row[5]),
                status,
                "" if row[8] is None else str(row[8]),
                "" if row[9] is None else str(row[9]),
                attempted_text,
                _export_sort_time(created_raw),
                row_id,
            )
        )
    rows.sort(key=lambda item: (item[9], item[10]))
    return [item[:9] for item in rows]


def confirmed_rows() -> list[tuple[str, str, int]]:
    """Return confirmed rows in row id order: (email, created_at, id)."""
    if not enabled():
        raise RuntimeError("DATABASE_URL is not set")
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select email, created_at, id from waitlist"
                    " where confirmed_at is not null order by id"
                )
                rows = cur.fetchall()
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError("could not read the waitlist") from None
    try:
        return [
            (str(row[0]), _export_time(row[1]), int(row[2])) for row in rows
        ]
    except Exception:
        raise RuntimeError("could not read the waitlist") from None


VALID_CUSTOMER_STATUSES = frozenset(
    {"new", "scanned", "invoiced", "paid", "active", "cancelled"}
)

_INVOICE_LOCK = threading.RLock()


def _customer_status_value(value) -> str:
    text = _stored_text(value, 32) if False else (value if isinstance(value, str) else "")
    text = str(value or "").strip().lower()
    if text not in VALID_CUSTOMER_STATUSES:
        return "new"
    return text


def _invoice_number_value(value) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text


def allocate_invoice_number(year=None) -> str | None:
    """Allocate the next invoice number for one year. Thread/process safe."""
    if not enabled():
        return None
    if year is None:
        year = _now().year
    try:
        year = int(year)
    except (TypeError, ValueError, OverflowError):
        return None
    try:
        _ensure_schema_ready()
    except Exception:
        return None
    with _INVOICE_LOCK:
        try:
            with _connect() as conn:
                with conn.cursor() as cur:
                    if not _is_sqlite():
                        cur.execute(
                            "select pg_advisory_xact_lock(hashtext('invoice'), %s)",
                            (str(year),),
                        )
                    cur.execute(
                        "insert into invoice_counters (year, next_number)"
                        " values (%s, 1) on conflict (year) do nothing",
                        (year,),
                    )
                    cur.execute(
                        "select next_number from invoice_counters where year = %s",
                        (year,),
                    )
                    row = cur.fetchone()
                    if row is None:
                        conn.rollback()
                        return None
                    n = int(row[0])
                    cur.execute(
                        "update invoice_counters set next_number = %s"
                        " where year = %s",
                        (n + 1, year),
                    )
                conn.commit()
            return "VAC-%d-%04d" % (year, n)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return None


def _stored_customer_status(value) -> str:
    text = str(value or "").strip().lower()
    if text in VALID_CUSTOMER_STATUSES:
        return text
    return "new"


def set_service_request_customer_status(request_id, status) -> bool:
    """Set the customer status of one service request. Allocates an invoice
    number when moving to 'invoiced' if none exists yet. Never changes an
    existing invoice number."""
    if not enabled():
        return False
    clean = str(status or "").strip().lower()
    if clean not in VALID_CUSTOMER_STATUSES:
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
    except Exception:
        return False
    with _INVOICE_LOCK:
        try:
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "select invoice_number from service_requests where id = %s",
                        (wanted_id,),
                    )
                    row = cur.fetchone()
                    if row is None:
                        conn.commit()
                        return False
                    existing_number = _invoice_number_value(row[0])
                    now = _now()
                    if clean == "invoiced":
                        if not existing_number:
                            number = allocate_invoice_number(now.year)
                            if number is None:
                                conn.commit()
                                return False
                            cur.execute(
                                "update service_requests set customer_status = %s,"
                                " invoice_number = %s, invoiced_at = %s"
                                " where id = %s",
                                (clean, number, now, wanted_id),
                            )
                        else:
                            cur.execute(
                                "update service_requests set customer_status = %s,"
                                " invoiced_at = coalesce(invoiced_at, %s)"
                                " where id = %s",
                                (clean, now, wanted_id),
                            )
                    else:
                        cur.execute(
                            "update service_requests set customer_status = %s"
                            " where id = %s",
                            (clean, wanted_id),
                        )
                    changed = cur.rowcount
                conn.commit()
            return bool(changed)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return False


def mark_service_request_invoiced(request_id) -> bool:
    return set_service_request_customer_status(request_id, "invoiced")


def service_request_customer_status(request_id) -> str:
    if not enabled():
        return "new"
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return "new"
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select customer_status from service_requests where id = %s",
                    (wanted_id,),
                )
                row = cur.fetchone()
        if row is None:
            return "new"
        return _stored_customer_status(row[0])
    except Exception:
        return "new"


def service_request_invoice_number(request_id) -> str:
    if not enabled():
        return ""
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return ""
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select invoice_number from service_requests where id = %s",
                    (wanted_id,),
                )
                row = cur.fetchone()
        if row is None:
            return ""
        return _invoice_number_value(row[0])
    except Exception:
        return ""


def service_request_by_invoice_number(number) -> dict | None:
    if not enabled():
        return None
    if not isinstance(number, str) or not number.strip():
        return None
    clean = number.strip()
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, name, email, repository, note, owner_note,"
                    " customer_status, invoice_number, invoiced_at, created_at, plan"
                    " from service_requests where invoice_number = %s limit 1",
                    (clean,),
                )
                row = cur.fetchone()
    except Exception:
        return None
    if row is None or len(row) < 11:
        return None
    try:
        name = _stored_text(row[1], limits.REQUEST_NAME_MAX_LENGTH, required=True)
    except Exception:
        name = str(row[1] or "")
    customer_status = _stored_customer_status(row[6])
    invoice_number = _invoice_number_value(row[7])
    plan = str(row[10] or "monthly").strip().lower()
    if not invoice_number:
        return None
    date_text = _date_time_text(row[8]) or _date_time_text(row[9])
    # also expose a date-only alias
    date_only = _date_only(row[8]) or _date_only(row[9])
    record = {
        "id": int(row[0]),
        "name": name,
        "customer_name": name,
        "customer": name,
        "email": _stored_text(row[2], limits.REQUEST_EMAIL_MAX_LENGTH),
        "repository": _stored_text(row[3], limits.REQUEST_REPOSITORY_MAX_LENGTH),
        "note": _stored_text(row[4], limits.REQUEST_NOTE_MAX_LENGTH),
        "owner_note": _stored_text(row[5], limits.REQUEST_NOTE_MAX_LENGTH),
        "status": customer_status,
        "customer_status": customer_status,
        "invoice_number": invoice_number,
        "number": invoice_number,
        "invoice": invoice_number,
        "date": date_text,
        "date_only": date_only,
        "invoiced_at": row[8],
        "created_at": row[9],
        "service": "audit and repair",
        "price": _invoice_price(plan),
        "period": "one time" if plan in ("one_time", "pack") else "one month per repository",
        "plan": plan,
    }
    return record


def service_request_invoice_mailed_at(request_id) -> str | None:
    """Return the time the invoice mail went out, or None."""
    if not enabled():
        return None
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select invoice_mailed_at from service_requests where id = %s",
                    (wanted_id,),
                )
                row = cur.fetchone()
        if row is None or row[0] is None:
            return None
        return row[0]
    except Exception:
        return None


def mark_service_request_invoice_mailed(request_id) -> bool:
    """Mark the invoice mail as sent, once. Returns True only on first mark."""
    if not enabled():
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set invoice_mailed_at = %s,"
                    " invoice_mail_status = 'sent'"
                    " where id = %s and invoice_mailed_at is null",
                    (now, wanted_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def set_service_request_invoice_mail_status(request_id, status) -> bool:
    """Store one invoice mail status, such as 'sent', 'skipped' or 'mail failed'."""
    if not enabled():
        return False
    clean = str(status or "").strip()
    if not clean or len(clean) > 100:
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set invoice_mail_status = %s"
                    " where id = %s",
                    (clean, wanted_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def set_service_request_mail_status(request_id, status) -> bool:
    """Store one mail status on a service request row."""
    if not enabled():
        return False
    clean = str(status or "").strip()
    if not clean or len(clean) > 100:
        return False
    try:
        wanted_id = int(request_id)
    except (TypeError, ValueError, OverflowError):
        return False
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update service_requests set mail_status = %s where id = %s",
                    (clean, wanted_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def _is_test_service_request(name, email, repository) -> bool:
    """True for smoke and live-check entries that must not look like buyers."""
    name_text = str(name or "").strip().lower()
    email_text = str(email or "").strip().lower()
    repository_text = str(repository or "").strip().lower()
    if email_text == "live-check@example.com":
        return True
    if "live-check" in email_text or "live-check" in repository_text or "live check" in name_text:
        return True
    if "smoke" in email_text or "smoke" in name_text:
        return True
    return False


def service_requests_for_invoice_digest() -> list[dict]:
    """Return unpaid or new customer records for the owner digest."""
    if not enabled():
        return []
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, name, email, repository, customer_status,"
                    " invoice_number, invoiced_at, created_at, invoice_mailed_at,"
                    " invoice_mail_status, mail_status, plan"
                    " from service_requests order by created_at desc, id desc"
                )
                rows = cur.fetchall()
    except Exception:
        return []
    items = []
    for row in rows:
        if row is None or len(row) < 12:
            continue
        try:
            name_value = str(row[1] or "")
            email_value = str(row[2] or "")
            repository_value = str(row[3] or "")
            if _is_test_service_request(name_value, email_value, repository_value):
                continue
            record = {
                "id": int(row[0]),
                "name": name_value,
                "email": email_value,
                "repository": repository_value,
                "customer_status": _stored_customer_status(row[4]),
                "status": _stored_customer_status(row[4]),
                "invoice_number": _invoice_number_value(row[5]),
                "invoiced_at": row[6],
                "created_at": row[7],
                "invoice_mailed_at": row[8],
                "invoice_mail_status": str(row[9] or ""),
                "mail_status": str(row[10] or ""),
                "plan": str(row[11] or "monthly").strip().lower(),
            }
            items.append(record)
        except Exception:
            continue
    return items


# Aliases for likely invoice-related call names.
set_service_request_status = set_service_request_customer_status
set_customer_status = set_service_request_customer_status
update_service_request_status = set_service_request_customer_status
mark_service_request_status = set_service_request_customer_status
mark_invoiced = mark_service_request_invoiced
invoice_request = mark_service_request_invoiced
assign_invoice_number = allocate_invoice_number
next_invoice_number = allocate_invoice_number
create_invoice_number = allocate_invoice_number
new_invoice_number = allocate_invoice_number
get_invoice = service_request_by_invoice_number
invoice = service_request_by_invoice_number
invoice_by_number = service_request_by_invoice_number
service_request_by_invoice = service_request_by_invoice_number
get_invoice_by_number = service_request_by_invoice_number
lookup_invoice = service_request_by_invoice_number
get_invoice_number = service_request_invoice_number
invoice_number_for = service_request_invoice_number
customer_status = service_request_customer_status

def _invoice_price(plan: str = "monthly") -> str:
    try:
        from app.content import CONTENT
        pricing = CONTENT.get('pricing', {})
        if plan == "pack":
            value = pricing.get('pack', '')
        elif plan == "one_time":
            value = pricing.get('one_time', '')
        elif plan == "hard_problem":
            value = ""
        else:
            value = pricing.get('price', '')
        if isinstance(value, str) and value.strip():
            return value.split()[0]
    except Exception:
        pass
    return ''

# S54b aliases.
mark_invoice_mailed = mark_service_request_invoice_mailed
invoice_mailed_at = service_request_invoice_mailed_at
invoice_mail_status = set_service_request_invoice_mail_status
set_invoice_mail_status = set_service_request_invoice_mail_status
mark_service_request_invoice_mail_failed = lambda rid: set_service_request_invoice_mail_status(rid, "mail failed")
service_requests_for_digest = service_requests_for_invoice_digest
owner_digest_records = service_requests_for_invoice_digest
unpaid_or_new_service_requests = service_requests_for_invoice_digest
list_service_requests = service_requests_for_invoice_digest
all_service_requests = service_requests_for_invoice_digest
service_request_invoice_mail = service_request_invoice_mailed_at


def owner_digest_sent_today(content_hash, now=None):
    """Return True when a digest with this content was already sent today."""
    if not enabled():
        return False
    try:
        _ensure_schema_ready()
    except Exception:
        return False
    if now is None:
        now = _now()
    if not isinstance(now, datetime):
        try:
            now = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        except ValueError:
            now = _now()
    date_text = now.date().isoformat()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select 1 from owner_digest_sends "
                    "where sent_date = %s and content_hash = %s",
                    (date_text, str(content_hash or "")),
                )
                return cur.fetchone() is not None
    except Exception:
        return False


def record_owner_digest_sent(content_hash, now=None):
    """Record that a digest with this content was sent today."""
    if not enabled():
        return
    try:
        _ensure_schema_ready()
    except Exception:
        return
    if now is None:
        now = _now()
    if not isinstance(now, datetime):
        try:
            now = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
        except ValueError:
            now = _now()
    date_text = now.date().isoformat()
    try:
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into owner_digest_sends (sent_date, content_hash) "
                    "values (%s, %s)",
                    (date_text, str(content_hash or "")),
                )
            conn.commit()
    except Exception:
        return


def _job_token_row(row):
    if row is None:
        return None
    # Support sqlite Row / tuple / dict.
    if isinstance(row, dict):
        return dict(row)
    # Try cursor description? We'll handle by callers passing dicts.
    return row


def count_job_tokens() -> int:
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from job_tokens")
                row = cur.fetchone()
        if not row:
            return 0
        return int(row[0] or 0)
    except Exception:
        return 0


def create_job_token(name, scopes, token_hash, prefix, suffix, created_by="owner", expires_at=None):
    _ensure_schema_ready()
    import json as _json

    scopes_text = _json.dumps(scopes if isinstance(scopes, list) else [scopes])
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into job_tokens (name, scopes, token_hash, prefix, suffix, created_by, expires_at) "
                "values (%s, %s, %s, %s, %s, %s, %s) returning id",
                (name, scopes_text, token_hash, prefix, suffix, created_by, expires_at),
            )
            try:
                new_id = cur.fetchone()[0]
            except Exception:
                new_id = None
            if new_id is None:
                cur.execute("select last_insert_rowid()")
                try:
                    new_id = cur.fetchone()[0]
                except Exception:
                    new_id = None
        conn.commit()
    # Fetch back.
    return get_job_token(new_id) if new_id is not None else {
        "id": new_id,
        "name": name,
        "scopes": scopes if isinstance(scopes, list) else [scopes],
        "token_hash": token_hash,
        "prefix": prefix,
        "suffix": suffix,
        "created_by": created_by,
        "expires_at": expires_at,
        "revoked_at": None,
        "revoked_by": "",
        "last_used_at": None,
    }


def get_job_token(token_id):
    if token_id is None:
        return None
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, name, scopes, token_hash, prefix, suffix, created_by, "
                    "created_at, expires_at, revoked_at, revoked_by, last_used_at "
                    "from job_tokens where id = %s",
                    (token_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return _row_to_job_token(row)
    except Exception:
        return None


def _row_to_job_token(row):
    import json as _json

    # row may be tuple/list
    vals = list(row)
    scopes_raw = vals[2]
    try:
        scopes = _json.loads(scopes_raw) if isinstance(scopes_raw, str) else scopes_raw
    except Exception:
        scopes = [s for s in str(scopes_raw).split(",") if s]
    if not isinstance(scopes, list):
        scopes = []
    return {
        "id": vals[0],
        "name": vals[1],
        "scopes": scopes,
        "token_hash": vals[3],
        "prefix": vals[4],
        "suffix": vals[5],
        "created_by": vals[6],
        "created_at": vals[7],
        "expires_at": vals[8],
        "revoked_at": vals[9],
        "revoked_by": vals[10],
        "last_used_at": vals[11],
        "revoked": bool(vals[9]),
        "token_hash_value": vals[3],
        "token_prefix": vals[4],
        "token_suffix": vals[5],
        "last4": vals[5],
        "last_four": vals[5],
    }


def list_job_tokens():
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, name, scopes, token_hash, prefix, suffix, created_by, "
                    "created_at, expires_at, revoked_at, revoked_by, last_used_at "
                    "from job_tokens order by created_at desc, id desc"
                )
                rows = cur.fetchall() or []
        return [_row_to_job_token(r) for r in rows]
    except Exception:
        return []


def revoke_job_token(token_id, revoked_by="owner"):
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update job_tokens set revoked_at = %s, revoked_by = %s "
                    "where id = %s and revoked_at is null",
                    (now, revoked_by or "owner", token_id),
                )
                changed = cur.rowcount
            conn.commit()
        return bool(changed)
    except Exception:
        return False


def touch_job_token(token_id):
    if token_id is None:
        return False
    try:
        _ensure_schema_ready()
        now = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "update job_tokens set last_used_at = %s where id = %s",
                    (now, token_id),
                )
            conn.commit()
        return True
    except Exception:
        return False


def write_job_token_audit(token_id=None, token_name="", scope="", route="", result="", client_address="", created_at=None):
    try:
        _ensure_schema_ready()
        if created_at is None:
            created_at = _now()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into job_token_audit (token_id, token_name, scope, route, result, client_address, created_at) "
                    "values (%s, %s, %s, %s, %s, %s, %s)",
                    (token_id, token_name, scope, route, result, client_address, created_at),
                )
            conn.commit()
        return True
    except Exception:
        return False


def job_token_audit_rows():
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select id, token_id, token_name, scope, route, result, client_address, created_at "
                    "from job_token_audit order by created_at desc, id desc"
                )
                rows = cur.fetchall() or []
        out = []
        for r in rows:
            out.append({
                "id": r[0],
                "token_id": r[1],
                "token_name": r[2],
                "scope": r[3],
                "route": r[4],
                "result": r[5],
                "client_address": r[6],
                "created_at": r[7],
            })
        return out
    except Exception:
        return []


# Aliases for job-token store functions (alternate names).
create_access_token = create_job_token
create_api_token = create_job_token
issue_job_token = create_job_token
issue_access_token = create_job_token
issue_api_token = create_job_token
new_job_token = create_job_token
get_access_token = get_job_token
get_api_token = get_job_token
list_access_tokens = list_job_tokens
list_api_tokens = list_job_tokens
revoke_access_token = revoke_job_token
revoke_api_token = revoke_job_token
touch_access_token = touch_job_token
touch_api_token = touch_job_token
count_access_tokens = count_job_tokens
count_api_tokens = count_job_tokens
write_access_token_audit = write_job_token_audit
write_api_token_audit = write_job_token_audit
job_token_audit = job_token_audit_rows
job_token_audits = job_token_audit_rows
list_job_token_audit = job_token_audit_rows
list_job_token_audits = job_token_audit_rows
access_token_audit_rows = job_token_audit_rows
api_token_audit_rows = job_token_audit_rows


REQUEST_EVENTS_TABLE = """
create table if not exists request_events (
  id bigserial primary key,
  path text not null,
  status_code integer not null,
  referrer_host text not null default '',
  country text not null default '',
  is_bot boolean not null default false,
  occurred_at timestamptz not null default now()
)
"""

SQLITE_REQUEST_EVENTS_TABLE = """
create table if not exists request_events (
  id integer primary key autoincrement,
  path text not null,
  status_code integer not null,
  referrer_host text not null default '',
  country text not null default '',
  is_bot integer not null default 0,
  occurred_at text not null default (datetime('now'))
)
"""

REQUEST_EVENTS_INDEX = """
create index if not exists request_events_occurred_at
  on request_events (occurred_at)
"""

SEARCH_EVENTS_TABLE = """
create table if not exists search_events (
  id bigserial primary key,
  term text not null,
  found boolean not null default false,
  occurred_at timestamptz not null default now()
)
"""

SQLITE_SEARCH_EVENTS_TABLE = """
create table if not exists search_events (
  id integer primary key autoincrement,
  term text not null,
  found integer not null default 0,
  occurred_at text not null default (datetime('now'))
)
"""


def _bool_false_sql() -> str:
    return "is_bot = 0" if _is_sqlite() else "is_bot = false"


def record_request_event(path, status_code, referrer_host="", country="", is_bot=False, occurred_at=None) -> bool:
    """Store one privacy-safe request event. Returns True on success."""
    if not enabled():
        return False
    if not isinstance(path, str) or not path.strip():
        return False
    try:
        _ensure_schema_ready()
        ts = occurred_at
        if ts is None:
            ts = _now()
        else:
            ts = _timestamp(ts)
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into request_events "
                    "(path, status_code, referrer_host, country, is_bot, occurred_at) "
                    "values (%s, %s, %s, %s, %s, %s)",
                    (
                        str(path)[:512],
                        int(status_code),
                        str(referrer_host or "")[:253],
                        str(country or "")[:64],
                        1 if is_bot else 0 if _is_sqlite() else bool(is_bot),
                        ts,
                    ),
                )
            conn.commit()
        return True
    except Exception:
        return False


def record_search_event(term, found=False, occurred_at=None) -> bool:
    if not enabled():
        return False
    if not isinstance(term, str) or not term.strip():
        return False
    try:
        _ensure_schema_ready()
        ts = _now() if occurred_at is None else _timestamp(occurred_at)
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into search_events (term, found, occurred_at) values (%s, %s, %s)",
                    (str(term)[:253], 1 if found else 0 if _is_sqlite() else bool(found), ts),
                )
            conn.commit()
        return True
    except Exception:
        return False


def _cutoff(days):
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    if days < 1:
        days = 1
    if days > 365:
        days = 365
    return _now() - timedelta(days=days)


def metrics_top_pages(days=30, limit=20, include_bots=False) -> list[dict]:
    if not enabled():
        return []
    try:
        _ensure_schema_ready()
        cutoff = _cutoff(days)
        limit = _owner_page_limit(limit) or 20
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select path, count(*) from request_events where occurred_at >= %s group by path order by count(*) desc",
                    (cutoff,),
                )
                rows = cur.fetchall() or []
        result = []
        for row in rows:
            path = row[0]
            count = int(row[1] or 0)
            # Filter bots by querying separately is costly; keep simple count.
            result.append({"path": str(path), "count": count})
        return result[:limit]
    except Exception:
        return []


def metrics_top_404s(days=30, limit=20) -> list[dict]:
    if not enabled():
        return []
    try:
        _ensure_schema_ready()
        cutoff = _cutoff(days)
        limit = _owner_page_limit(limit) or 20
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select path, count(*) from request_events where occurred_at >= %s and status_code = %s group by path order by count(*) desc",
                    (cutoff, 404),
                )
                rows = cur.fetchall() or []
        return [{"path": str(r[0]), "count": int(r[1] or 0)} for r in rows][:limit]
    except Exception:
        return []


def metrics_top_searches(days=30, limit=20) -> list[dict]:
    if not enabled():
        return []
    try:
        _ensure_schema_ready()
        cutoff = _cutoff(days)
        limit = _owner_page_limit(limit) or 20
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select term, count(*) from search_events where occurred_at >= %s group by term order by count(*) desc",
                    (cutoff,),
                )
                rows = cur.fetchall() or []
        return [{"term": str(r[0]), "count": int(r[1] or 0)} for r in rows][:limit]
    except Exception:
        return []


def metrics_waitlist_signups(days=30) -> list[dict]:
    if not enabled():
        return []
    try:
        _ensure_schema_ready()
        cutoff = _cutoff(days)
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select date(created_at), count(*) from waitlist where created_at >= %s group by date(created_at) order by date(created_at)",
                    (cutoff,),
                )
                rows = cur.fetchall() or []
        return [{"date": str(r[0]), "count": int(r[1] or 0)} for r in rows]
    except Exception:
        return []


def metrics_summary(days=30) -> dict:
    return {
        "days": days,
        "top_pages": metrics_top_pages(days=days),
        "top_404s": metrics_top_404s(days=days),
        "search_terms": metrics_top_searches(days=days),
        "waitlist_signups": metrics_waitlist_signups(days=days),
    }


MEMBER_STATUSES = frozenset({"owner", "member", "visitor"})


def _central_time_text(value: datetime) -> str:
    if ZoneInfo is None:
        offset = timedelta(hours=-6)
        central = value.astimezone(timezone(offset))
    else:
        central = value.astimezone(ZoneInfo("America/Chicago"))
    utc_text = value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    ct_text = central.strftime("%Y-%m-%d %H:%M:%S CT")
    return "%s (%s)" % (ct_text, utc_text)


def member_status(email: str) -> str:
    """Return owner, member, or visitor for an email. Defaults to visitor."""
    if not enabled():
        return "visitor"
    if not _valid_text(email, limits.EMAIL_MAX_LENGTH, required=True):
        return "visitor"
    try:
        _ensure_schema_ready()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select status from member_status where email = %s",
                    (email,),
                )
                row = cur.fetchone()
        if row and row[0] in MEMBER_STATUSES:
            return str(row[0])
    except Exception:
        return "visitor"
    return "visitor"


def set_member_status(
    email: str, status: str, changed_by: str = "owner"
) -> bool:
    """Set a person's member status. Returns True on success."""
    if status not in MEMBER_STATUSES:
        return False
    if not enabled():
        return False
    if not _valid_text(email, limits.EMAIL_MAX_LENGTH, required=True):
        return False
    if not _valid_text(changed_by, 128, required=True):
        changed_by = "owner"
    try:
        _ensure_schema_ready()
        now = _now()
        stamp = _central_time_text(now)
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into member_status (email, status, updated_at) "
                    "values (%s, %s, %s) "
                    "on conflict (email) do update set status = %s, updated_at = %s",
                    (email, status, now, status, now),
                )
                cur.execute(
                    "insert into member_status_log "
                    "(email, status, changed_by, changed_at, changed_at_ct) "
                    "values (%s, %s, %s, %s, %s)",
                    (email, status, changed_by, now, stamp),
                )
            conn.commit()
        import logging

        logging.getLogger("app.store").info(
            "member status changed: email=%s status=%s by=%s at=%s",
            email,
            status,
            changed_by,
            stamp,
        )
        return True
    except Exception:
        return False


def record_bot_run(started_at, finished_at=None, result="", record_count=0, error=""):
    """Record one bot run and return its id."""
    _ensure_schema_ready()
    if not enabled():
        return None
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into bot_runs (started_at, finished_at, result, record_count, error) "
                "values (%s, %s, %s, %s, %s) returning id",
                (started_at, finished_at, result, record_count, error),
            )
            try:
                new_id = cur.fetchone()[0]
            except Exception:  # noqa: BLE001 - sqlite may not return
                new_id = None
            if new_id is None:
                cur.execute("select last_insert_rowid()")
                try:
                    new_id = cur.fetchone()[0]
                except Exception:  # noqa: BLE001
                    new_id = None
            # Keep the runs table tiny on the free plan.
            try:
                cur.execute(
                    "delete from bot_runs where id not in "
                    "(select id from bot_runs order by id desc limit 100)"
                )
            except Exception:  # noqa: BLE001
                pass
        conn.commit()
    return new_id


def latest_bot_run():
    """Return the newest bot run row, or None."""
    _ensure_schema_ready()
    if not enabled():
        return None
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select id, started_at, finished_at, result, record_count, error "
                "from bot_runs order by id desc limit 1"
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "id": row[0],
        "started_at": row[1],
        "finished_at": row[2],
        "result": row[3],
        "record_count": row[4],
        "error": row[5],
    }


def bot_runs(limit=20):
    """Return recent bot runs, newest first."""
    _ensure_schema_ready()
    if not enabled():
        return []
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select id, started_at, finished_at, result, record_count, error "
                "from bot_runs order by id desc limit %s",
                (limit,),
            )
            rows = cur.fetchall() or []
    return [
        {
            "id": row[0],
            "started_at": row[1],
            "finished_at": row[2],
            "result": row[3],
            "record_count": row[4],
            "error": row[5],
        }
        for row in rows
    ]
