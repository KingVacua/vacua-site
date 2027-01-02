#!/usr/bin/env python3
"""One shared front gate for launch-gated workflows.

Each scheduled workflow that needs a launch value calls this helper as its
first step after checkout. The catalog below is the one place to change which
workflow needs which values.

When a value is missing the helper prints one plain line:

    SKIP <workflow>: needs <missing names>.

It writes the missing names to the step summary (GITHUB_STEP_SUMMARY), sets
``ready=false`` in GITHUB_OUTPUT, makes no network call and exits 0. When every
value is set it prints one READY line, sets ``ready=true`` and exits 0. The
workflow steps after the gate start only when ``ready`` is ``true``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SKIP_TEMPLATE = "SKIP %s: needs %s."
READY_TEMPLATE = "READY %s: all launch values are set."

# Display name -> file, gated jobs and the exact values each job needs.
# Keep this table in step with docs/audits/launch-gated-workflows.md.
WORKFLOW_SPECS = {
    "audit poll": {
        "file": "audit-poll.yml",
        "jobs": ("poll",),
        "needs": (
            "DATABASE_URL",
            "VACUA_EMAIL_SENDER",
            "RESEND_API_KEY",
            "VACUA_INTAKE_URL",
            "VACUA_INTAKE_TOKEN",
        ),
        "optional": ("VACUA_REQUEST_EMAIL",),
    },
    "domain cutover": {
        "file": "cutover.yml",
        "jobs": ("cutover",),
        "needs": ("VACUA_BASE_URL", "VACUA_EMAIL_SENDER"),
    },
    "launch readiness": {
        "file": "launch-readiness.yml",
        "jobs": ("readiness",),
        "needs": ("VACUA_BASE_URL", "VACUA_OWNER_TOKEN", "VACUA_EMAIL_SENDER"),
    },
    "live watch": {
        "file": "live-watch.yml",
        "jobs": ("watch",),
        "needs": ("VACUA_BASE_URL", "VACUA_OWNER_TOKEN", "VACUA_BYPASS_TOKEN"),
    },
    "live site check": {
        "file": "live-site-check.yml",
        "jobs": ("check",),
        "needs": ("VACUA_BASE_URL", "VACUA_BYPASS_TOKEN"),
    },
    "site health": {
        "file": "site-health.yml",
        "jobs": ("health",),
        "needs": ("VACUA_BASE_URL",),
    },
    "work calls": {
        "file": "loop-calls.yml",
        "jobs": ("calls",),
        "needs": ("VACUA_BASE_URL",),
    },
    "performance budget": {
        "file": "perf-budget.yml",
        "jobs": ("budget",),
        "needs": ("VACUA_BASE_URL",),
    },
    "owner digest": {
        "file": "owner-digest.yml",
        "jobs": ("digest",),
        "needs": (
            "DATABASE_URL",
            "VACUA_EMAIL_SENDER",
            "RESEND_API_KEY",
        ),
    },
    "retention": {
        "file": "retention.yml",
        "jobs": ("retention",),
        "needs": (
            "VACUA_BASE_URL",
            "VACUA_OWNER_TOKEN",
            "DATABASE_URL",
            "VACUA_BACKUP_KEY",
        ),
    },
    "store backup": {
        "file": "store-backup.yml",
        "jobs": ("backup",),
        "needs": ("VACUA_BASE_URL", "VACUA_OWNER_TOKEN", "VACUA_BACKUP_KEY"),
    },
    "store integrity": {
        "file": "store-integrity.yml",
        "jobs": ("live",),
        "needs": ("VACUA_BASE_URL", "VACUA_OWNER_TOKEN", "VACUA_BACKUP_KEY"),
    },
}


def needs_for(workflow: str) -> tuple[str, ...]:
    """Return the exact value names one workflow needs."""
    return tuple(WORKFLOW_SPECS[workflow]["needs"])


def _value_is_set(source, name: str) -> bool:
    try:
        value = source.get(name, "")
    except Exception:
        return False
    return isinstance(value, str) and bool(value.strip())


def missing_values(workflow: str, source=None) -> list[str]:
    """Return the needed names that are empty or absent, in catalog order."""
    env = os.environ if source is None else source
    return [name for name in needs_for(workflow) if not _value_is_set(env, name)]


def _write_github_file(env, name: str, text: str) -> None:
    path = env.get(name, "") if env is not None else os.environ.get(name, "")
    if not isinstance(path, str) or not path.strip():
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        pass


def run(
    workflow: str,
    env=None,
    out=print,
    output_path: str | None = None,
    summary_path: str | None = None,
) -> int:
    """Check one workflow's launch values and write the GitHub step files."""
    source = os.environ if env is None else env
    if workflow not in WORKFLOW_SPECS:
        out("FAIL launch gate: unknown workflow %s." % workflow)
        return 1
    missing = missing_values(workflow, source)
    if missing:
        names = ", ".join(missing)
        out(SKIP_TEMPLATE % (workflow, names))
        summary = (
            "## SKIP %s\n\n"
            "This run made no network call and changed nothing.\n\n"
            "Missing launch values: %s.\n" % (workflow, names)
        )
        if summary_path is None:
            _write_github_file(source, "GITHUB_STEP_SUMMARY", summary)
        elif summary_path:
            try:
                with open(summary_path, "a", encoding="utf-8") as handle:
                    handle.write(summary)
            except OSError:
                pass
        output = "ready=false\nmissing=%s\n" % names
        if output_path is None:
            _write_github_file(source, "GITHUB_OUTPUT", output)
        elif output_path:
            try:
                with open(output_path, "a", encoding="utf-8") as handle:
                    handle.write(output)
            except OSError:
                pass
        return 0
    out(READY_TEMPLATE % workflow)
    output = "ready=true\n"
    if output_path is None:
        _write_github_file(source, "GITHUB_OUTPUT", output)
    elif output_path:
        try:
            with open(output_path, "a", encoding="utf-8") as handle:
                handle.write(output)
        except OSError:
            pass
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        out("Error: usage: python3 scripts/launch_gate.py <workflow>")
        return 1
    return run(args[0], out=out)


if __name__ == "__main__":
    raise SystemExit(main())
