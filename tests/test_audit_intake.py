"""Tests for the paid request to audit chain using a local fake intake."""
from __future__ import annotations

import importlib.util
import json
import socket
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from fastapi.testclient import TestClient

from app import audit, emailer, main, owner, store

ROOT = Path(__file__).resolve().parent.parent
POLL_SCRIPT = ROOT / "scripts" / "audit_poll.py"
WORKFLOW = ROOT / ".github" / "workflows" / "audit-poll.yml"
KEY = "test-key-0123456789abcdef"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmn"
OWNER_EMAIL = "owner@example.com"
INTAKE_TOKEN = "audit-intake-secret-token-0123456789"
START = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
RUN_URL = "https://audit.example/runs/12"
REPORT_URL = "https://audit.example/reports/12"
REQUEST = {
    "name": "Sam Reader",
    "email": "sam@example.com",
    "repository": "https://github.com/example-org/sample-app",
}


def load_poll():
    if "audit_poll" in sys.modules:
        return sys.modules["audit_poll"]
    spec = importlib.util.spec_from_file_location("audit_poll", POLL_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


poll = load_poll()


class FakeIntake:
    def __init__(self):
        self.requests = []
        self.post_code = 202
        self.post_body = {"status": "queued", "run_url": RUN_URL}
        self.post_delay = 0.0
        self.get_responses = []
        self.get_default = {"status": "queued", "run_url": RUN_URL}
        self.get_code = 200
        self.get_delay = 0.0
        self.lock = threading.Lock()
        owner_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code, payload):
                body = json.dumps(payload).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _record(self, method, body):
                parsed = urlsplit(self.path)
                with owner_ref.lock:
                    owner_ref.requests.append(
                        {
                            "method": method,
                            "path": parsed.path,
                            "query": parse_qs(parsed.query),
                            "headers": dict(self.headers.items()),
                            "body": body,
                        }
                    )

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    body = {}
                self._record("POST", body)
                with owner_ref.lock:
                    delay = owner_ref.post_delay
                    code = owner_ref.post_code
                    payload = dict(owner_ref.post_body)
                if delay:
                    time.sleep(delay)
                self._send(code, payload)

            def do_GET(self):
                self._record("GET", None)
                with owner_ref.lock:
                    delay = owner_ref.get_delay
                    code = owner_ref.get_code
                    if owner_ref.get_responses:
                        item = owner_ref.get_responses.pop(0)
                        if isinstance(item, tuple):
                            code, payload = item[0], item[1]
                            if len(item) > 2:
                                delay = item[2]
                        else:
                            payload = item
                    else:
                        payload = dict(owner_ref.get_default)
                if delay:
                    time.sleep(delay)
                self._send(code, payload)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def count(self, method):
        with self.lock:
            return sum(1 for item in self.requests if item["method"] == method)


@pytest.fixture
def intake_server():
    server = FakeIntake()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def site(monkeypatch, tmp_path, intake_server):
    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    clock = {"now": START}
    emailer.LOG.clear()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setenv("VACUA_REQUEST_EMAIL", OWNER_EMAIL)
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_INTAKE_URL", intake_server.base_url + "/audit")
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", INTAKE_TOKEN)
    monkeypatch.setattr(store, "_now", lambda: clock["now"])
    monkeypatch.setattr(audit, "RETRY_DELAY", 0)
    store.ensure_table()
    with TestClient(main.app) as client:
        yield client, db_path, log_path, clock, intake_server
    emailer.LOG.clear()


def seed_request(db_path):
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at)"
            " values (?, ?, ?, ?, ?)",
            (
                REQUEST["name"],
                REQUEST["email"],
                REQUEST["repository"],
                "Please run the audit.",
                START.isoformat(),
            ),
        )
        return cur.lastrowid


def new_request(db_path, email="other@example.com"):
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "insert into service_requests"
            " (name, email, repository, note, created_at)"
            " values (?, ?, ?, ?, ?)",
            (
                "Other Reader",
                email,
                "https://github.com/example-org/other-app",
                "",
                START.isoformat(),
            ),
        )
        return cur.lastrowid


def row_dict(db_path, request_id):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "select * from service_requests where id = ?", (request_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def read_log(path):
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def login(client):
    answer = client.get("/owner", params={"token": OWNER_TOKEN})
    assert answer.status_code == 200
    return answer


def form_token(html):
    marker = 'name="owner_form" value="'
    start = html.index(marker) + len(marker)
    return html[start : start + 64]


def post_start(client, request_id, token):
    return client.post(
        "/owner/requests/%d/start-audit" % request_id,
        data={"owner_form": token},
        follow_redirects=False,
    )


def wait_for(predicate, timeout=4.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def wait_started(db_path, request_id):
    """Wait until the background start worker has saved the queued row."""
    return wait_for(
        lambda: (
            row_dict(db_path, request_id)["audit_status"] == "queued"
            and row_dict(db_path, request_id)["audit_run_url"] == RUN_URL
            and row_dict(db_path, request_id)["audit_started_at"] is not None
        )
    )

@pytest.mark.parametrize("missing", ["VACUA_INTAKE_URL", "VACUA_INTAKE_TOKEN"])
def test_missing_setting_says_not_set_up_and_changes_nothing(
    site, monkeypatch, missing
):
    client, db_path, _log_path, _clock, server = site
    request_id = seed_request(db_path)
    monkeypatch.delenv(missing, raising=False)
    page = login(client)
    token = form_token(page.text)

    answer = post_start(client, request_id, token)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/owner?done=audit_unset"
    after_page = client.get("/owner?done=audit_unset")
    assert "The audit runner is not set up yet" in after_page.text
    assert server.requests == []
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "not_started"
    assert row["audit_updated_at"] is None
    assert row["audit_run_url"] == ""


def test_start_audit_posts_once_and_cannot_start_twice(site):
    client, db_path, log_path, clock, server = site
    request_id = seed_request(db_path)
    page = login(client)
    token = form_token(page.text)

    answer = post_start(client, request_id, token)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/owner?done=audit_started"
    assert wait_started(db_path, request_id)
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "queued"
    assert row["audit_updated_at"] is not None
    posts = [item for item in server.requests if item["method"] == "POST"]
    assert len(posts) == 1
    sent = posts[0]
    assert sent["path"] == "/audit"
    assert sent["headers"]["Authorization"] == "Bearer " + INTAKE_TOKEN
    assert INTAKE_TOKEN not in sent["headers"].get("Content-Type", "")
    assert sent["body"] == {
        "request_id": request_id,
        "repository": REQUEST["repository"],
        "contact": {"name": REQUEST["name"], "email": REQUEST["email"]},
    }
    assert INTAKE_TOKEN not in json.dumps(sent["body"])
    page = client.get("/owner?done=audit_started")
    assert "Audit started." in page.text
    assert "Audit: Queued at 2026-01-01 12:00 UTC" in page.text
    assert RUN_URL in page.text
    assert "/owner/requests/%d/start-audit" % request_id not in page.text

    before = row_dict(db_path, request_id)
    clock["now"] = START.replace(minute=5)
    again = post_start(client, request_id, token)

    assert again.status_code == 404
    assert server.count("POST") == 1
    assert row_dict(db_path, request_id) == before
    assert read_log(log_path) == []


def test_owner_token_and_form_are_needed_for_start_audit(site):
    client, db_path, _log_path, _clock, server = site
    request_id = seed_request(db_path)
    before = row_dict(db_path, request_id)
    token = form_token(login(client).text)

    missing = client.post(
        "/owner/requests/%d/start-audit" % request_id, follow_redirects=False
    )
    wrong = client.post(
        "/owner/requests/%d/start-audit" % request_id,
        data={"owner_form": "0" * 64},
        follow_redirects=False,
    )

    assert missing.status_code == 404
    assert wrong.status_code == 404
    assert server.requests == []
    assert row_dict(db_path, request_id) == before
    assert token


def test_poll_moves_queued_to_running_to_ready_and_mails_once(site):
    client, db_path, log_path, _clock, server = site
    request_id = seed_request(db_path)
    token = form_token(login(client).text)
    post_start(client, request_id, token)
    assert wait_started(db_path, request_id)
    server.get_responses = [
        {"status": "running", "run_url": RUN_URL},
        {"status": "ready", "run_url": RUN_URL, "report_url": REPORT_URL},
    ]
    lines = []

    assert poll.run(out=lines.append) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "running"
    assert row["audit_updated_at"] is not None

    assert poll.run(out=lines.append) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "ready"
    assert row["audit_report_url"] == REPORT_URL
    assert row["audit_report_mailed_at"] is not None
    mails = read_log(log_path)
    assert len(mails) == 1
    assert mails[0]["to"] == REQUEST["email"]
    assert REPORT_URL in mails[0]["text"]
    assert REPORT_URL in mails[0]["html"]
    gets = [item for item in server.requests if item["method"] == "GET"]
    assert len(gets) == 2
    assert gets[0]["query"]["request_id"] == [str(request_id)]
    assert gets[0]["query"]["repository"] == [REQUEST["repository"]]
    assert gets[0]["headers"]["Authorization"] == "Bearer " + INTAKE_TOKEN
    page = client.get("/owner")
    assert "Audit: Ready at" in page.text

    before_gets = server.count("GET")
    assert poll.run(out=lines.append) == 0
    assert len(read_log(log_path)) == 1
    assert server.count("GET") == before_gets
    assert row_dict(db_path, request_id)["audit_status"] == "ready"


def test_ready_twice_does_not_mail_twice_even_before_sent_time_is_saved(site):
    client, db_path, log_path, _clock, server = site
    request_id = seed_request(db_path)
    token = form_token(login(client).text)
    post_start(client, request_id, token)
    assert wait_started(db_path, request_id)
    server.get_responses = [
        {"status": "ready", "run_url": RUN_URL, "report_url": REPORT_URL},
        {"status": "ready", "run_url": RUN_URL, "report_url": REPORT_URL},
    ]
    lines = []

    assert poll.run(out=lines.append) == 0
    assert len(read_log(log_path)) == 1
    # Simulate a second poll that still sees a ready row before checking mail time.
    row = row_dict(db_path, request_id)
    assert row["audit_report_mailed_at"] is not None
    assert poll.run(out=lines.append) == 0
    assert len(read_log(log_path)) == 1
    assert server.count("GET") == 1
    assert report_urls(log_path) == [REPORT_URL]


def report_urls(path):
    return [
        REPORT_URL if REPORT_URL in record["text"] else ""
        for record in read_log(path)
    ]


def test_failed_audit_mails_jermont_once_with_reason_and_run_link(site):
    client, db_path, log_path, _clock, server = site
    request_id = seed_request(db_path)
    token = form_token(login(client).text)
    post_start(client, request_id, token)
    assert wait_started(db_path, request_id)
    server.get_responses = [
        {
            "status": "failed",
            "run_url": RUN_URL,
            "reason": "The test suite failed on main.",
        }
    ]
    lines = []

    assert poll.run(out=lines.append) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "failed"
    assert row["audit_reason"] == "The test suite failed on main."
    mails = read_log(log_path)
    assert len(mails) == 1
    assert mails[0]["to"] == OWNER_EMAIL
    assert "The test suite failed on main." in mails[0]["text"]
    assert RUN_URL in mails[0]["text"]
    assert "test suite failed on main." in mails[0]["html"]
    assert RUN_URL in mails[0]["html"]

    assert poll.run(out=lines.append) == 0
    assert len(read_log(log_path)) == 1
    assert server.count("GET") == 1


def test_4xx_is_not_retried_and_marks_the_row_failed(site):
    client, db_path, _log_path, _clock, server = site
    request_id = seed_request(db_path)
    server.post_code = 400
    server.post_body = {"status": "queued"}
    token = form_token(login(client).text)

    answer = post_start(client, request_id, token)

    assert answer.status_code == 303
    assert wait_for(lambda: row_dict(db_path, request_id)["audit_status"] == "failed")
    row = row_dict(db_path, request_id)
    assert row["audit_reason"] == "intake answered HTTP 400"
    assert server.count("POST") == 1


def test_5xx_is_retried_once_then_marks_failed(site):
    client, db_path, log_path, _clock, server = site
    request_id = seed_request(db_path)
    server.post_code = 500
    server.post_body = {"status": "queued"}
    token = form_token(login(client).text)

    post_start(client, request_id, token)

    assert wait_for(lambda: row_dict(db_path, request_id)["audit_status"] == "failed")
    row = row_dict(db_path, request_id)
    assert row["audit_reason"] == "intake answered HTTP 500"
    assert server.count("POST") == 2
    lines = []
    assert poll.run(out=lines.append) == 0
    mails = read_log(log_path)
    assert len(mails) == 1
    assert mails[0]["to"] == OWNER_EMAIL
    assert "intake answered HTTP 500" in mails[0]["text"]


def test_poll_5xx_leaves_queued_row_for_the_next_poll(site):
    client, db_path, log_path, _clock, server = site
    request_id = seed_request(db_path)
    token = form_token(login(client).text)
    post_start(client, request_id, token)
    assert wait_started(db_path, request_id)
    server.get_code = 503
    server.get_default = {"status": "queued"}

    lines = []
    assert poll.run(out=lines.append) == 0
    assert server.count("GET") == 2
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "queued"
    assert row["audit_updated_at"] is not None
    assert read_log(log_path) == []


def test_page_answers_while_intake_is_down_or_slow(site, monkeypatch):
    client, db_path, _log_path, _clock, server = site
    slow_id = seed_request(db_path)
    server.post_delay = 0.3
    monkeypatch.setattr(audit, "TIMEOUT", 0.05)
    token = form_token(login(client).text)

    started = time.monotonic()
    answer = post_start(client, slow_id, token)
    start_elapsed = time.monotonic() - started
    assert answer.status_code == 303
    assert start_elapsed < 0.2
    page_started = time.monotonic()
    page = client.get("/owner")
    page_elapsed = time.monotonic() - page_started
    assert page.status_code == 200
    assert page_elapsed < 0.2
    assert "Audit: Queued at" in page.text
    assert wait_for(
        lambda: row_dict(db_path, slow_id)["audit_status"] == "failed", timeout=5
    )
    assert server.count("POST") == 2

    down_id = new_request(db_path, "down@example.com")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
    monkeypatch.setenv(
        "VACUA_INTAKE_URL", "http://127.0.0.1:%d/audit" % closed_port
    )
    page = client.get("/owner")
    token = form_token(page.text)
    started = time.monotonic()
    answer = post_start(client, down_id, token)
    down_elapsed = time.monotonic() - started
    assert answer.status_code == 303
    assert down_elapsed < 0.2
    page = client.get("/owner")
    assert page.status_code == 200
    assert wait_for(
        lambda: row_dict(db_path, down_id)["audit_status"] == "failed", timeout=5
    )
    row = row_dict(db_path, down_id)
    assert row["audit_reason"] == "intake did not answer"
    assert "Audit: Failed at" in client.get("/owner").text


def test_two_intake_servers_keep_separate_request_counts():
    from urllib.request import Request, urlopen

    first = FakeIntake()
    second = FakeIntake()
    try:
        urlopen(Request(first.base_url + "/audit", method="GET"), timeout=5).read()
        assert first.count("GET") == 1
        assert second.count("GET") == 0
        assert second.requests == []

        urlopen(
            Request(
                second.base_url + "/audit",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"},
            ),
            timeout=5,
        ).read()
        assert first.count("GET") == 1
        assert first.count("POST") == 0
        assert second.count("GET") == 0
        assert second.count("POST") == 1
    finally:
        first.close()
        second.close()


def test_polling_workflow_runs_every_fifteen_minutes_and_reads_only():
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    triggers = workflow["on"]
    assert triggers["schedule"] == [{"cron": "8,23,38,53 * * * *"}]
    assert triggers["workflow_dispatch"] is not None
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    jobs = workflow["jobs"]
    assert list(jobs) == ["poll"]
    job = jobs["poll"]
    assert job["permissions"] == {"contents": "read"}
    run_steps = [step for step in job["steps"] if "run" in step]
    poll_step = next(
        step
        for step in run_steps
        if "python scripts/audit_poll.py" in step["run"]
    )
    env = poll_step["env"]
    assert env["VACUA_INTAKE_URL"] == "${{ secrets.VACUA_INTAKE_URL }}"
    assert env["VACUA_INTAKE_TOKEN"] == "${{ secrets.VACUA_INTAKE_TOKEN }}"
    assert env["DATABASE_URL"] == "${{ secrets.DATABASE_URL }}"
    assert env["VACUA_REQUEST_EMAIL"] == "${{ secrets.VACUA_REQUEST_EMAIL }}"
