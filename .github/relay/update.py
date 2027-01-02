#!/usr/bin/env python3
"""Apply the closed site health notes, docs and rule counts, then rebuild CI fixes."""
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
## 2027-01-02 - closed site health check mistook the construction 503 for an outage (K-218) - vacua-site

Seen: 2027-01-02

Symptom: the live watch skipped every page while the construction or read-only screen answered 503, so a real outage of `/healthz` or a closed route with a wrong code could not be told apart from the closed design.

Status: closed.

Cause (K-218): the only public monitor treated the construction screen as a reason to skip live checks, and it did not require `/healthz` 200, the closed-route set 503 with the construction body, and a response time budget to hold together while the site is closed.

Evidence: `.github/workflows/live-watch.yml` skips live checks on the construction note, and `docs/READ_ONLY_OPENING.md` says closed paths answer 503 with `Under construction.`; an outage that changed one route to 500 or `/healthz` to 503 looked the same as the closed site.

Fixed by: adding `.github/workflows/site-health.yml` every 15 minutes and `scripts/site_health.py`. The check requires `/healthz` 200, every route in the closed set 503 with the construction body, and each response under the 3 second budget. It retries one network blip, opens one `site health: <what broke>` issue, never opens a second while one is open, and closes it when the next run is green.

Did not work: running the open-site page checks under construction would report the closed design as a break; skipping the closed routes would hide a real 500 or a missing construction body.

Guard: tests/test_site_health.py

Prevention (K-218): when a site closes on purpose with a 503 answer, add a scheduled health check that treats the closed code and construction body as expected, still requires `/healthz` 200 and a response time budget, and opens one issue per real break.

Rule (K-218): a closed 503 page must be checked for the expected code and construction body, never skipped or treated as a site outage.
"""

DOC_PARAGRAPH = """A second monitor checks the closed site. `.github/workflows/site-health.yml`
runs every 15 minutes and calls `scripts/site_health.py`. It requires `/healthz`
to answer HTTP 200, every route in its closed set to answer HTTP 503 with the
construction body, and each answer to stay under the 3 second response time
budget. A closed 503 with the construction body is the closed design and not a
break. A network error is retried once and logged. A real failure opens one
issue titled `site health: <what broke>` with the route, the code it got, the
code it wanted and the time. It does not open a second issue while one is open,
and it closes that issue on the next green run. It needs the same
`VACUA_BASE_URL` repository variable as `live watch`.

"""


def main() -> int:
    causes = ROOT / "app" / "data" / "ci-causes.md"
    text = causes.read_text(encoding="utf-8")
    if "K-218" not in text:
        causes.write_text(text.rstrip("\n") + "\n" + CAUSE, encoding="utf-8")

    replace_once(
        ROOT / "docs" / "OPERATIONS.md",
        "When the live site does not answer, the issue it opens says the domain may not\n",
        DOC_PARAGRAPH
        + "When the live site does not answer, the issue it opens says the domain may not\n",
    )

    replace_once(
        ROOT / "tests" / "test_ci_fixes.py",
        "    assert len(entries) == 190\n",
        "    assert len(entries) == 191\n",
    )
    replace_once(
        ROOT / "tests" / "test_fix_library_sync.py",
        '    assert result["rule_count"] == 190\n',
        '    assert result["rule_count"] == 191\n',
    )
    replace_once(
        ROOT / "tests" / "test_fix_library_sync.py",
        'Last checked: 190 rules, synced on %s.</p>',
        'Last checked: 191 rules, synced on %s.</p>',
    )
    replace_once(
        ROOT / "tests" / "test_live_watch.py",
        '    issue_writers = {\n        "live-watch.yml",\n',
        '    issue_writers = {\n        "site-health.yml",\n        "live-watch.yml",\n',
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
    print("Applied K-218 and rebuilt the CI fix library.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
