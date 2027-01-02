"""Tests for the read-only work calls script and its workflow."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "work_calls.py"
WORKFLOW = ROOT / ".github" / "workflows" / "loop-calls.yml"
TOGGLES = ROOT / "data" / "work-calls.json"

spec = importlib.util.spec_from_file_location("work_calls", SCRIPT)
work_calls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(work_calls)

CLOSED_ENV = {"VACUA_BASE_URL": "https://vacuainterval.test", "VACUA_READ_ONLY": ""}
OPEN_ENV = {"VACUA_BASE_URL": "https://vacuainterval.test", "VACUA_READ_ONLY": "1"}


class FakeLinks:
    def __init__(self, status: int, lines: list[str]):
        self.status = status
        self.lines = lines

    def run(self, out=print) -> int:
        for line in self.lines:
            out(line)
        return self.status


def fake_fetch(pages):
    def fetch(base_url, path, timeout=None):
        status, body = pages[path]
        return status, body, 0.01, None

    return fetch


def write_toggles(path: Path, values: dict[str, bool]) -> Path:
    path.write_text(
        json.dumps(
            {"calls": [{"name": name, "on": on} for name, on in values.items()]}
        ),
        encoding="utf-8",
    )
    return path


def test_site_code_pass_while_closed_prints_one_line():
    lines = []
    fetch = fake_fetch(
        {
            "/": (503, "<h1>Site under construction</h1>"),
            "/fix/push-to-protected-main": (503, "Under construction"),
        }
    )

    status = work_calls.call_site_code(env=CLOSED_ENV, out=lines.append, fetch=fetch)

    assert status == 0, lines
    assert lines == [
        "site_code: PASS closed site: / and /fix/push-to-protected-main "
        "answered HTTP 503 with the construction body."
    ]


def test_site_code_break_on_wrong_code_prints_one_line():
    lines = []
    fetch = fake_fetch(
        {
            "/": (200, "open"),
            "/fix/push-to-protected-main": (503, "Under construction"),
        }
    )

    status = work_calls.call_site_code(env=CLOSED_ENV, out=lines.append, fetch=fetch)

    assert status == 1, lines
    assert lines == [
        "site_code: FAIL / answered HTTP 200, wanted HTTP 503."
    ]
    assert "any code" not in lines[0]


def test_site_code_closed_break_without_construction_body():
    lines = []
    fetch = fake_fetch(
        {
            "/": (503, "maintenance"),
            "/fix/push-to-protected-main": (503, "Under construction"),
        }
    )

    status = work_calls.call_site_code(env=CLOSED_ENV, out=lines.append, fetch=fetch)

    assert status == 1
    assert lines == [
        "site_code: FAIL / answered HTTP 503 without the construction body."
    ]


def test_site_code_pass_after_cutover_reads_same_setting():
    lines = []
    fetch = fake_fetch(
        {
            "/": (200, "home"),
            "/fix/push-to-protected-main": (200, "fix"),
        }
    )

    status = work_calls.call_site_code(env=OPEN_ENV, out=lines.append, fetch=fetch)

    assert status == 0, lines
    assert lines == [
        "site_code: PASS open site: / and /fix/push-to-protected-main "
        "answered HTTP 200."
    ]


def test_links_pass_prints_one_line_with_date():
    lines = []
    fake = FakeLinks(0, ["PASS: 2 pages and 3 links checked, no problems."])

    status = work_calls.call_links(
        out=lines.append, module=fake, today="2027-01-02"
    )

    assert status == 0, lines
    assert lines == ["links: PASS 3 links on 2 pages opened on 2027-01-02."]


def test_links_break_prints_one_line_and_fails():
    lines = []
    fake = FakeLinks(
        1,
        [
            "FAIL: page=/ link=/missing reason=target answered 404",
            "FAIL: 2 pages and 3 links checked, 1 problem(s) found.",
        ],
    )

    status = work_calls.call_links(
        out=lines.append, module=fake, today="2027-01-02"
    )

    assert status == 1, lines
    assert lines == [
        "links: FAIL FAIL: page=/ link=/missing reason=target answered 404 "
        "(checked 2027-01-02)."
    ]


def test_demand_pass_without_board_prints_one_noop_line(tmp_path):
    lines = []

    status = work_calls.call_demand(
        out=lines.append, script_path=tmp_path / "missing.py"
    )

    assert status == 0, lines
    assert lines == ["demand: no demand board yet; no action."]


def test_demand_pass_with_board_script_prints_one_line(tmp_path):
    script = tmp_path / "demand_board.py"
    script.write_text("print('refreshed')\n", encoding="utf-8")
    lines = []

    status = work_calls.call_demand(out=lines.append, script_path=script)

    assert status == 0, lines
    assert lines == ["demand: PASS demand board refreshed."]


def test_demand_break_with_failing_board_script_prints_one_line(tmp_path):
    script = tmp_path / "demand_board.py"
    script.write_text("raise SystemExit(3)\n", encoding="utf-8")
    lines = []

    status = work_calls.call_demand(out=lines.append, script_path=script)

    assert status == 1, lines
    assert lines == ["demand: FAIL demand board refresh exited 3."]


def test_disabled_call_does_not_run_and_prints_off_line(tmp_path):
    config = write_toggles(
        tmp_path / "work-calls.json",
        {"site_code": False, "links": False, "demand": False},
    )
    lines = []

    def must_not_run(*args, **kwargs):
        raise AssertionError("a disabled call ran")

    status = work_calls.run(
        config_path=config,
        env=CLOSED_ENV,
        out=lines.append,
        fetch=must_not_run,
        link_module=object(),
        demand_path=tmp_path / "must-not-run.py",
    )

    assert status == 0, lines
    assert lines == ["site_code: off.", "links: off.", "demand: off."]


def test_failing_call_returns_nonzero_and_other_calls_still_print():
    lines = []
    fetch = fake_fetch({"/": (200, "open"), "/fix/push-to-protected-main": (200, "open")})
    status = work_calls.run(
        config_path=TOGGLES,
        env=CLOSED_ENV,
        out=lines.append,
        fetch=fetch,
        link_module=FakeLinks(0, ["PASS: 1 pages and 1 links checked, no problems."]),
        demand_path=ROOT / "data" / "no-demand-board.py",
        today="2027-01-02",
    )

    assert status == 1, lines
    assert lines[0].startswith("site_code: FAIL ")
    assert lines[1].startswith("links: PASS ")
    assert lines[2] == "demand: no demand board yet; no action."
    assert len(lines) == 3


def test_failing_call_exits_nonzero_in_a_process():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; sys.path.insert(0, 'scripts'); "
                "import work_calls; "
                "raise SystemExit(work_calls.call_site_code("
                "env={'VACUA_BASE_URL': 'ftp://bad'}))"
            ),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.strip() == "site_code: FAIL site address is not valid."


def test_toggle_file_lists_each_call_with_boolean_on():
    data = json.loads(TOGGLES.read_text(encoding="utf-8"))
    entries = data["calls"]
    assert [entry["name"] for entry in entries] == [
        "site_code",
        "links",
        "demand",
    ]
    for entry in entries:
        assert isinstance(entry["on"], bool)


def test_workflow_has_required_triggers_one_small_read_only_job():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)
    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch", "repository_dispatch"}
    assert triggers["schedule"] == [{"cron": "7,37 * * * *"}]
    assert triggers["repository_dispatch"] == {"types": ["work-calls"]}
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    jobs = workflow["jobs"]
    assert list(jobs) == ["calls"]
    job = jobs["calls"]
    assert job["runs-on"] == "ubuntu-24.04"
    assert job["timeout-minutes"] == "5"
    assert job["permissions"] == {"contents": "read"}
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
    gate = next(step for step in job["steps"] if step.get("id") == "launch_gate")
    assert gate["env"] == {"VACUA_BASE_URL": "${{ vars.VACUA_BASE_URL }}"}
    assert 'python3 scripts/launch_gate.py "work calls"' in gate["run"]
    call_step = next(
        step
        for step in job["steps"]
        if "python3 scripts/work_calls.py" in step.get("run", "")
    )
    assert call_step["if"] == "steps.launch_gate.outputs.ready == 'true'"
    assert call_step["env"] == {
        "VACUA_BASE_URL": "${{ vars.VACUA_BASE_URL }}",
        "VACUA_READ_ONLY": "${{ vars.VACUA_READ_ONLY }}",
        "GH_TOKEN": "${{ github.token }}",
    }
    assert "secrets." not in text
    assert "contents: write" not in text
    assert "issues: write" not in text


def test_existing_unit_test_job_runs_the_new_test_file():
    ci = yaml.load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    test_job = ci["jobs"]["test"]
    assert test_job["name"] == "Unit tests"
    runs = "\n".join(step.get("run", "") for step in test_job["steps"])
    assert "python -m pytest -q" in runs
    assert (ROOT / "tests" / "test_work_calls.py").is_file()
