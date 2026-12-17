"""Tests for the live site watch script and its workflow."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "live_watch.py"
WORKFLOW = ROOT / ".github" / "workflows" / "live-watch.yml"


def load_watch():
    spec = importlib.util.spec_from_file_location("live_watch", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


watch = load_watch()


class FakeServer:
    """One local server for the site health path and the GitHub issue API."""

    def __init__(self):
        self.mode = "up"
        self.health_calls = 0
        self.requests = []
        self.issues = []
        self.comments = []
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

            def _text(self, status, text):
                body = text.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/plain")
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
                    owner.requests.append(("GET", self.path))
                    if path == "/healthz":
                        owner.health_calls += 1
                        mode = owner.mode
                        if mode == "slow":
                            time.sleep(0.3)
                            self._text(200, "ok")
                            return
                        if mode == "down":
                            self._text(503, "not available")
                            return
                        self._text(200, "ok")
                        return
                    if path == "/repos/KingVacua/vacua-site/issues":
                        open_items = [
                            {
                                "number": item["number"],
                                "title": item["title"],
                                "body": item["body"],
                                "assignees": item["assignees"],
                                "state": item["state"],
                            }
                            for item in owner.issues
                            if item["state"] == "open"
                        ]
                        self._json(200, open_items)
                        return
                self._json(404, {"message": "not found"})

            def do_POST(self):
                path = urlsplit(self.path).path
                payload = self._read_json()
                with owner.lock:
                    owner.requests.append(("POST", self.path))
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
                        owner.comments.append(
                            {"number": int(match.group(1)), "body": payload.get("body", "")}
                        )
                        self._json(
                            201,
                            {"id": len(owner.comments), "body": payload.get("body", "")},
                        )
                        return
                self._json(404, {"message": "not found"})

            def do_PATCH(self):
                path = urlsplit(self.path).path
                payload = self._read_json()
                with owner.lock:
                    owner.requests.append(("PATCH", self.path))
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


@pytest.fixture
def fake_server():
    server = FakeServer()
    try:
        yield server
    finally:
        server.close()


def env_for(server):
    return {
        "VACUA_BASE_URL": server.base_url,
        "GITHUB_REPOSITORY": "KingVacua/vacua-site",
        "GH_TOKEN": "test-token",
        "GITHUB_API_URL": server.base_url,
    }


def test_up_site_checks_twice_and_opens_no_issue(fake_server):
    fake_server.mode = "up"
    lines = []

    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
        launch_path=ROOT / "missing-launch.md",
    )

    assert status == 0, lines
    assert fake_server.health_calls == 2
    assert fake_server.issues == []
    assert "No open issue to close." in " ".join(lines)


def test_two_failed_checks_open_one_issue_with_time_address_and_status(fake_server):
    fake_server.mode = "down"
    lines = []

    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
        launch_path=ROOT / "missing-launch.md",
        now=lambda: "2026-12-17T03:00:00Z",
    )

    assert status == 0, lines
    assert fake_server.health_calls == 2
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == watch.ISSUE_TITLE
    assert issue["assignees"] == ["KingVacua"]
    assert "Time: 2026-12-17T03:00:00Z" in issue["body"]
    assert "Address: %s/healthz" % fake_server.base_url in issue["body"]
    assert "HTTP 503" in issue["body"]


def test_a_second_down_run_adds_no_new_issue(fake_server):
    fake_server.mode = "down"
    env = env_for(fake_server)
    lines = []

    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
        launch_path=ROOT / "missing-launch.md",
    ) == 0
    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
        launch_path=ROOT / "missing-launch.md",
    ) == 0

    assert len(fake_server.issues) == 1
    assert fake_server.health_calls == 4
    assert any("already open" in line for line in lines), lines


def test_one_bad_check_and_one_good_check_opens_no_issue(fake_server):
    env = env_for(fake_server)
    answers = [(False, "HTTP 503"), (True, "HTTP 200")]
    health_calls = []

    def health(base_url, timeout):
        health_calls.append((base_url, timeout))
        return answers.pop(0)

    lines = []
    status = watch.run(
        env=env,
        out=lines.append,
        sleep=lambda seconds: None,
        health=health,
        interval=30,
        launch_path=ROOT / "missing-launch.md",
    )

    assert status == 0, lines
    assert len(health_calls) == 2
    assert fake_server.issues == []


def test_up_again_closes_the_open_issue_with_a_one_line_note(fake_server):
    fake_server.mode = "down"
    env = env_for(fake_server)
    lines = []

    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
        launch_path=ROOT / "missing-launch.md",
    ) == 0
    assert len(fake_server.issues) == 1

    fake_server.mode = "up"
    status = watch.run(
        env=env,
        out=lines.append,
        interval=0,
        launch_path=ROOT / "missing-launch.md",
        now=lambda: "2026-12-17T03:15:00Z",
    )

    assert status == 0, lines
    assert fake_server.issues[0]["state"] == "closed"
    assert len(fake_server.comments) == 1
    comment = fake_server.comments[0]["body"]
    assert "\n" not in comment
    assert "2026-12-17T03:15:00Z" in comment
    assert "answered again" in comment


def test_no_address_set_makes_no_check_and_no_issue(fake_server, tmp_path):
    launch = tmp_path / "LAUNCH.md"
    launch.write_text("# Launch\n\nNo site address here.\n", encoding="utf-8")
    env = env_for(fake_server)
    env.pop("VACUA_BASE_URL")
    lines = []

    status = watch.run(
        env=env,
        out=lines.append,
        interval=0,
        launch_path=launch,
    )

    assert status == 0, lines
    assert lines == [
        "Site address is not set. No check was made and no issue was opened."
    ]
    assert fake_server.health_calls == 0
    assert fake_server.requests == []
    assert fake_server.issues == []


def test_launch_md_address_is_the_fallback_when_the_variable_is_empty(fake_server, tmp_path):
    fake_server.mode = "up"
    launch = tmp_path / "LAUNCH.md"
    launch.write_text(
        "6. Set the base address.\n"
        "   - Do: Paste `%s` into `VACUA_BASE_URL` in Render. Save.\n"
        % fake_server.base_url,
        encoding="utf-8",
    )
    env = env_for(fake_server)
    env.pop("VACUA_BASE_URL")
    lines = []

    status = watch.run(
        env=env,
        out=lines.append,
        interval=0,
        launch_path=launch,
    )

    assert status == 0, lines
    assert fake_server.health_calls == 2


def test_checks_are_thirty_seconds_apart_by_default():
    slept = []
    calls = []

    def health(base_url, timeout):
        calls.append((base_url, timeout))
        return True, "HTTP 200"

    lines = []
    status = watch.run(
        env={"VACUA_BASE_URL": "https://example.com"},
        out=lines.append,
        sleep=slept.append,
        health=health,
        launch_path=ROOT / "missing-launch.md",
    )

    assert status == 0, lines
    assert calls == [
        ("https://example.com", watch.TIMEOUT_SECONDS),
        ("https://example.com", watch.TIMEOUT_SECONDS),
    ]
    assert slept == [30]


def test_no_answer_within_the_timeout_is_reported_as_a_failure(fake_server):
    fake_server.mode = "slow"

    ok, status = watch.check_health(fake_server.base_url, timeout=0.05)

    assert ok is False
    assert status.startswith("no answer within ")


def test_real_launch_doc_has_the_fallback_address_and_the_watch_variable():
    text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8")

    assert watch.read_base_url(env={}, launch_path=ROOT / "LAUNCH.md") == (
        "https://vacua-site.onrender.com"
    )
    assert "VACUA_BASE_URL" in text
    assert ".github/workflows/live-watch.yml" in text


def test_workflow_lint():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    schedule = triggers["schedule"]
    assert schedule == [{"cron": "*/15 * * * *"}]

    assert workflow["permissions"] == {
        "contents": "read",
        "issues": "write",
    }
    assert workflow["concurrency"]["group"].strip()
    assert workflow["concurrency"]["cancel-in-progress"] == "false"

    jobs = workflow["jobs"]
    assert jobs
    for job in jobs.values():
        assert job["runs-on"].strip()
        assert int(job["timeout-minutes"]) > 0
        assert "permissions" not in job
        steps = job["steps"]
        uses = [step["uses"] for step in steps if "uses" in step]
        assert uses
        for action in uses:
            assert re.search(r"@[0-9a-f]{40}$", action), action
        checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
        assert checkout.get("with", {}).get("persist-credentials") == "false"
        run_steps = [step for step in steps if "run" in step]
        assert any(
            "python scripts/live_watch.py" in step["run"]
            and step.get("env", {}).get("VACUA_BASE_URL") == "${{ vars.VACUA_BASE_URL }}"
            and step.get("env", {}).get("GH_TOKEN") == "${{ github.token }}"
            and step.get("env", {}).get("GITHUB_REPOSITORY") == "${{ github.repository }}"
            for step in run_steps
        )
