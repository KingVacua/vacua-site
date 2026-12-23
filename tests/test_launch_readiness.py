"""Tests for the outside-in Launch readiness issue script and workflow."""
import importlib.util
import json
import re
import socket
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "launch_readiness.py"
WORKFLOW = ROOT / ".github" / "workflows" / "launch-readiness.yml"
BASE = "https://example.test"
OWNER_TOKEN = "owner-token-0123456789abcdefghijklmnop"
EMAIL = "hello@vacuainterval.com"


def load_script():
    spec = importlib.util.spec_from_file_location("launch_readiness", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


readiness = load_script()
_DEFAULT = object()


class FakeGitHub:
    def __init__(
        self,
        run=_DEFAULT,
        find_error=None,
        create_error=None,
        create_returns=_DEFAULT,
        update_error=None,
        run_error=None,
    ):
        self.run = (
            {
                "status": "completed",
                "conclusion": "success",
                "run_number": 12,
                "html_url": "https://github.com/KingVacua/vacua-site/actions/runs/12",
            }
            if run is _DEFAULT
            else run
        )
        self.issues = []
        self.find_error = find_error
        self.create_error = create_error
        self.create_returns = create_returns
        self.update_error = update_error
        self.run_error = run_error
        self.created = 0
        self.updated = []

    def latest_backup_run(self):
        if self.run_error is not None:
            raise self.run_error
        return self.run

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
        if self.create_error is not None:
            raise self.create_error
        if self.create_returns is not _DEFAULT:
            return self.create_returns
        number = max((item["number"] for item in self.issues), default=0) + 1
        item = {
            "number": number,
            "title": title,
            "body": body,
            "state": "open",
            "assignees": [readiness.ASSIGNEE],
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


def env_for(**overrides):
    env = {
        "VACUA_BASE_URL": BASE,
        "VACUA_OWNER_TOKEN": OWNER_TOKEN,
        "VACUA_EMAIL_SENDER": EMAIL,
    }
    env.update(overrides)
    return env


def routes_http(routes):
    calls = []

    def http_get(url, headers=None, timeout=10):
        calls.append((url, headers or {}, timeout))
        path = urlsplit(url).path
        item = routes.get(path, readiness.FetchResult("response", 404, b""))
        if callable(item):
            item = item(url, headers or {}, timeout)
        return item

    http_get.calls = calls
    return http_get


def ok_http(export_body=b'{"tables": {}}'):
    return routes_http(
        {
            "/healthz": readiness.FetchResult("response", 200, b"ok\n"),
            "/owner/export": readiness.FetchResult("response", 200, export_body),
        }
    )


def resolved_dns(host, *args, **kwargs):
    return [("AF_INET", socket.SOCK_STREAM, 6, "", ("192.0.2.10", 443))]


def failing_next_step_lines(body):
    return [line for line in body.splitlines() if line.startswith("Next step:")]


def test_all_steps_done_creates_one_issue_with_sources():
    github = FakeGitHub()
    lines = []

    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
        github=github,
        now=lambda: "2026-12-20T15:37:00Z",
    )

    assert status == 0, lines
    assert github.created == 1
    assert len(github.issues) == 1
    issue = github.issues[0]
    assert issue["title"] == "Launch readiness"
    assert issue["assignees"] == ["KingVacua"]
    body = issue["body"]
    assert readiness.MARKER in body
    assert "Updated: 2026-12-20T15:37:00Z" in body
    assert "| Step | State | Detail | Checked from |" in body
    for name in readiness.STEP_NAMES:
        assert "| %s | done |" % name in body, name
    assert "| Site answers on the base URL | done | HTTP 200 ok | page GET %s/healthz |" % BASE in body
    assert "| URL resolves in DNS | done | resolved | DNS lookup for example.test |" in body
    assert "| Owner key on the site is long enough | done | set | setting VACUA_OWNER_TOKEN |" in body
    assert "| Store answers a read | done | export read | page GET %s/owner/export |" % BASE in body
    assert "| Mail sender is set | done | set | setting VACUA_EMAIL_SENDER |" in body
    assert "| Database is reachable | done | health check passed | page GET %s/healthz |" % BASE in body
    assert "| Newest store backup run passed | done | latest run passed |" in body
    assert "run store-backup.yml #12" in body
    assert "https://github.com/KingVacua/vacua-site/actions/runs/12" in body
    assert failing_next_step_lines(body) == []
    assert lines == ["Opened issue #1: 7 done, 0 not done, 0 unknown."]


def test_not_done_steps_have_phone_next_steps():
    github = FakeGitHub(
        run={"status": "completed", "conclusion": "failure", "run_number": 9}
    )
    http_get = routes_http(
        {
            "/healthz": readiness.FetchResult("response", 503, b""),
            "/owner/export": readiness.FetchResult("response", 503, b""),
        }
    )

    def failed_dns(host, *args, **kwargs):
        raise socket.gaierror("no record")

    lines = []
    status = readiness.run(
        env=env_for(VACUA_EMAIL_SENDER=""),
        out=lines.append,
        http_get=http_get,
        dns_lookup=failed_dns,
        github=github,
    )

    assert status == 0, lines
    body = github.issues[0]["body"]
    for name in (
        "Site answers on the base URL",
        "URL resolves in DNS",
        "Store answers a read",
        "Mail sender is set",
        "Database is reachable",
        "Newest store backup run passed",
    ):
        assert "| %s | not done |" % name in body, name
    assert "| Owner key on the site is long enough | done | set |" in body
    assert "| Mail sender is set | not done | not set | setting VACUA_EMAIL_SENDER |" in body
    next_lines = failing_next_step_lines(body)
    assert len(next_lines) == 6, next_lines
    joined = "\n".join(next_lines)
    for required in (
        "Render",
        "Manual Deploy",
        "DNS settings",
        "CNAME",
        "VACUA_OWNER_TOKEN",
        "DATABASE_URL",
        "VACUA_EMAIL_SENDER",
        "Resend",
        "Actions",
        "store backup",
        "Run workflow",
    ):
        assert required in joined, required
    assert all(line.count("Next step:") == 1 for line in next_lines)
    assert "Next step: Store answers a read - " in body


def test_owner_key_not_set_reports_only_not_set_and_store_unknown():
    github = FakeGitHub()
    http_get = ok_http(
        b'{"tables": {}, "private": "never-shown-value"}'
    )
    lines = []

    status = readiness.run(
        env=env_for(VACUA_OWNER_TOKEN="short"),
        out=lines.append,
        http_get=http_get,
        dns_lookup=resolved_dns,
        github=github,
    )

    assert status == 0, lines
    body = github.issues[0]["body"]
    assert "| Owner key on the site is long enough | not done | not set | setting VACUA_OWNER_TOKEN |" in body
    assert "| Store answers a read | unknown | owner key is not set |" in body
    assert "short" not in body
    assert "never-shown-value" not in body
    assert len(failing_next_step_lines(body)) == 1
    export_calls = [url for url, _headers, _timeout in http_get.calls if "/owner/export" in url]
    assert export_calls == []


def test_timeouts_and_in_progress_are_unknown_not_done():
    github = FakeGitHub(
        run={"status": "in_progress", "conclusion": None, "run_number": 14}
    )

    def timeout_dns(host, *args, **kwargs):
        raise TimeoutError()

    http_get = routes_http(
        {
            "/healthz": readiness.FetchResult("timeout"),
            "/owner/export": readiness.FetchResult("timeout"),
        }
    )
    lines = []

    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=http_get,
        dns_lookup=timeout_dns,
        github=github,
    )

    assert status == 0, lines
    body = github.issues[0]["body"]
    assert "| Site answers on the base URL | unknown | timed out |" in body
    assert "| URL resolves in DNS | unknown | timed out |" in body
    assert "| Owner key on the site is long enough | done | set |" in body
    assert "| Store answers a read | unknown | timed out |" in body
    assert "| Mail sender is set | done | set |" in body
    assert "| Database is reachable | unknown | timed out |" in body
    assert "| Newest store backup run passed | unknown | latest run is in_progress |" in body
    assert failing_next_step_lines(body) == []
    assert lines == ["Opened issue #1: 2 done, 0 not done, 5 unknown."]


def test_database_not_done_when_health_check_is_503():
    github = FakeGitHub()
    http_get = routes_http(
        {
            "/healthz": readiness.FetchResult("response", 503, b"not available\n"),
            "/owner/export": readiness.FetchResult("response", 200, b'{"tables": {}}'),
        }
    )
    lines = []

    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=http_get,
        dns_lookup=resolved_dns,
        github=github,
    )

    assert status == 0, lines
    body = github.issues[0]["body"]
    assert "| Site answers on the base URL | not done | HTTP 503 |" in body
    assert "| Database is reachable | not done | HTTP 503 |" in body
    assert "| Store answers a read | done | export read |" in body


def test_empty_base_url_refuses_with_one_plain_line():
    github = FakeGitHub()
    lines = []

    status = readiness.run(
        env={"VACUA_BASE_URL": "   "},
        out=lines.append,
        github=github,
    )

    assert status == 1
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error: ")
    assert "VACUA_BASE_URL is not set" in lines[0]
    assert "No readiness check was made" in lines[0]
    assert github.issues == []
    assert github.created == 0


def test_issue_not_found_or_not_created_refuses_with_one_plain_line():
    find_github = FakeGitHub(
        find_error=readiness.GitHubError("GitHub issue call answered HTTP 404")
    )
    lines = []
    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
        github=find_github,
    )
    assert status == 1
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error: ")
    assert "GitHub issue call answered HTTP 404" in lines[0]
    assert "No readiness issue was updated" in lines[0]

    create_github = FakeGitHub(create_returns=None)
    lines = []
    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
        github=create_github,
    )
    assert status == 1
    assert len(lines) == 1, lines
    assert "GitHub issue could not be created" in lines[0]
    assert create_github.issues == []


def test_api_error_refuses_with_one_plain_line_and_no_issue_update():
    github = FakeGitHub(
        run_error=readiness.GitHubError("GitHub API answered HTTP 500")
    )
    lines = []

    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
        github=github,
    )

    assert status == 1
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error: ")
    assert "GitHub API answered HTTP 500" in lines[0]
    assert "No readiness issue was updated" in lines[0]
    assert github.issues == []
    assert github.created == 0


def test_fake_secrets_never_appear_in_output_or_issue_body():
    fake_owner = "FAKE_OWNER_SECRET_TOKEN_0123456789abcdef"
    fake_sender = "FAKE_MAIL_SECRET@example.test"
    fake_github_token = "ghp_FAKE_GITHUB_SECRET_TOKEN_0123456789"
    github = FakeGitHub()
    lines = []

    status = readiness.run(
        env=env_for(
            VACUA_OWNER_TOKEN=fake_owner,
            VACUA_EMAIL_SENDER=fake_sender,
            GH_TOKEN=fake_github_token,
        ),
        out=lines.append,
        http_get=ok_http(
            json.dumps({"tables": {}, "secret": fake_owner}).encode("utf-8")
        ),
        dns_lookup=resolved_dns,
        github=github,
    )

    assert status == 0, lines
    output = "\n".join(lines)
    body = github.issues[0]["body"]
    for secret in (fake_owner, fake_sender, fake_github_token):
        assert secret not in output
        assert secret not in body
    assert "| Owner key on the site is long enough | done | set |" in body
    assert "| Mail sender is set | done | set |" in body


def test_invalid_env_github_token_is_not_echoed():
    fake_token = "FAKE_GH_TOKEN_WITH_SPACE secret"
    lines = []

    status = readiness.run(
        env={
            "VACUA_BASE_URL": BASE,
            "GITHUB_REPOSITORY": "KingVacua/vacua-site",
            "GH_TOKEN": fake_token,
        },
        out=lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
    )

    assert status == 1
    assert len(lines) == 1, lines
    assert "Error: " in lines[0]
    assert fake_token not in lines[0]
    assert "GitHub token is not valid" in lines[0]


def test_same_run_twice_updates_same_issue_instead_of_opening_second():
    github = FakeGitHub()
    first_lines = []
    second_lines = []

    first = readiness.run(
        env=env_for(),
        out=first_lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
        github=github,
        now=lambda: "2026-12-20T15:37:00Z",
    )
    second = readiness.run(
        env=env_for(),
        out=second_lines.append,
        http_get=ok_http(),
        dns_lookup=resolved_dns,
        github=github,
        now=lambda: "2026-12-21T15:37:00Z",
    )

    assert first == 0, first_lines
    assert second == 0, second_lines
    assert len(github.issues) == 1
    assert github.created == 1
    assert github.updated == [1]
    assert first_lines[0].startswith("Opened issue #1:")
    assert second_lines[0].startswith("Updated issue #1:")
    body = github.issues[0]["body"]
    assert "Updated: 2026-12-20T15:37:00Z" not in body
    assert "Updated: 2026-12-21T15:37:00Z" in body


def test_owner_export_sends_bearer_token_in_header_only():
    github = FakeGitHub()
    http_get = ok_http()
    lines = []

    status = readiness.run(
        env=env_for(),
        out=lines.append,
        http_get=http_get,
        dns_lookup=resolved_dns,
        github=github,
    )

    assert status == 0, lines
    export_call = next(
        call for call in http_get.calls if "/owner/export" in call[0]
    )
    assert export_call[1]["Authorization"] == "Bearer " + OWNER_TOKEN
    assert OWNER_TOKEN not in export_call[0]
    assert OWNER_TOKEN not in github.issues[0]["body"]


def test_issue_body_has_one_table_line_per_step_in_order():
    results = [
        readiness.StepResult(name, "done", "ok", "page GET %s" % BASE)
        for name in readiness.STEP_NAMES
    ]

    body = readiness.issue_body(results, "2026-12-20T15:37:00Z")

    rows = [
        line
        for line in body.splitlines()
        if line.startswith("| ") and "---" not in line and "Step | State" not in line
    ]
    assert len(rows) == 7
    for row, name in zip(rows, readiness.STEP_NAMES):
        assert row.startswith("| %s | done |" % name)
    assert "Next step:" not in body


def test_workflow_runs_daily_at_1537_and_by_hand_with_builtin_token():
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    assert triggers["schedule"] == [{"cron": "37 15 * * *"}]
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"] == "launch-readiness-${{ github.ref }}"
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    jobs = workflow["jobs"]
    assert list(jobs) == ["readiness"]
    job = jobs["readiness"]
    assert int(job["timeout-minutes"]) == 10
    assert job["permissions"] == {
        "contents": "read",
        "issues": "write",
        "actions": "read",
    }
    steps = job["steps"]
    uses = [step["uses"] for step in steps if "uses" in step]
    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action
    checkout = next(
        step
        for step in steps
        if step.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout.get("with", {}).get("persist-credentials") == "false"
    run_step = next(
        step for step in steps if "python scripts/launch_readiness.py" in step.get("run", "")
    )
    env = run_step["env"]
    assert (
        env["VACUA_BASE_URL"]
        == "${{ vars.VACUA_BASE_URL || 'https://vacua-site.onrender.com' }}"
    )
    assert env["VACUA_OWNER_TOKEN"] == "${{ secrets.VACUA_OWNER_TOKEN }}"
    assert env["VACUA_EMAIL_SENDER"] == "${{ secrets.VACUA_EMAIL_SENDER }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"
    assert env["GITHUB_REPOSITORY"] == "${{ github.repository }}"
    assert env["GITHUB_API_URL"] == "${{ github.api_url }}"
    assert set(env) == {
        "VACUA_BASE_URL",
        "VACUA_OWNER_TOKEN",
        "VACUA_EMAIL_SENDER",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "GITHUB_API_URL",
    }
    assert "${{ secrets." not in env["GH_TOKEN"]


def test_docs_and_readme_describe_launch_readiness():
    audit = (ROOT / "docs" / "audits" / "launch-readiness.md").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (
        "Launch readiness",
        "15:37",
        "done",
        "not done",
        "unknown",
        "Next step",
        "VACUA_OWNER_TOKEN",
        "VACUA_EMAIL_SENDER",
        "store-backup.yml",
    ):
        assert text in audit, text
    assert "Launch readiness" in readme
    assert "docs/audits/launch-readiness.md" in readme
