"""Waitlist storage: one table in one Postgres database.

The app runs without a database, so the page can always be seen. When
DATABASE_URL is missing, ``begin()`` returns "offline" and the page says so.
It never pretends to save an email.

An address is on the list only after it is confirmed. A signup first saves the
row as unconfirmed, with a hash of the token and the time the token expires.
``confirm()`` marks the row only when the token matches and is still in date.
"""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone

import psycopg

TABLE = """
create table if not exists waitlist (
  email text primary key,
  source text not null default 'landing',
  created_at timestamptz not null default now()
)
"""

COLUMNS = (
    "alter table waitlist add column if not exists confirmed_at timestamptz",
    "alter table waitlist add column if not exists token_hash text",
    "alter table waitlist add column if not exists token_expires_at timestamptz",
    "alter table waitlist add column if not exists token_sent_at timestamptz",
)


def dsn() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def enabled() -> bool:
    return bool(dsn())


def _connect():
    return psycopg.connect(dsn(), connect_timeout=10)


def ensure_table() -> None:
    if not enabled():
        return
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(TABLE)
            for column in COLUMNS:
                cur.execute(column)
        conn.commit()


def add(email: str, source: str = "landing") -> str:
    """Save one email. Returns "ok", "exists" or "offline". Unconfirmed."""
    if not enabled():
        return "offline"
    ensure_table()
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


def begin(
    email: str,
    token_hash: str = "",
    expires_at: datetime | None = None,
    source: str = "landing",
) -> str:
    """Save the address as unconfirmed and store the new token.

    Returns one of:
      "offline"   no database
      "new"       first signup, saved, the token is stored
      "confirmed" the address is already on the list, nothing changes
      "pending"   unconfirmed and the earlier link is still in date, so no
                  second mail goes out
      "resent"    unconfirmed and the earlier link expired, so a new token is
                  stored
    """
    if not enabled():
        return "offline"
    ensure_table()
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select confirmed_at, token_expires_at from waitlist where email = %s",
                (email,),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    "insert into waitlist"
                    " (email, source, token_hash, token_expires_at, token_sent_at)"
                    " values (%s, %s, %s, %s, now())",
                    (email, source, token_hash, expires_at),
                )
                status = "new"
            elif row[0] is not None:
                status = "confirmed"
            elif row[1] is not None and row[1] > now:
                status = "pending"
            else:
                cur.execute(
                    "update waitlist set token_hash = %s, token_expires_at = %s,"
                    " token_sent_at = now() where email = %s",
                    (token_hash, expires_at, email),
                )
                status = "resent"
        conn.commit()
    return status


def confirm(email: str, token_hash: str) -> str:
    """Mark the address confirmed. Returns "ok", "already", "expired", "bad" or "offline"."""
    if not enabled():
        return "offline"
    ensure_table()
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select confirmed_at, token_hash, token_expires_at"
                " from waitlist where email = %s",
                (email,),
            )
            row = cur.fetchone()
            if row is None:
                return "bad"
            if row[0] is not None:
                return "already"
            stored, expires = row[1], row[2]
            if not stored or not token_hash or not hmac.compare_digest(stored, token_hash):
                return "bad"
            if expires is None or expires <= now:
                return "expired"
            cur.execute(
                "update waitlist set confirmed_at = now(), token_hash = null,"
                " token_expires_at = null where email = %s",
                (email,),
            )
        conn.commit()
    return "ok"


def forget_token(email: str) -> None:
    """Drop the stored token, so a later signup can send a fresh link."""
    if not enabled():
        return
    ensure_table()
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "update waitlist set token_hash = null, token_expires_at = null"
                " where email = %s",
                (email,),
            )
        conn.commit()


def count() -> int | None:
    """How many rows the table holds. None when there is no database."""
    if not enabled():
        return None
    try:
        ensure_table()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from waitlist")
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except psycopg.Error:
        return None


def count_confirmed() -> int | None:
    """How many addresses are confirmed. None when there is no database."""
    if not enabled():
        return None
    try:
        ensure_table()
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from waitlist where confirmed_at is not null")
                row = cur.fetchone()
        return int(row[0]) if row else 0
    except psycopg.Error:
        return None
