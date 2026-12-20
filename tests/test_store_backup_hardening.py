"""Adversarial tests for store backup, restore and roundtrip helpers."""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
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


backup_lib = load_script("store_backup_lib")
backup_store = load_script("backup_store")
restore_store = load_script("restore_store")
roundtrip = load_script("store_roundtrip_check")


def sqlite_emails(path: Path) -> list[str]:
    with sqlite3.connect(str(path)) as conn:
        rows = conn.execute("select email from waitlist order by id").fetchall()
    return [row[0] for row in rows]


def existing_store(path: Path, monkeypatch, email: str = "keep@example.com") -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(path))
    assert store.add(email, "existing") == "ok"


def make_backup(tmp_path: Path, monkeypatch, name: str = "backup.json") -> Path:
    source = tmp_path / ("source-" + name.replace(".json", ".db"))
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    roundtrip.fill_sample_store()
    backup = tmp_path / name
    lines: list[str] = []
    assert backup_store.run(str(backup), out=lines.append) == 0, lines
    return backup


def test_bad_flags_give_one_error_line_and_exit_one(tmp_path):
    cases = [
        ("backup_store.py", ["--bogus"]),
        ("backup_store.py", []),
        ("restore_store.py", ["--bogus"]),
        ("restore_store.py", []),
        ("store_roundtrip_check.py", ["--bogus"]),
    ]
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    for script, args in cases:
        answer = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / script), *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert answer.returncode == 1, (script, args, answer.stdout, answer.stderr)
        assert answer.stderr == "", (script, args, answer.stderr)
        lines = answer.stdout.strip().splitlines()
        assert len(lines) == 1, (script, args, lines)
        assert lines[0].startswith("Error:"), (script, args, lines)


def test_bad_flags_do_not_echo_secret_or_path():
    secret = "SECRET-token-value-/private/store.db"
    lines: list[str] = []
    assert backup_store.main(["--token", secret], out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Error:")
    assert secret not in lines[0]
    lines = []
    assert restore_store.main([secret, "extra"], out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Error:")
    assert secret not in lines[0]
    lines = []
    assert roundtrip.main([secret], out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Error:")
    assert secret not in lines[0]


def test_restore_refuses_empty_truncated_and_wrong_type_backups(tmp_path, monkeypatch):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    raw = valid.read_text(encoding="utf-8")

    cases = [
        ("empty.json", "", "empty"),
        ("truncated.json", raw[: len(raw) // 2], "malformed"),
        ("short.json", "{}", "malformed"),
    ]
    for name, content, expected in cases:
        bad = tmp_path / name
        bad.write_text(content, encoding="utf-8")
        lines: list[str] = []
        assert restore_store.run(str(bad), out=lines.append) == 1, name
        assert len(lines) == 1 and lines[0].startswith("Refused:"), (name, lines)
        assert expected in lines[0], (name, lines)
        assert "Traceback" not in lines[0], name
        assert sqlite_emails(target) == ["keep@example.com"], name

    folder = tmp_path / "folder.json"
    folder.mkdir()
    lines = []
    assert restore_store.run(str(folder), out=lines.append) == 1
    assert len(lines) == 1 and "not a file" in lines[0]


def test_restore_refuses_symlink_and_escaping_backup_paths(tmp_path, monkeypatch):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    link = tmp_path / "link.json"
    link.symlink_to(valid)
    lines: list[str] = []
    assert restore_store.run(str(link), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "symlink" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]

    outside = tmp_path / "outside.json"
    outside.write_text(valid.read_text(encoding="utf-8"), encoding="utf-8")
    escape = tmp_path / "sub" / ".." / "outside.json"
    (tmp_path / "sub").mkdir()
    lines = []
    assert restore_store.run(str(escape), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "outside" in lines[0] or "allowed" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]


def test_restore_refuses_very_large_and_checksum_tampered_backups(tmp_path, monkeypatch):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    document = json.loads(valid.read_text(encoding="utf-8"))

    large = tmp_path / "large.json"
    with open(large, "wb") as handle:
        handle.truncate(50 * 1024 * 1024)
    lines: list[str] = []
    assert restore_store.run(str(large), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "large" in lines[0]
    assert str(tmp_path) not in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]

    tampered = json.loads(json.dumps(document))
    tampered["tables"]["waitlist"][0]["source"] = "changed"
    bad = tmp_path / "tampered.json"
    bad.write_text(json.dumps(tampered), encoding="utf-8")
    lines = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "checksum" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]

    missing = json.loads(json.dumps(document))
    missing.pop("checksum", None)
    bad.write_text(json.dumps(missing), encoding="utf-8")
    lines = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and "checksum" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]

    missing_table = json.loads(json.dumps(document))
    missing_table["tables"].pop("mail_sends")
    bad.write_text(json.dumps(missing_table), encoding="utf-8")
    lines = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "missing tables" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]


def test_restore_tampered_checksum_can_be_recomputed_only_on_purpose(tmp_path):
    document = {
        "schema_version": 1,
        "created_at": "2026-01-01T00:00:00Z",
        "tables": {name: [] for name in backup_lib.BACKUP_TABLES},
    }
    document["checksum"] = backup_lib.document_checksum(
        document["schema_version"], document["created_at"], document["tables"]
    )
    raw = json.dumps(document)
    assert restore_store.parse_backup(raw) == document["tables"]
    assert backup_lib.document_checksum(1, "x", {}) == backup_lib.document_checksum(
        1, "x", {}
    )


def test_restore_bad_checksum_does_not_change_store_or_leave_files(tmp_path, monkeypatch):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    document = json.loads(valid.read_text(encoding="utf-8"))
    document["tables"]["waitlist"][0]["source"] = "changed"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(document), encoding="utf-8")
    before = sorted(p.name for p in tmp_path.iterdir())
    lines: list[str] = []
    assert restore_store.run(str(bad), replace=True, out=lines.append) == 1
    assert len(lines) == 1 and "checksum" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_restore_write_failure_keeps_old_rows_and_no_temp_files(tmp_path, monkeypatch):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    document = json.loads(valid.read_text(encoding="utf-8"))
    duplicate = json.loads(json.dumps(document["tables"]["waitlist"][0]))
    document["tables"]["waitlist"].append(duplicate)
    document["checksum"] = backup_lib.document_checksum(
        document["schema_version"], document["created_at"], document["tables"]
    )
    bad = tmp_path / "duplicate.json"
    bad.write_text(json.dumps(document), encoding="utf-8")
    before = sorted(p.name for p in tmp_path.iterdir())
    lines: list[str] = []
    assert restore_store.run(str(bad), replace=True, out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith(("Refused:", "Restore failed:"))
    assert "Traceback" not in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_restore_failed_fresh_target_leaves_no_store_file(tmp_path, monkeypatch):
    valid = make_backup(tmp_path, monkeypatch)
    document = json.loads(valid.read_text(encoding="utf-8"))
    document["tables"]["waitlist"].append(
        json.loads(json.dumps(document["tables"]["waitlist"][0]))
    )
    document["checksum"] = backup_lib.document_checksum(
        document["schema_version"], document["created_at"], document["tables"]
    )
    bad = tmp_path / "duplicate.json"
    bad.write_text(json.dumps(document), encoding="utf-8")
    target = tmp_path / "fresh-target.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(target))
    lines: list[str] = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and "Traceback" not in lines[0]
    assert not target.exists()
    assert [p.name for p in tmp_path.iterdir() if "fresh-target" in p.name] == []


def test_restore_refuses_unknown_top_level_fields_without_echoing_secret(
    tmp_path, monkeypatch
):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    document = json.loads(valid.read_text(encoding="utf-8"))
    secret = "SECRET-token-in-backup-field"
    document[secret] = "secret-value"
    bad = tmp_path / "extra-field.json"
    bad.write_text(json.dumps(document), encoding="utf-8")
    lines: list[str] = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert secret not in lines[0]
    assert "unknown top-level fields" in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]


def test_restore_unknown_table_or_field_error_does_not_echo_secret(
    tmp_path, monkeypatch
):
    target = tmp_path / "target.db"
    existing_store(target, monkeypatch)
    valid = make_backup(tmp_path, monkeypatch)
    secret = "SECRET-token-in-table-or-field"
    document = json.loads(valid.read_text(encoding="utf-8"))
    document["tables"][secret] = []
    bad = tmp_path / "bad-table.json"
    bad.write_text(json.dumps(document), encoding="utf-8")
    lines: list[str] = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and "unknown tables" in lines[0]
    assert secret not in lines[0]

    document = json.loads(valid.read_text(encoding="utf-8"))
    document["tables"]["waitlist"][0][secret] = "bad"
    bad.write_text(json.dumps(document), encoding="utf-8")
    lines = []
    assert restore_store.run(str(bad), out=lines.append) == 1
    assert len(lines) == 1 and "unknown fields" in lines[0]
    assert secret not in lines[0]
    assert sqlite_emails(target) == ["keep@example.com"]


def test_backup_refuses_missing_empty_corrupt_truncated_store_files(tmp_path, monkeypatch):
    target = tmp_path / "out.json"
    missing = tmp_path / "missing.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(missing))
    lines: list[str] = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "could not read the store" in lines[0]
    assert not target.exists()
    assert not missing.exists()

    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(empty))
    lines = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert empty.read_bytes() == b""
    assert not target.exists()

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not a sqlite store" * 20)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(corrupt))
    lines = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert corrupt.read_bytes() == b"this is not a sqlite store" * 20
    assert not target.exists()

    source = tmp_path / "source.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    roundtrip.fill_sample_store()
    original = source.read_bytes()
    source.write_bytes(original[:100])
    lines = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert source.read_bytes() == original[:100]
    assert not target.exists()


def test_backup_refuses_wrong_type_symlink_huge_store_and_symlink_output(tmp_path, monkeypatch):
    target = tmp_path / "out.json"
    folder = tmp_path / "store-dir"
    folder.mkdir()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(folder))
    lines: list[str] = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert not target.exists()

    source = tmp_path / "source.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    roundtrip.fill_sample_store()
    link = tmp_path / "store-link.db"
    link.symlink_to(source)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(link))
    lines = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and "symlink" in lines[0]
    assert not target.exists()

    huge = tmp_path / "huge.db"
    with open(huge, "wb") as handle:
        handle.write(b"SQLite format 3\x00")
        handle.truncate(50 * 1024 * 1024)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(huge))
    lines = []
    assert backup_store.run(str(target), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "large" in lines[0]
    assert not target.exists()

    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    old = tmp_path / "old.json"
    old.write_text("old content\n", encoding="utf-8")
    output_link = tmp_path / "out-link.json"
    output_link.symlink_to(old)
    lines = []
    assert backup_store.run(str(output_link), overwrite=True, out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "symlink" in lines[0]
    assert old.read_text(encoding="utf-8") == "old content\n"


def test_backup_refuses_escaping_output_path(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    roundtrip.fill_sample_store()
    (tmp_path / "sub").mkdir()
    escape = tmp_path / "sub" / ".." / "escape.json"
    lines: list[str] = []
    assert backup_store.run(str(escape), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert "outside" in lines[0] or "allowed" in lines[0]
    assert not (tmp_path / "escape.json").exists()


def test_backup_failed_write_keeps_old_file_and_no_temp_files(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    roundtrip.fill_sample_store()
    target = tmp_path / "old.json"
    target.write_text("old content\n", encoding="utf-8")

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(backup_store.os, "replace", boom)
    lines: list[str] = []
    assert backup_store.run(str(target), overwrite=True, out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Failed:")
    assert "Traceback" not in lines[0]
    assert target.read_text(encoding="utf-8") == "old content\n"
    leftovers = [p.name for p in tmp_path.iterdir() if ".tmp" in p.name]
    assert leftovers == []

    monkeypatch.setattr(backup_store.json, "dump", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bad")))
    lines = []
    assert backup_store.run(str(target), overwrite=True, out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Failed:")
    assert target.read_text(encoding="utf-8") == "old content\n"
    assert [p.name for p in tmp_path.iterdir() if ".tmp" in p.name] == []


def test_backup_failed_read_keeps_old_file_and_no_temp_files(tmp_path, monkeypatch):
    target = tmp_path / "old.json"
    target.write_text("old content\n", encoding="utf-8")
    monkeypatch.setenv(
        "DATABASE_URL", "sqlite://" + str(tmp_path / "missing" / "store.db")
    )
    lines: list[str] = []
    assert backup_store.run(str(target), overwrite=True, out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert target.read_text(encoding="utf-8") == "old content\n"
    assert [p.name for p in tmp_path.iterdir() if ".tmp" in p.name] == []


def test_restore_refuses_corrupt_empty_symlink_huge_and_wrong_type_stores(
    tmp_path, monkeypatch
):
    valid = make_backup(tmp_path, monkeypatch)

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a database" * 100)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(corrupt))
    lines: list[str] = []
    assert restore_store.run(str(valid), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert corrupt.read_bytes() == b"not a database" * 100

    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(empty))
    lines = []
    assert restore_store.run(str(valid), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")
    assert empty.read_bytes() == b""

    real = tmp_path / "real.db"
    existing_store(real, monkeypatch)
    link = tmp_path / "store-link.db"
    link.symlink_to(real)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(link))
    lines = []
    assert restore_store.run(str(valid), replace=True, out=lines.append) == 1
    assert len(lines) == 1 and "symlink" in lines[0]
    assert sqlite_emails(real) == ["keep@example.com"]

    huge = tmp_path / "huge.db"
    with open(huge, "wb") as handle:
        handle.write(b"SQLite format 3\x00")
        handle.truncate(50 * 1024 * 1024)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(huge))
    lines = []
    assert restore_store.run(str(valid), out=lines.append) == 1
    assert len(lines) == 1 and "large" in lines[0]

    folder = tmp_path / "dir-store"
    folder.mkdir()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(folder))
    lines = []
    assert restore_store.run(str(valid), out=lines.append) == 1
    assert len(lines) == 1 and lines[0].startswith("Refused:")


def test_errors_do_not_print_db_path_secret_or_traceback(tmp_path, monkeypatch):
    secret = "very-secret-token-value"
    folder = tmp_path / ("db-" + secret)
    folder.mkdir()
    corrupt = folder / "store.db"
    corrupt.write_bytes(b"broken store data" * 10)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(corrupt))
    target = tmp_path / "out.json"

    lines: list[str] = []
    assert backup_store.run(str(target), out=lines.append) == 1
    text = "\n".join(lines)
    assert len(lines) == 1
    assert secret not in text
    assert str(folder) not in text
    assert "Traceback" not in text

    valid = make_backup(tmp_path, monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(corrupt))
    lines = []
    assert restore_store.run(str(valid), out=lines.append) == 1
    text = "\n".join(lines)
    assert len(lines) == 1
    assert secret not in text
    assert str(folder) not in text
    assert "Traceback" not in text

    # Error output stays the same when called again.
    again: list[str] = []
    assert restore_store.run(str(valid), out=again.append) == 1
    assert again == lines


def test_roundtrip_uses_temp_store_and_never_touches_real_store(tmp_path, monkeypatch):
    real = tmp_path / "real.db"
    existing_store(real, monkeypatch, email="real@example.com")
    real_bytes = real.read_bytes()
    real_url = os.environ["DATABASE_URL"]

    lines: list[str] = []
    assert roundtrip.run(out=lines.append, temp_parent=str(tmp_path)) == 0, lines
    assert os.environ["DATABASE_URL"] == real_url
    assert real.read_bytes() == real_bytes
    assert sqlite_emails(real) == ["real@example.com"]
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith("vacua-store-roundtrip-")] == []

    lines = []
    assert roundtrip.run(out=lines.append, temp_parent=str(tmp_path)) == 0, lines
    assert lines == ["PASS: store roundtrip kept 10 rows in 10 tables."]


def test_roundtrip_detects_bad_checksum(tmp_path, monkeypatch):
    original = roundtrip.backup_store.run

    def tampered(path, overwrite=False, out=print):
        status = original(path, overwrite=overwrite, out=out)
        if status == 0:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
            document["tables"]["waitlist"][0]["source"] = "changed"
            Path(path).write_text(json.dumps(document), encoding="utf-8")
        return status

    monkeypatch.setattr(roundtrip.backup_store, "run", tampered)
    lines: list[str] = []
    assert roundtrip.run(out=lines.append, temp_parent=str(tmp_path)) == 1
    assert len(lines) == 1 and lines[0].startswith("FAIL:")
    assert "checksum" in lines[0]
    assert "Traceback" not in lines[0]
