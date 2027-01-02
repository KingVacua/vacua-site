#!/usr/bin/env python3
"""Check that every launch-gated workflow skips cleanly and never hides a break.

Run with:

    python3 scripts/launch_gate_check.py

It prints one PASS line when clean, or one plain FAIL line per fault, then a
summary line, and exits non-zero on any fault. The five refusals are:

- a missing value that is not named in the skip line
- a job that reaches the network with a missing value
- a skip line written while every value is set
- a skip that returns a pass to a dependent step
- any workflow that needs a value but has no skip step at all

No network call is made. The helper is run in a child process with a temporary
step summary and output file.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import launch_gate  # noqa: E402

WORKFLOW_DIR = ROOT / ".github" / "workflows"
READY_GUARD_RE = re.compile(
    r"""steps\.(?P<id>[A-Za-z0-9_-]+)\.outputs\.ready\s*==\s*['"]true['"]"""
)
LAUNCH_ENV_RE = re.compile(r"\$\{\{\s*(?:secrets|vars)\.([A-Z0-9_]+)\s*\}\}")

# Only values that are real launch values (listed in scripts/launch_gate.py)
# make a workflow launch-gated. Other secrets (for example the CI-only
# VACUA_SAFEBROWSING_KEY) are not launch values and do not require a gate.
LAUNCH_VALUE_NAMES = set()
for _spec in getattr(launch_gate, "WORKFLOW_SPECS", {}).values():
    LAUNCH_VALUE_NAMES.update(_spec.get("needs", ()) or ())
    LAUNCH_VALUE_NAMES.update(_spec.get("optional", ()) or ())


def _load_yaml(path: Path):
    import yaml

    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _step_label(step: dict, index: int) -> str:
    return str(step.get("name") or step.get("uses") or "step %d" % (index + 1))


def _is_checkout(step: dict) -> bool:
    return str(step.get("uses", "")).startswith("actions/checkout@")


def _find_gate(steps: list[dict]):
    for index, step in enumerate(steps):
        run = str(step.get("run", ""))
        if "scripts/launch_gate.py" in run:
            return index, step
    return None, None


def _gate_target(run: str) -> str:
    try:
        tokens = shlex.split(run)
    except ValueError:
        return ""
    for index, token in enumerate(tokens):
        if token.endswith("scripts/launch_gate.py"):
            return tokens[index + 1] if index + 1 < len(tokens) else ""
    return ""


def _helper_command(root: Path, workflow: str, env_values: dict[str, str]):
    with tempfile.TemporaryDirectory() as folder:
        summary = Path(folder) / "summary.md"
        output = Path(folder) / "output.txt"
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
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
    lines = [line.strip() for line in answer.stdout.splitlines() if line.strip()]
    return answer, lines, summary_text, output_text


def _check_skip_line(root: Path, faults: list[str]) -> None:
    for workflow in launch_gate.WORKFLOW_SPECS:
        needs = list(launch_gate.needs_for(workflow))
        answer, lines, summary, output = _helper_command(root, workflow, {})
        combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
        if answer.returncode != 0 or "Traceback" in combined:
            faults.append(
                "FAIL a missing value that is not named in the skip line: "
                "%s helper did not stop cleanly" % workflow
            )
            continue
        if len(lines) != 1 or not lines[0].startswith("SKIP %s: needs " % workflow):
            faults.append(
                "FAIL a missing value that is not named in the skip line: "
                "%s helper did not print one plain SKIP line" % workflow
            )
            continue
        line = lines[0]
        names_text = line[len("SKIP %s: needs " % workflow) :]
        if names_text.endswith("."):
            names_text = names_text[:-1]
        named = [part.strip() for part in names_text.split(",") if part.strip()]
        omitted = [name for name in needs if name not in named]
        if omitted:
            faults.append(
                "FAIL a missing value that is not named in the skip line: "
                "%s skip line did not name %s"
                % (workflow, ", ".join(omitted))
            )
        if not all(name in summary for name in needs):
            faults.append(
                "FAIL a missing value that is not named in the skip line: "
                "%s step summary did not say which values are missing" % workflow
            )
        if "ready=false" not in output:
            faults.append(
                "FAIL a missing value that is not named in the skip line: "
                "%s helper did not write ready=false" % workflow
            )

        all_set = {name: "present-value" for name in needs}
        answer, lines, _summary, output = _helper_command(root, workflow, all_set)
        combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
        if (
            answer.returncode != 0
            or "Traceback" in combined
            or any(line.startswith("SKIP ") for line in lines)
        ):
            faults.append(
                "FAIL a skip line written while every value is set: "
                "%s helper skipped with all needed values present" % workflow
            )
        elif "ready=true" not in output:
            faults.append(
                "FAIL a skip line written while every value is set: "
                "%s helper did not write ready=true" % workflow
            )


def _job_has_launch_env(job: dict) -> bool:
    for step in job.get("steps") or []:
        env = step.get("env") or {}
        if not isinstance(env, dict):
            continue
        for value in env.values():
            if isinstance(value, str):
                for name in LAUNCH_ENV_RE.findall(value):
                    if name in LAUNCH_VALUE_NAMES:
                        return True
    return False


def _check_workflows(root: Path, faults: list[str]) -> None:
    workflow_dir = root / ".github" / "workflows"
    catalogued = {}
    for workflow, spec in launch_gate.WORKFLOW_SPECS.items():
        file_name = spec["file"]
        catalogued.setdefault(file_name, {})
        for job_name in spec["jobs"]:
            catalogued[file_name][job_name] = workflow

    for path in sorted(workflow_dir.glob("*.yml")):
        data = _load_yaml(path)
        jobs = data.get("jobs") or {}
        for job_name, job in jobs.items():
            expected_workflow = catalogued.get(path.name, {}).get(job_name)
            steps = job.get("steps") or []
            gate_index, gate_step = _find_gate(steps)
            if expected_workflow is None:
                if gate_step is not None:
                    faults.append(
                        "FAIL any workflow that needs a value but has no skip step at all: "
                        "%s job %s has a gate step not listed in the shared catalog"
                        % (path.name, job_name)
                    )
                elif _job_has_launch_env(job):
                    faults.append(
                        "FAIL any workflow that needs a value but has no skip step at all: "
                        "%s job %s reads a launch value with no gate step"
                        % (path.name, job_name)
                    )
                continue
            if gate_step is None:
                faults.append(
                    "FAIL any workflow that needs a value but has no skip step at all: "
                    "%s job %s has no launch gate step"
                    % (path.name, job_name)
                )
                continue
            target = _gate_target(str(gate_step.get("run", "")))
            if target != expected_workflow:
                faults.append(
                    "FAIL any workflow that needs a value but has no skip step at all: "
                    "%s job %s gate names %r, expected %r"
                    % (path.name, job_name, target, expected_workflow)
                )
            gate_env = gate_step.get("env") or {}
            missing_env = [
                name
                for name in launch_gate.needs_for(expected_workflow)
                if not str(gate_env.get(name, "")).strip()
            ]
            if missing_env:
                faults.append(
                    "FAIL any workflow that needs a value but has no skip step at all: "
                    "%s job %s gate does not read %s"
                    % (path.name, job_name, ", ".join(missing_env))
                )
            allowed = set(launch_gate.needs_for(expected_workflow)) | set(
                launch_gate.WORKFLOW_SPECS[expected_workflow].get("optional", ())
            )
            used = set()
            for step in steps:
                step_env = step.get("env") or {}
                if not isinstance(step_env, dict):
                    continue
                for value in step_env.values():
                    if isinstance(value, str):
                        used.update(
                            name
                            for name in LAUNCH_ENV_RE.findall(value)
                            if name in LAUNCH_VALUE_NAMES
                        )
            for name in sorted(used - allowed):
                faults.append(
                    "FAIL a missing value that is not named in the skip line: "
                    "%s job %s uses %s but the gate does not read it"
                    % (path.name, job_name, name)
                )
            gate_id = str(gate_step.get("id", "")).strip()
            if not gate_id:
                faults.append(
                    "FAIL a skip that returns a pass to a dependent step: "
                    "%s job %s gate step has no id for its ready output"
                    % (path.name, job_name)
                )
            for index, step in enumerate(steps[:gate_index]):
                if not _is_checkout(step):
                    faults.append(
                        "FAIL a job that reaches the network with a missing value: "
                        "%s job %s step %s runs before the launch gate"
                        % (path.name, job_name, _step_label(step, index))
                    )
            for index, step in enumerate(steps[gate_index + 1 :], gate_index + 1):
                condition = str(step.get("if", ""))
                guard = READY_GUARD_RE.search(condition)
                if not guard or (gate_id and guard.group("id") != gate_id):
                    faults.append(
                        "FAIL a skip that returns a pass to a dependent step: "
                        "%s job %s step %s is not guarded by steps.%s.outputs.ready == 'true'"
                        % (
                            path.name,
                            job_name,
                            _step_label(step, index),
                            gate_id or "launch_gate",
                        )
                    )
            for other_name, other_job in jobs.items():
                if other_name == job_name:
                    continue
                needs = other_job.get("needs")
                needed = [needs] if isinstance(needs, str) else list(needs or [])
                if job_name not in needed:
                    continue
                condition = str(other_job.get("if", ""))
                if not re.search(
                    r"needs\.%s\.outputs\.ready\s*==\s*['\"]1['\"]"
                    % re.escape(job_name),
                    condition,
                ):
                    faults.append(
                        "FAIL a skip that returns a pass to a dependent step: "
                        "%s job %s runs after gated job %s without checking its ready output"
                        % (path.name, other_name, job_name)
                    )

    for file_name, jobs in catalogued.items():
        path = workflow_dir / file_name
        if not path.exists():
            faults.append(
                "FAIL any workflow that needs a value but has no skip step at all: "
                "%s is missing" % file_name
            )
            continue
        data = _load_yaml(path)
        present = data.get("jobs") or {}
        for job_name in jobs:
            if job_name not in present:
                faults.append(
                    "FAIL any workflow that needs a value but has no skip step at all: "
                    "%s job %s is missing" % (file_name, job_name)
                )


def check(root: Path | str = ROOT) -> list[str]:
    """Return every FAULT line for one repo checkout."""
    root_path = Path(root)
    faults: list[str] = []
    _check_skip_line(root_path, faults)
    _check_workflows(root_path, faults)
    return faults


def main(argv: list[str] | None = None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        out("Error: launch_gate_check takes no arguments")
        return 1
    faults = check(ROOT)
    for line in faults:
        out(line)
    if faults:
        out("FAIL launch gate: %d fault(s) found." % len(faults))
        return 1
    out(
        "PASS launch gate: %d workflows checked; skip lines, step summaries and step guards are sound."
        % len(launch_gate.WORKFLOW_SPECS)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
