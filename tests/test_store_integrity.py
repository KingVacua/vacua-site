"""Tests for the store integrity rehearsal, live checks and workflow."""
from __future__ import annotations

import copy
import http.server
import importlib.util
import io
import json
import os
import re
import sqlite3
import sys
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "store_integrity.py"
WORKFLOW = ROOT / ".github" / "workflows" / "store-integrity.yml"
BASE = "https://example.test"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmnop"
NOW = datetime(2026, 12, 20, 16, 11, 0, tzinfo=timezone.utc)


def load_script():
    spec = importlib.util.spec_from_file_location("store_integrity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


integrity = load_script()
roundtrip = integrity.roundtrip


class FakeGitHub:
    def __init__(self, find_error=None, create_returns=None, update_error=None):
        self.issues = []
        self.find_error = find_error
        self.create_returns = create_returns
        self.update_error = update_error
        self.created = 0
        self.updated = []

    def find_issue(self, title):
        if self.find_error is not None:
            raise self.find_error
        found = [
            item
            for item in self.issues
            if item.get("title") == title and "pull_request" not in item
        ]
        found.sort(key=lambda item: item["number"])
        return found[0] if found else None

    def create_issue(self, title, body):
        if self.create_returns is not None:
            return self.create_returns
        number = max((item["number"] for item in self.issues), default=0) + 1
        item = {
            "number": number,
            "title": title,
            "body": body,
            "state": "open",
            "assignees": [integrity.ASSIGNEE],
        }
        self.issues.append(item)
        self.created += 1
        return item

    def update_issue(self, number, body):
        if self.update_error is not None:
            raise self.update_error
        for item in self.issues:
            if item["number"] == number:
                item["body"] = body
                self.updated.append(number)
                return item
        return None


def _stamp(day: int, hour: int) -> datetime:
    return datetime(2026, 1, day, hour, 0, 0, tzinfo=timezone.utc)


def sample_tables() -> dict:
    tables = {}
    for table, columns in integrity.TABLE_COLUMNS.items():
        rows = []
        for raw in roundtrip.SAMPLE_ROWS[table]:
            row = {}
            for column in columns:
                value = raw.get(column)
                if isinstance(value, datetime):
                    value = value.isoformat()
                row[column] = value
            rows.append(row)
        tables[table] = rows
    return tables


def make_document(tables=None, created_at="2026-12-20T16:00:00Z") -> dict:
    return integrity.backup_lib.build_document(
        sample_tables() if tables is None else tables,
        created_at,
    )


def write_backup(folder: Path, document: dict, name="vacua-store-backup-2026-12-20.json") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def env_for(**overrides):
    env = {
        "VACUA_BASE_URL": BASE,
        "VACUA_OWNER_TOKEN": OWNER_TOKEN,
    }
    env.update(overrides)
    return env


def export_http(document):
    body = json.dumps(document, ensure_ascii=False).encode("utf-8")
    calls = []

    def http_get(url, headers=None, timeout=10):
        calls.append((url, headers or {}, timeout))
        return integrity.FetchResult("response", 200, body)

    http_get.calls = calls
    return http_get


def test_clean_rehearsal_passes_with_one_plain_line(tmp_path):
    lines = []
    status = integrity.run_rehearsal_main(out=lines.append, temp_parent=str(tmp_path))

    assert status == 0, lines
    assert lines == [
        "PASS: rehearsal clean round trip kept 10 rows in 10 tables; "
        "every table, row and checksum matched."
    ]
    assert "roundtrip-waitlist@example.com" not in "\n".join(lines)
    assert list(tmp_path.iterdir()) == []


def test_rehearsal_refuses_schema_mismatch_with_one_plain_line(tmp_path, monkeypatch):
    original = integrity.backup_store.run

    def lossy_backup(path, overwrite=False, out=print):
        status = original(path, overwrite=overwrite, out=out)
        if status == 0:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
            document["tables"]["waitlist"][0].pop("mail_status", None)
            Path(path).write_text(json.dumps(document), encoding="utf-8")
        return status

    monkeypatch.setattr(integrity.backup_store, "run", lossy_backup)
    lines = []
    status = integrity.run_rehearsal_main(out=lines.append, temp_parent=str(tmp_path))

    assert status == 1
    assert lines == [integrity.REFUSE_SCHEMA]


def test_rehearsal_refuses_checksum_mismatch_with_one_plain_line(tmp_path, monkeypatch):
    original = integrity.backup_store.run

    def bad_checksum_backup(path, overwrite=False, out=print):
        status = original(path, overwrite=overwrite, out=out)
        if status == 0:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
            document["checksum"] = "0" * 64
            Path(path).write_text(json.dumps(document), encoding="utf-8")
        return status

    monkeypatch.setattr(integrity.backup_store, "run", bad_checksum_backup)
    lines = []
    status = integrity.run_rehearsal_main(out=lines.append, temp_parent=str(tmp_path))

    assert status == 1
    assert lines == [integrity.REFUSE_CHECKSUM]


def test_rehearsal_refuses_restore_with_fewer_rows(tmp_path, monkeypatch):
    original = integrity.restore_store.run

    def short_restore(path, replace=False, out=print):
        status = original(path, replace=replace, out=out)
        if status == 0:
            database = os.environ["DATABASE_URL"][len("sqlite://") :]
            with sqlite3.connect(database) as conn:
                conn.execute("delete from waitlist")
        return status

    monkeypatch.setattr(integrity.restore_store, "run", short_restore)
    lines = []
    status = integrity.run_rehearsal_main(out=lines.append, temp_parent=str(tmp_path))

    assert status == 1
    assert lines == [integrity.REFUSE_RESTORE_COUNT]


def test_rehearsal_refuses_any_restored_row_difference(tmp_path, monkeypatch):
    original = integrity.restore_store.run

    def changed_restore(path, replace=False, out=print):
        status = original(path, replace=replace, out=out)
        if status == 0:
            database = os.environ["DATABASE_URL"][len("sqlite://") :]
            with sqlite3.connect(database) as conn:
                conn.execute("update waitlist set mail_status = 'changed'")
        return status

    monkeypatch.setattr(integrity.restore_store, "run", changed_restore)
    lines = []
    status = integrity.run_rehearsal_main(out=lines.append, temp_parent=str(tmp_path))

    assert status == 1
    assert lines == [integrity.REFUSE_DIFF]


def test_rehearsal_refuses_temp_folder_it_cannot_write(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("file", encoding="utf-8")
    lines = []

    status = integrity.run_rehearsal_main(out=lines.append, temp_parent=str(blocker))

    assert status == 1
    assert lines == [integrity.REFUSE_TEMP]


def test_backup_file_symlink_or_outside_folder_is_refused(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    outside = write_backup(tmp_path, make_document(), name="outside.json")

    with pytest.raises(integrity.IntegrityRefusal) as outside_error:
        integrity.read_backup_file(folder, outside)
    assert outside_error.value.line == integrity.REFUSE_BACKUP_PATH

    link = folder / "vacua-store-backup-2026-12-20.json"
    link.symlink_to(outside)
    with pytest.raises(integrity.IntegrityRefusal) as link_error:
        integrity.read_backup_file(folder, link)
    assert link_error.value.line == integrity.REFUSE_BACKUP_PATH


def test_live_refuses_backup_file_outside_folder_with_no_issue_update(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    outside = write_backup(tmp_path, make_document(), name="outside.json")
    github = FakeGitHub()
    lines = []

    status = integrity.run_live(
        env=env_for(),
        out=lines.append,
        github=github,
        http_get=export_http(make_document(created_at="2026-12-20T16:11:00Z")),
        temp_parent=str(tmp_path),
        backup_dir=str(folder),
        backup_file=str(outside),
        now=None,
    )

    assert status == 1
    assert lines == [integrity.REFUSE_BACKUP_PATH]
    assert github.issues == []
    assert github.created == 0


def test_live_with_no_owner_key_prints_unknown_and_passes(tmp_path):
    github = FakeGitHub()
    lines = []

    status = integrity.run_live(
        env={},
        out=lines.append,
        github=github,
        temp_parent=str(tmp_path),
        now=NOW,
    )

    assert status == 0, lines
    assert lines == [integrity.UNKNOWN_LINE]
    assert len(github.issues) == 1
    issue = github.issues[0]
    assert issue["title"] == "Store integrity"
    assert issue["assignees"] == ["KingVacua"]
    body = issue["body"]
    assert "| schema | unknown |" in body
    assert "| row invariants | unknown |" in body
    assert "| backup freshness | unknown |" in body
    assert "| restore round trip | unknown |" in body
    assert "| rehearsal result | done |" in body


def test_live_with_missing_base_url_also_prints_unknown_and_passes(tmp_path):
    github = FakeGitHub()
    lines = []

    status = integrity.run_live(
        env={"VACUA_OWNER_TOKEN": OWNER_TOKEN},
        out=lines.append,
        github=github,
        temp_parent=str(tmp_path),
        now=NOW,
    )

    assert status == 0, lines
    assert lines == [integrity.UNKNOWN_LINE]
    assert len(github.issues) == 1


def test_live_clean_run_marks_every_row_done(tmp_path):
    backup_folder = tmp_path / "backups"
    write_backup(backup_folder, make_document(created_at="2026-12-20T16:00:00Z"))
    export = make_document(created_at="2026-12-20T16:11:00Z")
    github = FakeGitHub()
    http_get = export_http(export)
    lines = []

    status = integrity.run_live(
        env=env_for(),
        out=lines.append,
        github=github,
        http_get=http_get,
        temp_parent=str(tmp_path),
        backup_dir=str(backup_folder),
        now=NOW,
    )

    assert status == 0, lines
    assert lines == ["Opened issue #1: 5 done, 0 not done, 0 unknown."]
    body = github.issues[0]["body"]
    assert integrity.MARKER in body
    assert "Updated: 2026-12-20T16:11:00Z" in body
    assert "| Check | State | Detail | Checked from |" in body
    for name in integrity.ROW_ORDER:
        assert "| %s | done |" % name in body, name
    assert "| schema | done | export matches schema | page GET /owner/export |" in body
    assert "| row invariants | done | all rows inside bounds | page GET /owner/export |" in body
    assert "| backup freshness | done | newest backup matches live data |" in body
    assert "| restore round trip | done | newest backup restored every row |" in body
    assert "| rehearsal result | done | clean round trip kept 10 rows in 10 tables |" in body
    assert http_get.calls[0][1]["Authorization"] == "Bearer " + OWNER_TOKEN
    assert OWNER_TOKEN not in http_get.calls[0][0]
    assert OWNER_TOKEN not in body


def test_live_restore_round_trip_refuses_fewer_rows(tmp_path, monkeypatch):
    backup_folder = tmp_path / "backups"
    write_backup(backup_folder, make_document(created_at="2026-12-20T16:00:00Z"))
    original = integrity.restore_store.run
    calls = []

    def short_restore(path, replace=False, out=print):
        status = original(path, replace=replace, out=out)
        calls.append(status)
        if status == 0 and "restore.db" in os.environ["DATABASE_URL"]:
            database = os.environ["DATABASE_URL"][len("sqlite://") :]
            with sqlite3.connect(database) as conn:
                conn.execute("delete from waitlist")
        return status

    monkeypatch.setattr(integrity.restore_store, "run", short_restore)
    github = FakeGitHub()
    lines = []

    status = integrity.run_live(
        env=env_for(),
        out=lines.append,
        github=github,
        http_get=export_http(make_document(created_at="2026-12-20T16:11:00Z")),
        temp_parent=str(tmp_path),
        backup_dir=str(backup_folder),
        now=NOW,
    )

    assert status == 1
    assert lines == [integrity.REFUSE_RESTORE_COUNT]
    assert github.issues == []


def test_live_row_invariants_not_done_and_never_done_on_timeout(tmp_path):
    tables = copy.deepcopy(sample_tables())
    tables["waitlist"][0]["mail_status"] = "x" * 101
    bad_export = integrity.backup_lib.build_document(
        tables, "2026-12-20T16:11:00Z"
    )
    empty_folder = tmp_path / "empty"
    empty_folder.mkdir()
    github = FakeGitHub()
    lines = []

    status = integrity.run_live(
        env=env_for(),
        out=lines.append,
        github=github,
        http_get=export_http(bad_export),
        temp_parent=str(tmp_path),
        backup_dir=str(empty_folder),
        now=NOW,
    )

    assert status == 0, lines
    body = github.issues[0]["body"]
    assert "| schema | done |" in body
    assert "| row invariants | not done | 1 rows outside value bounds |" in body
    assert "| backup freshness | unknown | no backup file |" in body
    assert "| restore round trip | unknown | no backup file |" in body
    assert "| rehearsal result | done |" in body
    assert "x" * 101 not in body

    timeout_github = FakeGitHub()
    timeout_lines = []

    def timeout_get(url, headers=None, timeout=10):
        return integrity.FetchResult("timeout")

    status = integrity.run_live(
        env=env_for(),
        out=timeout_lines.append,
        github=timeout_github,
        http_get=timeout_get,
        temp_parent=str(tmp_path),
        now=NOW,
    )

    assert status == 0, timeout_lines
    timeout_body = timeout_github.issues[0]["body"]
    for name in ("schema", "row invariants", "backup freshness", "restore round trip"):
        assert "| %s | unknown | timed out |" % name in timeout_body
    assert "| rehearsal result | done |" in timeout_body
    assert "| schema | done |" not in timeout_body


def test_live_fake_token_and_email_never_appear_in_output_or_issue(tmp_path):
    fake_owner = "FAKE_OWNER_SECRET_TOKEN_0123456789abcdef"
    fake_email = "private-customer@example.test"
    fake_github = "ghp_FAKE_GITHUB_SECRET_TOKEN_0123456789"
    fake_mail_key = "re_FAKE_MAIL_SECRET_0123456789"
    fake_password = "fake-db-password-0123456789"
    tables = copy.deepcopy(sample_tables())
    tables["waitlist"][0]["email"] = fake_email
    export = integrity.backup_lib.build_document(tables, "2026-12-20T16:11:00Z")
    empty_folder = tmp_path / "empty"
    empty_folder.mkdir()
    github = FakeGitHub()
    lines = []

    status = integrity.run_live(
        env=env_for(
            VACUA_OWNER_TOKEN=fake_owner,
            VACUA_EMAIL_SENDER=fake_email,
            RESEND_API_KEY=fake_mail_key,
            GH_TOKEN=fake_github,
            DATABASE_URL="postgresql://user:%s@db.example/vacua" % fake_password,
        ),
        out=lines.append,
        github=github,
        http_get=export_http(export),
        temp_parent=str(tmp_path),
        backup_dir=str(empty_folder),
        now=NOW,
    )

    assert status == 0, lines
    output = "\n".join(lines)
    body = github.issues[0]["body"]
    for secret in (
        fake_owner,
        fake_email,
        fake_github,
        fake_mail_key,
        fake_password,
    ):
        assert secret not in output
        assert secret not in body
    assert "| schema | done |" in body
    assert "| row invariants | done |" in body


def test_live_checks_issue_update_twice_keeps_one_issue(tmp_path):
    empty_folder = tmp_path / "empty"
    empty_folder.mkdir()
    export = make_document(created_at="2026-12-20T16:11:00Z")
    github = FakeGitHub()
    first_lines = []
    second_lines = []

    first = integrity.run_live(
        env=env_for(),
        out=first_lines.append,
        github=github,
        http_get=export_http(export),
        temp_parent=str(tmp_path),
        backup_dir=str(empty_folder),
        now=NOW,
    )
    second = integrity.run_live(
        env=env_for(),
        out=second_lines.append,
        github=github,
        http_get=export_http(export),
        temp_parent=str(tmp_path),
        backup_dir=str(empty_folder),
        now=datetime(2026, 12, 21, 16, 11, 0, tzinfo=timezone.utc),
    )

    assert first == 0, first_lines
    assert second == 0, second_lines
    assert len(github.issues) == 1
    assert github.created == 1
    assert github.updated == [1]
    assert first_lines[0].startswith("Opened issue #1:")
    assert second_lines[0].startswith("Updated issue #1:")
    assert "Updated: 2026-12-21T16:11:00Z" in github.issues[0]["body"]


def test_live_github_error_is_one_plain_refusal_line(tmp_path):
    empty_folder = tmp_path / "empty"
    empty_folder.mkdir()
    github = FakeGitHub(
        find_error=integrity.GitHubError("GitHub API answered HTTP 500")
    )
    lines = []

    status = integrity.run_live(
        env=env_for(),
        out=lines.append,
        github=github,
        http_get=export_http(make_document(created_at="2026-12-20T16:11:00Z")),
        temp_parent=str(tmp_path),
        backup_dir=str(empty_folder),
        now=NOW,
    )

    assert status == 1
    assert lines == ["Refused: GitHub API answered HTTP 500."]
    assert github.issues == []


def _backup_zip(name: str, raw: bytes) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(name, raw)
    return stream.getvalue()


def test_backup_artifact_zip_unlocks_with_the_backup_key_only():
    key = integrity.backup_crypto.generate_key_text()
    wrong = integrity.backup_crypto.generate_key_text()
    document = make_document()
    plaintext = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8"
    )
    encrypted = integrity.backup_crypto.encrypt_bytes(
        plaintext, integrity.backup_crypto.key_bytes_from_text(key)
    )
    assert "roundtrip-waitlist@example.com".encode("utf-8") not in encrypted
    payload = _backup_zip("vacua-store-backup-2026-12-20.json.enc", encrypted)

    unlocked = integrity._extract_backup_zip(
        payload, integrity.backup_crypto.key_bytes_from_text(key)
    )
    assert unlocked == plaintext.decode("utf-8")

    with pytest.raises(integrity.IntegrityRefusal) as missing:
        integrity._extract_backup_zip(payload)
    assert missing.value.line == integrity.REFUSE_BACKUP_KEY

    with pytest.raises(integrity.IntegrityRefusal) as changed:
        integrity._extract_backup_zip(
            payload, integrity.backup_crypto.key_bytes_from_text(wrong)
        )
    assert changed.value.line == integrity.REFUSE_BACKUP_UNLOCK

    plain_payload = _backup_zip(
        "vacua-store-backup-2026-12-20.json", plaintext
    )
    assert integrity._extract_backup_zip(plain_payload) == plaintext.decode("utf-8")


def test_artifact_download_drops_the_token_on_a_cross_host_redirect():
    seen = {}

    class Blob(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen["authorization"] = self.headers.get("Authorization")
            seen["accept"] = self.headers.get("Accept")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"zip-bytes")

        def log_message(self, *args):
            pass

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header(
                "Location",
                "http://127.0.0.1:%d/blob" % blob.server_address[1],
            )
            self.end_headers()

        def log_message(self, *args):
            pass

    blob = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Blob)
    redirect = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    for server in (blob, redirect):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = integrity.GitHub(
            "KingVacua/vacua-site",
            OWNER_TOKEN,
            api_url="http://localhost:%d" % redirect.server_address[1],
        )
        assert client.download_artifact(7) == b"zip-bytes"
        assert seen.get("authorization") is None
        assert seen.get("accept") == "application/vnd.github+json"
    finally:
        for server in (redirect, blob):
            server.shutdown()
            server.server_close()


def test_workflow_runs_rehearsal_on_pr_and_full_schedule_with_builtin_token():
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch", "pull_request"}
    assert "workflow_dispatch" in triggers
    assert "pull_request" in triggers
    assert triggers["schedule"] == [{"cron": "11 16 * * *"}]
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"].strip()
    assert workflow["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name == 'pull_request' }}"
    )
    jobs = workflow["jobs"]
    assert list(jobs) == ["rehearsal", "live"]
    rehearsal = jobs["rehearsal"]
    live = jobs["live"]
    assert rehearsal["permissions"] == {"contents": "read"}
    assert live["permissions"] == {
        "contents": "read",
        "issues": "write",
        "actions": "read",
    }
    assert "github.event_name != 'pull_request'" in live["if"]
    assert live["needs"] == "rehearsal"
    for job in jobs.values():
        assert job["runs-on"].strip()
        assert int(job["timeout-minutes"]) > 0
        uses = [step["uses"] for step in job["steps"] if "uses" in step]
        assert uses
        for action in uses:
            assert re.search(r"@[0-9a-f]{40}$", action), action
        checkout = next(
            step
            for step in job["steps"]
            if step.get("uses", "").startswith("actions/checkout@")
        )
        assert checkout.get("with", {}).get("persist-credentials") == "false"
    rehearsal_run = "\n".join(
        step.get("run", "") for step in rehearsal["steps"]
    )
    assert "python scripts/store_integrity.py --rehearsal" in rehearsal_run
    live_step = next(
        step
        for step in live["steps"]
        if "python scripts/store_integrity.py --live" in step.get("run", "")
    )
    env = live_step["env"]
    assert env["VACUA_BASE_URL"] == "${{ vars.VACUA_BASE_URL }}"
    assert env["VACUA_OWNER_TOKEN"] == "${{ secrets.VACUA_OWNER_TOKEN }}"
    assert env["VACUA_BACKUP_KEY"] == "${{ secrets.VACUA_BACKUP_KEY }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"
    assert env["GITHUB_REPOSITORY"] == "${{ github.repository }}"
    assert env["GITHUB_API_URL"] == "${{ github.api_url }}"
    workflow_text = WORKFLOW.read_text(encoding="utf-8")
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", workflow_text)) == {
        "VACUA_OWNER_TOKEN",
        "VACUA_BACKUP_KEY",
    }
    assert set(re.findall(r"vars\.([A-Z0-9_]+)", workflow_text)) == {
        "VACUA_BASE_URL"
    }


def test_docs_and_readme_describe_store_integrity_and_safe_output():
    audit = (ROOT / "docs" / "audits" / "store-integrity.md").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (
        "--rehearsal",
        "--live",
        "Store integrity",
        "16:11",
        "schema",
        "row invariants",
        "backup freshness",
        "restore round trip",
        "rehearsal result",
        "safe to paste into an issue",
        "Refused: schema does not match the store schema.",
        "Refused: backup checksum does not match.",
        "Refused: restore wrote fewer rows than it read.",
        "Refused: temp folder cannot be written.",
        "Refused: backup file is a symlink or sits outside the folder.",
    ):
        assert text in audit, text
    assert "Store integrity" in readme
    assert "docs/audits/store-integrity.md" in readme
