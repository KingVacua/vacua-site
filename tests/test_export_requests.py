"""Tests for the service request CSV export using a temporary SQLite store."""
import csv
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import store

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "export_requests.py"
HEADER = [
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
SECRETS = (
    "export-intake-token-0123456789abcdef",
    "export-owner-token-0123456789abcdef",
    "export-secret-key-0123456789abcdef",
    "re_export_secret_key_987654321",
)


@pytest.fixture
def request_db(tmp_path, monkeypatch):
    db_path = tmp_path / "requests.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    store.ensure_table()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at, verified,"
            " handled_at, intake_state, intake_code, intake_attempted_at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "Sam Reader",
                "sam@example.com",
                "https://example.org/acme/widgets",
                "First note",
                "2026-01-01T00:00:01+00:00",
                1,
                None,
                "failed",
                "500",
                "2026-01-01T00:01:01+00:00",
            ),
        )
        conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at, verified,"
            " handled_at, intake_state, intake_code, intake_attempted_at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "Ada Writer",
                "ada@example.com",
                "https://example.org/acme/tools",
                "Second note",
                "2026-01-01T00:00:02+00:00",
                1,
                "2026-01-01T00:03:00+00:00",
                "sent",
                "",
                "2026-01-01T00:02:01+00:00",
            ),
        )
        conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at, verified,"
            " handled_at, intake_state, intake_code, intake_attempted_at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "Old Row",
                "old@example.com",
                "https://example.org/acme/old",
                "Old note",
                "2026-01-01T00:00:03+00:00",
                0,
                None,
                "",
                "",
                None,
            ),
        )
        conn.execute(
            "insert into waitlist (email, token_hash)"
            " values ('secret-waitlist@example.com', 'token-hash-secret')"
        )
    return db_path


def run_export(db_path, *args, extra_env=None, store_arg=False):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    for name in (
        "VACUA_INTAKE_TOKEN",
        "VACUA_OWNER_TOKEN",
        "VACUA_SECRET_KEY",
        "RESEND_API_KEY",
    ):
        env[name] = ""
    env["VACUA_INTAKE_TOKEN"], env["VACUA_OWNER_TOKEN"], env["VACUA_SECRET_KEY"], env["RESEND_API_KEY"] = SECRETS
    env.update(extra_env or {})
    argv = [sys.executable, str(SCRIPT), *map(str, args)]
    if store_arg:
        argv[2:2] = ["--store", str(db_path)]
        env.pop("DATABASE_URL", None)
    return subprocess.run(
        argv,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def test_exports_rows_in_order_with_headers_and_count(request_db, tmp_path):
    target = tmp_path / "requests.csv"

    answer = run_export(request_db, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stderr == ""
    rows = read_csv(target)
    assert rows[0] == HEADER
    assert len(rows) == 4
    assert [row[1] for row in rows[1:]] == ["Sam Reader", "Ada Writer", "Old Row"]
    assert rows[1] == [
        "2026-01-01T00:00:01+00:00",
        "Sam Reader",
        "sam@example.com",
        "https://example.org/acme/widgets",
        "First note",
        "Open",
        "failed",
        "500",
        "2026-01-01T00:01:01+00:00",
    ]
    assert rows[2][5:] == [
        "Handled",
        "sent",
        "",
        "2026-01-01T00:02:01+00:00",
    ]
    assert rows[3][5:] == ["Unverified", "", "", ""]
    assert "3 rows" in answer.stdout
    assert str(target) in answer.stdout


def test_store_argument_works_without_environment_setting(request_db, tmp_path):
    target = tmp_path / "requests.csv"

    answer = run_export(request_db, target, store_arg=True)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert len(read_csv(target)) == 4


def test_note_with_comma_and_newline_round_trips(tmp_path):
    db_path = tmp_path / "notes.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "create table service_requests ("
            "id integer primary key autoincrement, name text not null,"
            " email text not null, repository text not null,"
            " note text not null default '', owner_note text not null default '',"
            " address text not null default '', handled_at text,"
            " created_at text not null default (datetime('now')),"
            " verified integer not null default 1,"
            " mail_status text not null default '',"
            " intake_state text not null default '',"
            " intake_code text not null default '', intake_attempted_at text)"
        )
        note = 'First line, with comma.\nSecond line "quoted".'
        conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at, intake_state)"
            " values ('Comma Person', 'comma@example.com',"
            " 'https://example.org/acme/notes', ?,"
            " '2026-02-01T10:00:00+00:00', 'off')",
            (note,),
        )
    target = tmp_path / "notes.csv"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)

    answer = subprocess.run(
        [sys.executable, str(SCRIPT), str(target)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[1][4] == note


def test_empty_store_writes_header_only_file(tmp_path):
    db_path = tmp_path / "empty.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "create table service_requests ("
            "id integer primary key autoincrement, name text not null,"
            " email text not null, repository text not null,"
            " note text not null default '',"
            " created_at text not null default (datetime('now')))"
        )
    target = tmp_path / "empty.csv"

    answer = subprocess.run(
        [sys.executable, str(SCRIPT), str(target)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert read_csv(target) == [HEADER]
    assert "0 rows" in answer.stdout


def test_existing_file_refused_without_force_and_replaced_with_force(request_db, tmp_path):
    target = tmp_path / "requests.csv"
    target.write_text("older copy\n", encoding="utf-8")

    refused = run_export(request_db, target)

    assert refused.returncode == 1
    assert refused.stderr == ""
    assert "Refused" in refused.stdout
    assert "--force" in refused.stdout
    assert target.read_text(encoding="utf-8") == "older copy\n"

    replaced = run_export(request_db, target, "--force")

    assert replaced.returncode == 0, replaced.stdout + replaced.stderr
    rows = read_csv(target)
    assert rows[0] == HEADER
    assert len(rows) == 4


def test_output_inside_app_is_refused(request_db, tmp_path):
    for target in (
        ROOT / "app" / "requests-export.csv",
        ROOT / "app" / "static" / "requests-export.csv",
        ROOT / "app" / "templates" / "requests-export.csv",
    ):
        answer = run_export(request_db, target)
        assert answer.returncode == 1
        assert answer.stderr == ""
        assert len(answer.stdout.strip().splitlines()) == 1
        assert "Refused" in answer.stdout
        assert not target.exists()


def test_unreadable_encrypted_store_is_refused_with_no_file(tmp_path):
    db_path = tmp_path / "encrypted.db"
    db_path.write_bytes(b"not a readable sqlite store")
    target = tmp_path / "requests.csv"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)

    answer = subprocess.run(
        [sys.executable, str(SCRIPT), str(target)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert answer.returncode == 1
    assert answer.stderr == ""
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 1, lines
    assert db_path.name in lines[0]
    assert str(db_path) not in lines[0]
    assert "Traceback" not in answer.stdout + answer.stderr
    assert not target.exists()


def test_store_without_request_table_is_refused_with_no_file(tmp_path):
    db_path = tmp_path / "other.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("create table waitlist (email text primary key)")
    target = tmp_path / "requests.csv"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)

    answer = subprocess.run(
        [sys.executable, str(SCRIPT), str(target)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert answer.returncode == 1
    assert answer.stderr == ""
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 1, lines
    assert db_path.name in lines[0]
    assert str(db_path) not in lines[0]
    assert "no service request table" in lines[0]
    assert not target.exists()


def test_no_secret_appears_in_output_or_csv(request_db, tmp_path):
    target = tmp_path / "requests.csv"

    answer = run_export(request_db, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    csv_text = target.read_text(encoding="utf-8")
    printed = answer.stdout + answer.stderr
    db_text = str(request_db)
    for secret in (*SECRETS, "token-hash-secret", "secret-waitlist@example.com", db_text):
        assert secret not in printed
        if secret != db_text:
            assert secret not in csv_text
    assert len(printed.strip().splitlines()) == 1
