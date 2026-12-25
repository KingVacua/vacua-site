"""Tests and two break cases for the real-browser buyer funnel check.

The clean-tree test runs the real command. Each break test copies the repo to a
temporary folder, breaks one check in the copy, and requires the funnel check
to print a plain FAIL line for that fault. They use a local server, a local
browser and a temporary SQLite store only.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "funnel_check.py"


def load_funnel_check():
    spec = importlib.util.spec_from_file_location("funnel_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_only_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("VACUA_", "PG"))
        and key not in (
            "DATABASE_URL",
            "TEST_DATABASE_URL",
            "REQUIRE_DATABASE",
            "GITHUB_REPOSITORY",
            "GH_TOKEN",
        )
    }


def run_funnel_with_env(root: Path, extra_env: dict[str, str], timeout: int = 240):
    env = local_only_env()
    env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "funnel_check.py")],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )


def run_funnel(root: Path, timeout: int = 240):
    return run_funnel_with_env(root, {}, timeout=timeout)


def copy_repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(
        ROOT,
        target,
        ignore=shutil.ignore_patterns(
            ".git",
            ".venv",
            "tests",
            "docs",
            "reports",
            "build",
            "__pycache__",
            ".pytest_cache",
            "*.pyc",
            "*.db",
            "*.log",
        ),
    )
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, (path, old)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def lines_of(answer) -> list[str]:
    return [line.strip() for line in answer.stdout.splitlines() if line.strip()]


def assert_funnel_failure(answer, fault_prefix: str) -> str:
    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode != 0, combined
    assert "Traceback" not in combined, combined
    lines = lines_of(answer)
    faults = [line for line in lines if line.startswith("FAIL ")]
    assert faults, lines
    assert lines[-1].startswith("FAIL funnel check:"), lines[-3:]
    match = next(
        (line for line in faults if line.startswith("FAIL " + fault_prefix)), None
    )
    assert match is not None, lines
    return match


def test_funnel_check_passes_on_clean_tree():
    answer = run_funnel(ROOT)

    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode == 0, combined
    assert "Traceback" not in combined
    lines = lines_of(answer)
    for prefix in (
        "PASS entry /services:",
        "PASS entry /sample-report:",
        "PASS entry /fix/actions-billing-limit:",
        "PASS empty fields:",
        "PASS bad email:",
        "PASS same email together:",
        "PASS request mail:",
        "PASS signup confirmation mail:",
        "PASS removal link:",
        "PASS request stored:",
        "PASS owner page:",
        "PASS page status:",
        "PASS response time:",
    ):
        assert any(line.startswith(prefix) for line in lines), (prefix, lines)
    assert not any(line.startswith("FAIL") for line in lines), lines[-3:]
    assert lines[-1].startswith(
        "PASS funnel check: buyer path proved from 3 entry points;"
    ), lines[-1]


def test_break_missing_mail_turns_funnel_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "emailer.py",
        "def _send_log(to: str, message: dict) -> dict:\n",
        "def _send_log(to: str, message: dict) -> dict:\n"
        "    return {\"id\": \"log-dropped\", \"status_code\": 200}\n",
    )

    answer = run_funnel(repo)

    failure = assert_funnel_failure(answer, "form sent no mail:")
    assert "file mailer" in failure or "real body" in failure or "wrong subject" in failure


def test_break_double_submit_stores_twice_turns_funnel_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "_main_base.py",
        "        if not _claim_submit_nonce(submit_nonce):\n",
        "        if False:\n",
    )

    answer = run_funnel(repo)

    failure = assert_funnel_failure(answer, "request stored twice on a double submit:")
    assert "stored 2 rows" in failure


def test_postgres_refusal_when_database_url_is_not_postgres(tmp_path):
    answer = run_funnel_with_env(
        ROOT, {"DATABASE_URL": "sqlite:///" + str(tmp_path / "wrong.db")}
    )

    failure = assert_funnel_failure(
        answer, "Postgres run not proven when DATABASE_URL is set:"
    )
    assert "not a Postgres address" in failure


def test_database_error_is_reported_not_hidden(tmp_path):
    funnel_check = load_funnel_check()
    db_file = tmp_path / "empty.db"
    sqlite3.connect(str(db_file)).close()
    db = funnel_check._Db("sqlite", db_file, "")

    rows = db.fetchall(
        "select name from service_requests where email = ?", ("a@example.com",)
    )
    db.execute("delete from service_requests where email = ?", ("a@example.com",))

    assert rows == []
    assert any(line.startswith("the database read failed:") for line in db.errors)
    assert any("service_requests" in line for line in db.errors)
    assert any(line.startswith("the database write failed:") for line in db.errors)

    lines: list[str] = []
    status = funnel_check._emit_funnel(
        lines.append, [], [], 0, "sqlite", db.errors
    )
    assert status == 1
    assert any(line.startswith("FAIL the database read failed:") for line in lines)
    assert any(line.startswith("FAIL the database write failed:") for line in lines)
    assert lines[-1].startswith("FAIL funnel check:")


def test_bad_flag_unit():
    funnel_check = load_funnel_check()
    lines: list[str] = []

    status = funnel_check.main(["nope"], out=lines.append)

    assert status == 1
    assert lines == [
        "Error: funnel_check takes no arguments. Run: python scripts/funnel_check.py"
    ]
