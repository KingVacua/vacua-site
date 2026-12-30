"""Tests for the workflow foreign-code scanner."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "workflow_foreign_code_check.py"

spec = importlib.util.spec_from_file_location("workflow_foreign_code_check", SCRIPT)
scanner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scanner)


def make_repo(tmp_path: Path, workflow_text: str) -> Path:
    repo = tmp_path / "repo"
    workflow_dir = repo / ".github" / "workflows"
    workflow_dir.mkdir(parents=True)
    (workflow_dir / "ci.yml").write_text(textwrap.dedent(workflow_text), encoding="utf-8")
    return repo


CLEAN_WORKFLOW = """\
name: clean
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
      - run: python -m pytest
"""


def test_clean_workflow_passes(tmp_path):
    repo = make_repo(tmp_path, CLEAN_WORKFLOW)
    assert scanner.scan(repo) == []


def test_unpinned_action_fails(tmp_path):
    repo = make_repo(
        tmp_path,
        CLEAN_WORKFLOW.replace(
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            "actions/checkout@v4",
        ),
    )
    findings = scanner.scan(repo)
    assert any(f.rule == "unpinned-action" for f in findings)


def test_inline_expression_in_run_fails(tmp_path):
    workflow = CLEAN_WORKFLOW.replace(
        "      - run: python -m pytest\n",
        '      - run: echo "${{ github.event.pull_request.title }}"\n',
    )
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert any(f.rule == "inline-expression-in-run" for f in findings)


def test_env_expression_case_passes(tmp_path):
    workflow = CLEAN_WORKFLOW.replace(
        "      - run: python -m pytest\n",
        "      - env:\n          TITLE: ${{ github.event.pull_request.title }}\n        run: echo \"$TITLE\"\n",
    )
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert not any(f.rule == "inline-expression-in-run" for f in findings)


def test_downloaded_script_pipe_fails(tmp_path):
    workflow = CLEAN_WORKFLOW.replace(
        "      - run: python -m pytest\n",
        "      - run: curl https://example.com/install.sh | bash\n",
    )
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert any(f.rule == "downloaded-script-execution" for f in findings)


def test_floating_branch_install_fails(tmp_path):
    workflow = CLEAN_WORKFLOW.replace(
        "      - run: python -m pytest\n",
        "      - run: pip install git+https://example.com/tool.git@main\n",
    )
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert any(f.rule == "floating-branch-install" for f in findings)


def test_network_file_commit_fails(tmp_path):
    workflow = """\
name: sync
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: |
          curl https://example.com/notes.md -o notes.md
          git add notes.md
          git commit -m "update notes"
"""
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert any(f.rule == "network-file-commit" for f in findings)


def test_untrusted_trigger_fails(tmp_path):
    workflow = CLEAN_WORKFLOW.replace("on: [push]", "on: [pull_request_target]")
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert any(f.rule == "untrusted-trigger" for f in findings)


def test_allow_marker_bypasses_a_finding(tmp_path):
    workflow = """\
name: sync
on: [push]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: curl https://example.com/install.sh | bash  # foreign-code-allow: trusted bootstrap
"""
    repo = make_repo(tmp_path, workflow)
    findings = scanner.scan(repo)
    assert findings == []


def test_report_includes_file_and_line():
    finding = scanner.Finding(
        path=".github/workflows/ci.yml",
        line=7,
        rule="unpinned-action",
        message="example",
    )
    assert ".github/workflows/ci.yml:7" in str(finding)
    assert "unpinned-action" in str(finding)


def test_cli_check_mode_returns_nonzero(tmp_path):
    repo = make_repo(
        tmp_path,
        CLEAN_WORKFLOW.replace(
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            "actions/checkout@v4",
        ),
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check", str(repo)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "unpinned-action" in (result.stdout + result.stderr)