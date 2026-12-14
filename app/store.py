"""Waitlist storage: one table in one Postgres database.

The app runs without a database, so the page can always be seen. When
DATABASE_URL is missing, add() returns "offline" and the page says so. It
never pretends to save an email.
"""
from __future__ import annotations

import os

import psycopg

TABLE = """
create table if not exists waitlist (
  email text primary key,
  source text not null default 'landing',
  created_at timestamptz not null default now()
)
"""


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
        conn.commit()


def add(email: str, source: str = "landing") -> str:
    """Save one email. Returns "ok", "exists" or "offline"."""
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


def count() -> int | None:
    """How many emails are on the list. None when there is no database."""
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
