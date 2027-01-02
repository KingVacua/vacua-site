#!/usr/bin/env python3
"""Drop the private owner route from the closed set, add K-220 and rebuild data."""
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
## 2027-01-02 - closed site health check expected the private owner route to answer the closed 503 (K-220) - vacua-site

Seen: 2027-01-02

Symptom: the first site health run failed on live and opened issue #276 with `/owner` reported as HTTP 503 without the construction body; a normal request to `/owner` without an owner token answers HTTP 404. The same run also saw `/healthz` answer HTTP 503 for about a minute.

Status: closed.

Cause (K-220): `CLOSED_ROUTES` in `scripts/site_health.py` included `/owner`, a private owner page. With no owner token the owner guard hides it with a 404 page, and a rolling deploy briefly answered plain 503 on every path, so the check treated a normal private route as a broken closed route.

Evidence: workflow run 53313339295 job 165105249224 on main `f7a8b07297708ca7bcf2d3ead1082788403facb5`; issue #276 body listed `/owner` Code got HTTP 503, wanted HTTP 503 with the construction body; direct requests after the run return `/owner` 404 and `/healthz` 200.

Fixed by: removing `/owner` from `CLOSED_ROUTES` in `scripts/site_health.py`, adding a guard test that keeps the private owner page out of the closed set, and describing the public-only closed set in `docs/OPERATIONS.md`.

Did not work: keeping `/owner` in the closed set reports a break while the site is closed by design; treating a 404 from `/owner` as the closed state would hide a real missing construction page on a public route.

Guard: tests/test_site_health.py

Prevention (K-220): keep the closed-route set to public routes that answer HTTP 503 with the construction body; never put a private owner, admin or API route in the closed set when its no-token answer is 404.

Rule (K-220): the closed site health check covers public closed routes only, never the private owner page.
"""


def main() -> int:
    site_health = ROOT / "scripts" / "site_health.py"
    text = site_health.read_text(encoding="utf-8")
    if '    "/owner",\n' in text:
        site_health.write_text(text.replace('    "/owner",\n', "", 1), encoding="utf-8")
    replace_once(
        ROOT / "tests" / "test_site_health.py",
        'def test_workflow_runs_every_fifteen_minutes_with_issue_write_only():\n',
        'def test_closed_routes_leave_private_owner_page_out():\n'
        '    assert "/owner" not in health.CLOSED_ROUTES\n'
        '    assert "/services" in health.CLOSED_ROUTES\n'
        '\n'
        '\n'
        'def test_workflow_runs_every_fifteen_minutes_with_issue_write_only():\n',
    )
    replace_once(
        ROOT / "docs" / "OPERATIONS.md",
        "A closed 503 with the construction body is the closed design and not a\nbreak.",
        "A closed 503 with the construction body is the closed design and not a\nbreak. The closed set is public routes only; the private `/owner` page is not\nin it because a request without an owner token answers 404.",
    )
    causes = ROOT / "app" / "data" / "ci-causes.md"
    text = causes.read_text(encoding="utf-8")
    if "K-220" not in text:
        causes.write_text(text.rstrip("\n") + "\n" + CAUSE, encoding="utf-8")
    replace_once(
        ROOT / "tests" / "test_ci_fixes.py",
        "    assert len(entries) == 192\n",
        "    assert len(entries) == 193\n",
    )
    replace_once(
        ROOT / "tests" / "test_fix_library_sync.py",
        '    assert result["rule_count"] == 192\n',
        '    assert result["rule_count"] == 193\n',
    )
    replace_once(
        ROOT / "tests" / "test_fix_library_sync.py",
        "Last checked: 192 rules, synced on %s.</p>",
        "Last checked: 193 rules, synced on %s.</p>",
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
    print("Applied K-220 and rebuilt the CI fix library.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
