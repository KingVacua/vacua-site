#!/usr/bin/env python3
"""Add site health to the launch gate, add K-219 and rebuild the CI fix library."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if new in text:
        return
    if old not in text:
        raise SystemExit("marker missing in %s" % path.name)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


CAUSE = """
## 2027-01-02 - new site health workflow read a launch value without the shared launch gate (K-219) - vacua-site

Seen: 2027-01-02

Symptom: the site tests job Unit tests failed at Test without a database, and the pre-push audit failed, because `scripts/launch_gate_check.py` reported that `site-health.yml` job health reads a launch value with no gate step.

Status: closed.

Cause (K-219): the new site health workflow read `VACUA_BASE_URL` directly, so it was not listed in the shared launch gate catalog and had no shared front gate step. The launch gate check refuses any workflow job that reads a launch value without the gate.

Evidence: the Unit tests and audit checks on PR #275 failed on head `2bb7826d66de7a913fabf69d30d0bc7b5e2ccae1`; local output was `FAIL any workflow that needs a value but has no skip step at all: site-health.yml job health reads a launch value with no gate step`.

Fixed by: adding `site health` to `scripts/launch_gate.py` with `VACUA_BASE_URL`, adding the shared Check launch values step to `site-health.yml` and guarding the health step with `steps.launch_gate.outputs.ready == 'true'`, and adding the workflow row to `docs/audits/launch-gated-workflows.md`.

Did not work: removing the launch value from the workflow would stop the check from knowing the site address; skipping the launch gate check would weaken the guard.

Guard: tests/test_launch_gate.py, tests/test_site_health.py

Prevention (K-219): when a new workflow reads a repository variable or secret that is a launch value, add it to `scripts/launch_gate.py`, add the shared gate step right after checkout, guard every later step with its ready output, and add the row to `docs/audits/launch-gated-workflows.md`.

Rule (K-219): every workflow job that reads a launch value needs the shared launch gate step and a catalog row.
"""


def main() -> int:
    replace_once(
        ROOT / "scripts" / "launch_gate.py",
        '    "performance budget": {\n',
        '    "site health": {\n'
        '        "file": "site-health.yml",\n'
        '        "jobs": ("health",),\n'
        '        "needs": ("VACUA_BASE_URL",),\n'
        '    },\n'
        '    "performance budget": {\n',
    )
    replace_once(
        ROOT / "docs" / "audits" / "launch-gated-workflows.md",
        "| `performance budget` |",
        "| `site health` | `.github/workflows/site-health.yml` | `health` | `VACUA_BASE_URL` | The closed site at `VACUA_BASE_URL`. |\n"
        "| `performance budget` |",
    )
    replace_once(
        ROOT / "docs" / "OPERATIONS.md",
        "and it closes that issue on the next green run. It needs the same\n`VACUA_BASE_URL` repository variable as `live watch`.",
        "and it closes that issue on the next green run. It needs the same\n`VACUA_BASE_URL` repository variable as `live watch`, and it uses the shared\nlaunch gate so it skips in plain words before the variable is set.",
    )
    replace_once(
        ROOT / "tests" / "test_site_health.py",
        '    runs = " ".join(step.get("run", "") for step in job["steps"])\n    assert "python3 scripts/site_health.py" in runs\n',
        '    runs = " ".join(step.get("run", "") for step in job["steps"])\n'
        '    assert "python3 scripts/site_health.py" in runs\n'
        '    gate = next(step for step in job["steps"] if step.get("id") == "launch_gate")\n'
        '    assert gate["env"] == {"VACUA_BASE_URL": "${{ vars.VACUA_BASE_URL }}"}\n'
        '    assert \'python3 scripts/launch_gate.py "site health"\' in gate["run"]\n'
        '    check_step = next(\n'
        '        step for step in job["steps"] if "python3 scripts/site_health.py" in step.get("run", "")\n'
        '    )\n'
        '    assert check_step.get("if") == "steps.launch_gate.outputs.ready == \'true\'"\n',
    )
    causes = ROOT / "app" / "data" / "ci-causes.md"
    text = causes.read_text(encoding="utf-8")
    if "K-219" not in text:
        causes.write_text(text.rstrip("\n") + "\n" + CAUSE, encoding="utf-8")
    replace_once(
        ROOT / "tests" / "test_ci_fixes.py",
        "    assert len(entries) == 191\n",
        "    assert len(entries) == 192\n",
    )
    replace_once(
        ROOT / "tests" / "test_fix_library_sync.py",
        '    assert result["rule_count"] == 191\n',
        '    assert result["rule_count"] == 192\n',
    )
    replace_once(
        ROOT / "tests" / "test_fix_library_sync.py",
        'Last checked: 191 rules, synced on %s.</p>',
        'Last checked: 192 rules, synced on %s.</p>',
    )
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_ci_fixes as builder

    markdown = causes.read_text(encoding="utf-8")
    builder.OUTPUT.write_text(
        builder.dump_document(builder.build_document(markdown)), encoding="utf-8"
    )
    builder.STATE.write_text(
        builder.dump_state(builder.state_document(markdown, "2027-01-02")),
        encoding="utf-8",
    )
    problems = builder.check() + builder.check_state()
    if problems:
        for problem in problems:
            print("FAIL: " + problem)
        return 1
    print("Applied K-219 and rebuilt the CI fix library.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
