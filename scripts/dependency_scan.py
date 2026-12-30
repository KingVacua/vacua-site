#!/usr/bin/env python3
"""Scan pinned dependencies for known vulnerabilities.

Usage:
    python scripts/dependency_scan.py
    python scripts/dependency_scan.py --requirements requirements-dev.txt
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REQUIREMENTS = ROOT / "requirements-dev.txt"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan pinned dependencies.")
    parser.add_argument("--requirements", default=str(DEFAULT_REQUIREMENTS))
    args = parser.parse_args(argv)

    requirements = Path(args.requirements)
    if not requirements.is_absolute():
        requirements = (Path.cwd() / requirements).resolve()
    if not requirements.is_file():
        print(f"Dependency scan: missing requirements file {requirements}.")
        return 1

    pip_audit = shutil.which("pip-audit")
    if pip_audit is None:
        venv_audit = Path(sys.executable).with_name("pip-audit")
        if venv_audit.is_file():
            pip_audit = str(venv_audit)
    if pip_audit is not None:
        command = [pip_audit, "-r", str(requirements)]
    else:
        try:
            import pip_audit  # noqa: F401
        except ImportError:
            print("Dependency scan: pip-audit is not installed.")
            return 1
        command = [sys.executable, "-m", "pip_audit", "-r", str(requirements)]

    completed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    findings = [line for line in output.splitlines() if line.strip()]

    if completed.returncode != 0:
        # pip-audit returns non-zero when vulnerabilities are found.
        count = sum(1 for line in findings if "PYSEC-" in line or "GHSA-" in line or "CVE-" in line)
        if count == 0:
            count = len([line for line in findings if line.strip() and not line.lower().startswith("found ")])
        print(f"Dependency scan: vulnerable packages found ({len(findings)} finding lines).")
        for line in findings:
            print(line)
        return 1

    print("Dependency scan: clean (0 known vulnerabilities).")
    if findings:
        for line in findings:
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
