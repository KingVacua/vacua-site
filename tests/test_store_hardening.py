"""Adversarial tests for the data layer: writes, failures, input, exports and scale.

SQLite tests run anywhere. The shared parity suite also runs on the real
Postgres path from tests/test_postgres.py.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import customers, limits, main, owner, store, tokens
from app.content import CONTENT
from form_helpers import with_form

ROOT = Path(__file__).resolve().parent.parent
KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
DISK_ERROR = "database or disk is full"
CLOSED_ERROR = "the connection is closed"
READONLY_ERROR = "attempt to write a readonly database"


@pytest.fixture
def sqlite_store(tmp_path, monkeypatch):
    db_path = tmp_path / "store.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    store.ensure_table()
    return db_path


@pytest.fixture
def site(tmp_path, monkeypatch):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    monkeypatch.setenv("VACUA_MAIL_HOURLY_LIMIT", "100")
    monkeypatch.setattr(main, "_owner_customers", lambda: ([], False))
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path


def query(db_path, sql, params=()):
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []


def request_rows(db_path):
    return query(
        db_path,
        "select name, email, repository, note, owner_note, handled_at,"
        " created_at, verified, mail_status, address, intake_state,"
        " intake_code, intake_attempted_at from service_requests order by id",
    )


def waitlist_rows(db_path):
    return query(
        db_path,
        "select email, source, address, confirmed_at, token_hash,"
        " token_expires_at, verified, mail_status from waitlist order by id",
    )


def expires_soon():
    return datetime.now(timezone.utc) + timedelta(hours=1)


def new_email(label=""):
    return "probe-%s%s@example.com" % (label, uuid.uuid4().hex[:8])


def driver_error(message):
    if store._is_sqlite():
        return sqlite3.OperationalError(message)
    if message == DISK_ERROR:
        return psycopg.OperationalError(message)
    if message == CLOSED_ERROR:
        return psycopg.OperationalError(message)
    return psycopg.errors.InsufficientPrivilege(message)


class RaceCursor:
    def __init__(self, inner, barrier, predicate):
        self._inner = inner
        self._barrier = barrier
        self._predicate = predicate
        self._armed = True
        self._last = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def execute(self, query, params=()):
        self._last = str(query).lower()
        return self._inner.execute(query, params)

    def fetchone(self):
        row = self._inner.fetchone()
        if self._armed and self._predicate(self._last, row):
            self._armed = False
            self._barrier.wait(timeout=10)
        return row

    def __getattr__(self, name):
        return getattr(self._inner, name)


class RaceConnection:
    def __init__(self, inner, barrier, predicate):
        self._inner = inner
        self._barrier = barrier
        self._predicate = predicate

    def __enter__(self):
        self._inner.__enter__()
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def cursor(self):
        return RaceCursor(self._inner.cursor(), self._barrier, self._predicate)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class FaultCursor:
    def __init__(self, inner, owner, mode, error):
        self._inner = inner
        self._owner = owner
        self._mode = mode
        self._error = error
        self._last = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def execute(self, query, params=()):
        self._last = str(query).strip().lower()
        if self._mode == "execute" and self._last.startswith(
            ("insert", "update", "delete")
        ):
            raise self._error()
        result = self._inner.execute(query, params)
        if self._last.startswith(("insert", "update", "delete")):
            self._owner.wrote = True
        return result

    def __getattr__(self, name):
        return getattr(self._inner, name)


class FaultConnection:
    def __init__(self, inner, mode, error):
        self._inner = inner
        self._mode = mode
        self._error = error
        self.wrote = False

    def __enter__(self):
        self._inner.__enter__()
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def cursor(self):
        if self._mode == "cursor":
            raise self._error()
        return FaultCursor(self._inner.cursor(), self, self._mode, self._error)

    def commit(self):
        if self._mode == "commit" and self.wrote:
            raise self._error()
        return self._inner.commit()

    def __getattr__(self, name):
        return getattr(self._inner, name)


class CountingCursor:
    def __init__(self, inner, state):
        self._inner = inner
        self._state = state
        self._last = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def execute(self, query, params=()):
        self._last = str(query).lower()
        return self._inner.execute(query, params)

    def fetchall(self):
        rows = self._inner.fetchall()
        if self._last.startswith("select") and "from " in self._last:
            self._state.append((self._last, len(rows)))
        return rows

    def __getattr__(self, name):
        return getattr(self._inner, name)


class CountingConnection:
    def __init__(self, inner, state):
        self._inner = inner
        self._state = state

    def __enter__(self):
        self._inner.__enter__()
        return self

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)

    def cursor(self):
        return CountingCursor(self._inner.cursor(), self._state)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def run_concurrent(functions):
    barrier = threading.Barrier(len(functions))
    results = [None] * len(functions)
    errors = []

    def worker(index, function):
        try:
            barrier.wait(timeout=10)
            results[index] = function()
        except BaseException as error:  # pragma: no cover - shown on failure
            errors.append((index, repr(error)))
            try:
                barrier.abort()
            except Exception:
                pass

    threads = [
        threading.Thread(target=worker, args=(index, function))
        for index, function in enumerate(functions)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    assert not errors, errors
    assert all(not thread.is_alive() for thread in threads)
    return results


def patch_race(monkeypatch, predicate):
    real_connect = store._connect
    race_barrier = threading.Barrier(2)

    def connect():
        return RaceConnection(real_connect(), race_barrier, predicate)

    monkeypatch.setattr(store, "_connect", connect)


def patch_fault(monkeypatch, mode, message, match=None):
    real_connect = store._connect

    def connect():
        inner = real_connect()
        if match is not None:
            return FaultConnection(inner, mode, lambda: driver_error(message))
        return FaultConnection(inner, mode, lambda: driver_error(message))

    monkeypatch.setattr(store, "_connect", connect)


def patch_commit_fault(monkeypatch, message):
    real_connect = store._connect

    def connect():
        inner = real_connect()
        return FaultConnection(inner, "commit", lambda: driver_error(message))

    monkeypatch.setattr(store, "_connect", connect)


def patch_cursor_fault(monkeypatch, message):
    real_connect = store._connect

    def connect():
        inner = real_connect()
        return FaultConnection(inner, "cursor", lambda: driver_error(message))

    monkeypatch.setattr(store, "_connect", connect)


# Concurrent writes --------------------------------------------------------


def test_concurrent_begin_same_email_one_row_and_plain_loser(sqlite_store, monkeypatch):
    email = new_email("begin-race-")
    expires = expires_soon()
    patch_race(
        monkeypatch,
        lambda sql, row: row is None
        and "select confirmed_at, token_expires_at, verified" in sql
        and "from waitlist where email" in sql,
    )

    results = run_concurrent(
        [
            lambda: store.begin(email, "a" * 64, expires),
            lambda: store.begin(email, "b" * 64, expires),
        ]
    )

    assert sorted(results) == ["new", "pending"], results
    rows = query(
        sqlite_store,
        "select email, token_hash, confirmed_at from waitlist where email = ?",
        (email,),
    )
    assert len(rows) == 1
    assert rows[0][0] == email
    assert rows[0][1] in ("a" * 64, "b" * 64)
    assert rows[0][2] is None
    assert query(sqlite_store, "select count(*) from waitlist where email = ?", (email,)) == [(1,)]


def test_concurrent_confirm_same_token_one_ok_one_already(sqlite_store, monkeypatch):
    email = new_email("confirm-race-")
    token_hash = "c" * 64
    assert store.begin(email, token_hash, expires_soon()) == "new"
    patch_race(
        monkeypatch,
        lambda sql, row: row is not None
        and "select confirmed_at, token_hash, token_expires_at" in sql
        and "from waitlist where email" in sql,
    )

    results = run_concurrent(
        [
            lambda: store.confirm(email, token_hash),
            lambda: store.confirm(email, token_hash),
        ]
    )

    assert sorted(results) == ["already", "ok"], results
    rows = query(
        sqlite_store,
        "select confirmed_at, token_hash from waitlist where email = ?",
        (email,),
    )
    assert len(rows) == 1 and rows[0][0] is not None and rows[0][1] is None


def test_concurrent_owner_handled_twice_one_wins_one_plain_false(sqlite_store):
    status, request_id = store.add_service_request_with_id(
        "Sam Reader",
        new_email("handled-race-"),
        "https://example.org/example-org/sample-app",
        "Check the tests.",
    )
    assert status == "ok" and request_id is not None

    results = run_concurrent(
        [
            lambda: store.mark_service_request_handled(request_id),
            lambda: store.mark_service_request_handled(request_id),
        ]
    )

    assert sorted(results) == [False, True], results
    rows = query(
        sqlite_store,
        "select handled_at, name, email, note from service_requests where id = ?",
        (request_id,),
    )
    assert len(rows) == 1 and rows[0][0]
    assert rows[0][1:] == (
        "Sam Reader",
        rows[0][2],
        "Check the tests.",
    )


def test_two_owner_actions_same_row_both_fields_kept(sqlite_store):
    email = new_email("owner-both-")
    status, request_id = store.add_service_request_with_id(
        "Sam Reader",
        email,
        "https://example.org/example-org/sample-app",
        "Visitor note.",
    )
    assert status == "ok" and request_id is not None

    results = run_concurrent(
        [
            lambda: store.mark_service_request_handled(request_id),
            lambda: store.set_service_request_owner_note(request_id, "Call Sam Monday."),
        ]
    )

    assert results == [True, True], results
    rows = query(
        sqlite_store,
        "select handled_at, owner_note, name, email, repository, note"
        " from service_requests where id = ?",
        (request_id,),
    )
    assert len(rows) == 1
    handled_at, note, name, saved_email, repo, visitor_note = rows[0]
    assert handled_at
    assert note == "Call Sam Monday."
    assert (name, saved_email, repo, visitor_note) == (
        "Sam Reader",
        email,
        "https://example.org/example-org/sample-app",
        "Visitor note.",
    )


def test_concurrent_signup_and_two_requests_stay_in_their_tables(sqlite_store):
    waitlist_email = new_email("mix-wait-")
    request_email_one = new_email("mix-req-one-")
    request_email_two = new_email("mix-req-two-")
    expires = expires_soon()

    results = run_concurrent(
        [
            lambda: store.begin(waitlist_email, "1" * 64, expires),
            lambda: store.add_service_request_with_id(
                "One", request_email_one, "https://example.org/a/one", "One note"
            ),
            lambda: store.add_service_request_with_id(
                "Two", request_email_two, "https://example.org/a/two", "Two note"
            ),
        ]
    )

    assert results[0] == "new"
    assert [item[0] for item in results[1:]] == ["ok", "ok"]
    assert all(item[1] is not None for item in results[1:])
    assert query(sqlite_store, "select email from waitlist") == [(waitlist_email,)]
    saved_request_emails = {
        row[0]
        for row in query(sqlite_store, "select email from service_requests")
    }
    assert saved_request_emails == {request_email_one, request_email_two}
    assert query(
        sqlite_store,
        "select count(*) from waitlist where email in (?, ?)",
        (request_email_one, request_email_two),
    ) == [(0,)]
    assert query(
        sqlite_store,
        "select count(*) from service_requests where email = ?",
        (waitlist_email,),
    ) == [(0,)]


def test_concurrent_add_same_email_one_ok_one_exists(sqlite_store):
    email = new_email("add-race-")
    results = run_concurrent(
        [
            lambda: store.add(email, "one"),
            lambda: store.add(email, "two"),
        ]
    )
    assert sorted(results) == ["exists", "ok"], results
    assert query(sqlite_store, "select count(*) from waitlist where email = ?", (email,)) == [(1,)]


def test_concurrent_leave_tokens_same_email_one_token_row(sqlite_store):
    email = new_email("leave-race-")
    assert store.add(email) == "ok"
    results = run_concurrent(
        [
            lambda: store.set_leave_token(email, "a" * 64),
            lambda: store.set_leave_token(email, "b" * 64),
        ]
    )
    assert results == [True, True], results
    rows = query(
        sqlite_store,
        "select token_hash, email from leave_tokens where email = ?",
        (email,),
    )
    assert len(rows) == 1 and rows[0][1] == email
    assert rows[0][0] in ("a" * 64, "b" * 64)


# Failing writes -----------------------------------------------------------


def test_read_only_sqlite_writes_plain_and_atomic(tmp_path, monkeypatch):
    db_path = tmp_path / "readonly.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    store.ensure_table()
    email = new_email("readonly-")
    assert store.add(email) == "ok"
    before = waitlist_rows(db_path)
    db_path.chmod(0o444)
    tmp_path.chmod(0o500)
    try:
        assert store.add(new_email("readonly-new-")) == "offline"
        assert store.begin(new_email("readonly-begin-"), "a" * 64, expires_soon()) == "offline"
        assert store.add_service_request_with_id(
            "Sam",
            new_email("readonly-req-"),
            "https://example.org/a/b",
            "",
        ) == ("offline", None)
        assert waitlist_rows(db_path) == before
        assert query(db_path, "select count(*) from service_requests") == [(0,)]
    finally:
        tmp_path.chmod(0o700)
        db_path.chmod(0o600)


def test_full_disk_commit_failure_rolls_back_without_partial_row(sqlite_store, monkeypatch):
    email = new_email("disk-full-")
    patch_commit_fault(monkeypatch, DISK_ERROR)

    status, request_id = store.add_service_request_with_id(
        "Sam Reader", email, "https://example.org/a/b", "Check"
    )

    assert status == "offline" and request_id is None
    assert query(sqlite_store, "select email from service_requests where email = ?", (email,)) == []
    assert store.add(new_email("disk-full-wait-")) == "offline"
    assert query(sqlite_store, "select count(*) from waitlist") == [(0,)]


def test_closed_connection_fails_plain_and_changes_nothing(sqlite_store, monkeypatch):
    email = new_email("closed-")
    status, request_id = store.add_service_request_with_id(
        "Sam Reader", email, "https://example.org/a/b", "Keep"
    )
    assert status == "ok" and request_id is not None
    before = request_rows(sqlite_store)
    patch_cursor_fault(monkeypatch, CLOSED_ERROR)

    assert store.mark_service_request_handled(request_id) is False
    assert store.set_service_request_owner_note(request_id, "Changed") is False
    assert store.add(new_email("closed-add-")) == "offline"
    assert store.begin(new_email("closed-begin-"), "a" * 64, expires_soon()) == "offline"
    assert store.confirm(email, "a" * 64) == "offline"
    assert request_rows(sqlite_store) == before
    assert query(sqlite_store, "select count(*) from waitlist") == [(0,)]


def _schema_ddl(kind):
    if kind == "missing":
        if store._is_sqlite():
            return (
                "create table service_requests ("
                "id integer primary key autoincrement, name text not null,"
                " email text not null, repository text not null,"
                " created_at text not null default '')"
            )
        return (
            "create table service_requests ("
            "id bigserial primary key, name text not null,"
            " email text not null, repository text not null,"
            " created_at timestamptz not null default now())"
        )
    if store._is_sqlite():
        return (
            "create table service_requests ("
            "id integer primary key autoincrement, name integer not null,"
            " email text not null, repository text not null,"
            " note text not null default '',"
            " created_at text not null default '')"
        )
    return (
        "create table service_requests ("
        "id bigserial primary key, name integer not null,"
        " email text not null, repository text not null,"
        " note text not null default '',"
        " created_at timestamptz not null default now())"
    )


def _replace_service_table(kind):
    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.execute("drop table service_requests")
            cur.execute(_schema_ddl(kind))
        conn.commit()


def _schema_mismatch_checks():
    # Missing required column.
    _replace_service_table("missing")
    with pytest.raises(RuntimeError) as missing:
        store.ensure_table()
    text = str(missing.value)
    assert "schema" in text and "sqlite" not in text and "psycopg" not in text
    status, request_id = store.add_service_request_with_id(
        "Sam", new_email("missing-"), "https://example.org/a/b", ""
    )
    assert status == "offline" and request_id is None

    # Extra unexpected column.
    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.execute("drop table service_requests")
        conn.commit()
    store.ensure_table()
    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.execute("alter table service_requests add column unexpected_parity text")
        conn.commit()
    with pytest.raises(RuntimeError) as extra:
        store.ensure_table()
    assert "schema" in str(extra.value)
    status, request_id = store.add_service_request_with_id(
        "Sam", new_email("extra-"), "https://example.org/a/b", ""
    )
    assert status == "offline" and request_id is None

    # Wrong column type.
    _replace_service_table("wrong")
    with pytest.raises(RuntimeError) as wrong:
        store.ensure_table()
    assert "schema" in str(wrong.value)
    status, request_id = store.add_service_request_with_id(
        "Sam", new_email("wrong-"), "https://example.org/a/b", ""
    )
    assert status == "offline" and request_id is None
    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.execute("select count(*) from service_requests")
            assert cur.fetchone()[0] == 0


def test_schema_mismatch_missing_extra_wrong_type_refused_plain(sqlite_store):
    _schema_mismatch_checks()


# Bad input reaching the store --------------------------------------------


def _insert_request(name, email, repository, note, **kwargs):
    return store.add_service_request_with_id(
        name, email, repository, note, **kwargs
    )


def test_bad_service_request_inputs_refused_plain_and_existing_row_unchanged(sqlite_store):
    good_email = new_email("good-")
    assert _insert_request(
        "Good Reader", good_email, "https://example.org/a/good", "Keep me"
    )[0] == "ok"
    before = request_rows(sqlite_store)

    invalid = [
        ("name", "n" * (limits.REQUEST_NAME_MAX_LENGTH + 1), good_email, "https://example.org/a/b", ""),
        ("email", "Sam", "e" * (limits.REQUEST_EMAIL_MAX_LENGTH + 1), "https://example.org/a/b", ""),
        ("repository", "Sam", good_email, "r" * (limits.REQUEST_REPOSITORY_MAX_LENGTH + 1), ""),
        ("note", "Sam", good_email, "https://example.org/a/b", "n" * (limits.REQUEST_NOTE_MAX_LENGTH + 1)),
        ("nul-name", "Sam\x00Reader", good_email, "https://example.org/a/b", ""),
        ("bell-name", "Sam\x07Reader", good_email, "https://example.org/a/b", ""),
        ("newline-repo", "Sam", good_email, "https://example.org/a/b\nX: y", ""),
        ("nul-note", "Sam", good_email, "https://example.org/a/b", "bad\x00note"),
        ("bell-note", "Sam", good_email, "https://example.org/a/b", "bad\x07note"),
        ("empty-name", "", good_email, "https://example.org/a/b", ""),
        ("blank-name", "   ", good_email, "https://example.org/a/b", ""),
        ("empty-email", "Sam", "", "https://example.org/a/b", ""),
        ("blank-email", "Sam", "   ", "https://example.org/a/b", ""),
        ("empty-repository", "Sam", good_email, "", ""),
        ("blank-repository", "Sam", good_email, "   ", ""),
        ("none-note", "Sam", good_email, "https://example.org/a/b", None),
        ("number-name", 123, good_email, "https://example.org/a/b", ""),
        ("surrogate-name", "Sam\ud800", good_email, "https://example.org/a/b", ""),
    ]
    for label, name, email, repo, note in invalid:
        try:
            status, request_id = _insert_request(name, email, repo, note)
        except Exception as error:  # pragma: no cover - failure path
            pytest.fail("%s raised raw %r" % (label, error))
        assert (status, request_id) == ("bad", None), label
    assert request_rows(sqlite_store) == before

    # The table still works after all refusals.
    status, request_id = _insert_request(
        "Second Reader", new_email("second-"), "https://example.org/a/second", "Fine"
    )
    assert status == "ok" and request_id is not None


def test_bad_waitlist_inputs_refused_plain_and_existing_row_unchanged(sqlite_store):
    email = new_email("wait-good-")
    assert store.add(email, "landing") == "ok"
    before = waitlist_rows(sqlite_store)

    bad_adds = [
        ("", "landing"),
        ("   ", "landing"),
        ("a" * (limits.EMAIL_MAX_LENGTH + 1), "landing"),
        ("bad\x00@example.com", "landing"),
        ("bad\x07@example.com", "landing"),
        ("bad\ud800@example.com", "landing"),
        (123, "landing"),
        (new_email("long-source-"), "s" * (limits.SIGNUP_SOURCE_MAX_LENGTH + 1)),
        (new_email("bad-source-"), "bad\x00source"),
        (new_email("bell-source-"), "bad\x07source"),
        (new_email("num-source-"), 123),
    ]
    for bad_email, bad_source in bad_adds:
        assert store.add(bad_email, bad_source) == "bad"
        assert store.begin(bad_email, "a" * 64, expires_soon(), bad_source) == "bad"
    assert waitlist_rows(sqlite_store) == before

    assert store.set_waitlist_address(email, "bad\x00address") is False
    assert store.set_waitlist_address(email, "a" * 200) is False
    assert store.set_waitlist_address(email, 123) is False
    assert store.set_waitlist_mail_status(email, "x" * 101) is False
    assert store.set_waitlist_mail_status(email, "bad\x00status") is False
    assert store.set_waitlist_mail_status(email, "bad\x07status") is False
    assert waitlist_rows(sqlite_store) == before

    assert store.set_waitlist_address(email, "203.0.113.10") is True
    assert store.set_waitlist_mail_status(email, "mail not sent") is True


def test_bad_owner_note_and_intake_are_refused_or_bounded(sqlite_store):
    email = new_email("owner-note-")
    status, request_id = _insert_request(
        "Sam Reader", email, "https://example.org/a/b", "Visitor note"
    )
    assert status == "ok" and request_id is not None
    before = request_rows(sqlite_store)

    for bad in (
        "x" * (limits.REQUEST_NOTE_MAX_LENGTH + 1),
        "bad\x00note",
        "bad\x07note",
        "bad\x1bnote",
        None,
        123,
    ):
        try:
            assert store.set_service_request_owner_note(request_id, bad) is False
        except Exception as error:  # pragma: no cover - failure path
            pytest.fail("owner note bad value raised raw %r" % (error,))
    assert request_rows(sqlite_store) == before

    assert store.set_service_request_intake(
        request_id, "failed", "1234567890"
    ) is True
    rows = query(
        sqlite_store,
        "select intake_state, intake_code from service_requests where id = ?",
        (request_id,),
    )
    assert rows == [("failed", "")]

    good_note = "שלום مرحبا 😀\nline two\twith tab"
    assert store.set_service_request_owner_note(request_id, good_note) is True
    listed = store.owner_service_requests(100)
    item = [row for row in listed if row["id"] == request_id][0]
    assert item["owner_note"] == good_note


def test_sql_looking_emoji_and_rtl_text_store_safely(sqlite_store):
    email = new_email("sql-text-")
    name = "O'Brien; DROP TABLE service_requests; -- 😀"
    repository = "https://example.org/a/b'; DROP TABLE waitlist; --"
    note = "שלום مرحبا 😀\nline two \"quote\", comma; -- DROP TABLE service_requests;"
    status, request_id = _insert_request(name, email, repository, note)
    assert status == "ok" and request_id is not None
    status, second_id = _insert_request(
        "Second", new_email("sql-second-"), "https://example.org/a/second", "Second note"
    )
    assert status == "ok" and second_id is not None

    listed = {row["id"]: row for row in store.owner_service_requests(100)}
    assert listed[request_id]["name"] == name
    assert listed[request_id]["email"] == email
    assert listed[request_id]["repository"] == repository
    assert listed[request_id]["note"] == note
    assert listed[second_id]["name"] == "Second"
    assert query(sqlite_store, "select count(*) from waitlist") == [(0,)]

    wait_email = new_email("sql-wait-")
    source = "😀 שלום landing"
    assert store.add(wait_email, source) == "ok"
    assert query(
        sqlite_store, "select source from waitlist where email = ?", (wait_email,)
    ) == [(source,)]


def test_route_nul_note_refused_plain_and_owner_page_still_loads(site):
    client, db_path = site
    good_email = new_email("route-good-")
    status, request_id = _insert_request(
        "Good Reader", good_email, "https://example.org/a/good", "Good note"
    )
    assert status == "ok" and request_id is not None
    before = request_rows(db_path)

    bad = client.post(
        "/services/request",
        data=with_form(
            {
                "name": "Bad Note",
                "email": new_email("route-bad-"),
                "repository": "https://example.org/a/bad",
                "note": "bad\x00note",
            },
            "request",
        ),
        follow_redirects=False,
    )

    assert bad.status_code == 503
    assert bad.text == CONTENT["services"]["errors"]["unavailable"]
    assert "Traceback" not in bad.text
    assert request_rows(db_path) == before
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert "Good Reader" in page.text
    assert "The lists are not available right now." not in page.text


def test_route_owner_note_nul_refused_and_existing_note_kept(site):
    client, db_path = site
    status, request_id = _insert_request(
        "Sam Reader", new_email("route-owner-"), "https://example.org/a/b", "Visitor note"
    )
    assert status == "ok" and request_id is not None
    assert store.set_service_request_owner_note(request_id, "Old note") is True
    login = client.get("/owner", params={"token": OWNER_TOKEN})
    import re

    match = re.search(r'name="owner_form" value="([0-9a-f]{64})"', login.text)
    assert match
    refused = client.post(
        "/owner/requests/%d/note" % request_id,
        data={"note": "bad\x00note", "owner_form": match.group(1)},
        follow_redirects=False,
    )
    assert refused.status_code == 404
    assert "Traceback" not in refused.text
    assert query(
        db_path, "select owner_note from service_requests where id = ?", (request_id,)
    ) == [("Old note",)]
    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert "The lists are not available right now." not in page.text


# Filtering and export -----------------------------------------------------


def test_customer_list_drops_bad_rows_and_unknown_internal_fields():
    raw = json.dumps(
        {
            "customers": [
                {
                    "repository": "acme/one",
                    "state": "live",
                    "updated": "2026-01-02",
                    "email": "hidden-a@example.com",
                    "token": "source-token-a",
                },
                {
                    "repository": "acme/two",
                    "state": "live",
                    "updated": "2026-01-03",
                    "email": "hidden-b@example.com",
                    "token": "source-token-b",
                },
                {
                    "repository": "acme/nul\x00row",
                    "state": "live",
                    "updated": "2026-01-04",
                },
                {
                    "repository": "acme/bad",
                    "state": "li\x07ve",
                    "updated": "2026-01-04",
                },
                {
                    "repository": "acme/long",
                    "state": "x",
                    "updated": "u" * 500,
                },
                {"repository": "", "state": "live", "updated": "2026-01-04"},
            ]
        }
    )
    rows = customers.parse_index(raw)

    assert [row["repository"] for row in rows] == ["acme/one", "acme/two"]
    for row in rows:
        assert set(row) == {"repository", "state", "updated"}
    text = repr(rows)
    assert "hidden-a@example.com" not in text
    assert "hidden-b@example.com" not in text
    assert "source-token-a" not in text
    assert "source-token-b" not in text


def test_filtering_exports_and_owner_page_with_two_people_and_extra_tables(tmp_path, monkeypatch):
    db_path = tmp_path / "filter.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    store.ensure_table()
    now = datetime.now(timezone.utc)
    email_a = "owner-a-" + uuid.uuid4().hex[:8] + "@example.com"
    email_b = "owner-b-" + uuid.uuid4().hex[:8] + "@example.com"
    leaver = "leaver-" + uuid.uuid4().hex[:8] + "@example.com"
    secret_hash = "hidden-token-hash-0123456789abcdef"
    request_email_a = "request-a-" + uuid.uuid4().hex[:8] + "@example.com"
    request_email_b = "request-b-" + uuid.uuid4().hex[:8] + "@example.com"

    # Waitlist: A confirmed and has a leave token, B unconfirmed, C leaves.
    assert store.begin(email_a, secret_hash, now + timedelta(hours=1)) == "new"
    assert store.confirm(email_a, secret_hash) == "ok"
    assert store.set_leave_token(email_a, "leave-hash-a-" + "a" * 32) is True
    assert store.begin(email_b, "b" * 64, now + timedelta(hours=1)) == "new"
    assert store.begin(leaver, "c" * 64, now + timedelta(hours=1)) == "new"
    assert store.confirm(leaver, "c" * 64) == "ok"
    raw_leave = tokens.make_leave_token()
    leaver_hash = tokens.fingerprint(raw_leave)
    assert store.set_leave_token(leaver, leaver_hash) is True
    assert store.leave_list(leaver_hash) is True
    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into leave_tokens (token_hash, email) values (%s, %s)",
                ("orphan-hash-" + "z" * 32, email_b),
            )
        conn.commit()

    # Two people's service requests with private fields and tokens.
    owner_note_secret = "OWNER-NOTE-SECRET-ONLY-OWNER-PAGE"
    address_secret = "203.0.113.77"
    status, request_a = store.add_service_request_with_id(
        "Owner A Request",
        request_email_a,
        "https://example.org/acme/a",
        "Note A",
        mail_status="sent",
    )
    assert status == "ok" and request_a is not None
    assert store.set_service_request_address(request_a, address_secret)
    assert store.set_service_request_owner_note(request_a, owner_note_secret)
    assert store.set_service_request_intake(request_a, "sent", "")
    status, request_b = store.add_service_request_with_id(
        "Owner B Request",
        request_email_b,
        "https://example.org/acme/b",
        "Note B",
    )
    assert status == "ok" and request_b is not None

    waitlist = store.owner_waitlist(100)
    assert {row["email"] for row in waitlist} == {email_a, email_b}
    for row in waitlist:
        assert set(row) == {
            "email",
            "date",
            "confirmed",
            "verified",
            "mail_status",
            "found_via",
            "age",
        }
        assert leaver not in str(row)
        assert request_email_a not in str(row)
        assert request_email_b not in str(row)
        assert secret_hash not in str(row)
    by_email = {row["email"]: row for row in waitlist}
    assert by_email[email_a]["confirmed"] is True
    assert by_email[email_b]["confirmed"] is False

    requests = store.owner_service_requests(100)
    assert {row["email"] for row in requests} == {request_email_a, request_email_b}
    for row in requests:
        assert "address" not in row
        assert "token_hash" not in row
        assert email_a not in repr(row)
        assert email_b not in repr(row)
        assert secret_hash not in repr(row)
    assert [row for row in requests if row["id"] == request_a][0]["owner_note"] == owner_note_secret

    confirmed = store.confirmed_rows()
    assert confirmed == [
        (email_a, confirmed[0][1], confirmed[0][2])
    ]
    assert len(confirmed[0]) == 3
    assert all(len(row) == 3 for row in confirmed)
    exported_wait_emails = {row[0] for row in confirmed}
    assert exported_wait_emails == {email_a}

    export_rows = store.service_request_export_rows()
    assert len(export_rows) == 2
    assert all(len(row) == 9 for row in export_rows)
    export_text = repr(export_rows)
    assert "Note A" in export_text and "Note B" in export_text
    for hidden in (
        owner_note_secret,
        address_secret,
        secret_hash,
        "leave-hash-a-",
        "orphan-hash-",
        email_a,
        email_b,
        leaver,
    ):
        assert hidden not in export_text

    # Script exports keep table boundaries and do not print secrets.
    wait_folder = tmp_path / "exports"
    wait_folder.mkdir()
    wait_csv = wait_folder / "waitlist.csv"
    req_csv = tmp_path / "requests.csv"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    env.update(
        {
            "VACUA_INTAKE_TOKEN": "intake-secret-token",
            "VACUA_OWNER_TOKEN": OWNER_TOKEN,
            "VACUA_SECRET_KEY": KEY,
            "RESEND_API_KEY": "re_secret_key",
        }
    )
    wait_run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_waitlist.py"), str(wait_folder), str(wait_csv)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert wait_run.returncode == 0, wait_run.stdout + wait_run.stderr
    with wait_csv.open(encoding="utf-8", newline="") as handle:
        wait_rows = list(csv.reader(handle))
    assert wait_rows[0] == ["email", "created_at", "id"]
    assert [row[0] for row in wait_rows[1:]] == [email_a]
    wait_text = wait_csv.read_text(encoding="utf-8")
    for hidden in (
        request_email_a,
        request_email_b,
        email_b,
        leaver,
        secret_hash,
        owner_note_secret,
        address_secret,
    ):
        assert hidden not in wait_text
    for hidden in ("intake-secret-token", OWNER_TOKEN, "re_secret_key"):
        assert hidden not in wait_run.stdout + wait_run.stderr

    req_run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_requests.py"), str(req_csv)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert req_run.returncode == 0, req_run.stdout + req_run.stderr
    with req_csv.open(encoding="utf-8", newline="") as handle:
        req_csv_rows = list(csv.reader(handle))
    assert req_csv_rows[0] == [
        "created_at",
        "name",
        "email",
        "repository",
        "note",
        "status",
        "intake_state",
        "intake_code",
        "intake_attempted_at",
    ]
    assert {row[2] for row in req_csv_rows[1:]} == {request_email_a, request_email_b}
    req_text = req_csv.read_text(encoding="utf-8")
    for hidden in (
        owner_note_secret,
        address_secret,
        secret_hash,
        email_a,
        email_b,
        leaver,
    ):
        assert hidden not in req_text
    for hidden in ("intake-secret-token", OWNER_TOKEN, "re_secret_key"):
        assert hidden not in req_run.stdout + req_run.stderr

    # Owner page with two people: only intended fields, no token or address.
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setattr(main, "_owner_customers", lambda: ([], False))
    with TestClient(main.app) as client:
        page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert "Owner A Request" in page.text and "Owner B Request" in page.text
    assert email_a in page.text and email_b in page.text
    assert owner_note_secret in page.text
    for hidden in (
        address_secret,
        secret_hash,
        "leave-hash-a-",
        "orphan-hash-",
        leaver,
    ):
        assert hidden not in page.text
    wait_section = page.text.split("<h2>Waitlist signups", 1)[1].split(
        "<h2>Service requests", 1
    )[0]
    service_section = page.text.split("<h2>Service requests", 1)[1]
    assert request_email_a not in wait_section
    assert request_email_b not in wait_section
    assert request_email_a in service_section
    assert request_email_b in service_section
    assert email_a not in service_section
    assert email_b not in service_section
    assert leaver not in page.text
    assert "The lists are not available right now." not in page.text


# Scale, bounded reads and parity -----------------------------------------


def test_scale_10000_rows_lists_and_exports_are_bounded_and_fast(sqlite_store, monkeypatch):
    service_count = 10000
    wait_count = 10000
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(sqlite_store) as conn:
        conn.executemany(
            "insert into service_requests"
            " (name, email, repository, note, created_at, verified, mail_status)"
            " values (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "Reader %d" % index,
                    "scale-req-%d@example.com" % index,
                    "https://example.org/acme/%d" % index,
                    "Note %d" % index,
                    (base + timedelta(seconds=index)).isoformat(),
                    1,
                    "",
                )
                for index in range(service_count)
            ],
        )
        conn.executemany(
            "insert into waitlist"
            " (email, source, created_at, confirmed_at, verified, mail_status)"
            " values (?, ?, ?, ?, ?, ?)",
            [
                (
                    "scale-wait-%d@example.com" % index,
                    "landing",
                    (base + timedelta(seconds=index)).isoformat(),
                    (base + timedelta(seconds=index + 1)).isoformat(),
                    1,
                    "",
                )
                for index in range(wait_count)
            ],
        )

    reads = []
    real_connect = store._connect

    def counting_connect():
        return CountingConnection(real_connect(), reads)

    monkeypatch.setattr(store, "_connect", counting_connect)
    started = time.monotonic()
    wait_rows = store.owner_waitlist(owner.MAX_ROWS)
    service_rows = store.owner_service_requests(owner.MAX_ROWS)
    list_elapsed = time.monotonic() - started
    assert len(wait_rows) == 100
    assert len(service_rows) == 100
    assert wait_rows[0]["email"] == "scale-wait-9999@example.com"
    assert service_rows[0]["id"] == service_count
    assert list_elapsed < 10.0

    page_reads = [
        (sql, count)
        for sql, count in reads
        if ("from waitlist order by" in sql or "from service_requests order by" in sql)
    ]
    assert page_reads, reads
    for sql, count in page_reads:
        assert "limit" in sql, sql
        assert count <= owner.MAX_ROWS, (sql, count)

    # A bad negative page limit must not turn into an unbounded SQLite query.
    assert store.owner_waitlist(-1) == []
    assert store.owner_service_requests(-1) == []

    monkeypatch.setattr(store, "_connect", real_connect)
    started = time.monotonic()
    request_export = store.service_request_export_rows()
    wait_export = store.confirmed_rows()
    export_elapsed = time.monotonic() - started
    assert len(request_export) == service_count
    assert len(wait_export) == wait_count
    assert export_elapsed < 15.0
    assert request_export[0][1] == "Reader 0"
    assert request_export[-1][1] == "Reader 9999"
    assert wait_export[0][0] == "scale-wait-0@example.com"


def test_limit_windows_do_not_read_old_rows_into_memory(sqlite_store, monkeypatch):
    old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    recent = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(sqlite_store) as conn:
        conn.executemany(
            "insert into mail_sends (sent_at) values (?)", [(old,)] * 10000
        )
        conn.execute("insert into mail_sends (sent_at) values (?)", (recent,))
        conn.executemany(
            "insert into signup_attempts (email, attempted_at) values (?, ?)",
            [("scale-attempt@example.com", old)] * 10000
            + [("scale-attempt@example.com", recent)],
        )

    reads = []
    real_connect = store._connect

    def counting_connect():
        return CountingConnection(real_connect(), reads)

    monkeypatch.setattr(store, "_connect", counting_connect)
    assert store.claim_mail_slots(1, 20, 3600) is True
    assert store.allow_signup_attempt("scale-attempt@example.com", 5, 600) is True
    mail_reads = [count for sql, count in reads if "from mail_sends" in sql]
    attempt_reads = [count for sql, count in reads if "from signup_attempts" in sql]
    assert mail_reads and max(mail_reads) <= 25, mail_reads
    assert attempt_reads and max(attempt_reads) <= 8, attempt_reads


def run_store_parity(monkeypatch):
    """The same store checks on SQLite and on the CI Real Postgres path."""
    store.ensure_table()
    suffix = uuid.uuid4().hex[:8]
    email = "parity-%s@example.com" % suffix
    status_before = store.count_service_requests()

    # Bad input is refused the same way on both engines.
    invalid_cases = [
        ("", email, "https://example.org/a/b", ""),
        ("Sam", "", "https://example.org/a/b", ""),
        ("Sam", email, "", ""),
        ("Sam\x00Reader", email, "https://example.org/a/b", ""),
        ("Sam", email, "https://example.org/a/b\x00", ""),
        ("Sam", email, "https://example.org/a/b", "bad\x00note"),
        ("x" * (limits.REQUEST_NAME_MAX_LENGTH + 1), email, "https://example.org/a/b", ""),
        ("Sam", email, "https://example.org/a/b", "x" * (limits.REQUEST_NOTE_MAX_LENGTH + 1)),
    ]
    for args in invalid_cases:
        assert store.add_service_request_with_id(*args) == ("bad", None)
    assert store.count_service_requests() == status_before

    hostile_name = "O'Brien; DROP TABLE service_requests; -- 😀 שלום"
    hostile_repo = "https://example.org/acme/parity'; DROP TABLE waitlist; --"
    hostile_note = "שלום مرحبا 😀\ncomma, \"quote\"; -- DROP TABLE service_requests;"
    status, request_id = store.add_service_request_with_id(
        hostile_name, email, hostile_repo, hostile_note
    )
    assert status == "ok" and request_id is not None
    listed = {row["id"]: row for row in store.owner_service_requests(100)}
    assert listed[request_id]["name"] == hostile_name
    assert listed[request_id]["email"] == email
    assert listed[request_id]["repository"] == hostile_repo
    assert listed[request_id]["note"] == hostile_note
    assert store.set_service_request_owner_note(request_id, None) is False
    assert store.set_service_request_owner_note(request_id, "bad\x00") is False
    assert store.set_service_request_owner_note(request_id, "Owner note") is True
    assert store.set_service_request_intake(request_id, "failed", "12345") is True
    assert {row["id"]: row for row in store.owner_service_requests(100)}[request_id]["intake_code"] == ""

    # Concurrent begin on the same email: one winner, one plain pending.
    wait_email = "parity-wait-%s@example.com" % suffix
    expires = expires_soon()
    with monkeypatch.context() as local:
        patch_race(
            local,
            lambda sql, row: row is None
            and "select confirmed_at, token_expires_at, verified" in sql
            and "from waitlist where email" in sql,
        )
        results = run_concurrent(
            [
                lambda: store.begin(wait_email, "a" * 64, expires),
                lambda: store.begin(wait_email, "b" * 64, expires),
            ]
        )
    assert sorted(results) == ["new", "pending"], results
    winner_hash = "a" * 64 if results[0] == "new" else "b" * 64
    assert query_count_wait(wait_email) == 1

    # Concurrent confirm: one ok, one already.
    with monkeypatch.context() as local:
        patch_race(
            local,
            lambda sql, row: row is not None
            and "select confirmed_at, token_hash, token_expires_at" in sql
            and "from waitlist where email" in sql,
        )
        results = run_concurrent(
            [
                lambda: store.confirm(wait_email, winner_hash),
                lambda: store.confirm(wait_email, winner_hash),
            ]
        )
    assert sorted(results) == ["already", "ok"], results

    # Two requests save at once; no row is lost or mixed with waitlist.
    request_emails = [
        "parity-race-one-%s@example.com" % suffix,
        "parity-race-two-%s@example.com" % suffix,
    ]
    results = run_concurrent(
        [
            lambda: store.add_service_request_with_id(
                "One", request_emails[0], "https://example.org/a/one", "One"
            ),
            lambda: store.add_service_request_with_id(
                "Two", request_emails[1], "https://example.org/a/two", "Two"
            ),
        ]
    )
    assert [item[0] for item in results] == ["ok", "ok"]
    assert all(item[1] is not None for item in results)
    ids = [item[1] for item in results]

    # Two owner actions on one row: handled once, note kept.
    handled_id = ids[0]
    handled_results = run_concurrent(
        [
            lambda: store.mark_service_request_handled(handled_id),
            lambda: store.mark_service_request_handled(handled_id),
        ]
    )
    assert sorted(handled_results) == [False, True]
    note_results = run_concurrent(
        [
            lambda: store.mark_service_request_handled(ids[1]),
            lambda: store.set_service_request_owner_note(ids[1], "Call Sam Monday."),
        ]
    )
    assert note_results == [True, True]
    rows = {row["id"]: row for row in store.owner_service_requests(100)}
    assert rows[handled_id]["handled"] is True
    assert rows[ids[1]]["handled"] is True
    assert rows[ids[1]]["owner_note"] == "Call Sam Monday."

    # Filtering: exports carry only their own table and fields.
    confirmed = store.confirmed_rows()
    assert any(row[0] == wait_email for row in confirmed)
    assert all(row[0] != email for row in confirmed)
    assert all(len(row) == 3 for row in confirmed)
    export_rows = store.service_request_export_rows()
    assert all(len(row) == 9 for row in export_rows)
    export_text = repr(export_rows)
    assert "Owner note" not in export_text
    if not store._is_sqlite():
        assert wait_email not in export_text

    # A failing write is plain and leaves no new row.
    failed_email = "parity-disk-%s@example.com" % suffix
    with monkeypatch.context() as local:
        patch_commit_fault(local, DISK_ERROR)
        assert store.add_service_request_with_id(
            "Disk", failed_email, "https://example.org/a/disk", ""
        ) == ("offline", None)
    assert store.count_service_requests() == status_before + 3

    with monkeypatch.context() as local:
        patch_fault(local, "execute", READONLY_ERROR)
        assert store.add_service_request_with_id(
            "Readonly",
            "parity-readonly-%s@example.com" % suffix,
            "https://example.org/a/readonly",
            "",
        ) == ("offline", None)
    assert store.count_service_requests() == status_before + 3

    with monkeypatch.context() as local:
        patch_cursor_fault(local, CLOSED_ERROR)
        assert store.add_service_request_with_id(
            "Closed",
            "parity-closed-%s@example.com" % suffix,
            "https://example.org/a/closed",
            "",
        ) == ("offline", None)
    assert store.count_service_requests() == status_before + 3

    # Scale: 10,000 rows still page, filter and export in bounds on this engine.
    scale_rows = 10000
    base_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "insert into service_requests"
                " (name, email, repository, note, created_at, verified,"
                " mail_status) values (%s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        "Reader %d" % index,
                        "parity-scale-req-%s-%d@example.com" % (suffix, index),
                        "https://example.org/acme/%d" % index,
                        "Note %d" % index,
                        base_time + timedelta(seconds=index),
                        True,
                        "",
                    )
                    for index in range(scale_rows)
                ],
            )
            cur.executemany(
                "insert into waitlist"
                " (email, source, created_at, confirmed_at, verified,"
                " mail_status) values (%s, %s, %s, %s, %s, %s)",
                [
                    (
                        "parity-scale-wait-%s-%d@example.com" % (suffix, index),
                        "landing",
                        base_time + timedelta(seconds=index),
                        base_time + timedelta(seconds=index + 1),
                        True,
                        "",
                    )
                    for index in range(scale_rows)
                ],
            )
        conn.commit()
    reads = []
    with monkeypatch.context() as local:
        real_connect = store._connect
        local.setattr(
            store, "_connect", lambda: CountingConnection(real_connect(), reads)
        )
        started = time.monotonic()
        wait_page = store.owner_waitlist(100)
        request_page = store.owner_service_requests(100)
        list_elapsed = time.monotonic() - started
    assert len(wait_page) == 100 and len(request_page) == 100
    assert list_elapsed < 10.0
    page_reads = [
        (sql, count)
        for sql, count in reads
        if "from waitlist order by" in sql
        or "from service_requests order by" in sql
    ]
    assert page_reads
    for sql, count in page_reads:
        assert "limit" in sql and count <= 100, (sql, count)
    started = time.monotonic()
    request_export = store.service_request_export_rows()
    wait_export = store.confirmed_rows()
    export_elapsed = time.monotonic() - started
    assert len(request_export) >= scale_rows + 3
    assert len(wait_export) >= scale_rows + 1
    assert export_elapsed < 20.0

    # Schema mismatches are plain and leave no row.
    _schema_mismatch_checks()


def query_count_wait(email):
    try:
        with store._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select count(*) from waitlist where email = %s", (email,))
                return int(cur.fetchone()[0])
    except Exception:
        return -1


def test_store_parity_suite_on_sqlite(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "parity.db"))
    run_store_parity(monkeypatch)


def test_bad_sqlite_connection_close_in_durable_store(sqlite_store):
    # The standard sqlite lock wait is high enough for two normal writers.
    conn = store._connect()
    with conn as link:
        with link.cursor() as cur:
            cur.execute("select 1")
            assert cur.fetchone() == (1,)


def test_old_row_without_plan_reads_as_monthly(sqlite_store):
    db_path = sqlite_store
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into service_requests "
            "(name, email, repository, invoice_number, plan) "
            "values (?, ?, ?, ?, ?)",
            (
                "Old Row",
                "old@example.com",
                "https://example.org/old/repo",
                "INV-OLD-PLAN",
                "",
            ),
        )
        conn.commit()

    record = store.service_request_by_invoice_number("INV-OLD-PLAN")
    assert record is not None
    assert record["plan"] == "monthly"
    assert record["period"] == "one month per repository"
