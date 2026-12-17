"""Tests for the waitlist CSV export using a temporary SQLite file."""
import csv
import importlib.util
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import store, tokens

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "export_waitlist.py"
HEADER = ["email", "created_at", "id"]
CONFIRMED = [
    ("alpha@example.com", "2026-01-01T00:00:01+00:00"),
    ("bravo@example.com", "2026-01-01T00:00:02+00:00"),
    ("charlie@example.com", "2026-01-01T00:00:03+00:00"),
]
LEAVER = "leaver@example.com"
UNCONFIRMED = "waiting@example.com"


@pytest.fixture
def waitlist_db(tmp_path, monkeypatch):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    store.ensure_table()
    expires = datetime.now(timezone.utc) + timedelta(hours=1)

    def add_confirmed(email, when):
        token_hash = tokens.fingerprint(tokens.make_leave_token())
        assert store.begin(email, token_hash, expires, "export-test") == "new"
        assert store.confirm(email, token_hash) == "ok"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "update waitlist set created_at = ? where email = ?", (when, email)
            )

    for email, when in CONFIRMED:
        add_confirmed(email, when)
    add_confirmed(LEAVER, "2026-01-01T00:00:04+00:00")
    raw = tokens.make_leave_token()
    assert store.set_leave_token(LEAVER, tokens.fingerprint(raw)) is True
    assert store.leave_list(tokens.fingerprint(raw)) is True
    assert store.add(UNCONFIRMED) == "ok"
    return db_path


def run_export(db_path, *args):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def test_exports_confirmed_people_in_order_and_leaver_is_absent(waitlist_db, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    answer = run_export(waitlist_db, folder, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stderr == ""
    assert target.read_text(encoding="utf-8").splitlines()[0] == "email,created_at,id"
    rows = read_csv(target)
    assert rows[0] == HEADER
    assert len(rows) == 4
    assert [row[0] for row in rows[1:]] == [item[0] for item in CONFIRMED]
    assert [row[1] for row in rows[1:]] == [item[1] for item in CONFIRMED]
    assert all(row[2].isdigit() for row in rows[1:])
    assert [int(row[2]) for row in rows[1:]] == sorted(
        int(row[2]) for row in rows[1:]
    )
    exported = "\n".join(row[0] for row in rows[1:])
    assert LEAVER not in exported
    assert UNCONFIRMED not in exported
    assert "3 rows" in answer.stdout
    assert str(target) in answer.stdout


def test_existing_file_is_refused_without_flag_and_kept_intact(waitlist_db, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"
    target.write_text("older copy\n", encoding="utf-8")

    answer = run_export(waitlist_db, folder, target)

    assert answer.returncode == 1
    assert "Refused" in answer.stdout
    assert "already exists" in answer.stdout
    assert "--overwrite" in answer.stdout
    assert target.read_text(encoding="utf-8") == "older copy\n"
    assert all(email not in answer.stdout + answer.stderr for email, _ in CONFIRMED)


def test_overwrite_flag_replaces_the_file(waitlist_db, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"
    target.write_text("older copy\n", encoding="utf-8")

    answer = run_export(waitlist_db, folder, target, "--overwrite")

    assert answer.returncode == 0, answer.stdout + answer.stderr
    rows = read_csv(target)
    assert rows[0] == HEADER
    assert [row[0] for row in rows[1:]] == [item[0] for item in CONFIRMED]


def test_path_outside_folder_is_refused(waitlist_db, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    outside = tmp_path / "outside.csv"

    for raw_path in (outside, "../outside-relative.csv"):
        answer = run_export(waitlist_db, folder, raw_path)
        assert answer.returncode == 1
        assert "Refused" in answer.stdout
        assert "outside the export folder" in answer.stdout
        assert all(
            email not in answer.stdout + answer.stderr for email, _ in CONFIRMED
        )
    assert not outside.exists()
    assert not (tmp_path / "outside-relative.csv").exists()


def test_output_prints_only_count_and_path_with_no_email(waitlist_db, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    target = folder / "waitlist.csv"

    answer = run_export(waitlist_db, folder, target)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stderr == ""
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 1, lines
    assert "3 rows" in lines[0]
    assert str(target) in lines[0]
    for email, _ in CONFIRMED:
        assert email not in answer.stdout + answer.stderr
    assert LEAVER not in answer.stdout + answer.stderr
    assert UNCONFIRMED not in answer.stdout + answer.stderr


def test_old_sqlite_table_gets_an_id_and_exports(tmp_path, monkeypatch):
    db_path = tmp_path / "old.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "create table waitlist ("
            "email text primary key, "
            "source text not null default 'landing', "
            "created_at text not null default (datetime('now')), "
            "confirmed_at text, token_hash text, "
            "token_expires_at text, token_sent_at text)"
        )
        conn.execute(
            "insert into waitlist"
            " (email, source, created_at, confirmed_at)"
            " values (?, ?, ?, ?)",
            (
                "old@example.com",
                "landing",
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:01",
            ),
        )
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))

    rows = store.confirmed_rows()

    assert rows == [("old@example.com", "2026-01-01T00:00:00+00:00", 1)]


def load_export_script():
    spec = importlib.util.spec_from_file_location("export_waitlist_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_output_path_equal_to_folder_is_refused(tmp_path):
    script = load_export_script()
    lines = []

    status = script.run(str(tmp_path), ".", False, out=lines.append)

    assert status == 1
    assert lines == ["Refused: the output path is outside the export folder."]


def test_database_read_failure_is_reported(tmp_path, monkeypatch):
    script = load_export_script()
    folder = tmp_path / "exports"
    folder.mkdir()

    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(script.store, "confirmed_rows", broken)
    lines = []

    status = script.run(str(folder), "waitlist.csv", False, out=lines.append)

    assert status == 1
    assert lines == ["Export failed: could not read the waitlist database."]
    assert not (folder / "waitlist.csv").exists()


def test_write_failure_is_reported(tmp_path, monkeypatch):
    script = load_export_script()
    folder = tmp_path / "exports"
    folder.mkdir()
    monkeypatch.setattr(
        script.store,
        "confirmed_rows",
        lambda: [("alpha@example.com", "2026-01-01T00:00:01+00:00", 1)],
    )

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(script, "write_csv", broken)
    lines = []

    status = script.run(str(folder), "waitlist.csv", False, out=lines.append)

    assert status == 1
    assert lines == ["Export failed: could not write the CSV file."]
