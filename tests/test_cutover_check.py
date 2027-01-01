"""Tests for the domain cutover check and its workflow."""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cutover_check.py"
WORKFLOW = ROOT / ".github" / "workflows" / "cutover.yml"


def load_script():
    spec = importlib.util.spec_from_file_location("cutover_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cutover = load_script()


class FakeGitHub:
    def __init__(self):
        self.issues = []
        self.created = 0
        self.updated = []

    def find_issue(self, title):
        found = [
            item
            for item in self.issues
            if item.get("title") == title and "pull_request" not in item
        ]
        found.sort(key=lambda item: item["number"])
        return found[0] if found else None

    def create_issue(self, title, body):
        number = max((item["number"] for item in self.issues), default=0) + 1
        item = {
            "number": number,
            "title": title,
            "body": body,
            "state": "open",
            "assignees": [cutover.ASSIGNEE],
        }
        self.issues.append(item)
        self.created += 1
        return item

    def update_issue(self, number, body):
        for item in self.issues:
            if item["number"] == number:
                item["body"] = body
                self.updated.append(number)
                return item
        return None


def apex_answer():
    return cutover.dns_check.Answer(0, (("A", "216.24.57.1"),))


def no_answer():
    return cutover.dns_check.Answer(3, ())


def resolver(answer):
    def lookup(name, record_type="A"):
        assert name == cutover.DOMAIN
        return answer

    return lookup


def health_ok(base_url):
    assert base_url == cutover.DOMAIN_URL
    return True, "HTTP 200, ok"


def health_down(base_url):
    return False, "could not reach the site: the connection was refused"


def ready_checks():
    return {
        cutover.CHECK_SMOKE: lambda: (True, cutover.READY_SMOKE),
        cutover.CHECK_DNS: lambda: (True, cutover.READY_DNS),
        cutover.CHECK_SIGNUP: lambda: (True, cutover.READY_SIGNUP),
        cutover.CHECK_LAUNCH: lambda: (True, cutover.READY_LAUNCH),
    }


def write_content(tmp_path, address="hello@vacuainterval.com"):
    path = tmp_path / "content.py"
    path.write_text(
        'CONTENT = {"contact": {"address": %r}}\n' % address,
        encoding="utf-8",
    )
    return path


def live_env(**overrides):
    env = {
        "VACUA_BASE_URL": "https://vacuainterval.com",
        "VACUA_EMAIL_SENDER": "hello@vacuainterval.com",
    }
    env.update(overrides)
    return env


def test_domain_not_yet_pointing_prints_one_waiting_line_and_keeps_one_line_body(
    tmp_path,
):
    github = FakeGitHub()
    lines = []
    content_path = write_content(tmp_path)

    status = cutover.run(
        env=live_env(),
        out=lines.append,
        github=github,
        dns_lookup=resolver(no_answer()),
        health_check=health_down,
        checks=ready_checks(),
        content_path=content_path,
    )

    assert status == 0, lines
    assert lines == [cutover.WAITING_LINE]
    assert len(github.issues) == 1
    issue = github.issues[0]
    assert issue["title"] == "Domain cutover"
    assert issue["assignees"] == ["KingVacua"]
    assert issue["body"] == cutover.WAITING_BODY
    assert "| Check |" not in issue["body"]


def test_dns_points_but_health_does_not_answer_waits_and_exits_zero(tmp_path):
    github = FakeGitHub()
    lines = []
    health_calls = []

    def health(base_url):
        health_calls.append(base_url)
        return health_down(base_url)

    status = cutover.run(
        env=live_env(VACUA_BASE_URL="https://vacua-site.onrender.com"),
        out=lines.append,
        github=github,
        dns_lookup=resolver(apex_answer()),
        health_check=health,
        checks=ready_checks(),
        content_path=write_content(tmp_path, "contact@example.com"),
    )

    assert status == 0, lines
    assert health_calls == [cutover.DOMAIN_URL]
    assert lines == [cutover.WAITING_LINE]
    assert github.issues[0]["body"] == cutover.WAITING_BODY


def test_domain_pointing_with_all_checks_ready_prints_ready_lines_and_table(tmp_path):
    github = FakeGitHub()
    lines = []

    status = cutover.run(
        env=live_env(),
        out=lines.append,
        github=github,
        dns_lookup=resolver(apex_answer()),
        health_check=health_ok,
        checks=ready_checks(),
        content_path=write_content(tmp_path),
        now=lambda: "2026-12-20T06:07:00Z",
    )

    assert status == 0, lines
    assert lines == [
        "smoke_live.py: ready - all smoke steps passed",
        "dns_check.py: ready - vacuainterval.com and www.vacuainterval.com are correct",
        "signup e2e (read-only): ready - read-only signup checks passed",
        "launch_check.py: ready - content check ok",
        "Stale settings: none.",
    ]
    assert len(github.issues) == 1
    issue = github.issues[0]
    assert issue["title"] == "Domain cutover"
    assert issue["assignees"] == ["KingVacua"]
    body = issue["body"]
    assert "Updated: 2026-12-20T06:07:00Z" in body
    assert "| Check | State | Detail |" in body
    for name in (
        "smoke_live.py",
        "dns_check.py",
        "signup e2e (read-only)",
        "launch_check.py",
    ):
        assert "| %s | ready |" % name in body, name
    assert "Stale settings: none." in body
    assert cutover.WAITING_BODY not in body


def test_domain_pointing_with_one_check_not_ready_exits_one_and_names_it(tmp_path):
    github = FakeGitHub()
    lines = []
    checks = ready_checks()
    checks[cutover.CHECK_SMOKE] = lambda: (
        False,
        "Test signup: POST /join answered HTTP 500",
    )

    status = cutover.run(
        env=live_env(),
        out=lines.append,
        github=github,
        dns_lookup=resolver(apex_answer()),
        health_check=health_ok,
        checks=checks,
        content_path=write_content(tmp_path),
    )

    assert status == 1, lines
    assert lines[0] == (
        "smoke_live.py: not ready - Test signup: POST /join answered HTTP 500"
    )
    assert "dns_check.py: ready - " in lines[1]
    assert "signup e2e (read-only): ready - " in lines[2]
    assert "launch_check.py: ready - " in lines[3]
    body = github.issues[0]["body"]
    assert "| smoke_live.py | not ready | Test signup: POST /join answered HTTP 500 |" in body
    assert "| dns_check.py | ready |" in body


@pytest.mark.parametrize(
    "case,expected",
    [
        ("base", cutover.STALE_BASE),
        ("sender", cutover.STALE_SENDER),
        ("contact", cutover.STALE_CONTACT),
    ],
)
def test_each_stale_setting_is_named_plainly(tmp_path, case, expected):
    github = FakeGitHub()
    lines = []
    env = live_env()
    address = "hello@vacuainterval.com"
    if case == "base":
        env["VACUA_BASE_URL"] = "https://vacua-site.onrender.com"
    elif case == "sender":
        env["VACUA_EMAIL_SENDER"] = "old-sender@example.com"
    else:
        address = "contact@example.com"
    content_path = write_content(tmp_path, address)

    status = cutover.run(
        env=env,
        out=lines.append,
        github=github,
        dns_lookup=resolver(apex_answer()),
        health_check=health_ok,
        checks=ready_checks(),
        content_path=content_path,
    )

    assert status == 0, lines
    assert expected in lines
    assert cutover.NO_STALE not in lines
    body = github.issues[0]["body"]
    assert expected in body
    assert "old-sender@example.com" not in "\n".join(lines)
    assert "old-sender@example.com" not in body
    assert "contact@example.com" not in "\n".join(lines)
    assert "contact@example.com" not in body
    if case == "base":
        assert cutover.STALE_SENDER not in lines
        assert cutover.STALE_CONTACT not in lines
    elif case == "sender":
        assert cutover.STALE_BASE not in lines
        assert cutover.STALE_CONTACT not in lines
    else:
        assert cutover.STALE_BASE not in lines
        assert cutover.STALE_SENDER not in lines


def test_token_and_sender_secret_never_print_into_output_or_issue(tmp_path):
    secret = "ghp_FAKE_SECRET_TOKEN_0123456789"
    sender = "FAKE-SENDER-SECRET@example.com"
    github = FakeGitHub()
    lines = []

    status = cutover.run(
        env=live_env(
            VACUA_EMAIL_SENDER=sender,
            GH_TOKEN=secret,
            GITHUB_REPOSITORY="KingVacua/vacua-site",
        ),
        out=lines.append,
        github=github,
        dns_lookup=resolver(apex_answer()),
        health_check=health_ok,
        checks=ready_checks(),
        content_path=write_content(tmp_path),
    )

    assert status == 0, lines
    output = "\n".join(lines)
    body = github.issues[0]["body"]
    assert secret not in output
    assert secret not in body
    assert sender not in output
    assert sender not in body


def test_second_run_updates_the_same_issue_in_place(tmp_path):
    github = FakeGitHub()
    first_lines = []
    second_lines = []

    first = cutover.run(
        env=live_env(),
        out=first_lines.append,
        github=github,
        dns_lookup=resolver(no_answer()),
        health_check=health_down,
        checks=ready_checks(),
        content_path=write_content(tmp_path),
    )
    second = cutover.run(
        env=live_env(),
        out=second_lines.append,
        github=github,
        dns_lookup=resolver(apex_answer()),
        health_check=health_ok,
        checks=ready_checks(),
        content_path=write_content(tmp_path),
        now=lambda: "2026-12-20T12:07:00Z",
    )

    assert first == 0, first_lines
    assert second == 0, second_lines
    assert len(github.issues) == 1
    assert github.created == 1
    assert github.updated == [1]
    assert github.issues[0]["body"] != cutover.WAITING_BODY
    assert "| Check | State | Detail |" in github.issues[0]["body"]


def test_real_content_contact_address_is_on_the_domain():
    lines = cutover.stale_setting_lines(env=live_env())

    assert cutover.STALE_CONTACT not in lines
    assert cutover.STALE_BASE not in lines
    assert cutover.STALE_SENDER not in lines


def test_workflow_schedule_odd_minute_and_job_only_issue_permission():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    assert triggers["schedule"] == [
        {"cron": "7 */12 * * *"},
        {"cron": "29 7 * * *"},
    ]
    assert workflow["permissions"] == {"contents": "read"}
    assert "issues" not in workflow["permissions"]
    assert workflow["concurrency"]["group"].strip()
    assert workflow["concurrency"]["cancel-in-progress"] == "false"

    jobs = workflow["jobs"]
    assert set(jobs) == {"cutover", "freshness"}
    for name in ("cutover", "freshness"):
        job = jobs[name]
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
        checkout = next(
            step
            for step in steps
            if step.get("uses", "").startswith("actions/checkout@")
        )
        assert checkout.get("with", {}).get("persist-credentials") == "false"

    cutover_step = next(
        step
        for step in jobs["cutover"]["steps"]
        if "python scripts/cutover_check.py" in step.get("run", "")
    )
    env = cutover_step["env"]
    assert env["VACUA_BASE_URL"] == "${{ vars.VACUA_BASE_URL }}"
    assert env["VACUA_EMAIL_SENDER"] == "${{ secrets.VACUA_EMAIL_SENDER }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"
    assert env["GITHUB_REPOSITORY"] == "${{ github.repository }}"
    assert env["GITHUB_API_URL"] == "${{ github.api_url }}"
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", text)) == {
        "VACUA_EMAIL_SENDER"
    }
    assert set(re.findall(r"vars\.([A-Z0-9_]+)", text)) == {"VACUA_BASE_URL"}

    freshness_step = next(
        step
        for step in jobs["freshness"]["steps"]
        if "python scripts/freshness.py" in step.get("run", "")
    )
    assert freshness_step["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert freshness_step["env"]["GITHUB_REPOSITORY"] == "${{ github.repository }}"


def test_flattened_render_apex_addresses_pass_the_cutover_gate(tmp_path):
    github = FakeGitHub()
    lines = []
    render_records = (("A", "216.24.57.16"), ("A", "216.24.57.18"))

    def lookup(name, record_type="A"):
        if name in (cutover.DOMAIN, "vacua-site.onrender.com"):
            return cutover.dns_check.Answer(0, render_records)
        return no_answer()

    ready, detail = cutover.apex_ready(cutover.DOMAIN, dns_lookup=lookup)
    assert ready is True, detail

    status = cutover.run(
        env=live_env(),
        out=lines.append,
        github=github,
        dns_lookup=lookup,
        health_check=health_ok,
        checks=ready_checks(),
        content_path=write_content(tmp_path),
    )

    assert status == 0, lines
    assert cutover.WAITING_LINE not in lines
    assert "| dns_check.py | ready |" in github.issues[0]["body"]


def test_apex_address_that_differs_from_render_still_fails_the_cutover_gate():
    render_records = (("A", "216.24.57.16"), ("A", "216.24.57.18"))

    def lookup(name, record_type="A"):
        if name == cutover.DOMAIN:
            return cutover.dns_check.Answer(0, (("A", "203.0.113.9"),))
        if name == "vacua-site.onrender.com":
            return cutover.dns_check.Answer(0, render_records)
        return no_answer()

    ready, detail = cutover.apex_ready(cutover.DOMAIN, dns_lookup=lookup)
    assert ready is False
    assert detail == "wrong address"
