"""Tests for the scheduled live store backup and its workflow."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "scheduled_backup.py"
WORKFLOW = ROOT / ".github" / "workflows" / "store-backup.yml"
OWNER_TOKEN = "scheduled-owner-token-0123456789abcdef"
TEST_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY"
CUSTOMER_EMAIL = "private-customer-canary@example.com"
CUSTOMER_NAME = "Private Customer Canary"
FIXED_TIME = datetime(2026, 12, 19, 10, 17, 0, tzinfo=timezone.utc)


def load_script():
    spec = importlib.util.spec_from_file_location("scheduled_backup", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


backup = load_script()
backup_lib = backup.backup_lib


def sample_tables():
    tables = {name: [] for name in backup_lib.BACKUP_TABLES}
    tables["waitlist"] = [
        {
            "id": 1,
            "email": CUSTOMER_EMAIL,
            "source": "landing",
            "address": "",
            "created_at": "2026-12-19T09:00:00Z",
            "confirmed_at": "2026-12-19T09:01:00Z",
            "verified": True,
            "mail_status": "sent",
        },
        {
            "id": 2,
            "email": "second-private@example.com",
            "source": "landing",
            "address": "",
            "created_at": "2026-12-19T09:02:00Z",
            "confirmed_at": None,
            "verified": True,
            "mail_status": "",
        },
    ]
    tables["service_requests"] = [
        {
            "id": 1,
            "name": CUSTOMER_NAME,
            "email": "request-private@example.com",
            "repository": "https://example.org/private/repo",
            "note": "Private note canary.",
            "created_at": "2026-12-19T09:03:00Z",
            "verified": True,
            "handled_at": None,
            "mail_status": "sent",
            "owner_note": "",
        }
    ]
    return tables


def sample_document(tables=None, created_at="2026-12-19T10:17:00Z"):
    return backup_lib.build_document(
        sample_tables() if tables is None else tables, created_at
    )


def page_html(waitlist_count, request_count):
    return (
        "<!doctype html><html><body><main>"
        "<h2>Waitlist signups (%d)</h2>"
        "<h2>Service requests (%d)</h2>"
        "</main></body></html>"
        % (waitlist_count, request_count)
    )


class FakeSite:
    """One local HTTPS site with the owner page and owner export."""

    def __init__(self, cert_path: Path, key_path: Path):
        self.mode = "good"
        self.page_status = 200
        self.export_status = 200
        self.challenge_mode = False
        self.delay = 0
        self.page_text = page_html(2, 1)
        self.export_text = json.dumps(sample_document(), indent=2) + "\n"
        self.requests = []
        self.lock = threading.Lock()
        self.httpd = None
        self.thread = None
        self.port = None
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _answer(self, status, body, content_type):
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                path = urlsplit(self.path).path
                with owner.lock:
                    owner.requests.append(
                        {
                            "path": self.path,
                            "authorization": self.headers.get("Authorization", ""),
                        }
                    )
                    if owner.mode == "login":
                        self._answer(403, "refused", "text/plain")
                        return
                    if path == "/owner":
                        query = urlsplit(self.path).query
                        if query != "token=" + OWNER_TOKEN:
                            self._answer(404, "not found", "text/plain")
                            return
                        self._answer(
                            owner.page_status, owner.page_text, "text/html; charset=utf-8"
                        )
                        return
                    if path == "/owner/export":
                        if owner.delay:
                            time.sleep(owner.delay)
                        if owner.challenge_mode:
                            body = "<html>challenge</html>"
                            data = body.encode("utf-8")
                            self.send_response(429)
                            self.send_header("Content-Type", "text/html")
                            self.send_header("cf-mitigated", "challenge")
                            self.send_header("Content-Length", str(len(data)))
                            self.end_headers()
                            self.wfile.write(data)
                            return
                        self._answer(
                            owner.export_status,
                            owner.export_text,
                            "application/json",
                        )
                        return
                self._answer(404, "not found", "text/plain")

        self.cert_path = cert_path
        self.key_path = key_path
        self.handler = Handler
        self.start()

    def start(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(self.cert_path), str(self.key_path))
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
        self.httpd = httpd
        self.port = httpd.server_address[1]
        self.thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self):
        return "https://127.0.0.1:%d" % self.port

    def stop(self):
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None


class FakeGitHub:
    """One local HTTP GitHub issue API for issue handling tests."""

    def __init__(self):
        self.issues = []
        self.comments = []
        self.requests = []
        self.next_number = 1
        self.lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _json(self, status, payload):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length else b""
                return json.loads(raw.decode("utf-8")) if raw else {}

            def do_GET(self):
                path = urlsplit(self.path).path
                with owner.lock:
                    owner.requests.append(("GET", self.path, None))
                    if path == "/repos/KingVacua/vacua-site/issues":
                        open_items = [
                            item for item in owner.issues if item["state"] == "open"
                        ]
                        self._json(
                            200,
                            [
                                {
                                    "number": item["number"],
                                    "title": item["title"],
                                    "body": item["body"],
                                    "state": item["state"],
                                }
                                for item in open_items
                            ],
                        )
                        return
                self._json(404, {"message": "not found"})

            def do_POST(self):
                path = urlsplit(self.path).path
                payload = self._read_json()
                with owner.lock:
                    owner.requests.append(("POST", self.path, payload))
                    if path == "/repos/KingVacua/vacua-site/issues":
                        number = owner.next_number
                        owner.next_number += 1
                        issue = {
                            "number": number,
                            "title": payload.get("title", ""),
                            "body": payload.get("body", ""),
                            "assignees": payload.get("assignees", []),
                            "state": "open",
                        }
                        owner.issues.append(issue)
                        self._json(201, issue)
                        return
                    match = re.fullmatch(
                        r"/repos/KingVacua/vacua-site/issues/(\d+)/comments", path
                    )
                    if match:
                        comment = {
                            "number": int(match.group(1)),
                            "body": payload.get("body", ""),
                        }
                        owner.comments.append(comment)
                        self._json(201, {"id": len(owner.comments)})
                        return
                self._json(404, {"message": "not found"})

            def do_PATCH(self):
                path = urlsplit(self.path).path
                payload = self._read_json()
                with owner.lock:
                    owner.requests.append(("PATCH", self.path, payload))
                    match = re.fullmatch(
                        r"/repos/KingVacua/vacua-site/issues/(\d+)", path
                    )
                    if match:
                        number = int(match.group(1))
                        for item in owner.issues:
                            if item["number"] == number:
                                item["state"] = payload.get("state", item["state"])
                                self._json(200, item)
                                return
                self._json(404, {"message": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


@pytest.fixture(scope="module")
def tls_files(tmp_path_factory):
    if shutil.which("openssl") is None:
        pytest.skip("openssl is required for the local HTTPS test server")
    folder = tmp_path_factory.mktemp("scheduled-backup-tls")
    cert = folder / "cert.pem"
    key = folder / "key.pem"
    answer = subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-sha256",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert answer.returncode == 0, answer.stdout + answer.stderr
    return cert, key


@pytest.fixture
def services(tls_files):
    cert, key = tls_files
    site = FakeSite(cert, key)
    github = FakeGitHub()
    try:
        yield site, github
    finally:
        site.stop()
        github.close()


def env_for(site, github=None):
    env = {
        "VACUA_BASE_URL": site.base_url,
        "VACUA_OWNER_TOKEN": OWNER_TOKEN,
        "VACUA_BACKUP_KEY": TEST_KEY,
    }
    if github is not None:
        env.update(
            {
                "GITHUB_REPOSITORY": "KingVacua/vacua-site",
                "GH_TOKEN": "test-built-in-token",
                "GITHUB_API_URL": github.base_url,
            }
        )
    return env


def test_good_run_writes_verified_backup_and_prints_one_row_count_line(
    services, tmp_path
):
    site, github = services
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 0, lines
    assert len(lines) == 1, lines
    assert lines[0] == (
        "Backed up 3 rows from 10 tables to vacua-store-backup-2026-12-19.json.enc."
    )
    target = out_dir / "vacua-store-backup-2026-12-19.json.enc"
    assert target.is_file()
    raw = target.read_bytes()
    assert CUSTOMER_EMAIL.encode("utf-8") not in raw
    assert CUSTOMER_NAME.encode("utf-8") not in raw
    assert "second-private@example.com".encode("utf-8") not in raw
    assert TEST_KEY.encode("utf-8") not in raw
    assert backup.backup_crypto.is_encrypted_bytes(raw)
    plaintext = backup.backup_crypto.decrypt_bytes(
        raw, backup.backup_crypto.key_bytes_from_text(TEST_KEY)
    )
    document = json.loads(plaintext.decode("utf-8"))
    backup_lib.verify_checksum(document)
    assert document["tables"] == sample_tables()
    assert site.requests
    assert site.requests[0]["path"] == "/owner?token=" + OWNER_TOKEN
    assert site.requests[0]["authorization"] == ""
    assert site.requests[1]["path"] == "/owner/export"
    assert site.requests[1]["authorization"] == "Bearer " + OWNER_TOKEN
    output = "\n".join(lines)
    assert OWNER_TOKEN not in output
    assert TEST_KEY not in output
    assert CUSTOMER_EMAIL not in output
    assert CUSTOMER_NAME not in output
    assert github.issues == []


def test_unreachable_site_fails_plainly_writes_nothing_and_opens_one_issue(
    services, tmp_path
):
    site, github = services
    site.stop()
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: site did not answer.")
    assert "Opened issue #1." in lines[0]
    assert not out_dir.exists()
    assert len(github.issues) == 1
    issue = github.issues[0]
    assert issue["title"] == "Scheduled store backup failed"
    assert issue["assignees"] == ["KingVacua"]
    assert "scheduled-store-backup" in issue["body"]
    assert OWNER_TOKEN not in issue["body"]
    assert CUSTOMER_EMAIL not in issue["body"]
    assert CUSTOMER_NAME not in issue["body"]


@pytest.mark.parametrize("where", ["page", "export"])
def test_login_or_permission_error_fails_plainly_and_writes_nothing(
    services, tmp_path, where
):
    site, github = services
    if where == "page":
        site.mode = "login"
    else:
        site.export_status = 403
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: owner login or permission was refused.")
    assert not out_dir.exists()
    assert len(github.issues) == 1


@pytest.mark.parametrize(
    "kind",
    ["malformed", "wrong_version", "missing_table", "count_mismatch"],
)
def test_incomplete_export_fails_plainly_and_writes_nothing(
    services, tmp_path, kind
):
    site, github = services
    document = sample_document()
    if kind == "malformed":
        site.export_text = '{"schema_version": 1, "tables":'
    elif kind == "wrong_version":
        document["schema_version"] = 2
        site.export_text = json.dumps(document)
    elif kind == "missing_table":
        document["tables"].pop("service_requests")
        site.export_text = json.dumps(document)
    else:
        document["tables"]["waitlist"] = document["tables"]["waitlist"][:1]
        document["checksum"] = backup_lib.document_checksum(
            document["schema_version"],
            document["created_at"],
            document["tables"],
        )
        site.export_text = json.dumps(document)
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: export is incomplete.")
    assert not out_dir.exists()
    assert len(github.issues) == 1


def test_checksum_mismatch_fails_plainly_and_writes_nothing(services, tmp_path):
    site, github = services
    document = sample_document()
    document["tables"]["waitlist"][0]["email"] = "changed-private@example.com"
    site.export_text = json.dumps(document)
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: backup checksum does not match.")
    assert not out_dir.exists()
    assert "changed-private@example.com" not in lines[0]
    assert len(github.issues) == 1


def test_second_failure_comments_then_good_run_closes_the_issue(services, tmp_path):
    site, github = services
    out_dir = tmp_path / "store-backup"
    env = env_for(site, github)
    context = ssl._create_unverified_context()
    first = []
    assert backup.run(
        env=env,
        out_dir=str(out_dir),
        out=first.append,
        now=lambda: FIXED_TIME,
        ssl_context=context,
    ) == 0, first

    site.export_text = "{}"
    failed = []
    status = backup.run(
        env=env,
        out_dir=str(out_dir),
        out=failed.append,
        now=lambda: FIXED_TIME,
        ssl_context=context,
    )
    assert status == 1, failed
    assert "Opened issue #1." in failed[0]
    assert len(github.issues) == 1

    again = []
    status = backup.run(
        env=env,
        out_dir=str(out_dir),
        out=again.append,
        now=lambda: datetime(2026, 12, 20, 10, 17, tzinfo=timezone.utc),
        ssl_context=context,
    )
    assert status == 1, again
    assert "Commented on issue #1." in again[0]
    assert len(github.issues) == 1
    assert len(github.comments) == 1

    site.export_text = json.dumps(sample_document(), indent=2) + "\n"
    good = []
    status = backup.run(
        env=env,
        out_dir=str(out_dir),
        out=good.append,
        now=lambda: datetime(2026, 12, 21, 10, 17, tzinfo=timezone.utc),
        ssl_context=context,
    )
    assert status == 0, good
    assert len(good) == 1, good
    assert "Backed up 3 rows" in good[0]
    assert "Closed issue #1." in good[0]
    assert github.issues[0]["state"] == "closed"
    assert len(github.comments) == 2
    close_note = github.comments[-1]["body"]
    assert "\n" not in close_note
    assert "Scheduled store backup passed" in close_note
    assert "3 rows" in close_note
    assert (out_dir / "vacua-store-backup-2026-12-21.json.enc").is_file()


def test_http_base_url_is_refused_before_any_network_call(services, tmp_path):
    site, github = services
    env = env_for(site, github)
    env["VACUA_BASE_URL"] = "http://127.0.0.1:%d" % site.port
    lines = []

    status = backup.run(
        env=env,
        out_dir=str(tmp_path / "store-backup"),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert lines == [
        "Error: VACUA_BASE_URL must start with https://. No backup was made."
    ]
    assert site.requests == []
    assert github.requests == []
    assert not (tmp_path / "store-backup").exists()


def test_missing_settings_name_the_setting_without_echo(tmp_path):
    lines = []
    status = backup.run(
        env={"VACUA_BASE_URL": "https://example.com"},
        out_dir=str(tmp_path / "store-backup"),
        out=lines.append,
        now=lambda: FIXED_TIME,
    )
    assert status == 1, lines
    assert lines == [
        "Error: VACUA_OWNER_TOKEN is not set. No backup was made."
    ]
    assert not (tmp_path / "store-backup").exists()

    lines = []
    status = backup.run(
        env={"VACUA_BASE_URL": "https://example.com", "VACUA_OWNER_TOKEN": "x" * 40},
        out_dir="",
        out=lines.append,
        now=lambda: FIXED_TIME,
    )
    assert status == 1, lines
    assert lines == [
        "Error: backup folder is not set. No backup was made."
    ]

    target_dir = tmp_path / "store-backup"
    lines = []
    status = backup.run(
        env={"VACUA_BASE_URL": "https://example.com", "VACUA_OWNER_TOKEN": "x" * 40},
        out_dir=str(target_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
    )
    assert status == 1, lines
    assert lines == ["Error: VACUA_BACKUP_KEY is not set. No backup was made."]
    assert not target_dir.exists()

    for bad_key in ("short", "!" * 43, TEST_KEY + "x", 123):
        lines = []
        status = backup.run(
            env={
                "VACUA_BASE_URL": "https://example.com",
                "VACUA_OWNER_TOKEN": "x" * 40,
                "VACUA_BACKUP_KEY": bad_key,
            },
            out_dir=str(target_dir),
            out=lines.append,
            now=lambda: FIXED_TIME,
        )
        assert status == 1, lines
        assert lines == ["Error: VACUA_BACKUP_KEY is not valid. No backup was made."]
        assert str(bad_key) not in lines[0]
        assert not target_dir.exists()


def test_bad_arguments_print_one_plain_error_line():
    answer = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--bogus",
            "SECRET-arg-value",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert answer.returncode == 1, answer.stdout + answer.stderr
    assert answer.stderr == ""
    lines = answer.stdout.strip().splitlines()
    assert lines == ["Error: bad arguments."]
    assert "SECRET-arg-value" not in answer.stdout


@pytest.fixture
def owner_site(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "https://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    from app import main, store

    monkeypatch.setattr(main, "_owner_customers", lambda: ([], False))
    store.ensure_table()
    with sqlite3.connect(db_path) as conn:
        for index in range(105):
            conn.execute(
                "insert into waitlist (email, source, created_at, confirmed_at)"
                " values (?, 'landing', ?, ?)",
                (
                    "reader-%03d@example.com" % index,
                    "2026-12-%02dT09:00:00+00:00" % (1 + index % 18),
                    "2026-12-%02dT09:01:00+00:00" % (1 + index % 18)
                    if index % 2 == 0
                    else None,
                ),
            )
            conn.execute(
                "insert into service_requests (name, email, repository, note, created_at)"
                " values (?, ?, ?, ?, ?)",
                (
                    "Reader %03d" % index,
                    "request-%03d@example.com" % index,
                    "https://example.org/acme/app-%03d" % index,
                    "Note %03d" % index,
                    "2026-12-%02dT09:02:00+00:00" % (1 + index % 18),
                ),
            )
    from fastapi.testclient import TestClient

    with TestClient(main.app, base_url="https://testserver") as client:
        yield client, db_path


def test_owner_export_needs_auth_and_returns_full_verified_backup(owner_site):
    client, _db_path = owner_site
    unknown = client.get("/no-such-page")
    for headers in (
        {},
        {"Authorization": "Bearer wrong-token"},
        {"Authorization": "Basic " + OWNER_TOKEN},
    ):
        answer = client.get("/owner/export", headers=headers)
        assert answer.status_code == 404
        assert re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', answer.text) == re.sub(r'nonce=\"[^\"]*\"', 'nonce=\"\"', unknown.text)
        assert answer.headers["cache-control"] == "no-store"
        assert "noindex" in answer.headers.get("x-robots-tag", "").lower()

    page = client.get("/owner", params={"token": OWNER_TOKEN})
    assert page.status_code == 200
    assert "Waitlist signups (105)" in page.text
    assert "Service requests (105)" in page.text

    export = client.get(
        "/owner/export", headers={"Authorization": "Bearer " + OWNER_TOKEN}
    )
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("application/json")
    assert export.headers["cache-control"] == "no-store"
    assert "noindex" in export.headers.get("x-robots-tag", "").lower()
    assert "set-cookie" not in export.headers
    document = json.loads(export.text)
    backup_lib.verify_checksum(document)
    assert set(document["tables"]) == set(backup_lib.BACKUP_TABLES)
    assert len(document["tables"]["waitlist"]) == 105
    assert len(document["tables"]["service_requests"]) == 105
    assert "leave_tokens" not in document["tables"]
    waitlist_keys = set(document["tables"]["waitlist"][0])
    assert "token_hash" not in waitlist_keys
    assert "token_expires_at" not in waitlist_keys
    assert "token_sent_at" not in waitlist_keys
    raw = export.text
    assert OWNER_TOKEN not in raw
    assert "reader-000@example.com" in raw


def test_owner_export_failure_is_plain_and_keeps_secrets_out(
    owner_site, monkeypatch
):
    from app import main

    client, _db_path = owner_site
    secret = "SECRET-database-path-canary"

    def broken():
        raise RuntimeError(secret)

    monkeypatch.setattr(main.backup_lib, "read_tables", broken)
    answer = client.get(
        "/owner/export", headers={"Authorization": "Bearer " + OWNER_TOKEN}
    )
    assert answer.status_code == 503
    assert answer.text == "Export is not available.\n"
    assert secret not in answer.text
    assert OWNER_TOKEN not in answer.text


def test_workflow_lint():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    assert triggers["schedule"] == [{"cron": "17 10 * * *"}]

    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"] == "store-backup-${{ github.ref }}"
    assert workflow["concurrency"]["cancel-in-progress"] == "false"

    jobs = workflow["jobs"]
    assert list(jobs) == ["backup"]
    job = jobs["backup"]
    assert job["runs-on"].strip()
    assert int(job["timeout-minutes"]) == 10
    assert job["permissions"] == {
        "contents": "read",
        "issues": "write",
    }
    steps = job["steps"]
    uses = [step["uses"] for step in steps if "uses" in step]
    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action
    checkout = next(
        step for step in steps if step.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout.get("with", {}).get("persist-credentials") == "false"
    gate = next(
        step for step in steps if "scripts/launch_gate.py" in step.get("run", "")
    )
    assert gate["env"]["VACUA_BACKUP_KEY"] == "${{ secrets.VACUA_BACKUP_KEY }}"
    run_steps = [step for step in steps if "run" in step]
    assert any(
        "python scripts/scheduled_backup.py" in step["run"]
        and step.get("env", {}).get("VACUA_BASE_URL") == "${{ vars.VACUA_BASE_URL }}"
        and step.get("env", {}).get("VACUA_OWNER_TOKEN")
        == "${{ secrets.VACUA_OWNER_TOKEN }}"
        and step.get("env", {}).get("VACUA_BACKUP_KEY")
        == "${{ secrets.VACUA_BACKUP_KEY }}"
        and step.get("env", {}).get("GH_TOKEN") == "${{ github.token }}"
        and step.get("env", {}).get("GITHUB_REPOSITORY")
        == "${{ github.repository }}"
        and step.get("env", {}).get("GITHUB_API_URL") == "${{ github.api_url }}"
        for step in run_steps
    )
    upload = next(
        step
        for step in steps
        if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert upload["with"]["path"].endswith("/vacua-store-backup-*.json.enc")
    assert upload["with"]["retention-days"] == "14"
    assert upload["with"]["if-no-files-found"] == "error"


def test_docs_name_the_workflow_secrets_and_restore_rehearsal():
    audit = (ROOT / "docs" / "audits" / "scheduled-backup.md").read_text(
        encoding="utf-8"
    )
    operations = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    assert ".github/workflows/store-backup.yml" in operations
    assert "VACUA_BASE_URL" in operations
    assert "VACUA_OWNER_TOKEN" in operations
    assert "VACUA_BACKUP_KEY" in operations
    assert "Restore rehearsal" in operations
    assert "scripts/restore_store.py" in operations
    assert "Scheduled store backup failed" in audit
    assert "store-backup.yml" in audit
    assert "VACUA_BACKUP_KEY" in audit


def test_challenge_page_fails_plainly_and_writes_nothing(services, tmp_path):
    site, github = services
    site.challenge_mode = True
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: site answered a Cloudflare challenge page (HTTP 429).")
    assert not out_dir.exists()
    assert len(github.issues) == 1


def test_construction_page_fails_plainly_and_writes_nothing(services, tmp_path):
    site, github = services
    site.export_status = 503
    site.export_text = "Under construction.\n"
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: site is under construction (HTTP 503).")
    assert not out_dir.exists()
    assert len(github.issues) == 1


def test_timeout_fails_plainly_and_writes_nothing(services, tmp_path):
    site, github = services
    site.delay = 5
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        timeout=1,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL: site did not answer (timed out).")
    assert not out_dir.exists()
    assert len(github.issues) == 1


def test_good_export_still_saves_and_verifies(services, tmp_path):
    site, github = services
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 0, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Backed up 3 rows")
    target = out_dir / "vacua-store-backup-2026-12-19.json.enc"
    assert target.is_file()
    raw = target.read_bytes()
    plaintext = backup.backup_crypto.decrypt_bytes(
        raw, backup.backup_crypto.key_bytes_from_text(TEST_KEY)
    )
    document = json.loads(plaintext.decode("utf-8"))
    backup_lib.verify_checksum(document)
    assert document["tables"] == sample_tables()


def test_break_blocked_answer_is_not_counted_as_good_backup(monkeypatch, services, tmp_path):
    site, github = services
    monkeypatch.setattr(backup, "_fetch_https", lambda *args, **kwargs: b"blocked")
    out_dir = tmp_path / "store-backup"
    lines = []

    status = backup.run(
        env=env_for(site, github),
        out_dir=str(out_dir),
        out=lines.append,
        now=lambda: FIXED_TIME,
        ssl_context=ssl._create_unverified_context(),
    )

    assert status == 1, lines
    assert not out_dir.exists()
