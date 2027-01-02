"""Tests for the closed site health check script and its workflow."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "site_health.py"
WORKFLOW = ROOT / ".github" / "workflows" / "site-health.yml"


def load_script():
    spec = importlib.util.spec_from_file_location("site_health", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


health = load_script()


class FakeServer:
    """One local server for the site and the GitHub issue API."""

    def __init__(self):
        self.health_status = 200
        self.health_body = "ok\n"
        self.route_status = {}
        self.route_body = {}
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
                        self._text(owner.health_status, owner.health_body)
                        return
                    if path in health.CLOSED_ROUTES:
                        status = owner.route_status.get(path, 503)
                        body = owner.route_body.get(path, "Under construction.\n")
                        self._text(status, body)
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


def test_healthy_closed_site_passes_with_one_exact_code_line_per_route(fake_server):
    lines = []
    status = health.run(
        env=env_for(fake_server),
        out=lines.append,
        sleep=lambda seconds: None,
        now=lambda: "2026-12-17T03:00:00Z",
    )

    assert status == 0, lines
    assert fake_server.issues == []
    route_lines = [line for line in lines if line.startswith(("PASS ", "FAIL "))]
    assert len(route_lines) == 1 + len(health.CLOSED_ROUTES)
    assert "PASS GET /healthz: HTTP 200 (wanted 200)" in lines[0]
    for path in health.CLOSED_ROUTES:
        assert any(
            line.startswith("PASS GET %s: HTTP 503 (wanted 503)" % path)
            for line in route_lines
        ), path


def test_healthz_200_stays_a_pass_while_closed_routes_answer_503(fake_server):
    lines = []
    status = health.run(
        env=env_for(fake_server),
        out=lines.append,
        sleep=lambda seconds: None,
    )

    assert status == 0, lines
    assert fake_server.health_status == 200
    assert any("PASS GET /healthz: HTTP 200" in line for line in lines)
    assert not any(line.startswith("FAIL ") for line in lines)
    assert fake_server.issues == []


def test_wrong_code_on_closed_route_fails_with_the_right_issue_title(fake_server):
    fake_server.route_status["/services"] = 500
    fake_server.route_body["/services"] = "Server error"
    lines = []
    status = health.run(
        env=env_for(fake_server),
        out=lines.append,
        sleep=lambda seconds: None,
        now=lambda: "2026-12-17T03:00:00Z",
    )

    assert status == 1, lines
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == "site health: /services answered HTTP 500 (wanted 503)"
    assert issue["assignees"] == ["KingVacua"]
    assert "Route: /services" in issue["body"]
    assert "Code got: HTTP 500" in issue["body"]
    assert "Code wanted: HTTP 503" in issue["body"]
    assert "Time: 2026-12-17T03:00:00Z" in issue["body"]
    assert any(
        line.startswith("FAIL GET /services: HTTP 500 (wanted 503)") for line in lines
    )


def test_healthz_503_fails_with_the_right_issue_title(fake_server):
    fake_server.health_status = 503
    fake_server.health_body = "not available\n"
    lines = []
    status = health.run(
        env=env_for(fake_server),
        out=lines.append,
        sleep=lambda seconds: None,
        now=lambda: "2026-12-17T03:00:00Z",
    )

    assert status == 1, lines
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == "site health: /healthz answered HTTP 503 (wanted 200)"
    assert "Route: /healthz" in issue["body"]
    assert "Code got: HTTP 503" in issue["body"]
    assert "Code wanted: HTTP 200" in issue["body"]


def test_second_failing_run_does_not_open_a_duplicate_issue(fake_server):
    fake_server.route_status["/services"] = 500
    env = env_for(fake_server)
    lines = []

    assert health.run(env=env, out=lines.append, sleep=lambda seconds: None) == 1
    assert health.run(env=env, out=lines.append, sleep=lambda seconds: None) == 1

    assert len(fake_server.issues) == 1
    assert fake_server.issues[0]["title"].startswith("site health: /services answered HTTP 500")
    assert any("already open" in line for line in lines), lines


def test_next_green_run_closes_the_open_issue(fake_server):
    fake_server.route_status["/services"] = 500
    env = env_for(fake_server)
    lines = []

    assert health.run(env=env, out=lines.append, sleep=lambda seconds: None) == 1
    assert len(fake_server.issues) == 1
    fake_server.route_status.pop("/services")
    status = health.run(
        env=env,
        out=lines.append,
        sleep=lambda seconds: None,
        now=lambda: "2026-12-17T03:15:00Z",
    )

    assert status == 0, lines
    assert fake_server.issues[0]["state"] == "closed"
    assert len(fake_server.comments) == 1
    comment = fake_server.comments[0]["body"]
    assert "\n" not in comment
    assert "2026-12-17T03:15:00Z" in comment
    assert "passed" in comment


def test_network_blip_is_retried_once_and_logged(fake_server):
    calls = []

    def flaky_fetch(base_url, path, timeout=10):
        calls.append(path)
        if path == "/healthz" and calls.count("/healthz") == 1:
            return None, "", 0.01, "no answer within 10 seconds"
        if path == "/healthz":
            return 200, "ok\n", 0.01, None
        return 503, "Under construction.\n", 0.01, None

    lines = []
    status = health.run(
        env=env_for(fake_server),
        out=lines.append,
        sleep=lambda seconds: None,
        fetch=flaky_fetch,
    )

    assert status == 0, lines
    assert calls.count("/healthz") == 2
    retry_lines = [line for line in lines if line.startswith("RETRY ")]
    assert len(retry_lines) == 1
    assert "/healthz" in retry_lines[0]
    assert fake_server.issues == []


def test_response_over_budget_fails_with_issue_title(fake_server):
    def slow_fetch(base_url, path, timeout=10):
        if path == "/healthz":
            return 200, "ok\n", 4.2, None
        return 503, "Under construction.\n", 0.01, None

    lines = []
    status = health.run(
        env=env_for(fake_server),
        out=lines.append,
        sleep=lambda seconds: None,
        fetch=slow_fetch,
        budget=3.0,
        now=lambda: "2026-12-17T03:00:00Z",
    )

    assert status == 1, lines
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == "site health: /healthz took 4.20s (budget 3.0s)"
    assert "Code got: HTTP 200" in issue["body"]
    assert "Code wanted: HTTP 200" in issue["body"]
    assert "Time: 2026-12-17T03:00:00Z" in issue["body"]


def test_closed_routes_leave_private_owner_page_out():
    assert "/owner" not in health.CLOSED_ROUTES
    assert "/services" in health.CLOSED_ROUTES


def test_workflow_runs_every_fifteen_minutes_with_issue_write_only():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)
    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["schedule"] == [{"cron": "6,21,36,51 * * * *"}]
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    jobs = workflow["jobs"]
    assert list(jobs) == ["health"]
    job = jobs["health"]
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    uses = [step["uses"] for step in job["steps"] if "uses" in step]
    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action
    checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout.get("with", {}).get("persist-credentials") == "false"
    runs = " ".join(step.get("run", "") for step in job["steps"])
    assert "python3 scripts/site_health.py" in runs
    gate = next(step for step in job["steps"] if step.get("id") == "launch_gate")
    assert gate["env"] == {"VACUA_BASE_URL": "${{ vars.VACUA_BASE_URL }}"}
    assert 'python3 scripts/launch_gate.py "site health"' in gate["run"]
    check_step = next(
        step for step in job["steps"] if "python3 scripts/site_health.py" in step.get("run", "")
    )
    assert check_step.get("if") == "steps.launch_gate.outputs.ready == 'true'"
