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
        self.page_requests = []
        self.page_status = {}
        self.fail_once = set()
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
                    if path in watch.PUBLIC_PATHS:
                        owner.page_requests.append(path)
                        if path in owner.fail_once:
                            owner.fail_once.remove(path)
                            self._text(500, "broken page")
                            return
                        status = owner.page_status.get(path, 200)
                        self._text(status, "ok" if status == 200 else "broken page")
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
    )

    assert status == 0, lines
    assert fake_server.health_calls == 2
    assert fake_server.page_requests == list(watch.PUBLIC_PATHS)
    assert fake_server.issues == []
    assert "No open issue to close." in " ".join(lines)


def test_two_failed_checks_open_one_issue_with_time_address_and_status(fake_server):
    fake_server.mode = "down"
    lines = []

    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
        now=lambda: "2026-12-17T03:00:00Z",
    )

    assert status == 1, lines
    assert fake_server.health_calls == 2
    assert fake_server.page_requests == []
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == watch.ISSUE_TITLE
    assert issue["assignees"] == ["KingVacua"]
    assert "Time: 2026-12-17T03:00:00Z" in issue["body"]
    assert "Address: %s/healthz" % fake_server.base_url in issue["body"]
    assert "HTTP 503" in issue["body"]


def test_not_pointed_issue_says_plain_fix_and_is_not_a_page_failure(fake_server):
    lines = []
    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
        health=lambda base_url, timeout: (
            False,
            "no answer within 10 seconds",
        ),
        now=lambda: "2026-12-17T03:30:00Z",
    )

    assert status == 1, lines
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == watch.ISSUE_TITLE
    assert not issue["title"].startswith(watch.PAGE_ISSUE_PREFIX)
    body = issue["body"]
    assert "The domain is not pointed at the site yet, see docs/DNS.md." in body
    assert "public page" not in body.lower()
    assert "Site page did not answer" not in body


def test_a_second_down_run_adds_no_new_issue(fake_server):
    fake_server.mode = "down"
    env = env_for(fake_server)
    lines = []

    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
    ) == 1
    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
    ) == 1

    assert len(fake_server.issues) == 1
    assert fake_server.health_calls == 4
    assert any("already open" in line for line in lines), lines


def test_down_with_open_issue_keeps_red_path_and_existing_issue_line(fake_server):
    fake_server.mode = "down"
    fake_server.issues.append(
        {
            "number": 44,
            "title": watch.ISSUE_TITLE,
            "body": "open issue",
            "assignees": ["KingVacua"],
            "state": "open",
        }
    )
    lines = []

    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
    )

    assert status == 1, lines
    assert lines == ["Site did not answer twice. Issue already open: #44."]
    assert fake_server.health_calls == 2
    assert len(fake_server.issues) == 1
    assert fake_server.issues[0]["state"] == "open"
    assert fake_server.comments == []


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
    ) == 1
    assert len(fake_server.issues) == 1

    fake_server.mode = "up"
    status = watch.run(
        env=env,
        out=lines.append,
        interval=0,
        now=lambda: "2026-12-17T03:15:00Z",
    )

    assert status == 0, lines
    assert fake_server.issues[0]["state"] == "closed"
    assert len(fake_server.comments) == 1
    comment = fake_server.comments[0]["body"]
    assert "\n" not in comment
    assert "2026-12-17T03:15:00Z" in comment
    assert "answered again" in comment


def test_empty_address_waits_and_does_not_touch_issue_44(fake_server):
    fake_server.issues.append(
        {
            "number": 44,
            "title": watch.ISSUE_TITLE,
            "body": "open issue",
            "assignees": ["KingVacua"],
            "state": "open",
        }
    )
    env = env_for(fake_server)
    env.pop("VACUA_BASE_URL")
    lines = []

    status = watch.run(
        env=env,
        out=lines.append,
        interval=0,
    )

    assert status == 0, lines
    assert lines == ["Waiting: no site address yet."]
    assert fake_server.health_calls == 0
    assert fake_server.requests == []
    assert len(fake_server.issues) == 1
    assert fake_server.issues[0]["number"] == 44
    assert fake_server.issues[0]["state"] == "open"


def test_checks_are_thirty_seconds_apart_by_default():
    slept = []
    calls = []
    page_calls = []

    def health(base_url, timeout):
        calls.append((base_url, timeout))
        return True, "HTTP 200"

    def pages(base_url, path, timeout):
        page_calls.append((base_url, path, timeout))
        return True, "HTTP 200"

    class NoIssues:
        def open_issues(self, title=None, prefix=None):
            return []

    lines = []
    status = watch.run(
        env={"VACUA_BASE_URL": "https://example.com"},
        out=lines.append,
        sleep=slept.append,
        health=health,
        page_check=pages,
        github=NoIssues(),
    )

    assert status == 0, lines
    assert calls == [
        ("https://example.com", watch.TIMEOUT_SECONDS),
        ("https://example.com", watch.TIMEOUT_SECONDS),
    ]
    assert page_calls == [
        ("https://example.com", path, watch.TIMEOUT_SECONDS)
        for path in watch.PUBLIC_PATHS
    ]
    assert slept == [30]


def test_broken_page_opens_issue_naming_the_page(fake_server):
    fake_server.page_status["/services"] = 500
    lines = []

    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
        now=lambda: "2026-12-17T04:00:00Z",
    )

    assert status == 1, lines
    assert len(fake_server.issues) == 1
    issue = fake_server.issues[0]
    assert issue["title"] == "Site page did not answer: /services"
    assert issue["assignees"] == ["KingVacua"]
    assert "Time: 2026-12-17T04:00:00Z" in issue["body"]
    assert "Address: %s" % fake_server.base_url in issue["body"]
    assert "- /services: HTTP 500" in issue["body"]
    assert "docs/DNS.md" not in issue["body"]
    assert "public pages" in issue["body"]
    assert fake_server.page_requests.count("/services") == 2
    for path in watch.PUBLIC_PATHS:
        expected = 2 if path == "/services" else 1
        assert fake_server.page_requests.count(path) == expected, path


def test_broken_page_does_not_open_a_second_issue(fake_server):
    fake_server.page_status["/privacy"] = 503
    env = env_for(fake_server)
    lines = []

    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
    ) == 1
    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
    ) == 1

    assert len(fake_server.issues) == 1
    assert fake_server.issues[0]["title"] == "Site page did not answer: /privacy"
    assert fake_server.page_requests.count("/privacy") == 4
    assert any("already open" in line for line in lines), lines


def test_broken_page_recovers_and_closes_the_issue(fake_server):
    fake_server.page_status["/contact"] = 404
    env = env_for(fake_server)
    lines = []

    assert watch.run(
        env=env,
        out=lines.append,
        interval=0,
    ) == 1
    assert len(fake_server.issues) == 1
    assert fake_server.issues[0]["state"] == "open"

    fake_server.page_status.pop("/contact")
    status = watch.run(
        env=env,
        out=lines.append,
        interval=0,
        now=lambda: "2026-12-17T04:15:00Z",
    )

    assert status == 0, lines
    assert fake_server.issues[0]["state"] == "closed"
    assert len(fake_server.comments) == 1
    comment = fake_server.comments[0]["body"]
    assert "\n" not in comment
    assert "2026-12-17T04:15:00Z" in comment
    assert "public pages again" in comment


def test_a_single_page_failure_is_confirmed_before_it_opens_an_issue(fake_server):
    fake_server.fail_once.add("/novel")
    lines = []

    status = watch.run(
        env=env_for(fake_server),
        out=lines.append,
        interval=0,
    )

    assert status == 0, lines
    assert fake_server.page_requests.count("/novel") == 2
    assert fake_server.issues == []


def test_no_answer_within_the_timeout_is_reported_as_a_failure(fake_server):
    fake_server.mode = "slow"

    ok, status = watch.check_health(fake_server.base_url, timeout=0.05)

    assert ok is False
    assert status.startswith("no answer within ")


def test_watched_paths_are_real_public_routes(monkeypatch):
    for name, value in {
        "DATABASE_URL": "sqlite:///:memory:",
        "VACUA_SECRET_KEY": "test-key-0123456789abcdef",
        "VACUA_EMAIL_SENDER": "hello@example.com",
        "RESEND_API_KEY": "re_test",
    }.items():
        monkeypatch.setenv(name, value)
    from fastapi.testclient import TestClient
    from app import main

    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    client = TestClient(main.app)

    for path in watch.PUBLIC_PATHS:
        assert client.get(path).status_code == 200, path


def test_real_launch_doc_names_watch_variable_and_waiting_line():
    text = (ROOT / "LAUNCH.md").read_text(encoding="utf-8")

    assert watch.read_base_url(env={}) == ""
    assert "VACUA_BASE_URL" in text
    assert ".github/workflows/live-watch.yml" in text
    assert "Waiting: no site address yet." in text


def test_other_workflows_have_no_write_permissions():
    paths = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    assert paths
    issue_writers = {
        "site-health.yml",
        "live-watch.yml",
        "live-site-check.yml",
        "site-self-check.yml",
        "store-backup.yml",
        "launch-readiness.yml",
        "store-integrity.yml",
        "retention.yml",
        "cutover.yml",
    }
    heal_permissions = {
        "actions": "write",
        "contents": "write",
        "issues": "write",
    }
    fix_library_permissions = {
        "fix-library-stale.yml": {
            "contents": "read",
            "issues": "write",
        },
        "fix-library-sync.yml": {
            "contents": "write",
            "issues": "write",
            "pull-requests": "write",
        },
    }
    payment_link_permissions = {
        "contents": "write",
        "issues": "write",
    }
    for path in paths:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        permissions = data.get("permissions") or {}
        for name, level in permissions.items():
            assert level == "read", (path.name, name, level)
        for job_name, job in (data.get("jobs") or {}).items():
            job_permissions = job.get("permissions") or {}
            if path.name == "heal-schedules.yml" and job_name == "heal":
                assert job_permissions == heal_permissions, (
                    path.name,
                    job_name,
                    job_permissions,
                )
                continue
            if path.name == "heal-backstop.yml":
                assert job_name == "backstop", (path.name, job_name)
                assert job_permissions == {
                    "contents": "read",
                    "actions": "write",
                    "issues": "write",
                }, (
                    path.name,
                    job_name,
                    job_permissions,
                )
                continue
            if path.name in fix_library_permissions:
                assert job_permissions == fix_library_permissions[path.name], (
                    path.name,
                    job_name,
                    job_permissions,
                )
                continue
            if path.name == "payment-links-check.yml":
                assert job_permissions == payment_link_permissions, (
                    path.name,
                    job_name,
                    job_permissions,
                )
                continue
            for name, level in job_permissions.items():
                if name == "issues" and path.name in issue_writers:
                    assert level == "write", (path.name, name, level)
                else:
                    assert level == "read", (path.name, name, level)


def _cron_field_values(field: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for part in field.split(","):
        step = 1
        base = part
        if "/" in part:
            base, step_text = part.split("/", 1)
            step = int(step_text)
        if base == "*":
            start, end = low, high
        elif "-" in base:
            start_text, end_text = base.split("-", 1)
            start, end = int(start_text), int(end_text)
        else:
            start = int(base)
            end = high if "/" in part else start
        values.update(range(start, end + 1, step))
    return values


def test_scheduled_workflows_do_not_share_a_start_minute():
    scheduled = []
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        triggers = data.get("on") or {}
        for entry in triggers.get("schedule") or []:
            cron = str(entry.get("cron", "")).strip()
            fields = cron.split()
            assert len(fields) == 5, (path.name, cron)
            minutes = _cron_field_values(fields[0], 0, 59)
            hours = _cron_field_values(fields[1], 0, 23)
            starts = {(hour, minute) for hour in hours for minute in minutes}
            scheduled.append((path.name, cron, starts))
    # Exact shared start pairs kept on purpose. The work calls schedule is
    # required at minute 7 and 37 every hour, so it meets cutover at 00:07 and
    # 12:07 UTC and launch readiness at 15:37 UTC. No other shared start is ok.
    allowed_overlaps = {
        ("cutover.yml", "loop-calls.yml"): {(0, 7), (12, 7)},
        ("launch-readiness.yml", "loop-calls.yml"): {(15, 37)},
    }
    for index, first in enumerate(scheduled):
        for second in scheduled[index + 1 :]:
            if {first[0], second[0]} == {"live-site-check.yml", "live-watch.yml"}:
                continue
            key = tuple(sorted((first[0], second[0])))
            shared = sorted(first[2] & second[2] - allowed_overlaps.get(key, set()))
            assert not shared, (
                "%s (%s) and %s (%s) share start minute/hour pairs %s"
                % (first[0], first[1], second[0], second[1], shared)
            )


@pytest.mark.parametrize(
    "bad",
    [
        "example.com",
        "ftp://example.com",
        "https://example.com/watch?x=1",
        "https://example.com/#part",
        "https://user:pass@example.com",
        "https://example.com:notaport",
    ],
)
def test_invalid_base_url_fails_without_network(bad):
    calls = []
    lines = []

    status = watch.run(
        env={"VACUA_BASE_URL": bad},
        out=lines.append,
        sleep=lambda seconds: calls.append(("sleep", seconds)),
        health=lambda base_url, timeout: calls.append((base_url, timeout)),
    )

    assert status == 1, lines
    assert lines == [
        "Error: site address is not valid. No check was made and no issue was opened."
    ]
    assert calls == []


def test_failure_without_github_settings_returns_one():
    lines = []

    status = watch.run(
        env={"VACUA_BASE_URL": "https://example.com"},
        out=lines.append,
        sleep=lambda seconds: None,
        health=lambda base_url, timeout: (False, "HTTP 503"),
    )

    assert status == 1, lines
    assert "No GitHub issue settings were set." in lines[0]


def test_github_error_fails_with_plain_fail_line():
    class BrokenGitHub:
        def open_issues(self, title=None, prefix=None):
            raise watch.GitHubError("GitHub issue call answered HTTP 500")

    lines = []
    status = watch.run(
        env={"VACUA_BASE_URL": "https://example.com"},
        out=lines.append,
        sleep=lambda seconds: None,
        health=lambda base_url, timeout: (False, "HTTP 503"),
        github=BrokenGitHub(),
    )

    assert status == 1, lines
    assert lines == ["FAIL: GitHub issue call answered HTTP 500"]


def test_workflow_lint():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    schedule = triggers["schedule"]
    assert schedule == [{"cron": "*/30 * * * *"}]

    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"].strip()
    assert workflow["concurrency"]["cancel-in-progress"] == "false"

    jobs = workflow["jobs"]
    assert list(jobs) == ["watch"]
    for job in jobs.values():
        assert job["runs-on"].strip()
        assert int(job["timeout-minutes"]) > 0
        assert job["permissions"] == {
            "contents": "read",
            "issues": "write",
        }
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


def test_construction_note_skips_live_checks(monkeypatch):
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/healthz":
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = b"Under construction | VacuaInterval"
            self.send_response(503)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = "http://127.0.0.1:%d" % server.server_port
        lines = []

        def out(line):
            lines.append(line)

        result = watch.run(env={"VACUA_BASE_URL": base_url, "GITHUB_REPOSITORY": "KingVacua/vacua-site", "GH_TOKEN": "test-token"}, out=out, interval=0, timeout=1)
        assert result == 0
        assert any("construction" in line.lower() for line in lines)
    finally:
        server.shutdown()
        server.server_close()
