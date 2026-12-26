"""Check workflow permission and concurrency rules."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"


def _load(name: str) -> dict:
    with (WORKFLOWS / name).open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


EXPECTED = {
    ("ci.yml", "test"): {"contents": "read"},
    ("ci.yml", "postgres"): {"contents": "read"},
    ("ci.yml", "rehearsal"): {"contents": "read"},
    ("ci.yml", "container"): {"contents": "read"},
    ("ci.yml", "godot"): {"contents": "read"},
    ("pre-push-audit.yml", "audit"): {"contents": "read"},
    ("signup-e2e.yml", "signup"): {"contents": "read"},
    ("site-self-check.yml", "report"): {"issues": "write"},
}


def check_workflows(root: Path) -> None:
    workflows_dir = root / ".github" / "workflows"
    for (filename, job_name), expected in EXPECTED.items():
        data = yaml.safe_load((workflows_dir / filename).read_text(encoding="utf-8"))
        jobs = data.get("jobs", {}) or {}
        assert job_name in jobs, f"{filename}:{job_name} missing"
        actual = jobs[job_name].get("permissions")
        assert actual == expected, (
            f"{filename}:{job_name} permissions {actual!r} != {expected!r}"
        )

    # No job may grant write access to repository contents.
    for filename in ("ci.yml", "pre-push-audit.yml", "signup-e2e.yml", "site-self-check.yml"):
        data = yaml.safe_load((workflows_dir / filename).read_text(encoding="utf-8"))
        for job_name, job in (data.get("jobs", {}) or {}).items():
            perms = job.get("permissions") or {}
            assert perms.get("contents") != "write", (
                f"{filename}:{job_name} has contents: write"
            )
            for key, value in perms.items():
                if key != "issues":
                    assert value != "write", (
                        f"{filename}:{job_name} has {key}: write"
                    )

    # Both concurrency groups must end with the commit sha.
    for filename, expected_suffix in (
        ("pre-push-audit.yml", "-${{ github.sha }}"),
        ("signup-e2e.yml", "-${{ github.sha }}"),
    ):
        data = yaml.safe_load((workflows_dir / filename).read_text(encoding="utf-8"))
        group = (data.get("concurrency") or {}).get("group", "")
        assert str(group).endswith(expected_suffix), (
            f"{filename} concurrency group {group!r} does not end with {expected_suffix!r}"
        )


def test_workflow_permissions_and_concurrency():
    check_workflows(ROOT)


def test_godot_job_pins_download_checksum_and_runs_checks():
    data = _load("ci.yml")
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    job = data["jobs"]["godot"]
    runs = " ".join(step.get("run", "") for step in job["steps"])
    assert "sha256sum -c -" in runs
    assert "game/config/toolchain.json" in runs
    assert "python3 scripts/godot_check.py --require-godot" in runs
    assert "python3 scripts/game_bench.py --headless" in runs
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in text


def test_break_removing_permission_fails():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        shutil.copytree(ROOT / ".github", tmp / ".github")
        target = tmp / ".github" / "workflows" / "ci.yml"
        text = target.read_text(encoding="utf-8")
        # Remove the permission block from the test job.
        text = text.replace(
            "  test:\n    name: Unit tests\n    runs-on: ubuntu-24.04\n    timeout-minutes: 10\n    permissions:\n      contents: read\n",
            "  test:\n    name: Unit tests\n    runs-on: ubuntu-24.04\n    timeout-minutes: 10\n",
        )
        target.write_text(text, encoding="utf-8")
        try:
            check_workflows(tmp)
        except AssertionError:
            return
        raise AssertionError("check_workflows did not fail after removing a permission")
