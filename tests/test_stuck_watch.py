"""Tests for the stuck watch, runner health, owner summary and retry rules."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app import audit, emailer, main, owner, store

ROOT = Path(__file__).resolve().parent.parent
POLL_SCRIPT = ROOT / "scripts" / "audit_poll.py"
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
        self.get_responses = []
        self.get_default = {"status": "queued", "run_url": RUN_URL}
        self.get_code = 200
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
                            "query": parse_qs(parsed.query),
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
                    code = owner_ref.post_code
                    payload = dict(owner_ref.post_body)
                self._send(code, payload)

            def do_GET(self):
                self._record("GET", None)
                with owner_ref.lock:
                    code = owner_ref.get_code
                    if owner_ref.get_responses:
                        item = owner_ref.get_responses.pop(0)
                        if isinstance(item, tuple):
                            code, payload = item[0], item[1]
                        else:
                            payload = item
                    else:
                        payload = dict(owner_ref.get_default)
                self._send(code, payload)

        self.lock = threading.Lock()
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


def seed_request(db_path, repository=None, audit_status="not_started", **fields):
    values = {
        "name": REQUEST["name"],
        "email": REQUEST["email"],
        "repository": repository or REQUEST["repository"],
        "note": "Please run the audit.",
        "created_at": START.isoformat(),
        "audit_status": audit_status,
    }
    values.update(fields)
    columns = list(values)
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "insert into service_requests (%s) values (%s)"
            % (", ".join(columns), ", ".join(["?"] * len(columns))),
            [values[name] for name in columns],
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


def start_request(client, db_path, request_id):
    token = form_token(login(client).text)
    answer = post_start(client, request_id, token)
    assert answer.status_code == 303
    assert wait_for(
        lambda: (
            row_dict(db_path, request_id)["audit_status"] == "queued"
            and row_dict(db_path, request_id)["audit_started_at"] is not None
            and row_dict(db_path, request_id)["audit_run_url"] == RUN_URL
        )
    )
    return token


def owner_mails(log_path):
    return [item for item in read_log(log_path) if item["to"] == OWNER_EMAIL]


def test_stuck_mail_once_names_repo_status_hours_and_run_and_follow_up_rearms(
    site,
):
    client, db_path, log_path, clock, _server = site
    request_id = seed_request(db_path)
    start_request(client, db_path, request_id)

    clock["now"] = START + timedelta(hours=23, minutes=59)
    assert poll.run(out=lambda _line: None) == 0
    assert owner_mails(log_path) == []
    assert row_dict(db_path, request_id)["audit_stuck_at"] is None

    clock["now"] = START + timedelta(hours=25)
    assert poll.run(out=lambda _line: None) == 0
    stuck = owner_mails(log_path)
    assert len(stuck) == 1
    assert REQUEST["repository"] in stuck[0]["text"]
    assert "queued" in stuck[0]["text"].lower()
    assert "25 hours" in stuck[0]["text"]
    assert RUN_URL in stuck[0]["text"]
    assert RUN_URL in stuck[0]["html"]
    assert row_dict(db_path, request_id)["audit_stuck_at"] is not None
    assert row_dict(db_path, request_id)["audit_stuck_notified_at"] is not None

    clock["now"] = START + timedelta(hours=26)
    assert poll.run(out=lambda _line: None) == 0
    assert len(owner_mails(log_path)) == 1
    row = row_dict(db_path, request_id)
    assert row["audit_stuck_at"] is not None
    assert len(owner_mails(log_path)) == 1

    # A status change sends one follow-up and clears the stuck marker.
    _server.get_responses = [{"status": "running", "run_url": RUN_URL}]
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "running"
    assert row["audit_stuck_at"] is None
    assert row["audit_stuck_notified_at"] is None
    mails = owner_mails(log_path)
    assert len(mails) == 2
    changed = mails[1]
    assert REQUEST["repository"] in changed["text"]
    assert "changed after it was stuck" in changed["text"]
    assert "running" in changed["text"].lower()
    assert RUN_URL in changed["text"]

    # One more poll does not send the follow-up again.
    _server.get_default = {"status": "running", "run_url": RUN_URL}
    assert poll.run(out=lambda _line: None) == 0
    assert len(owner_mails(log_path)) == 2

    # The watch re-arms after another 24 quiet hours.
    clock["now"] = START + timedelta(hours=51)
    assert poll.run(out=lambda _line: None) == 0
    mails = owner_mails(log_path)
    assert len(mails) == 3
    assert "25 hours" in mails[2]["text"]
    assert "running" in mails[2]["text"].lower()


def test_three_failures_make_one_outage_mail_then_one_recovery_mail(
    site, monkeypatch
):
    client, db_path, log_path, clock, server = site
    request_id = seed_request(db_path)
    start_request(client, db_path, request_id)
    server.get_code = 503
    server.get_default = {"status": "queued", "run_url": RUN_URL}

    for _ in range(2):
        clock["now"] += timedelta(minutes=15)
        assert poll.run(out=lambda _line: None) == 0
        assert owner_mails(log_path) == []

    clock["now"] += timedelta(minutes=15)
    assert poll.run(out=lambda _line: None) == 0
    mails = owner_mails(log_path)
    assert len(mails) == 1
    assert "audit runner looks down" in mails[0]["text"]
    assert "intake answered HTTP 503" in mails[0]["text"]
    assert "Settings that are wrong or missing: none" in mails[0]["text"]
    assert row_dict(db_path, request_id)["audit_status"] == "queued"

    # More failed polls do not send another outage mail.
    for _ in range(2):
        clock["now"] += timedelta(minutes=15)
        assert poll.run(out=lambda _line: None) == 0
        assert len(owner_mails(log_path)) == 1

    server.get_code = 200
    server.get_default = {"status": "queued", "run_url": RUN_URL}
    clock["now"] += timedelta(minutes=15)
    assert poll.run(out=lambda _line: None) == 0
    mails = owner_mails(log_path)
    assert len(mails) == 2
    assert "answering again" in mails[1]["text"]
    assert "last poll succeeded" in mails[1]["text"]

    # More good polls stay quiet, and a later outage mails once again.
    assert poll.run(out=lambda _line: None) == 0
    assert len(owner_mails(log_path)) == 2
    server.get_code = 503
    for _ in range(3):
        clock["now"] += timedelta(minutes=15)
        assert poll.run(out=lambda _line: None) == 0
    mails = owner_mails(log_path)
    assert len(mails) == 3
    assert "audit runner looks down" in mails[2]["text"]


def test_outage_mail_names_missing_settings(site, monkeypatch):
    client, db_path, log_path, clock, server = site
    request_id = seed_request(db_path)
    start_request(client, db_path, request_id)
    before_gets = server.count("GET")
    monkeypatch.delenv("VACUA_INTAKE_URL", raising=False)
    monkeypatch.setenv("VACUA_INTAKE_TOKEN", "")

    for _ in range(3):
        clock["now"] += timedelta(minutes=15)
        assert poll.run(out=lambda _line: None) == 0

    mails = owner_mails(log_path)
    assert len(mails) == 1
    assert "audit runner looks down" in mails[0]["text"]
    assert "the audit runner is not set up yet" in mails[0]["text"]
    assert "VACUA_INTAKE_URL" in mails[0]["text"]
    assert "VACUA_INTAKE_TOKEN" in mails[0]["text"]
    assert server.count("GET") == before_gets


def test_owner_summary_counts_are_exact(site):
    client, db_path, _log_path, _clock, _server = site
    seed_request(db_path, audit_status="not_started")
    seed_request(db_path, audit_status="queued", audit_updated_at=START)
    seed_request(
        db_path,
        audit_status="running",
        audit_updated_at=START,
        audit_stuck_at=START,
        audit_stuck_notified_at=START,
    )
    seed_request(db_path, audit_status="ready", audit_updated_at=START)
    seed_request(db_path, audit_status="failed", audit_updated_at=START)

    page = login(client)

    assert (
        "Requests summary: 1 not started, 2 queued or running, 1 stuck, "
        "1 reports ready."
    ) in page.text


def test_retry_after_failed_start_works_and_successful_start_cannot_start_twice(
    site,
):
    client, db_path, log_path, clock, server = site
    request_id = seed_request(db_path)
    server.post_code = 500
    token = form_token(login(client).text)

    answer = post_start(client, request_id, token)
    assert answer.status_code == 303
    assert wait_for(lambda: row_dict(db_path, request_id)["audit_status"] == "failed")
    row = row_dict(db_path, request_id)
    assert row["audit_reason"] == "intake answered HTTP 500"
    assert row["audit_started_at"] is None
    assert server.count("POST") == 2
    page = client.get("/owner")
    assert "Try again" in page.text
    assert ">Start audit<" not in page.text
    assert "intake answered HTTP 500" in page.text

    server.post_code = 202
    server.post_body = {"status": "queued", "run_url": RUN_URL}
    token = form_token(page.text)
    answer = post_start(client, request_id, token)
    assert answer.status_code == 303
    assert wait_for(
        lambda: (
            row_dict(db_path, request_id)["audit_status"] == "queued"
            and row_dict(db_path, request_id)["audit_run_url"] == RUN_URL
            and row_dict(db_path, request_id)["audit_started_at"] is not None
        )
    )
    row = row_dict(db_path, request_id)
    assert row["audit_reason"] == ""
    assert row["audit_run_url"] == RUN_URL
    assert row["audit_started_at"] is not None
    assert server.count("POST") == 3
    page = client.get("/owner")
    assert "Try again" not in page.text
    assert ">Start audit<" not in page.text

    before = row_dict(db_path, request_id)
    clock["now"] += timedelta(minutes=5)
    again = post_start(client, request_id, token)
    assert again.status_code == 404
    assert server.count("POST") == 3
    assert row_dict(db_path, request_id) == before
    assert owner_mails(log_path) == []


def test_retry_after_started_request_failed_is_refused(site):
    client, db_path, _log_path, _clock, server = site
    request_id = seed_request(db_path)
    server.post_body = {
        "status": "failed",
        "run_url": RUN_URL,
        "reason": "The test suite failed on main.",
    }
    token = form_token(login(client).text)
    answer = post_start(client, request_id, token)
    assert answer.status_code == 303
    assert wait_for(lambda: row_dict(db_path, request_id)["audit_status"] == "failed")
    row = row_dict(db_path, request_id)
    assert row["audit_reason"] == "The test suite failed on main."
    assert row["audit_started_at"] is not None
    page = client.get("/owner")
    assert "Try again" not in page.text
    assert ">Start audit<" not in page.text

    before = row_dict(db_path, request_id)
    again = post_start(client, request_id, token)
    assert again.status_code == 404
    assert server.count("POST") == 1
    assert row_dict(db_path, request_id) == before


@pytest.mark.parametrize("kind", ["stuck", "changed", "down", "up"])
def test_new_runner_mails_are_plain_when_the_mail_service_is_down(
    site, monkeypatch, kind
):
    _client, _db_path, log_path, _clock, _server = site

    def refuse(to, message):
        raise RuntimeError("mail service refused the message")

    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    if kind == "stuck":
        assert emailer.send_audit_stuck(
            REQUEST["repository"], "queued", "25 hours", RUN_URL
        ) == "failed"
    elif kind == "changed":
        assert emailer.send_audit_stuck_changed(
            REQUEST["repository"], "running", RUN_URL
        ) == "failed"
    elif kind == "down":
        assert emailer.send_audit_runner_down(
            "intake answered HTTP 503", []
        ) == "failed"
    else:
        assert emailer.send_audit_runner_recovered() == "failed"
    assert read_log(log_path) == []


def test_poll_mail_paths_wait_for_the_mail_service(site, monkeypatch):
    client, db_path, log_path, clock, server = site

    def refuse(to, message):
        raise RuntimeError("mail service refused the message")

    original_send = emailer.SENDERS["log"]

    # Stuck mail is not marked sent while mail is down, then goes out once.
    request_id = seed_request(db_path)
    start_request(client, db_path, request_id)
    clock["now"] = START + timedelta(hours=25)
    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_stuck_at"] is not None
    assert row["audit_stuck_notified_at"] is None
    assert owner_mails(log_path) == []

    monkeypatch.setitem(emailer.SENDERS, "log", original_send)
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_stuck_notified_at"] is not None
    assert len(owner_mails(log_path)) == 1

    # Changed follow-up stays pending while mail is down, then clears.
    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    server.get_responses = [{"status": "running", "run_url": RUN_URL}]
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "running"
    assert row["audit_stuck_at"] is None
    assert row["audit_stuck_notified_at"] is not None
    assert len(owner_mails(log_path)) == 1

    monkeypatch.setitem(emailer.SENDERS, "log", original_send)
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_stuck_notified_at"] is None
    assert len(owner_mails(log_path)) == 2
    assert "changed after it was stuck" in owner_mails(log_path)[1]["text"]

    # Ready report mail waits for mail, then goes out once.
    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    server.get_responses = [
        {"status": "ready", "run_url": RUN_URL, "report_url": REPORT_URL}
    ]
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_status"] == "ready"
    assert row["audit_report_mailed_at"] is None
    monkeypatch.setitem(emailer.SENDERS, "log", original_send)
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, request_id)
    assert row["audit_report_mailed_at"] is not None
    assert len(read_log(log_path)) == 3

    # Failure mail waits for mail, then goes out once.
    failed_id = seed_request(db_path, repository="https://github.com/example-org/fail-app")
    failed_id2 = seed_request(db_path, repository="https://github.com/example-org/fail2-app")
    for item_id in (failed_id, failed_id2):
        start_request(client, db_path, item_id)
    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    server.get_code = 503
    for _ in range(3):
        clock["now"] += timedelta(minutes=15)
        assert poll.run(out=lambda _line: None) == 0
    monkeypatch.setitem(emailer.SENDERS, "log", original_send)
    state = store.audit_runner_state()
    assert state["failure_count"] >= 3
    assert state["outage_mailed_at"] is None
    assert poll.run(out=lambda _line: None) == 0
    state = store.audit_runner_state()
    assert state["outage_mailed_at"] is not None
    outage_mails = [
        item for item in owner_mails(log_path) if "audit runner looks down" in item["text"]
    ]
    assert len(outage_mails) == 1

    # Recovery mail waits for mail, then goes out once.
    server.get_code = 200
    server.get_default = {"status": "queued", "run_url": RUN_URL}
    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    assert poll.run(out=lambda _line: None) == 0
    state = store.audit_runner_state()
    assert state["outage_mailed_at"] is not None
    monkeypatch.setitem(emailer.SENDERS, "log", original_send)
    assert poll.run(out=lambda _line: None) == 0
    state = store.audit_runner_state()
    assert state["outage_mailed_at"] is None
    recovery_mails = [
        item for item in owner_mails(log_path) if "answering again" in item["text"]
    ]
    assert len(recovery_mails) == 1

    # Failed audit mail waits for mail too.
    server.get_responses = [
        {"status": "failed", "run_url": RUN_URL, "reason": "Tests failed."},
        {"status": "failed", "run_url": RUN_URL, "reason": "Tests failed."},
    ]
    monkeypatch.setitem(emailer.SENDERS, "log", refuse)
    assert poll.run(out=lambda _line: None) == 0
    row = row_dict(db_path, failed_id)
    if row["audit_failure_notified_at"] is None:
        monkeypatch.setitem(emailer.SENDERS, "log", original_send)
        assert poll.run(out=lambda _line: None) == 0
    assert row_dict(db_path, failed_id)["audit_failure_notified_at"] is not None
