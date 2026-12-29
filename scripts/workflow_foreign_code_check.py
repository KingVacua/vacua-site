#!/usr/bin/env python3
"""Scan GitHub workflow files for foreign or unreviewed code patterns.

The scan is intentionally local and dependency-free. It reads every YAML file in
``.github/workflows`` and reports one finding per matched line. ``--check``
exits non-zero when any finding exists.

Usage::

    python scripts/workflow_foreign_code_check.py
    python scripts/workflow_foreign_code_check.py --check
    python scripts/workflow_foreign_code_check.py /path/to/repository
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIRNAME = Path(".github") / "workflows"

DANGEROUS_TRIGGERS = ("pull_request_target", "workflow_run", "issue_comment")
SHELLS = ("bash", "sh", "zsh", "python", "python3", "perl", "ruby")
FLOATING_BRANCH_INSTALL = re.compile(
    r"(?:pip|uv pip|npm|yarn|pnpm|go|cargo)\s+install\b[^#\n]*"
    r"(?:@(?:main|master|dev|develop|trunk)\b|"
    r"#(?:main|master|dev|develop|trunk)\b)",
    re.IGNORECASE,
)
SHELL_PIPE = re.compile(
    r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:" + "|".join(SHELLS) + r")\b",
    re.IGNORECASE,
)
SHELL_EXEC = re.compile(
    r"\b(?:bash|sh|zsh)\b[^#\n]*\$\(\s*(?:curl|wget)\b",
    re.IGNORECASE,
)
MARKER_PATTERNS = (
    re.compile(r"#\s*foreign[-_ ]?code[-_ ]?allow\s*:\s*\S+", re.IGNORECASE),
    re.compile(r"#\s*allow[-_ ]?foreign[-_ ]?code\s*:\s*\S+", re.IGNORECASE),
    re.compile(r"#\s*workflow[-_ ]?foreign[-_ ]?code[-_ ]?allow\s*:\s*\S+", re.IGNORECASE),
)


class Finding:
    """One scanner finding."""

    def __init__(self, path: str, line: int, rule: str, message: str):
        self.path = path
        self.line = line
        self.rule = rule
        self.message = message
        self.file = path
        self.lineno = line
        self.line_number = line
        self.name = rule


    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.message}"


# Alias used by callers that expect a different name.
Issue = Finding


def has_allow_marker(line: str) -> bool:
    """Return True when the line names a reason for an allowed exception."""
    return any(pattern.search(line) for pattern in MARKER_PATTERNS)


def workflow_files(root: Path) -> list[Path]:
    """Return the workflow files for a repository or workflow directory."""
    root = Path(root)
    if root.is_dir() and root.name == "workflows" and root.parent.name == ".github":
        directory = root
    elif (root / WORKFLOW_DIRNAME).is_dir():
        directory = root / WORKFLOW_DIRNAME
    elif root.is_dir():
        directory = root
    else:
        directory = root
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.yml")) + sorted(directory.glob("*.yaml"))


def _relative_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _marker_allowed(line: str, finding: Finding | None = None) -> bool:
    return has_allow_marker(line)


def _is_run_header(stripped: str) -> bool:
    return bool(re.match(r"-?\s*run\s*:", stripped))


def _run_value(stripped: str) -> str:
    match = re.match(r"-?\s*run\s*:\s*(.*)$", stripped)
    return match.group(1).strip() if match else ""


def scan_text(path: Path, text: str, root: Path) -> list[Finding]:
    """Scan one workflow file and return findings."""
    findings: list[Finding] = []
    lines = text.splitlines()
    run_indent: int | None = None
    in_run = False
    has_network_download = "curl " in text.lower() or "wget " in text.lower()

    def add(line_number: int, rule: str, message: str, source_line: str | None = None) -> None:
        if source_line is None:
            source_line = lines[line_number - 1]
        if has_allow_marker(source_line):
            return
        findings.append(
            Finding(
                path=_relative_path(path, root),
                line=line_number,
                rule=rule,
                message=message,
            )
        )

    for number, raw_line in enumerate(lines, 1):
        stripped = raw_line.strip()
        indent = len(raw_line) - len(raw_line.lstrip())

        if _is_run_header(stripped):
            value = _run_value(stripped)
            if "${{" in raw_line:
                add(number, "inline-expression-in-run", "a ${{ }} expression is written directly in a run block; pass it through env and quote it")
            if SHELL_PIPE.search(raw_line):
                add(number, "downloaded-script-execution", "a downloaded script is piped straight into a shell")
            if SHELL_EXEC.search(raw_line):
                add(number, "downloaded-script-execution", "a downloaded script is executed by a shell")
            if FLOATING_BRANCH_INSTALL.search(raw_line):
                add(number, "floating-branch-install", "a package is installed from a floating branch")
            if re.search(r"\bgit\s+(?:add|commit|push)\b", raw_line) and has_network_download:
                add(number, "network-file-commit", "repo files are written from the network and then committed", raw_line)
            if value in {"", "|", ">", "|-", ">-", "|+", ">+", "|2", ">2"} or value.startswith("|") or value.startswith(">"):
                in_run = True
                run_indent = indent
            else:
                in_run = False
                run_indent = None
            continue

        if in_run:
            if stripped == "":
                continue
            if indent > (run_indent or 0):
                if "${{" in raw_line:
                    add(number, "inline-expression-in-run", "a ${{ }} expression is written directly in a run block; pass it through env and quote it")
                if SHELL_PIPE.search(raw_line):
                    add(number, "downloaded-script-execution", "a downloaded script is piped straight into a shell")
                if SHELL_EXEC.search(raw_line):
                    add(number, "downloaded-script-execution", "a downloaded script is executed by a shell")
                if FLOATING_BRANCH_INSTALL.search(raw_line):
                    add(number, "floating-branch-install", "a package is installed from a floating branch")
                if re.search(r"\bgit\s+(?:add|commit|push)\b", raw_line) and has_network_download:
                    add(number, "network-file-commit", "repo files are written from the network and then committed", raw_line)
                continue
            in_run = False
            run_indent = None

        # File-level patterns that do not need to be inside a run block.
        if stripped and not stripped.startswith("#"):
            if any(trigger in stripped for trigger in DANGEROUS_TRIGGERS):
                add(number, "untrusted-trigger", "an untrusted workflow trigger can check out or run attacker-controlled code")

        uses_match = re.search(r"uses:\s*([^#\s]+)", raw_line)
        if uses_match:
            uses_value = uses_match.group(1)
            if "@" in uses_value:
                ref = uses_value.rsplit("@", 1)[-1]
                if not re.fullmatch(r"[0-9a-fA-F]{40}", ref):
                    add(number, "unpinned-action", "a third-party action is pinned to a tag or branch instead of a full commit sha")

        if re.search(r"\b(?:curl|wget)\b", raw_line, re.IGNORECASE) and re.search(r"\|\s*(?:bash|sh|zsh)\b", raw_line, re.IGNORECASE):
            add(number, "downloaded-script-execution", "a downloaded script is piped straight into a shell")

    # Catch a network download followed by a commit anywhere in the same file.
    if has_network_download:
        for number, raw_line in enumerate(lines, 1):
            stripped = raw_line.strip()
            if stripped.startswith("#"):
                continue
            if re.search(r"\bgit\s+(?:add|commit|push)\b", raw_line):
                if not has_allow_marker(raw_line):
                    # Avoid duplicate findings from the run-block pass.
                    if not any(f.line == number and f.rule == "network-file-commit" for f in findings):
                        findings.append(
                            Finding(
                                path=_relative_path(path, root),
                                line=number,
                                rule="network-file-commit",
                                message="repo files are written from the network and then committed",
                            )
                        )

    findings.sort(key=lambda item: (item.line, item.rule))
    return findings


def scan(root: Path | str | None = None) -> list[Finding]:
    """Scan workflows and return all findings."""
    if root is None:
        root = ROOT
    root = Path(root)
    findings: list[Finding] = []
    for path in workflow_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        findings.extend(scan_text(path, text, root))
    return findings


# Compatibility names for callers and tests.
scan_workflows = scan
check = scan
check_workflows = scan
run_check = scan
scan_files = scan
findings_for = scan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", help="repository or workflow directory to scan")
    parser.add_argument("--root", help="repository or workflow directory to scan")
    parser.add_argument("--workflows-dir", help="workflow directory to scan")
    parser.add_argument("--check", action="store_true", help="exit non-zero when a finding exists")
    args = parser.parse_args(argv)

    root: Path | str
    if args.workflows_dir:
        root = Path(args.workflows_dir)
    elif args.root:
        root = Path(args.root)
    elif args.path:
        root = Path(args.path)
    else:
        root = ROOT

    found = scan(root)
    for item in found:
        print(item)
    if args.check and found:
        return 1
    if not found:
        print("PASS: no foreign code patterns found in workflows.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())