"""Tests for the one-command site self check and its weekly workflow."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "site_check.py"
WORKFLOW = ROOT / ".github" / "workflows" / "site-self-check.yml"


def load_checker():
    spec = importlib.util.spec_from_file_location("self_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


self_check = load_checker()


def fake_check(name: str, code: str, timeout: int = 30):
    return self_check.Check(name, (sys.executable, "-c", code), timeout=timeout)


def test_all_checks_pass_prints_one_line_per_check_and_last_line():
    lines = []
    checks = [
        fake_check("first_check", "print('PASS: first is fine')"),
        fake_check("second_check", "print('PASS: second is fine')"),
    ]

    status = self_check.run(checks=checks, out=lines.append)

    assert status == 0, lines
    assert lines == [
        "PASS first_check: first is fine",
        "PASS second_check: second is fine",
        "All checks passed.",
    ]


def test_a_failing_check_exits_nonzero_and_still_runs_later_checks():
    lines = []
    checks = [
        fake_check(
            "bad_check",
            "import sys; print('FAIL: broke'); sys.exit(1)",
        ),
        fake_check("later_check", "print('PASS: later check ran')"),
    ]

    status = self_check.run(checks=checks, out=lines.append)

    assert status == 1, lines
    assert lines[0] == "FAIL bad_check: broke"
    assert lines[1] == "PASS later_check: later check ran"
    assert lines[-1] == "Failed: bad_check."


def test_a_crashing_check_counts_as_a_fail_with_no_traceback_at_top_level():
    lines = []
    checks = [
        fake_check("crash_check", "raise RuntimeError('boom')"),
        fake_check("after_check", "print('PASS: after crash')"),
    ]

    status = self_check.run(checks=checks, out=lines.append)

    output = "\n".join(lines)
    assert status == 1, lines
    assert lines[0].startswith("FAIL crash_check: check crashed:")
    assert "RuntimeError: boom" in lines[0]
    assert "Traceback (most recent call last)" not in output
    assert lines[1] == "PASS after_check: after crash"
    assert lines[-1] == "Failed: crash_check."


def test_a_timeout_counts_as_a_fail_with_its_name():
    lines = []
    checks = [fake_check("slow_check", "import time; time.sleep(2)", timeout=0.1)]

    status = self_check.run(checks=checks, out=lines.append)

    assert status == 1, lines
    assert lines[0] == "FAIL slow_check: timed out after 0.1 seconds"
    assert lines[-1] == "Failed: slow_check."


def test_default_checks_run_every_site_check_in_order_and_include_tests():
    checks = self_check.default_checks()

    assert [item.name for item in checks] == [
                    "public_words_check",
            "name_check",
            "link_check",
        "a11y_check",
        "check_phone_layout",
        "access_check",
        "store_roundtrip_check",
        "env_check",
        "launch_check",
        "launch_report",
        "launch_doc_check",
        "truth_guard",
        "machine_readable_check",
        "tests",
    ]
    for item in checks[:-1]:
        script = item.argv[1]
        assert script.startswith(str(ROOT / "scripts")), script
        assert Path(script).is_file(), script
    launch = next(item for item in checks if item.name == "launch_check")
    assert launch.argv[-1] == "--allow-marked"
    assert checks[-1].argv[1:] == ("-m", "pytest", "-q")


def test_docs_name_the_one_command_and_weekly_workflow():
    for name in ("README.md", "docs/OPERATIONS.md", "DEPLOY.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "scripts/site_check.py" in text, name
        assert "site-self-check.yml" in text, name


def extract_report_script() -> str:
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    step = next(
        step
        for step in workflow["jobs"]["report"]["steps"]
        if "python3 - <<'PY'" in step.get("run", "")
    )
    run = step["run"]
    match = re.search(r"python3 - <<'PY'\n(.*?)\nPY\b", run, re.S)
    assert match, run
    return textwrap.dedent(match.group(1))


class FakeIssues:
    """One local GitHub API server for the workflow issue step."""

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

            def _payload(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length else b""
                return json.loads(raw.decode("utf-8")) if raw else {}

            def do_GET(self):
                path = urlsplit(self.path).path
                with owner.lock:
                    owner.requests.append(("GET", self.path))
                    if path == "/repos/KingVacua/vacua-site/issues":
                        self._json(
                            200,
                            [item for item in owner.issues if item["state"] == "open"],
                        )
                        return
                self._json(404, {"message": "not found"})

            def do_POST(self):
                path = urlsplit(self.path).path
                payload = self._payload()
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
                            {
                                "number": int(match.group(1)),
                                "body": payload.get("body", ""),
                            }
                        )
                        self._json(201, {"id": len(owner.comments)})
                        return
                self._json(404, {"message": "not found"})

            def do_PATCH(self):
                path = urlsplit(self.path).path
                payload = self._payload()
                with owner.lock:
                    owner.requests.append(("PATCH", self.path))
                    match = re.fullmatch(
                        r"/repos/KingVacua/vacua-site/issues/(\d+)/?", path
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
def fake_issues():
    server = FakeIssues()
    try:
        yield server
    finally:
        server.close()


def run_report(server, status: str, failures: str = "", tail: str = ""):
    env = {
        "GH_TOKEN": "test-token",
        "GITHUB_REPOSITORY": "KingVacua/vacua-site",
        "GITHUB_API_URL": server.base_url,
        "SELF_CHECK_STATUS": status,
        "SELF_CHECK_FAILURES": failures,
        "SELF_CHECK_TAIL": tail,
    }
    return subprocess.run(
        [sys.executable, "-c", extract_report_script()],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def test_report_opens_one_marked_issue_then_comments_then_closes_on_pass(fake_issues):
    failed = run_report(
        fake_issues,
        "1",
        failures="link_check, tests",
        tail="FAIL link_check: broken link\nFailed: link_check, tests.",
    )
    assert failed.returncode == 0, failed.stdout + failed.stderr
    assert len(fake_issues.issues) == 1
    issue = fake_issues.issues[0]
    assert issue["title"] == "Site self check failed"
    assert issue["assignees"] == ["KingVacua"]
    assert "site-self-check" in issue["body"]
    assert "link_check, tests" in issue["body"]
    assert "FAIL link_check: broken link" in issue["body"]

    again = run_report(
        fake_issues,
        "1",
        failures="a11y_check",
        tail="FAIL a11y_check: bad heading\nFailed: a11y_check.",
    )
    assert again.returncode == 0, again.stdout + failed.stderr
    assert len(fake_issues.issues) == 1
    assert len(fake_issues.comments) == 1
    assert fake_issues.comments[0]["number"] == issue["number"]
    assert "a11y_check" in fake_issues.comments[0]["body"]

    passed = run_report(fake_issues, "0", tail="All checks passed.")
    assert passed.returncode == 0, passed.stdout + failed.stderr
    assert len(fake_issues.issues) == 1
    assert len(fake_issues.issues[0]["state"] == "closed"
    assert len(fake_issues.comments) == 2
    assert "passed" in fake_issues.comments[1]["body"]


def test_report_on_pass_with_no_issue_opens_nothing(fake_issues):
    answer = run_report(fake_issues, "0", tail="All checks passed.")

    assert answer.returncode == 0, answer.stdout + failed.stderr
    assert fake_issues.issues == []
    assert fake_issues.comments == []


def test_workflow_lint():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    assert triggers["schedule"] == [{"cron": "26 9 * * 1"}]

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    assert triggers["schedule"] == [{"cron": "26 9 * * 1"}]

    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"] == "site-self-check"
    assert workflow["concurrency"]["cancel-in-progress"] == "false"

    jobs = workflow["jobs"]
    assert list(jobs) == ["check", "report"]
    assert jobs["check"]["permissions"] == {"contents": "read"}
    assert jobs["report"]["permissions"] == {
        "contents": "read",
        "issues": "write",
    }
    for job in jobs.values():
        assert job["runs-on"].strip()
        assert int(job["timeout-minutes"]) > 0
        for step in job["steps"]:
            if "uses" in step:
                assert re.search(r"@[0-9a-f]{40}$", step["uses"]), step["uses"]
                if step["uses"].startswith("actions/checkout@"):
                    assert step.get("with", {}).get("persist-credentials") == "false"
    check_runs = " ".join(
        step.get("run", "") for step in jobs["check"]["steps"]
    )
    assert "python scripts/site_check.py" in check_runs
    assert "GITHUB_OUTPUT" in check_runs
    report_text = text[text.index("\n  report:") :]
    assert 'ISSUE_TITLE = "Site self check failed"' in report_text
    assert 'MARKER = "site-self-check"' in report_text
    assert 'ASSIGNEE = "KingVacua"' in report_text
    assert '"state": "closed"' in report_text
