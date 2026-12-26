#!/usr/bin/env python3
"""Run every site check in order and print one plain result.

Run with:

    python scripts/site_check.py

Each check runs as its own script or test command. A failing or crashing check
does not stop the rest. The script prints one plain line per check and a last
line of "All checks passed." or "Failed: name, name.". It exits non-zero when
any check fails.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TIMEOUT = 600
MAX_DETAIL = 240


@dataclass(frozen=True)
class Check:
    name: str
    argv: tuple[str, ...]
    timeout: int = DEFAULT_TIMEOUT


def default_checks(python: str = sys.executable) -> list[Check]:
    """Return every site check in the order the self check runs them."""
    scripts = ROOT / "scripts"

    def script(name: str) -> str:
        return str(scripts / name)

    return [
        Check("foundation_check", (python, script("foundation_check.py"))),
        Check("ci_fixes_check", (python, script("ci_fixes_check.py"))),
        Check("public_words_check", (python, script("public_words_check.py"))),
        Check("name_check", (python, script("name_check.py"))),
        Check("link_check", (python, script("link_check.py"))),
        Check("a11y_check", (python, script("a11y_check.py"))),
        Check("check_phone_layout", (python, script("check_phone_layout.py"))),
        Check("access_check", (python, script("access_check.py"))),
        Check(
            "store_roundtrip_check",
            (python, script("store_roundtrip_check.py")),
        ),
        Check("env_check", (python, script("env_check.py"))),
        Check("launch_check", (python, script("launch_check.py"), "--allow-marked")),
        Check("launch_report", (python, script("launch_report.py"))),
        Check("launch_doc_check", (python, script("launch_doc_check.py"))),
        Check("truth_guard", (python, script("truth_guard.py"))),
        Check("machine_readable_check", (python, script("machine_readable_check.py"))),
        Check("godot_check", (python, script("godot_check.py"))),
        Check("tests", (python, "-m", "pytest", "-q")),
    ]


def _lines(output: str) -> list[str]:
    return [line.strip() for line in output.splitlines() if line.strip()]


def _short(text: str) -> str:
    clean = " ".join(text.split())
    if len(clean) <= MAX_DETAIL:
        return clean
    return clean[: MAX_DETAIL - 3] + "..."


def _strip_label(line: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        if line.startswith(label):
            return line[len(label) :].strip()
    return line


def _pass_detail(output: str) -> str:
    lines = _lines(output)
    for line in lines:
        if line.startswith("PASS:") or line.startswith("PASS "):
            detail = _strip_label(line, ("PASS:", "PASS "))
            if detail:
                return _short(detail)
    return "ok"


def _fail_detail(output: str, returncode: int) -> str:
    lines = _lines(output)
    crashed = any("Traceback (most recent call last)" in line for line in lines)
    if crashed:
        detail = lines[-1] if lines else "exited with code %d" % returncode
        if "Traceback" in detail:
            detail = "exited with code %d" % returncode
        return "check crashed: " + _short(detail)
    for line in lines:
        if line.startswith("FAIL"):
            return _short(_strip_label(line, ("FAIL:", "FAIL ")))
    if lines:
        return _short(lines[-1])
    return "exited with code %d" % returncode


def run_check(check: Check, cwd: Path = ROOT, env=None) -> tuple[bool, str]:
    """Run one check and return (passed, plain one-line detail)."""
    try:
        answer = subprocess.run(
            list(check.argv),
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=check.timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "timed out after %s seconds" % check.timeout
    except OSError as error:
        return False, "check crashed: " + _short(str(error))
    output = (answer.stdout or "") + "\n" + (answer.stderr or "")
    if answer.returncode == 0:
        return True, _pass_detail(output)
    return False, _fail_detail(output, answer.returncode)


def run(
    checks: list[Check] | None = None,
    out=print,
    cwd: Path = ROOT,
    env=None,
) -> int:
    """Run every check in order, print one line per check and the result line."""
    items = default_checks() if checks is None else checks
    failed: list[str] = []
    for check in items:
        passed, detail = run_check(check, cwd=cwd, env=env)
        if passed:
            out("PASS %s: %s" % (check.name, detail))
        else:
            failed.append(check.name)
            out("FAIL %s: %s" % (check.name, detail))
    if failed:
        out("Failed: %s." % ", ".join(failed))
        return 1
    out("All checks passed.")
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        out("Error: site_check takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main())
