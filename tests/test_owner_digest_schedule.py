"""Tests for the daily owner digest schedule (S54c)."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "owner-digest.yml"
SCRIPT = ROOT / "scripts" / "owner_digest.py"


def load_digest():
    if "owner_digest_schedule" in sys.modules:
        return sys.modules["owner_digest_schedule"]
    spec = importlib.util.spec_from_file_location("owner_digest_schedule", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


digest = load_digest()


def _cron_values(field, low, high):
    values = set()
    for part in field.split(","):
        step = 1
        base = part
        if "/" in part:
            base, step_text = part.split("/", 1)
            step = int(step_text)
        if base == "*":
            start, end = low, high
        elif "-" in base:
            start_text, end_text = base.split("-", 1)
            start, end = int(start_text), int(end_text)
        else:
            start = int(base)
            end = high if "/" in part else start
        values.update(range(start, end + 1, step))
    return values


def test_workflow_exists_and_has_one_cron_entry():
    assert WORKFLOW.is_file()
    data = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    triggers = data.get("on") or {}
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert triggers["workflow_dispatch"] is not None
    schedule = triggers.get("schedule") or []
    assert len(schedule) == 1
    assert schedule[0] == {"cron": "17 13 * * *"}


def test_cron_minute_is_not_used_by_any_other_workflow():
    this_minutes = _cron_values("17", 0, 59)
    this_hours = _cron_values("13", 0, 23)
    this_starts = {(hour, minute) for hour in this_hours for minute in this_minutes}
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        if path == WORKFLOW:
            continue
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        triggers = data.get("on") or {}
        for entry in triggers.get("schedule") or []:
            cron = str(entry.get("cron", "")).strip()
            fields = cron.split()
            assert len(fields) == 5
            minutes = _cron_values(fields[0], 0, 59)
            hours = _cron_values(fields[1], 0, 23)
            starts = {(hour, minute) for hour in hours for minute in minutes}
            assert not (starts & this_starts), (path.name, cron)


def test_permissions_are_read_only_and_nothing_pushes():
    data = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert data.get("permissions") == {"contents": "read"}
    jobs = data.get("jobs") or {}
    assert jobs
    for job in jobs.values():
        job_permissions = job.get("permissions") or {}
        for name, level in job_permissions.items():
            assert level == "read", (name, level)
        steps = job.get("steps") or []
        for step in steps:
            run_text = str(step.get("run", ""))
            assert "git push" not in run_text
            assert "git commit" not in run_text


def test_missing_settings_send_nothing_and_exit_zero(monkeypatch, tmp_path):
    from app import emailer, store

    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    monkeypatch.setattr(store, "_now", store._now)
    emailer.LOG.clear()
    lines = []
    assert digest.run(out=lines.append) == 0
    assert lines == ["Owner digest is not set up yet."]
    assert not log_path.exists() or log_path.read_text().strip() == ""


def test_store_error_sends_nothing_and_exit_zero(monkeypatch, tmp_path):
    from app import emailer, store

    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    store.ensure_table()
    monkeypatch.setattr(
        store, "service_requests_for_invoice_digest", lambda: (_ for _ in ()).throw(RuntimeError("store down"))
    )
    emailer.LOG.clear()
    lines = []
    assert digest.run(out=lines.append) == 0
    assert lines == ["store down"]
    assert not log_path.exists() or log_path.read_text().strip() == ""


def test_normal_run_sends_one_digest_and_calls_sender_once(monkeypatch, tmp_path):
    from app import emailer, store

    db_path = tmp_path / "waitlist.db"
    log_path = tmp_path / "mail.log"
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    monkeypatch.setenv("VACUA_SECRET_KEY", "test-key-0123456789abcdef")
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    store.ensure_table()
    emailer.LOG.clear()
    lines = []
    assert digest.run(out=lines.append) == 0
    assert any("Owner digest:" in line for line in lines)
    records = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
    assert len(records) == 1
    assert records[0]["to"] == "powellmonty13@gmail.com"
