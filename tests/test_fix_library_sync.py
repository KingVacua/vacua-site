"""Tests for the fix library sync, the stale check and the hub date line."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app import ci_fixes, main

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_ci_fixes as builder  # noqa: E402
import fix_library_stale as stale  # noqa: E402
import fix_library_sync as sync  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.store, "count_confirmed", lambda: None)
    monkeypatch.setattr(main.store, "ping", lambda: True)
    return TestClient(main.app)


def _load_workflow(name: str) -> dict:
    return yaml.load((WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


GIT_ID_RE = re.compile(
    r"(?<![\w-])git\s+(?:commit\b|rebase\b|pull\b[^\n]*--rebase\b)"
)
GIT_IDENTITY_KEYS = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
)


def _commit_steps_without_identity(text: str) -> list[str]:
    """Mirror P45 K-37: a git commit/rebase step needs identity in the same step."""
    data = yaml.load(text, Loader=yaml.BaseLoader)
    missing = []
    for job_name, job in (data.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            run = step.get("run") or ""
            command = GIT_ID_RE.search(run)
            if command is None:
                continue
            env = {}
            for source in (data.get("env"), job.get("env"), step.get("env")):
                if isinstance(source, dict):
                    env.update(source)
            if all(str(env.get(key, "")).strip() for key in GIT_IDENTITY_KEYS):
                continue
            prefix = run[: command.start()]
            has_name = re.search(
                r"git\s+config\s+(?:--local\s+)?user\.name\b", prefix
            )
            has_email = re.search(
                r"git\s+config\s+(?:--local\s+)?user\.email\b", prefix
            )
            if has_name and has_email:
                continue
            missing.append("%s:%s" % (job_name, step.get("name") or "unnamed step"))
    return missing


def _fixture_notes() -> str:
    """Base notes with one rule removed, one fix changed and one rule added."""
    text = builder.MARKDOWN.read_text(encoding="utf-8")
    blocks = re.split(r"(?=^## )", text, flags=re.M)
    kept = []
    removed = False
    for block in blocks:
        if "(K-123)" in block.splitlines()[0]:
            removed = True
            continue
        kept.append(block)
    assert removed
    changed = False
    out = []
    for block in kept:
        if block.startswith("## ") and "(K-1)" in block.splitlines()[0]:
            lines = block.splitlines()
            target = None
            for prefix in ("Prevention", "Fixed by:"):
                for index, line in enumerate(lines):
                    if line.startswith(prefix):
                        target = index
                        break
                if target is not None:
                    break
            assert target is not None
            lines[target] = (
                "Prevention: Run the smallest check before the full suite every time."
            )
            changed = True
            block = "\n".join(lines) + ("\n" if block.endswith("\n") else "")
        out.append(block)
    assert changed
    added = (
        "## 2026-12-27 - fixture rule title (K-999) - pre-push-audit\n\n"
        "Symptom: The job stops after the new fixture step.\n\n"
        "Cause: The fixture notes added a new rule.\n\n"
        "Fix: Run the fixture step before the job.\n\n"
        "Prevention: Keep the fixture step in one place.\n"
    )
    return "".join(out).rstrip("\n") + "\n\n" + added


def _copy_site_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    copy = tmp_path / "ci-causes.md"
    output = tmp_path / "ci_fixes.json"
    state = tmp_path / "ci_fixes_state.json"
    shutil.copy2(builder.MARKDOWN, copy)
    shutil.copy2(builder.OUTPUT, output)
    shutil.copy2(builder.STATE, state)
    return copy, output, state


def test_sync_adds_changes_and_removes_rules_and_rebuilds_the_json(tmp_path):
    fixture = _fixture_notes()
    source = tmp_path / "source.md"
    source.write_text(fixture, encoding="utf-8")
    copy, output, state = _copy_site_files(tmp_path)

    result = sync.sync(source, copy, output, state, "2026-12-27")

    assert result["copy_changed"] is True
    assert result["rule_count"] == 172
    assert result["summary"]["added"] == ["K-999"]
    assert result["summary"]["removed"] == ["K-123"]
    assert "K-1" in result["summary"]["changed"]
    assert copy.read_text(encoding="utf-8") == fixture
    expected_json = builder.dump_document(builder.build_document(fixture))
    assert output.read_text(encoding="utf-8") == expected_json
    entries = {entry["id"]: entry for entry in json.loads(expected_json)["entries"]}
    assert "K-999" in entries and "K-123" not in entries
    assert entries["K-999"]["title"].endswith("Fixture rule title")
    assert entries["K-999"]["symptom"] == "The job stops after the new fixture step."
    assert entries["K-999"]["fix"] == "Keep the fixture step in one place."
    assert entries["K-1"]["fix"] == "Run the smallest check before the full suite every time."
    state_data = json.loads(state.read_text(encoding="utf-8"))
    assert state_data["copy_date"] == "2026-12-27"
    assert state_data["rule_ids"] == builder.rule_ids(fixture)
    assert builder.check(copy, output) == []
    assert builder.check_state(copy, state) == []


def test_sync_cli_runs_on_a_fixture(tmp_path, capsys):
    fixture = _fixture_notes()
    source = tmp_path / "source.md"
    source.write_text(fixture, encoding="utf-8")
    copy, output, state = _copy_site_files(tmp_path)

    code = sync.main(
        [
            "--source",
            str(source),
            "--copy",
            str(copy),
            "--output",
            str(output),
            "--state",
            str(state),
            "--date",
            "2026-12-27",
        ]
    )

    assert code == 0
    assert "118 added" not in capsys.readouterr().out
    assert json.loads(output.read_text(encoding="utf-8"))["entries"][-1]["id"] == "K-999"


def test_sync_bumps_the_shared_site_date_when_the_copy_date_is_newer(tmp_path):
    fixture = _fixture_notes()
    source = tmp_path / "source.md"
    source.write_text(fixture, encoding="utf-8")
    copy, output, state = _copy_site_files(tmp_path)
    dates_file = tmp_path / "dates.py"
    dates_file.write_text('LAST_UPDATED = "December 26, 2026"\n', encoding="utf-8")

    result = sync.sync(source, copy, output, state, "2026-12-27", dates_file)

    assert result["dates_changed"] is True
    assert 'LAST_UPDATED = "December 27, 2026"' in dates_file.read_text(encoding="utf-8")

    again = sync.sync(source, copy, output, state, "2026-12-28", dates_file)
    assert again["copy_changed"] is False
    assert again["dates_changed"] is False
    assert 'LAST_UPDATED = "December 27, 2026"' in dates_file.read_text(encoding="utf-8")


def test_sync_is_a_no_op_when_the_copy_matches(tmp_path):
    source = tmp_path / "source.md"
    source.write_text(builder.MARKDOWN.read_text(encoding="utf-8"), encoding="utf-8")
    copy, output, state = _copy_site_files(tmp_path)
    before = (copy.read_text(), output.read_text(), state.read_text())

    result = sync.sync(source, copy, output, state, "2026-12-31")

    assert result["changed"] is False
    assert (copy.read_text(), output.read_text(), state.read_text()) == before
    assert json.loads(state.read_text())["copy_date"] == json.loads(before[2])["copy_date"]


def test_stale_check_exits_non_zero_when_the_copy_is_old(tmp_path):
    fixture = _fixture_notes()
    source = tmp_path / "source.md"
    source.write_text(fixture, encoding="utf-8")
    copy, _output, state = _copy_site_files(tmp_path)
    lines = []

    code = stale.main(
        [
            "--source",
            str(source),
            "--copy",
            str(copy),
            "--state",
            str(state),
            "--today",
            "2027-01-02",
        ],
        out=lines.append,
    )

    assert code == 1
    assert lines and lines[-1].startswith("FAIL:")
    assert "behind the notes by 2 days" in lines[-1]
    assert "K-999" in lines[-1]


def test_stale_check_gives_one_day_grace_and_passes_when_current(tmp_path):
    fixture = _fixture_notes()
    source = tmp_path / "source.md"
    source.write_text(fixture, encoding="utf-8")
    copy, _output, state = _copy_site_files(tmp_path)
    lines = []

    code = stale.main(
        [
            "--source",
            str(source),
            "--copy",
            str(copy),
            "--state",
            str(state),
            "--today",
            "2026-12-27",
        ],
        out=lines.append,
    )
    assert code == 0
    assert lines[0].startswith("Waiting:")

    result = stale.evaluate(source, copy, state, "2027-01-05")
    assert result["stale"] is True
    assert result["behind_days"] > 1

    current_source = tmp_path / "current.md"
    current_source.write_text(builder.MARKDOWN.read_text(encoding="utf-8"), encoding="utf-8")
    current = stale.evaluate(current_source, copy, state, "2027-01-30")
    assert current["current"] is True
    assert current["stale"] is False
    lines.clear()
    code = stale.main(
        [
            "--source",
            str(current_source),
            "--copy",
            str(copy),
            "--state",
            str(state),
            "--today",
            "2027-01-30",
        ],
        out=lines.append,
    )
    assert code == 0
    assert lines[0].startswith("PASS:")


class FakeIssueClient:
    def __init__(self, issues=None):
        self.issues = issues or []
        self.created = []
        self.updated = []
        self.comments = []
        self.closed = []

    def open_issues(self):
        return list(self.issues)

    def create_issue(self, body):
        self.created.append(body)
        return {"number": 77}

    def update_issue(self, number, body):
        self.updated.append((number, body))
        return {"number": number}

    def comment_and_close(self, number, text):
        self.comments.append((number, text))
        self.closed.append(number)


def _stale_result(tmp_path):
    fixture = _fixture_notes()
    source = tmp_path / "source.md"
    source.write_text(fixture, encoding="utf-8")
    copy, _output, state = _copy_site_files(tmp_path)
    return stale.evaluate(source, copy, state, "2027-01-02")


def test_stale_issue_opens_updates_and_closes_by_itself(tmp_path):
    result = _stale_result(tmp_path)
    assert result["stale"] is True
    lines = []

    fake = FakeIssueClient()
    stale.report(result, fake, out=lines.append)
    assert len(fake.created) == 1
    assert stale.ISSUE_TITLE == "Fix library behind the notes"
    assert stale.MARKER in fake.created[0]
    assert "K-999" in fake.created[0]
    assert "Opened issue #77" in lines[-1]

    existing = [{"number": 12, "title": stale.ISSUE_TITLE, "body": stale.MARKER}]
    fake = FakeIssueClient(existing)
    stale.report(result, fake, out=lines.append)
    assert fake.created == []
    assert fake.updated and fake.updated[0][0] == 12
    assert "Updated issue #12" in lines[-1]

    current = dict(result, stale=False, current=True, behind=False)
    fake = FakeIssueClient(existing)
    stale.report(current, fake, out=lines.append)
    assert fake.closed == [12]
    assert fake.comments and "matches the notes again" in fake.comments[0][1]


def test_hub_shows_rule_count_and_sync_date(client):
    state = json.loads(builder.STATE.read_text(encoding="utf-8"))
    year, month, day = (int(part) for part in state["copy_date"].split("-"))
    months = (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    )
    label = "%d %s %d" % (day, months[month - 1], year)
    html = client.get("/fixes").text

    assert "Last checked:" in html
    assert "%d rules" % len(ci_fixes.ENTRIES) in html
    assert "synced on %s" % label in html
    assert ci_fixes.LAST_CHECKED["date_label"] == label
    [line] = re.findall(r"<p class=\"fix-nav\">Last checked:[^<]*</p>", html)
    assert "<p class=\"fix-nav\">Last checked: 172 rules, synced on %s.</p>" % label == line


def test_ci_fixes_check_guard_catches_a_stale_state_file(tmp_path):
    copy, output, state = _copy_site_files(tmp_path)
    state_data = json.loads(state.read_text(encoding="utf-8"))
    state_data["rule_ids"] = state_data["rule_ids"][:-1]
    state.write_text(json.dumps(state_data), encoding="utf-8")

    assert builder.check(copy, output) == []
    problems = builder.check_state(copy, state)
    assert problems and "rule ids do not match" in problems[0]


def test_fix_sync_workflows_are_daily_pinned_and_never_force_push():
    sync_data = _load_workflow("fix-library-sync.yml")
    stale_data = _load_workflow("fix-library-stale.yml")

    assert sync_data["on"]["schedule"] == [{"cron": "43 6 * * *"}]
    assert "workflow_dispatch" in sync_data["on"]
    assert stale_data["on"]["schedule"] == [{"cron": "47 6 * * *"}]
    assert "workflow_dispatch" in stale_data["on"]

    sync_text = (WORKFLOWS / "fix-library-sync.yml").read_text(encoding="utf-8")
    stale_text = (WORKFLOWS / "fix-library-stale.yml").read_text(encoding="utf-8")
    for text in (sync_text, stale_text):
        assert "persist-credentials: false" in text
        assert "pre-push-audit/main/plans/knowledge/ci-causes.md" in text
        assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in text
        assert "actions/setup-python@0b93645e9fea7318ecaed2b359559ac225c90a2b" in text
    assert "python3 scripts/fix_library_sync.py" in sync_text
    assert "python3 scripts/fix_library_stale.py" in stale_text
    assert "--report" in stale_text
    assert "pull-requests: write" in sync_text
    assert "contents: write" in sync_text
    assert "issues: write" in stale_text
    assert not re.search(r"git push[^\n]*(?:--force|-f\b|--force-with-lease)", sync_text)
    assert not re.search(r"git (?:reset --hard|branch -D|push --delete)", sync_text)
    assert "rm -" not in sync_text
    assert "Fix library behind the notes" in sync_text
    assert "Fix library behind the notes" in stale_text


def test_sync_commit_step_sets_identity_and_guard_catches_missing_identity():
    path = WORKFLOWS / "fix-library-sync.yml"
    text = path.read_text(encoding="utf-8")
    assert _commit_steps_without_identity(text) == []

    data = _load_workflow("fix-library-sync.yml")
    steps = data["jobs"]["sync"]["steps"]
    compare = next(
        step for step in steps if step.get("name") == "Compare and update the copy"
    )
    run = compare["run"]
    assert 'git config user.name "fix-library-sync"' in run
    assert 'git config user.email "fix-library-sync@invalid"' in run
    commit_at = run.index("git commit")
    assert run.index('git config user.name "fix-library-sync"') < commit_at
    assert run.index('git config user.email "fix-library-sync@invalid"') < commit_at

    broken = text.replace(
        "      - name: Compare and update the copy\n"
        "        shell: bash\n"
        "        run: |\n"
        "          set -Eeuo pipefail\n"
        "          git config user.name \"fix-library-sync\"\n"
        "          git config user.email \"fix-library-sync@invalid\"\n",
        "      - name: Compare and update the copy\n"
        "        shell: bash\n"
        "        run: |\n"
        "          set -Eeuo pipefail\n",
        1,
    )
    assert broken != text
    assert _commit_steps_without_identity(broken) == [
        "sync:Compare and update the copy"
    ]
