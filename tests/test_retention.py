"""Tests for retention rules, erase, backups, refusal lines and workflow."""
from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "retention.py"
RULES = ROOT / "spec" / "retention_rules.json"
WORKFLOW = ROOT / ".github" / "workflows" / "retention.yml"
NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
TODAY = "2026-12-20"


def load_script():
    spec = importlib.util.spec_from_file_location("retention", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


retention = load_script()
backup_lib = retention.backup_lib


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
            "assignees": [retention.ASSIGNEE],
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


def stamp(days_ago: int, now: datetime = NOW) -> str:
    return retention._iso(now - timedelta(days=days_ago))


def make_store(tmp_path, name="store.db"):
    db_path = tmp_path / name
    env = {"DATABASE_URL": "sqlite://" + str(db_path)}
    with retention._database(env["DATABASE_URL"]):
        retention.store.ensure_table()
    return db_path, env


def execute(db_path: Path, query: str, params=()):
    with sqlite3.connect(str(db_path)) as conn:
        cur = conn.execute(query, params)
        conn.commit()
        return cur


def scalar(db_path: Path, query: str, params=()):
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(query, params).fetchone()
    return row[0] if row else None


def rows(db_path: Path, query: str, params=()):
    with sqlite3.connect(str(db_path)) as conn:
        return conn.execute(query, params).fetchall()


def add_waitlist(db_path: Path, email: str, created: str, mail_status: str = "") -> int:
    cur = execute(
        db_path,
        "insert into waitlist"
        " (email, source, address, created_at, confirmed_at, verified, mail_status)"
        " values (?, 'landing', '192.0.2.30', ?, ?, 1, ?)",
        (email, created, created if mail_status != "removed" else None, mail_status),
    )
    return cur.lastrowid


def add_request(
    db_path: Path,
    name: str,
    email: str,
    created: str,
    repository: str = "https://example.org/example/app",
    note: str = "private note",
    owner_note: str = "private owner note",
    handled_at=None,
):
    cur = execute(
        db_path,
        "insert into service_requests"
        " (name, email, repository, note, owner_note, address, handled_at,"
        " created_at, verified, mail_status, intake_state, intake_code,"
        " intake_attempted_at, audit_status, audit_updated_at, audit_run_url,"
        " audit_report_url, audit_reason, audit_report_mailed_at,"
        " audit_failure_notified_at, audit_started_at, audit_stuck_at,"
        " audit_stuck_notified_at, status_key_hash, status_link_mailed_at)"
        " values (?, ?, ?, ?, ?, '192.0.2.31', ?, ?, 1, 'sent', 'sent', '',"
        " ?, 'ready', ?, 'https://audit.example/runs/1',"
        " 'https://audit.example/reports/1', 'reason', ?, null, ?, null, null,"
        " ?, ?)",
        (
            name,
            email,
            repository,
            note,
            owner_note,
            handled_at,
            created,
            created,
            created,
            created,
            created,
            "a" * 64,
            created,
        ),
    )
    return cur.lastrowid


def add_boundary_row(db_path: Path, table: str, time_column: str, age_days: int, label: str):
    boundary = stamp(age_days)
    earlier = stamp(age_days - 1)
    if table == "signup_attempts":
        execute(
            db_path,
            "insert into signup_attempts (email, attempted_at) values (?, ?)",
            ("boundary-%s@example.com" % label, boundary),
        )
        execute(
            db_path,
            "insert into signup_attempts (email, attempted_at) values (?, ?)",
            ("earlier-%s@example.com" % label, earlier),
        )
    elif table == "request_attempts":
        execute(
            db_path,
            "insert into request_attempts (email, attempted_at) values (?, ?)",
            ("boundary-%s@example.com" % label, boundary),
        )
        execute(
            db_path,
            "insert into request_attempts (email, attempted_at) values (?, ?)",
            ("earlier-%s@example.com" % label, earlier),
        )
    elif table == "address_attempts":
        execute(
            db_path,
            "insert into address_attempts (scope, address, attempted_at)"
            " values ('signup', ?, ?)",
            ("192.0.2.40", boundary),
        )
        execute(
            db_path,
            "insert into address_attempts (scope, address, attempted_at)"
            " values ('signup', ?, ?)",
            ("192.0.2.41", earlier),
        )
    elif table == "confirmation_mails":
        execute(
            db_path,
            "insert into confirmation_mails (email, sent_at) values (?, ?)",
            ("boundary-%s@example.com" % label, boundary),
        )
        execute(
            db_path,
            "insert into confirmation_mails (email, sent_at) values (?, ?)",
            ("earlier-%s@example.com" % label, earlier),
        )
    elif table == "request_mails":
        execute(
            db_path,
            "insert into request_mails (email, repository, sent_at)"
            " values (?, 'https://example.org/example/app', ?)",
            ("boundary-%s@example.com" % label, boundary),
        )
        execute(
            db_path,
            "insert into request_mails (email, repository, sent_at)"
            " values (?, 'https://example.org/example/app', ?)",
            ("earlier-%s@example.com" % label, earlier),
        )
    elif table == "form_refusals":
        execute(
            db_path,
            "insert into form_refusals (form, refused_at) values ('signup', ?)",
            (boundary,),
        )
        execute(
            db_path,
            "insert into form_refusals (form, refused_at) values ('request', ?)",
            (earlier,),
        )
    elif table == "mail_sends":
        execute(
            db_path,
            "insert into mail_sends (sent_at) values (?)",
            (boundary,),
        )
        execute(
            db_path,
            "insert into mail_sends (sent_at) values (?)",
            (earlier,),
        )
    elif table == "audit_runner_state":
        execute(
            db_path,
            "insert into audit_runner_state"
            " (id, failure_count, outage_mailed_at, last_error, updated_at)"
            " values (1, 0, null, 'boundary', ?)",
            (boundary,),
        )
        execute(
            db_path,
            "insert into audit_runner_state"
            " (id, failure_count, outage_mailed_at, last_error, updated_at)"
            " values (2, 0, null, 'earlier', ?)",
            (earlier,),
        )
    elif table == "service_requests":
        add_request(
            db_path,
            "Boundary Reader",
            "boundary-request@example.com",
            boundary,
            note="boundary private note",
            owner_note="boundary owner note",
        )
        add_request(
            db_path,
            "Earlier Reader",
            "earlier-request@example.com",
            earlier,
            note="earlier private note",
            owner_note="earlier owner note",
        )
    else:
        raise AssertionError("unhandled rule table %s" % table)
    return boundary, earlier


def make_today_backup(db_path: Path, env: dict, backup_dir: Path, now: datetime = NOW) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    with retention._database(env["DATABASE_URL"]):
        tables = backup_lib.read_tables()
    document = backup_lib.build_document(tables, retention._iso(now))
    target = backup_dir / ("vacua-store-backup-%s.json" % now.date().isoformat())
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def load_rule_list():
    return json.loads(RULES.read_text(encoding="utf-8"))["rules"]


def test_rules_file_names_each_rule_table_and_boundaries():
    data = json.loads(RULES.read_text(encoding="utf-8"))
    assert data["version"] == 1
    rules = data["rules"]
    assert len(rules) == 10
    by_table = {rule["table"]: rule for rule in rules}
    assert by_table["service_requests"]["age_days"] == 400
    assert by_table["service_requests"]["action"] == "close_and_strip"
    for table in (
        "signup_attempts",
        "request_attempts",
        "address_attempts",
        "confirmation_mails",
        "request_mails",
        "form_refusals",
        "mail_sends",
        "audit_runner_state",
    ):
        assert by_table[table]["age_days"] == 200
        assert by_table[table]["action"] == "remove"
    assert by_table["waitlist"]["action"] == "count_marked_removed"
    assert by_table["waitlist"]["marked_column"] == "mail_status"
    assert by_table["waitlist"]["marked_value"] == "removed"
    names = [rule["name"] for rule in rules]
    assert len(names) == len(set(names))
    assert all(rule["name"].strip() for rule in rules)


@pytest.mark.parametrize(
    "rule",
    [rule for rule in load_rule_list() if rule["action"] != "count_marked_removed"],
    ids=lambda rule: rule["name"],
)
def test_each_age_rule_fires_at_its_boundary_and_not_one_day_earlier(tmp_path, rule):
    db_path, env = make_store(tmp_path, "boundary-%s.db" % rule["table"])
    add_boundary_row(
        db_path,
        rule["table"],
        rule["time_column"],
        rule["age_days"],
        rule["table"],
    )
    backup_dir = tmp_path / ("backups-%s" % rule["table"])
    make_today_backup(db_path, env, backup_dir)
    lines = []

    status = retention.run_live(
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
        issue=False,
    )

    assert status == 0, lines
    assert len(lines) == 1
    assert lines[0].startswith("Summary: examined 2 rows;")
    assert ("%s 1 " % rule["table"]) in lines[0]
    if rule["action"] == "close_and_strip":
        rows_after = rows(
            db_path,
            "select name, email, repository, note, owner_note, address,"
            " handled_at, audit_reason, audit_run_url, audit_report_url,"
            " status_key_hash, status_link_mailed_at, created_at"
            " from service_requests order by created_at",
        )
        boundary_row, earlier_row = rows_after
        assert boundary_row[0] == "Removed"
        assert boundary_row[1] == "removed@example.invalid"
        assert boundary_row[2] == "removed"
        assert boundary_row[3] == ""
        assert boundary_row[4] == ""
        assert boundary_row[5] == ""
        assert boundary_row[6] is not None
        assert boundary_row[7] == ""
        assert boundary_row[8] == ""
        assert boundary_row[9] == ""
        assert boundary_row[10] == ""
        assert boundary_row[11] is None
        assert earlier_row[0] == "Earlier Reader"
        assert earlier_row[1] == "earlier-request@example.com"
        assert earlier_row[3] == "earlier private note"
        assert earlier_row[4] == "earlier owner note"
        assert earlier_row[6] is None
        assert earlier_row[10] == "a" * 64
        assert earlier_row[11] is not None
        assert "service_requests 1 cleared" in lines[0]
    else:
        remaining = rows(db_path, "select * from %s" % rule["table"])
        assert len(remaining) == 1, remaining
        if rule["table"] == "audit_runner_state":
            assert scalar(db_path, "select id from audit_runner_state") == 2
        elif rule["table"] == "form_refusals":
            assert remaining[0][1] == "request"
        elif rule["table"] == "mail_sends":
            assert remaining[0][0] == 2
        else:
            dumped = repr(remaining)
            assert "earlier-" in dumped or "192.0.2.41" in dumped
        assert "%s 1 removed" % rule["table"] in lines[0]
    assert "kept %d rows" % (2 if rule["action"] == "close_and_strip" else 1) in lines[0]


def test_removed_signup_rule_keeps_only_an_anonymous_count(tmp_path):
    db_path, env = make_store(tmp_path)
    active_id = add_waitlist(db_path, "active@example.com", stamp(500), "")
    removed_id = add_waitlist(db_path, "removed@example.com", stamp(100), "removed")
    backup_dir = tmp_path / "backups"
    make_today_backup(db_path, env, backup_dir)
    lines = []

    status = retention.run_live(
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
        issue=False,
    )

    assert status == 0, lines
    assert lines == [
        "Summary: examined 2 rows; waitlist 1 removed; kept 1 rows;"
        " oldest kept 2025-08-07T12:00:00Z."
    ]
    assert rows(db_path, "select id from waitlist") == [(active_id,)]
    assert scalar(db_path, "select count(*) from waitlist where id = ?", (removed_id,)) == 0
    assert scalar(
        db_path,
        "select removed_count from retention_counts where rule = ?",
        ("removed signups keep only a count",),
    ) == 1
    stored = rows(db_path, "select * from retention_counts")
    assert "removed@example.com" not in repr(stored)
    assert "active@example.com" not in repr(stored)


def test_summary_shows_examined_per_table_kept_and_oldest(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "active@example.com", stamp(500), "")
    add_waitlist(db_path, "marked@example.com", stamp(50), "removed")
    add_request(db_path, "Old Reader", "old@example.com", stamp(401))
    add_request(
        db_path,
        "Fresh Reader",
        "fresh@example.com",
        stamp(1),
        note="fresh note",
        owner_note="fresh owner note",
    )
    execute(
        db_path,
        "insert into signup_attempts (email, attempted_at) values (?, ?)",
        ("old-attempt@example.com", stamp(201)),
    )
    execute(
        db_path,
        "insert into signup_attempts (email, attempted_at) values (?, ?)",
        ("fresh-attempt@example.com", stamp(1)),
    )
    backup_dir = tmp_path / "backups"
    backup = make_today_backup(db_path, env, backup_dir)
    before_backup = backup.read_bytes()
    before_mtime = backup.stat().st_mtime_ns
    lines = []

    status = retention.run_live(
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
        issue=False,
    )

    assert status == 0, lines
    assert lines == [
        "Summary: examined 6 rows; service_requests 1 cleared;"
        " signup_attempts 1 removed; waitlist 1 removed; kept 4 rows;"
        " oldest kept 2025-08-07T12:00:00Z."
    ]
    assert backup.read_bytes() == before_backup
    assert backup.stat().st_mtime_ns == before_mtime
    assert backup.exists()


def test_rehearsal_uses_temp_copy_and_leaves_real_store_unchanged(tmp_path):
    db_path, env = make_store(tmp_path)
    add_request(db_path, "Real Reader", "real@example.com", stamp(401))
    add_waitlist(db_path, "marked@example.com", stamp(100), "removed")
    before = db_path.read_bytes()
    lines = []

    status = retention.run_rehearsal(
        env=env,
        out=lines.append,
        now=NOW,
        issue=False,
    )

    assert status == 0, lines
    assert len(lines) == 1
    assert lines[0] == (
        "Summary: examined 2 rows; service_requests 1 cleared;"
        " waitlist 1 removed; kept 1 rows; oldest kept 2025-11-14T12:00:00Z."
    )
    assert db_path.read_bytes() == before
    tables = {
        row[0]
        for row in rows(db_path, "select name from sqlite_master where type='table'")
    }
    assert "retention_counts" not in tables
    assert "retention_tombstones" not in tables
    assert scalar(db_path, "select count(*) from service_requests") == 1
    assert scalar(db_path, "select email from service_requests") == "real@example.com"


def test_rehearsal_without_a_store_prints_one_sample_summary_and_no_email(tmp_path):
    lines = []
    status = retention.run_rehearsal(
        env={},
        out=lines.append,
        now=NOW,
        issue=False,
        temp_parent=str(tmp_path),
    )

    assert status == 0, lines
    assert lines == [
        "Summary: examined 19 rows; service_requests 1 cleared;"
        " signup_attempts 1 removed; request_attempts 1 removed;"
        " address_attempts 1 removed; confirmation_mails 1 removed;"
        " request_mails 1 removed; form_refusals 1 removed;"
        " mail_sends 1 removed; audit_runner_state 1 removed;"
        " waitlist 1 removed; kept 10 rows; oldest kept 2025-08-07T12:00:00Z."
    ]
    assert "@" not in lines[0]


def test_erase_touches_only_that_customer_and_prints_each_table(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "alice@example.com", stamp(10))
    add_waitlist(db_path, "bob@example.com", stamp(10))
    execute(
        db_path,
        "insert into leave_tokens (token_hash, email) values ('hash-alice', 'alice@example.com')",
    )
    execute(
        db_path,
        "insert into leave_tokens (token_hash, email) values ('hash-bob', 'bob@example.com')",
    )
    alice_first = add_request(db_path, "Alice Reader", "alice@example.com", stamp(10))
    alice_second = add_request(db_path, "Alice Reader", "alice@example.com", stamp(9))
    add_request(db_path, "Bob One", "bob@example.com", stamp(10))
    execute(
        db_path,
        "insert into confirmation_mails (email, sent_at) values ('alice@example.com', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into confirmation_mails (email, sent_at) values ('bob@example.com', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into request_mails (email, repository, sent_at)"
        " values ('alice@example.com', 'https://example.org/example/a', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into request_mails (email, repository, sent_at)"
        " values ('bob@example.com', 'https://example.org/example/b', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into signup_attempts (email, attempted_at) values ('alice@example.com', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into signup_attempts (email, attempted_at) values ('bob@example.com', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into request_attempts (email, attempted_at) values ('alice@example.com', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into request_attempts (email, attempted_at) values ('bob@example.com', ?)",
        (stamp(10),),
    )
    execute(
        db_path,
        "insert into address_attempts (scope, address, attempted_at)"
        " values ('signup', '192.0.2.50', ?)",
        (stamp(10),),
    )
    execute(db_path, "insert into form_refusals (form, refused_at) values ('signup', ?)", (stamp(10),))
    execute(db_path, "insert into mail_sends (sent_at) values (?)", (stamp(10),))
    backup_dir = tmp_path / "backups"
    backup = make_today_backup(db_path, env, backup_dir)
    before_backup = backup.read_bytes()
    lines = []

    status = retention.run_erase(
        "alice@example.com",
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
    )

    assert status == 0, lines
    assert lines == [
        "Erased 1 customer: 8 rows removed from 7 tables; tombstone kept.",
        "waitlist: 1 removed",
        "leave_tokens: 1 removed",
        "service_requests: 2 removed",
        "confirmation_mails: 1 removed",
        "request_mails: 1 removed",
        "signup_attempts: 1 removed",
        "request_attempts: 1 removed",
        "retention_tombstones: 1 kept",
    ]
    assert backup.read_bytes() == before_backup
    assert scalar(db_path, "select count(*) from waitlist where email like 'alice%'") == 0
    assert scalar(db_path, "select count(*) from leave_tokens where email like 'alice%'") == 0
    assert scalar(db_path, "select count(*) from service_requests where email like 'alice%'") == 0
    for table in ("confirmation_mails", "request_mails", "signup_attempts", "request_attempts"):
        assert scalar(db_path, "select count(*) from %s where email like 'alice%%'" % table) == 0
    assert scalar(db_path, "select count(*) from waitlist where email = 'bob@example.com'") == 1
    assert scalar(db_path, "select count(*) from leave_tokens where email = 'bob@example.com'") == 1
    assert scalar(db_path, "select count(*) from service_requests where email = 'bob@example.com'") == 1
    for table in ("confirmation_mails", "request_mails", "signup_attempts", "request_attempts"):
        assert scalar(db_path, "select count(*) from %s where email = 'bob@example.com'" % table) == 1
    assert scalar(db_path, "select count(*) from address_attempts") == 1
    assert scalar(db_path, "select count(*) from form_refusals") == 1
    assert scalar(db_path, "select count(*) from mail_sends") == 1
    assert scalar(db_path, "select count(*) from retention_tombstones") == 1
    tombstone = rows(db_path, "select * from retention_tombstones")
    assert "alice@example.com" not in repr(tombstone)
    assert alice_first != alice_second


def test_erase_by_request_id_targets_the_same_customer(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "alice@example.com", stamp(10))
    add_waitlist(db_path, "bob@example.com", stamp(10))
    request_id = add_request(db_path, "Alice Reader", "alice@example.com", stamp(10))
    add_request(db_path, "Bob One", "bob@example.com", stamp(10))
    backup_dir = tmp_path / "backups"
    make_today_backup(db_path, env, backup_dir)
    lines = []

    status = retention.run_erase(
        str(request_id),
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
    )

    assert status == 0, lines
    assert lines[0].startswith("Erased 1 customer: 2 rows removed from 2 tables;")
    assert "waitlist: 1 removed" in lines
    assert "service_requests: 1 removed" in lines
    assert scalar(db_path, "select count(*) from waitlist where email = 'alice@example.com'") == 0
    assert scalar(db_path, "select count(*) from service_requests where email = 'alice@example.com'") == 0
    assert scalar(db_path, "select count(*) from waitlist where email = 'bob@example.com'") == 1
    assert scalar(db_path, "select count(*) from service_requests where email = 'bob@example.com'") == 1


def test_erase_keeps_one_anonymous_tombstone_and_repeats_the_same_answer(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "alice@example.com", stamp(10))
    add_waitlist(db_path, "bob@example.com", stamp(10))
    add_request(db_path, "Alice", "alice@example.com", stamp(10))
    add_request(db_path, "Bob", "bob@example.com", stamp(10))
    backup_dir = tmp_path / "backups"
    make_today_backup(db_path, env, backup_dir)
    first_lines = []
    second_lines = []

    first = retention.run_erase(
        "alice@example.com",
        env=env,
        out=first_lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
    )
    second = retention.run_erase(
        "alice@example.com",
        env=env,
        out=second_lines.append,
        backup_dir=str(backup_dir),
        now=NOW + timedelta(hours=1),
    )

    assert first == 0, first_lines
    assert second == 0, second_lines
    assert second_lines == first_lines
    assert scalar(db_path, "select count(*) from retention_tombstones") == 1
    stored = rows(db_path, "select target_hash, erased_at, rows_removed, table_counts from retention_tombstones")
    assert len(stored[0][0]) == 64
    assert "alice" not in repr(stored)
    assert stored[0][3] == '{"service_requests": 1, "waitlist": 1}'
    assert scalar(db_path, "select count(*) from waitlist where email = 'bob@example.com'") == 1
    assert scalar(db_path, "select count(*) from service_requests where email = 'bob@example.com'") == 1


def test_missing_backup_refuses_with_one_line_and_changes_nothing(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "alice@example.com", stamp(10))
    add_request(db_path, "Alice", "alice@example.com", stamp(401))
    before = db_path.read_bytes()
    empty_backup_dir = tmp_path / "empty-backups"
    empty_backup_dir.mkdir()
    live_lines = []
    erase_lines = []

    live_status = retention.run_live(
        env=env,
        out=live_lines.append,
        backup_dir=str(empty_backup_dir),
        now=NOW,
        issue=False,
    )
    erase_status = retention.run_erase(
        "alice@example.com",
        env=env,
        out=erase_lines.append,
        backup_dir=str(empty_backup_dir),
        now=NOW,
    )

    assert live_status == 1
    assert live_lines == [retention.REFUSE_NO_BACKUP]
    assert erase_status == 1
    assert erase_lines == [retention.REFUSE_NO_BACKUP]
    assert db_path.read_bytes() == before

    old_dir = tmp_path / "old-backups"
    old_dir.mkdir()
    with retention._database(env["DATABASE_URL"]):
        tables = backup_lib.read_tables()
    old_doc = backup_lib.build_document(tables, "2026-12-19T10:17:00Z")
    (old_dir / "vacua-store-backup-2026-12-19.json").write_text(
        json.dumps(old_doc), encoding="utf-8"
    )
    lines = []
    status = retention.run_live(
        env=env,
        out=lines.append,
        backup_dir=str(old_dir),
        now=NOW,
        issue=False,
    )
    assert status == 1
    assert lines == [retention.REFUSE_NO_BACKUP]
    assert db_path.read_bytes() == before


def test_symlink_store_refuses_and_leaves_target_unchanged(tmp_path):
    real_db, env = make_store(tmp_path, "real.db")
    add_waitlist(real_db, "alice@example.com", stamp(401))
    backup_dir = tmp_path / "backups"
    make_today_backup(real_db, env, backup_dir)
    link = tmp_path / "link.db"
    link.symlink_to(real_db)
    before = real_db.read_bytes()
    link_env = {"DATABASE_URL": "sqlite://" + str(link)}
    lines = []

    status = retention.run_erase(
        "alice@example.com",
        env=link_env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
    )

    assert status == 1
    assert lines == [retention.REFUSE_STORE_SYMLINK]
    assert real_db.read_bytes() == before
    assert scalar(real_db, "select count(*) from waitlist where email = 'alice@example.com'") == 1

    live_lines = []
    live_status = retention.run_live(
        env=link_env,
        out=live_lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
        issue=False,
    )
    assert live_status == 1
    assert live_lines == [retention.REFUSE_STORE_SYMLINK]
    assert real_db.read_bytes() == before


def test_missing_store_refuses_with_one_line(tmp_path):
    lines = []
    status = retention.run_live(env={}, out=lines.append, now=NOW, issue=False)
    assert status == 1
    assert lines == [retention.REFUSE_STORE_MISSING]

    lines = []
    missing_env = {"DATABASE_URL": "sqlite://" + str(tmp_path / "missing.db")}
    status = retention.run_erase(
        "alice@example.com",
        env=missing_env,
        out=lines.append,
        backup_dir=str(tmp_path),
        now=NOW,
    )
    assert status == 1
    assert lines == [retention.REFUSE_STORE_MISSING]


def test_ambiguous_target_refuses_and_changes_nothing(tmp_path):
    db_path, env = make_store(tmp_path)
    add_request(db_path, "Alice One", "shared@example.com", stamp(10))
    add_request(db_path, "Bob Two", "shared@example.com", stamp(9))
    add_waitlist(db_path, "someone@example.com", stamp(10))
    before = rows(
        db_path,
        "select id, name, email, note from service_requests order by id",
    )
    backup_dir = tmp_path / "backups"
    make_today_backup(db_path, env, backup_dir)
    lines = []

    status = retention.run_erase(
        "shared@example.com",
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
    )

    assert status == 1
    assert lines == [retention.REFUSE_AMBIGUOUS]
    assert rows(
        db_path,
        "select id, name, email, note from service_requests order by id",
    ) == before
    assert scalar(db_path, "select count(*) from waitlist where email = 'someone@example.com'") == 1
    assert scalar(
        db_path,
        "select count(*) from sqlite_master"
        " where type='table' and name='retention_tombstones'",
    ) == 0


def test_unknown_target_refuses_changes_nothing(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "someone@example.com", stamp(10))
    backup_dir = tmp_path / "backups"
    make_today_backup(db_path, env, backup_dir)
    lines = []

    status = retention.run_erase(
        "nobody@example.com",
        env=env,
        out=lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
    )

    assert status == 1
    assert lines == [retention.REFUSE_NO_MATCH]
    assert scalar(db_path, "select count(*) from waitlist where email = 'someone@example.com'") == 1


def test_live_and_rehearsal_update_one_issue_and_never_echo_secrets(tmp_path):
    secret = "SECRET-owner-token-0123456789abcdef"
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "canary-customer@example.com", stamp(10))
    add_request(db_path, "Canary Customer", "canary-customer@example.com", stamp(401))
    backup_dir = tmp_path / "backups"
    make_today_backup(db_path, env, backup_dir)
    github = FakeGitHub()
    env_with_issue = dict(env)
    env_with_issue.update(
        {
            "VACUA_OWNER_TOKEN": secret,
            "GH_TOKEN": "ghp_FAKE_0123456789abcdef",
            "GITHUB_REPOSITORY": "KingVacua/vacua-site",
        }
    )
    live_lines = []
    rehearsal_lines = []

    live_status = retention.run_live(
        env=env_with_issue,
        out=live_lines.append,
        backup_dir=str(backup_dir),
        now=NOW,
        github=github,
    )
    rehearsal_status = retention.run_rehearsal(
        env=env_with_issue,
        out=rehearsal_lines.append,
        now=NOW,
        github=github,
    )

    assert live_status == 0, live_lines
    assert rehearsal_status == 0, rehearsal_lines
    assert len(github.issues) == 1
    assert github.created == 1
    assert github.updated == [1]
    issue = github.issues[0]
    assert issue["title"] == "Retention"
    assert issue["assignees"] == ["KingVacua"]
    assert retention.MARKER in issue["body"]
    assert "Mode: rehearsal" in issue["body"]
    assert rehearsal_lines[0] in issue["body"]
    output = "\n".join(live_lines + rehearsal_lines)
    for text in (secret, "canary-customer@example.com", "ghp_FAKE_0123456789abcdef"):
        assert text not in output
        assert text not in issue["body"]


def test_live_refusal_updates_one_issue_in_place(tmp_path):
    db_path, env = make_store(tmp_path)
    add_waitlist(db_path, "alice@example.com", stamp(401))
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    github = FakeGitHub()
    lines = []

    status = retention.run_live(
        env=env,
        out=lines.append,
        backup_dir=str(empty_dir),
        now=NOW,
        github=github,
    )

    assert status == 1
    assert lines == [retention.REFUSE_NO_BACKUP]
    assert len(github.issues) == 1
    assert retention.REFUSE_NO_BACKUP in github.issues[0]["body"]
    assert "alice@example.com" not in github.issues[0]["body"]


def test_workflow_schedule_mode_selection_and_job_permissions():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.load(text, Loader=yaml.BaseLoader)

    triggers = workflow["on"]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    assert triggers["schedule"] == [{"cron": "42 11 * * *"}]
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["group"].strip()
    assert workflow["concurrency"]["cancel-in-progress"] == "false"
    jobs = workflow["jobs"]
    assert list(jobs) == ["retention"]
    job = jobs["retention"]
    assert job["runs-on"].strip()
    assert int(job["timeout-minutes"]) > 0
    assert job["permissions"] == {
        "contents": "read",
        "issues": "write",
        "actions": "read",
    }
    steps = job["steps"]
    uses = [step["uses"] for step in steps if "uses" in step]
    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action
    checkout = next(
        step for step in steps if step.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout.get("with", {}).get("persist-credentials") == "false"
    run_step = next(
        step for step in steps
        if "python scripts/retention.py --live" in step.get("run", "")
    )
    run_text = run_step["run"]
    assert "python scripts/retention.py --rehearsal" in run_text
    assert "VACUA_OWNER_TOKEN" in run_text
    assert "VACUA_BASE_URL" in run_text
    env = run_step["env"]
    assert env["VACUA_BASE_URL"] == "${{ vars.VACUA_BASE_URL }}"
    assert env["VACUA_OWNER_TOKEN"] == "${{ secrets.VACUA_OWNER_TOKEN }}"
    assert env["VACUA_BACKUP_KEY"] == "${{ secrets.VACUA_BACKUP_KEY }}"
    assert env["GH_TOKEN"] == "${{ github.token }}"
    assert env["GITHUB_REPOSITORY"] == "${{ github.repository }}"
    assert env["GITHUB_API_URL"] == "${{ github.api_url }}"
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", text)) == {
        "VACUA_OWNER_TOKEN",
        "DATABASE_URL",
        "VACUA_BACKUP_KEY",
    }
    assert set(re.findall(r"vars\.([A-Z0-9_]+)", text)) == {"VACUA_BASE_URL"}


def test_docs_and_readme_describe_retention_rules_and_refusals():
    audit = (ROOT / "docs" / "audits" / "retention.md").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (
        "--rehearsal",
        "--live",
        "--erase",
        "spec/retention_rules.json",
        "service_requests",
        "400",
        "200",
        "waitlist",
        "Retention",
        "11:42",
        "Refused: no backup exists for today.",
        "Refused: the target matches more than one customer.",
        "Refused: the store is missing.",
        "Refused: the store file is a symlink.",
        "keeps one anonymous tombstone",
    ):
        assert text in audit, text
    assert "Retention" in readme
    assert "docs/audits/retention.md" in readme
