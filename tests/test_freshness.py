"""Tests for the public content freshness check."""
from __future__ import annotations

import copy
import importlib.util
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "freshness.py"
TODAY = date(2026, 12, 20)


def load_script():
    spec = importlib.util.spec_from_file_location("freshness", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


freshness = load_script()
BASE_CONTENT = freshness.load_content()
BASE_REPORT = freshness.load_sample_report()


class FakeGitHub:
    def __init__(self):
        self.issues = []
        self.created = 0
        self.updated = []

    def find_issue(self, title):
        found = [
            item
            for item in self.issues
            if item.get("title") == title and "pull_request" not in item
        ]
        found.sort(key=lambda item: item["number"])
        return found[0] if found else None

    def create_issue(self, title, body):
        number = max((item["number"] for item in self.issues), default=0) + 1
        item = {
            "number": number,
            "title": title,
            "body": body,
            "state": "open",
            "assignees": [freshness.ASSIGNEE],
        }
        self.issues.append(item)
        self.created += 1
        return item

    def update_issue(self, number, body):
        for item in self.issues:
            if item["number"] == number:
                item["body"] = body
                self.updated.append(number)
                return item
        return None


def env_for(**overrides):
    env = {
        "GH_TOKEN": "ghp_FAKE_FRESHNESS_TOKEN_0123456789",
        "GITHUB_REPOSITORY": "KingVacua/vacua-site",
    }
    env.update(overrides)
    return env


def fresh_inputs(templates=None):
    return (
        copy.deepcopy(BASE_CONTENT),
        copy.deepcopy(BASE_REPORT),
        {"services.html": "<p>Last updated 2026-12-01.</p>"}
        if templates is None
        else templates,
    )


def run_freshness(content, report, templates, github=None, lines=None, now=None):
    github = FakeGitHub() if github is None else github
    lines = [] if lines is None else lines
    status = freshness.run(
        env=env_for(),
        out=lines.append,
        github=github,
        now=now or (lambda: "2026-12-20T07:29:00Z"),
        today=TODAY,
        content=content,
        sample_report=report,
        templates=templates,
    )
    return status, lines, github


def test_fresh_content_prints_one_summary_line_and_one_issue_line_per_item():
    content, report, templates = fresh_inputs()
    github = FakeGitHub()
    lines = []

    status, lines, _ = run_freshness(
        content, report, templates, github=github, lines=lines
    )

    assert status == 0, lines
    assert lines == [
        "Freshness: price ok; service name ok; promises ok; dated text fresh."
    ]
    assert len(github.issues) == 1
    issue = github.issues[0]
    assert issue["title"] == "Freshness"
    assert issue["assignees"] == ["KingVacua"]
    body = issue["body"]
    assert freshness.MARKER in body
    assert "Updated: 2026-12-20T07:29:00Z" in body
    assert "price: ok - 1 price mention agrees on $9.77 a month" in body
    assert (
        "service name: ok - VacuaInterval and GitHub Actions agree across "
        "public sources"
    ) in body
    assert (
        "promises: ok - no other mail, cancel any time, one mail and the "
        "status line agree"
    ) in body
    assert (
        "dated text: fresh - newest 2026-12-01 is 19 days old (limit 90 days) "
        "in templates/services.html"
    ) in body
    for name in freshness.ITEM_NAMES:
        assert sum(1 for line in body.splitlines() if line.startswith(name + ":")) == 1


def test_no_dated_text_is_fresh():
    content, report, _ = fresh_inputs()
    status, lines, github = run_freshness(content, report, {})

    assert status == 0, lines
    assert lines == [
        "Freshness: price ok; service name ok; promises ok; dated text fresh."
    ]
    assert "dated text: fresh - no dated text found" in github.issues[0]["body"]


def test_price_that_disagrees_is_reported_with_both_lines():
    content, report, _ = fresh_inputs()
    templates = {"services.html": "<p>Last updated 2026-12-01. Only $24.00 a month.</p>"}

    status, lines, github = run_freshness(content, report, templates)

    assert status == 1, lines
    assert lines == [
        "Freshness: price disagrees; service name ok; promises ok; dated text fresh."
    ]
    body = github.issues[0]["body"]
    assert (
        "price: disagrees - templates/services.html says $24.00 a month, "
        "expected $9.77 a month"
    ) in body


def test_missing_single_price_source_is_reported():
    content, report, templates = fresh_inputs()
    del content["pricing"]["price"]

    status, lines, github = run_freshness(content, report, templates)

    assert status == 1, lines
    assert "price: disagrees - pricing.price is missing" in github.issues[0]["body"]


def test_service_name_that_disagrees_is_reported():
    content, report, templates = fresh_inputs()
    content["universe"]["title"] = "The universe — Another Name"

    status, lines, github = run_freshness(content, report, templates)

    assert status == 1, lines
    assert lines == [
        "Freshness: price ok; service name disagrees; promises ok; dated text fresh."
    ]
    assert (
        "service name: disagrees - universe.title"
        in github.issues[0]["body"]
    )


def test_service_subject_that_disagrees_between_page_lines_is_reported():
    content, report, templates = fresh_inputs()
    content["services"]["heading"] = "I repair and watch GitLab CI."

    status, lines, github = run_freshness(content, report, templates)

    assert status == 1, lines
    assert "service name disagrees" in lines[0]
    assert (
        "services.heading names GitLab CI but services.description names "
        "GitHub Actions"
    ) in github.issues[0]["body"]


def test_promise_that_disagrees_is_reported():
    content, report, templates = fresh_inputs()
    content["privacy"]["what_happens"] = content["privacy"]["what_happens"].replace(
        "No other mail.", "We send a weekly mail."
    )

    status, lines, github = run_freshness(content, report, templates)

    assert status == 1, lines
    assert lines == [
        "Freshness: price ok; service name ok; promises disagree; dated text fresh."
    ]
    assert (
        "promises: disagree - privacy.what_happens does not say no other mail"
        in github.issues[0]["body"]
    )


def test_dated_text_over_90_days_is_stale():
    content, report, templates = fresh_inputs(
        {"old.html": "<p>Last updated 2026-08-01.</p>"}
    )

    status, lines, github = run_freshness(content, report, templates)

    assert status == 1, lines
    assert lines == [
        "Freshness: price ok; service name ok; promises ok; dated text stale."
    ]
    assert (
        "dated text: stale - newest 2026-08-01 is 141 days old (limit 90 days) "
        "in templates/old.html"
    ) in github.issues[0]["body"]


def test_dated_text_at_90_days_is_stale_and_89_days_is_fresh():
    content, report, _ = fresh_inputs()
    boundary = {"page.html": "<p>Updated 2026-09-21.</p>"}
    assert freshness.evaluate(
        content, report, boundary, today=TODAY
    )[3].ok is False

    recent = {"page.html": "<p>Updated 2026-09-22.</p>"}
    item = freshness.evaluate(content, report, recent, today=TODAY)[3]
    assert item.ok is True
    assert "89 days old" in item.detail


def test_dated_text_formats_and_content_dates_are_read():
    content, report, templates = fresh_inputs(
        {
            "a.html": "<p>December 1, 2026</p>",
            "b.html": "<p>20 November 2026</p>",
            "c.html": "<p>2026-11-05</p>",
        }
    )
    item = freshness.evaluate(content, report, templates, today=TODAY)[3]
    assert item.ok is True
    assert "2026-12-01" in item.detail


def test_second_run_updates_the_same_issue_in_place():
    content, report, templates = fresh_inputs()
    github = FakeGitHub()
    first_lines = []
    second_lines = []

    first, _, _ = run_freshness(
        content,
        report,
        templates,
        github=github,
        lines=first_lines,
        now=lambda: "2026-12-20T07:29:00Z",
    )
    second, _, _ = run_freshness(
        content,
        report,
        templates,
        github=github,
        lines=second_lines,
        now=lambda: "2026-12-21T07:29:00Z",
    )

    assert first == 0, first_lines
    assert second == 0, second_lines
    assert len(github.issues) == 1
    assert github.created == 1
    assert github.updated == [1]
    assert "Updated: 2026-12-20T07:29:00Z" not in github.issues[0]["body"]
    assert "Updated: 2026-12-21T07:29:00Z" in github.issues[0]["body"]


def test_fake_token_never_prints_into_output_or_issue():
    content, report, templates = fresh_inputs()
    token = "ghp_FAKE_FRESHNESS_TOKEN_0123456789"
    github = FakeGitHub()
    lines = []

    status, lines, _ = run_freshness(
        content, report, templates, github=github, lines=lines
    )

    assert status == 0, lines
    assert token not in "\n".join(lines)
    assert token not in github.issues[0]["body"]


def test_a_log_is_a_one_time_cadence_and_does_not_disagree_with_monthly_price():
    assert freshness._cadence("$5 a log") == "one time"
    content, report, templates = fresh_inputs()
    templates["fix_log.html"] = "<p>Broken build mail: $5 a log.</p>"

    item = freshness.check_price(content, report, templates)

    assert content["pricing"]["fix_log"] == "$5 a log"
    assert item.ok is True
    assert "1 price mention agrees on $9.77 a month" in item.detail


def test_real_repo_content_is_fresh_without_templates():
    github = FakeGitHub()
    lines = []
    status = freshness.run(
        env=env_for(),
        out=lines.append,
        github=github,
        now=lambda: "2026-12-20T07:29:00Z",
        today=TODAY,
    )

    assert status == 0, lines
    assert lines == [
        "Freshness: price ok; service name ok; promises ok; dated text fresh."
    ]
    assert "dated text: fresh - no dated text found" in github.issues[0]["body"]


def test_workflow_runs_freshness_daily_and_docs_name_both_commands():
    workflow = (
        ROOT / ".github" / "workflows" / "cutover.yml"
    ).read_text(encoding="utf-8")
    assert 'cron: "29 7 * * *"' in workflow
    assert "python scripts/freshness.py" in workflow
    audit = (ROOT / "docs" / "audits" / "domain-cutover.md").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (
        "python scripts/cutover_check.py",
        "python scripts/freshness.py",
        "Domain cutover",
        "Freshness",
        "90",
        "VACUA_BASE_URL",
        "VACUA_EMAIL_SENDER",
        "contact.address",
    ):
        assert text in audit, text
    assert "python scripts/cutover_check.py" in readme
    assert "python scripts/freshness.py" in readme
    assert "docs/audits/domain-cutover.md" in readme
