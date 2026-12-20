"""Tests for store backup, restore and the roundtrip check."""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import store

ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str):
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


backup_store = load_script("backup_store")
restore_store = load_script("restore_store")
roundtrip = load_script("store_roundtrip_check")


@pytest.fixture
def roundtripped(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    backup_path = tmp_path / "backup.json"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    roundtrip.fill_sample_store()
    lines: list[str] = []
    assert backup_store.run(str(backup_path), out=lines.append) == 0, lines
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(target))
    lines = []
    assert restore_store.run(str(backup_path), out=lines.append) == 0, lines
    return {
        "source": source,
        "target": target,
        "backup": backup_path,
        "backup_lines": lines,
    }


def existing_store(path: Path, monkeypatch, email: str = "keep@example.com") -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(path))
    assert store.add(email, "existing") == "ok"


def sqlite_emails(path: Path) -> list[str]:
    with sqlite3.connect(str(path)) as conn:
        rows = conn.execute("select email from waitlist order by id").fetchall()
    return [row[0] for row in rows]


@pytest.mark.parametrize("table", list(roundtrip.COMPARE_COLUMNS))
def test_roundtrip_keeps_every_field_in_each_table(table, roundtripped):
    columns = roundtrip.COMPARE_COLUMNS[table]
    source_rows = roundtrip._sqlite_rows(roundtripped["source"], table, columns)
    target_rows = roundtrip._sqlite_rows(roundtripped["target"], table, columns)

    assert source_rows, table
    assert target_rows == source_rows, table


def test_backup_file_has_version_utc_timestamp_and_all_tables(roundtripped):
    document = json.loads(roundtripped["backup"].read_text(encoding="utf-8"))

    assert document["schema_version"] == 1
    stamp = datetime.fromisoformat(document["created_at"].replace("Z", "+00:00"))
    assert stamp.tzinfo is not None
    assert stamp.utcoffset() == timedelta(0)
    assert set(document["tables"]) == set(roundtrip.COMPARE_COLUMNS)


def test_backup_and_restore_leave_out_token_data(roundtripped):
    raw = roundtripped["backup"].read_text(encoding="utf-8")
    for forbidden in roundtrip.SECRET_TEXT:
        assert forbidden not in raw
    with sqlite3.connect(str(roundtripped["target"])) as conn:
        waitlist_tokens = conn.execute(
            "select token_hash, token_expires_at, token_sent_at from waitlist"
        ).fetchall()
        leave_count = conn.execute("select count(*) from leave_tokens").fetchone()[0]
    assert all(value is None for row in waitlist_tokens for value in row)
    assert leave_count == 0


def test_backup_refuses_plainly_when_store_cannot_be_read(tmp_path, monkeypatch):
    target = tmp_path / "backup.json"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    lines: list[str] = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert lines[0].startswith("Refused:")
    assert "DATABASE_URL" in lines[0]
    assert "Traceback" not in "\n".join(lines)
    assert not target.exists()

    monkeypatch.setenv(
        "DATABASE_URL", "sqlite://" + str(tmp_path / "missing-dir" / "store.db")
    )
    lines = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert lines[0].startswith("Refused:")
    assert "could not read the store" in lines[0]
    assert "Traceback" not in "\n".join(lines)
    assert not target.exists()


def test_backup_existing_output_needs_overwrite(tmp_path, monkeypatch, roundtripped):
    target = tmp_path / "existing.json"
    target.write_text("old copy\n", encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(roundtripped["source"]))

    lines: list[str] = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert "already exists" in lines[0]
    assert "--overwrite" in lines[0]
    assert target.read_text(encoding="utf-8") == "old copy\n"

    lines = []
    assert backup_store.run(str(target), overwrite=True, out=lines.append) == 0, lines
    assert json.loads(target.read_text(encoding="utf-8"))["schema_version"] == 1


def test_backup_and_restore_output_has_no_email_or_tokens(roundtripped, tmp_path):
    source = roundtripped["source"]
    target = tmp_path / "fresh.db"
    backup_path = tmp_path / "fresh-backup.json"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite://" + str(source)
    backup_answer = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_store.py"), str(backup_path)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert backup_answer.returncode == 0, backup_answer.stdout + backup_answer.stderr
    env["DATABASE_URL"] = "sqlite://" + str(target)
    restore_answer = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "restore_store.py"), str(backup_path)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert restore_answer.returncode == 0, restore_answer.stdout + restore_answer.stderr
    output = backup_answer.stdout + backup_answer.stderr + restore_answer.stdout
    assert "roundtrip-waitlist@example.com" not in output
    assert "roundtrip-request@example.com" not in output
    assert "roundtrip-secret" not in output
    assert "Backed up" in backup_answer.stdout
    assert "Restored" in restore_answer.stdout


def test_restore_refuses_missing_file(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    lines: list[str] = []
    assert restore_store.run(str(tmp_path / "missing.json"), out=lines.append) == 1
    assert lines == ["Refused: the backup file is missing."]


def test_restore_refuses_store_without_database_setting(tmp_path, monkeypatch, roundtripped):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    lines: list[str] = []
    assert restore_store.run(str(roundtripped["backup"]), out=lines.append) == 1
    assert lines[0].startswith("Refused:")
    assert "DATABASE_URL" in lines[0]
    assert "Traceback" not in "\n".join(lines)


def test_restore_refuses_store_with_rows_unless_replace(tmp_path, monkeypatch, roundtripped):
    target = tmp_path / "existing.db"
    existing_store(target, monkeypatch)

    lines: list[str] = []
    assert (
        restore_store.run(str(roundtripped["backup"]), out=lines.append) == 1
    )
    assert "already has rows" in lines[0]
    assert "--replace" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]

    lines = []
    assert (
        restore_store.run(
            str(roundtripped["backup"]), replace=True, out=lines.append
        )
        == 0
    ), lines
    assert sqlite_emails(target) == ["roundtrip-waitlist@example.com"]
    for table, columns in roundtrip.COMPARE_COLUMNS.items():
        assert roundtrip._sqlite_rows(
            roundtripped["source"], table, columns
        ) == roundtrip._sqlite_rows(target, table, columns), table


def test_break_bad_backup_files_are_refused_and_store_stays_unchanged(
    tmp_path, monkeypatch, roundtripped
):
    valid = json.loads(roundtripped["backup"].read_text(encoding="utf-8"))
    bad_cases = []

    bad_cases.append(("malformed", "{not json", "malformed"))
    bad_cases.append(("not_object", "[]", "malformed"))
    bad_cases.append(
        (
            "missing_version",
            json.dumps({"created_at": valid["created_at"], "tables": {}}),
            "malformed",
        )
    )
    wrong_version = json.loads(json.dumps(valid))
    wrong_version["schema_version"] = 2
    bad_cases.append(("wrong_version", json.dumps(wrong_version), "version"))
    unknown_table = json.loads(json.dumps(valid))
    unknown_table["tables"]["cookies"] = []
    bad_cases.append(("unknown_table", json.dumps(unknown_table), "unknown tables"))
    unknown_field = json.loads(json.dumps(valid))
    unknown_field["tables"]["waitlist"][0]["cookie"] = "bad"
    bad_cases.append(("unknown_field", json.dumps(unknown_field), "unknown fields"))
    missing_field = json.loads(json.dumps(valid))
    missing_field["tables"]["waitlist"][0].pop("mail_status")
    bad_cases.append(("missing_field", json.dumps(missing_field), "missing fields"))

    for name, raw, expected in bad_cases:
        target = tmp_path / (name + ".db")
        existing_store(target, monkeypatch)
        bad_file = tmp_path / (name + ".json")
        bad_file.write_text(raw, encoding="utf-8")
        lines: list[str] = []
        status = restore_store.run(str(bad_file), out=lines.append)
        assert status == 1, (name, lines)
        assert lines[0].startswith("Refused:"), (name, lines)
        assert expected in lines[0], (name, lines)
        assert "Traceback" not in "\n".join(lines), (name, lines)
        assert sqlite_emails(target) == ["keep@example.com"], name


def test_break_dropped_field_in_backup_fails_the_roundtrip_check(monkeypatch, tmp_path):
    original = roundtrip.backup_store.run

    def lossy_backup(path, overwrite=False, out=print):
        status = original(path, overwrite=overwrite, out=out)
        if status == 0:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
            for row in document["tables"]["waitlist"]:
                row.pop("mail_status", None)
            Path(path).write_text(json.dumps(document), encoding="utf-8")
        return status

    monkeypatch.setattr(roundtrip.backup_store, "run", lossy_backup)
    lines: list[str] = []
    assert roundtrip.run(out=lines.append, temp_parent=str(tmp_path)) == 1
    assert lines[-1].startswith("FAIL:")
    assert "waitlist" in lines[-1]
    assert "Traceback" not in "\n".join(lines)


def test_break_lost_field_in_restore_fails_the_roundtrip_check(monkeypatch, tmp_path):
    original = roundtrip.restore_store.run

    def lossy_restore(path, replace=False, out=print):
        status = original(path, replace=replace, out=out)
        if status == 0:
            database = os.environ["DATABASE_URL"][len("sqlite://") :]
            with sqlite3.connect(database) as conn:
                conn.execute("update waitlist set mail_status = ''")
        return status

    monkeypatch.setattr(roundtrip.restore_store, "run", lossy_restore)
    lines: list[str] = []
    assert roundtrip.run(out=lines.append, temp_parent=str(tmp_path)) == 1
    assert lines[-1].startswith("FAIL:")
    assert "waitlist" in lines[-1]
    assert "Traceback" not in "\n".join(lines)


def test_roundtrip_check_script_passes_from_command_line():
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    answer = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "store_roundtrip_check.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stderr == ""
    assert answer.stdout.strip() == "PASS: store roundtrip kept 10 rows in 10 tables."
