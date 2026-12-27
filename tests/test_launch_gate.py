"""Tests and break cases for the shared launch gate.

The clean tests run the helper and the checker against this repo. Each break
test copies the repo, breaks one thing in the copy, and requires
scripts/launch_gate_check.py to print a plain FAIL line for that fault. No test
makes a network call.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from test_funnel_check import copy_repo, edit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import launch_gate  # noqa: E402


def run_checker(root: Path):
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "launch_gate_check.py")],
        cwd=str(root),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=60,
    )


def lines_of(answer) -> list[str]:
    return [line.strip() for line in answer.stdout.splitlines() if line.strip()]


def assert_checker_failure(answer, fault_prefix: str) -> str:
    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode != 0, combined
    assert "Traceback" not in combined, combined
    lines = lines_of(answer)
    faults = [line for line in lines if line.startswith("FAIL ")]
    assert faults, lines
    assert lines[-1].startswith("FAIL launch gate:"), lines[-3:]
    match = next(
        (line for line in faults if line.startswith("FAIL " + fault_prefix)), None
    )
    assert match is not None, lines
    return match


def run_helper(root: Path, workflow: str, env_values: dict[str, str], tmp_path: Path):
    summary = tmp_path / "summary.md"
    output = tmp_path / "output.txt"
    env = {
        "PATH": "/usr/bin:/bin",
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_OUTPUT": str(output),
    }
    env.update(env_values)
    answer = subprocess.run(
        [sys.executable, str(root / "scripts" / "launch_gate.py"), workflow],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
    )
    summary_text = summary.read_text(encoding="utf-8") if summary.exists() else ""
    output_text = output.read_text(encoding="utf-8") if output.exists() else ""
    return answer, summary_text, output_text


def test_launch_gate_check_passes_on_clean_tree():
    answer = run_checker(ROOT)

    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode == 0, combined
    assert "Traceback" not in combined
    lines = lines_of(answer)
    assert len(lines) == 1, lines
    assert lines[0].startswith("PASS launch gate:"), lines
    assert "%d workflows checked" % len(launch_gate.WORKFLOW_SPECS) in lines[0]


def test_helper_skips_with_one_line_and_summary_for_one_missing_value(tmp_path):
    for workflow in launch_gate.WORKFLOW_SPECS:
        needs = list(launch_gate.needs_for(workflow))
        missing = needs[-1]
        present = {name: "present-value" for name in needs[:-1]}

        answer, summary, output = run_helper(ROOT, workflow, present, tmp_path)

        combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
        assert answer.returncode == 0, combined
        assert "Traceback" not in combined
        lines = lines_of(answer)
        assert lines == ["SKIP %s: needs %s." % (workflow, missing)], lines
        assert "Missing launch values: %s." % missing in summary, summary
        assert "ready=false" in output, output
        assert "missing=%s" % missing in output, output


def test_helper_skips_with_all_missing_values_named(tmp_path):
    for workflow in launch_gate.WORKFLOW_SPECS:
        needs = list(launch_gate.needs_for(workflow))

        answer, summary, output = run_helper(ROOT, workflow, {}, tmp_path)

        combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
        assert answer.returncode == 0, combined
        assert "Traceback" not in combined
        lines = lines_of(answer)
        assert lines == [
            "SKIP %s: needs %s." % (workflow, ", ".join(needs))
        ], lines
        for name in needs:
            assert name in summary, (name, summary)
        assert "ready=false" in output, output


def test_helper_prints_ready_and_no_skip_when_every_value_is_set(tmp_path):
    for workflow in launch_gate.WORKFLOW_SPECS:
        needs = list(launch_gate.needs_for(workflow))
        env = {name: "present-value" for name in needs}

        answer, summary, output = run_helper(ROOT, workflow, env, tmp_path)

        combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
        assert answer.returncode == 0, combined
        assert "Traceback" not in combined
        lines = lines_of(answer)
        assert lines == ["READY %s: all launch values are set." % workflow], lines
        assert "SKIP " not in answer.stdout, lines
        assert summary == "", summary
        assert "ready=true" in output, output


def test_docs_list_every_gated_workflow_and_exact_value():
    text = (ROOT / "docs" / "audits" / "launch-gated-workflows.md").read_text(
        encoding="utf-8"
    )
    for workflow, spec in launch_gate.WORKFLOW_SPECS.items():
        assert workflow in text, workflow
        assert spec["file"] in text, spec["file"]
        for job in spec["jobs"]:
            assert job in text, job
        for name in spec["needs"]:
            assert name in text, (workflow, name)
    for phrase in (
        "SKIP <workflow>: needs <missing names>.",
        "a missing value that is not named in the skip line",
        "a job that reaches the network with a missing value",
        "a skip line written while every value is set",
        "a skip that returns a pass to a dependent step",
        "any workflow that needs a value but has no skip step at all",
        "VACUA_SECRET_KEY",
    ):
        assert phrase in text, phrase
    operations = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    assert "launch-gated-workflows.md" in operations
    assert "SKIP <workflow>: needs" in operations


def test_break_missing_value_not_named_in_skip_line_turns_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "launch_gate.py",
        '        names = ", ".join(missing)\n',
        '        names = ", ".join(missing[:-1])\n',
    )

    answer = run_checker(repo)

    assert_checker_failure(
        answer, "a missing value that is not named in the skip line:"
    )


def test_break_job_reaches_network_before_gate_turns_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / ".github" / "workflows" / "store-backup.yml",
        "      - name: Check launch values\n",
        "      - name: Network before the gate\n"
        "        run: echo network\n"
        "      - name: Check launch values\n",
    )

    answer = run_checker(repo)

    assert_checker_failure(
        answer, "a job that reaches the network with a missing value:"
    )


def test_break_skip_line_when_all_values_set_turns_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "launch_gate.py",
        "    if missing:\n",
        "    if True:\n",
    )

    answer = run_checker(repo)

    assert_checker_failure(
        answer, "a skip line written while every value is set:"
    )


def test_break_skip_passes_to_a_dependent_step_turns_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / ".github" / "workflows" / "store-backup.yml",
        "      - name: Back up the live store\n"
        "        if: steps.launch_gate.outputs.ready == 'true'\n"
        "        env:\n",
        "      - name: Back up the live store\n"
        "        env:\n",
    )

    answer = run_checker(repo)

    assert_checker_failure(
        answer, "a skip that returns a pass to a dependent step:"
    )


def test_break_workflow_without_skip_step_turns_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / ".github" / "workflows" / "store-backup.yml",
        "      - name: Check launch values\n"
        "        id: launch_gate\n"
        "        env:\n"
        "          VACUA_BASE_URL: ${{ vars.VACUA_BASE_URL }}\n"
        "          VACUA_OWNER_TOKEN: ${{ secrets.VACUA_OWNER_TOKEN }}\n"
        "          VACUA_BACKUP_KEY: ${{ secrets.VACUA_BACKUP_KEY }}\n"
        '        run: python3 scripts/launch_gate.py "store backup"\n',
        "",
    )

    answer = run_checker(repo)

    assert_checker_failure(
        answer, "any workflow that needs a value but has no skip step at all:"
    )
