"""Tests for the full owner launch rehearsal.

The clean-tree test runs the real command. The break tests copy the repo to a
temporary folder, break one launch step in the copy, and require one plain FAIL
line from that step. They use local sockets and temporary stores only.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "launch_rehearsal.py"


def load_launch_report():
    if "launch_report" in sys.modules:
        return sys.modules["launch_report"]
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    spec = importlib.util.spec_from_file_location(
        "launch_report", ROOT / "scripts" / "launch_report.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_rehearsal(root: Path, env: dict[str, str] | None = None, timeout: int = 120):
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "launch_rehearsal.py")],
        cwd=str(root),
        env=os.environ.copy() if env is None else env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )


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


def local_only_env() -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("VACUA_", "PG"))
        and key not in ("DATABASE_URL", "TEST_DATABASE_URL", "REQUIRE_DATABASE")
    }
    return env


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, (path, old)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def lines_of(answer) -> list[str]:
    return [line.strip() for line in answer.stdout.splitlines() if line.strip()]


def assert_plain_failure(answer, step: str) -> str:
    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode != 0, combined
    assert "Traceback" not in combined, combined
    failures = [line for line in lines_of(answer) if line.startswith("FAIL ")]
    assert len(failures) == 1, lines_of(answer)
    assert failures[0].startswith("FAIL %s:" % step), failures
    return failures[0]


def test_rehearsal_passes_on_clean_tree():
    answer = run_rehearsal(ROOT)

    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode == 0, combined
    assert "Traceback" not in combined
    lines = lines_of(answer)
    for prefix in (
        "PASS settings:",
        "PASS start:",
        "PASS public pages:",
        "PASS signup:",
        "PASS service request:",
        "PASS owner page:",
        "PASS owner export:",
        "PASS backup restore:",
        "PASS smoke_live:",
    ):
        assert any(line.startswith(prefix) for line in lines), lines
    assert not any(line.startswith("FAIL") for line in lines), lines
    assert "Still needs Jermont:" in lines, lines
    report = load_launch_report()
    by_key = {item.key: item for item in report.ITEMS}
    for key in ("domain", "mail-sender", "mail-key", "paid-database", "database"):
        assert by_key[key].done_when in answer.stdout, key
    assert "DNS" in answer.stdout


def test_break_missing_setting_refuses_to_start(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "render.yaml",
        "      # Required. Paste the address mail comes from. Use a verified Resend sender.\n"
        "      - key: VACUA_EMAIL_SENDER\n"
        "        sync: false\n",
        "",
    )

    answer = run_rehearsal(repo, local_only_env())

    failure = assert_plain_failure(answer, "settings")
    assert "VACUA_EMAIL_SENDER" in failure
    assert not any(line.startswith("PASS start:") for line in lines_of(answer))


def test_break_signup_mail_not_sent_fails_signup(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "emailer.py",
        "def _send_log(to: str, message: dict) -> dict:\n",
        "def _send_log(to: str, message: dict) -> dict:\n"
        "    return {\"id\": \"log-dropped\", \"status_code\": 200}\n",
    )

    answer = run_rehearsal(repo, local_only_env())

    failure = assert_plain_failure(answer, "signup")
    assert "not sent by the fake mail provider" in failure
    assert not any(line.startswith("PASS signup:") for line in lines_of(answer))


def test_break_wrong_person_check_answer_fails_request(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "human.py",
        "    allowed = SCOPE_ANSWERS.get(scope, frozenset({ANSWER}))\n",
        "    allowed = SCOPE_ANSWERS[scope] if scope in SCOPE_ANSWERS else frozenset()\n",
    )

    answer = run_rehearsal(repo, local_only_env())

    failure = assert_plain_failure(answer, "service request")
    assert "person check" in failure
    assert not any(
        line.startswith("PASS service request:") for line in lines_of(answer)
    )


def test_break_restore_count_mismatch_fails_backup_restore(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "restore_store.py",
        '    row_word = "row" if inserted == 1 else "rows"\n',
        "    try:\n"
        "        from app import store\n"
        "        with store._connect() as conn:\n"
        "            with conn.cursor() as cur:\n"
        "                cur.execute(\"delete from service_requests\")\n"
        "            conn.commit()\n"
        "    except Exception:\n"
        "        pass\n"
        '    row_word = "row" if inserted == 1 else "rows"\n',
    )

    answer = run_rehearsal(repo, local_only_env())

    failure = assert_plain_failure(answer, "backup restore")
    assert "row counts do not match" in failure
    assert not any(line.startswith("PASS backup restore:") for line in lines_of(answer))


def test_break_smoke_failure_fails_smoke_step(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "smoke_live.py",
        'if __name__ == "__main__":\n    sys.exit(main())\n',
        'if __name__ == "__main__":\n'
        '    print("FAIL Address answers: forced smoke failure")\n'
        "    sys.exit(1)\n",
    )

    answer = run_rehearsal(repo, local_only_env())

    failure = assert_plain_failure(answer, "smoke_live")
    assert "forced smoke failure" in failure
    assert any(line.startswith("PASS backup restore:") for line in lines_of(answer))
    assert not any(line.startswith("PASS smoke_live:") for line in lines_of(answer))
