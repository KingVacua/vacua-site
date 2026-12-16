"""Tests for the post-deploy smoke script.

These tests start the local app with a temporary SQLite file and a fake email
sender. They only talk to 127.0.0.1, so no test touches the outside network.
"""
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "smoke_live.py"
KEY = "test-key-0123456789abcdef"

LOCAL_SERVER = (
    "import sys, uvicorn\n"
    "from app import main\n"
    "main.emailer.send_confirmation = lambda to, link: 'sent'\n"
    "uvicorn.run(main.app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')\n"
)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def server_env(db_path: Path, port: int) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": "sqlite://" + str(db_path),
            "VACUA_SECRET_KEY": KEY,
            "VACUA_EMAIL_SENDER": "hello@example.com",
            "RESEND_API_KEY": "re_test",
            "VACUA_BASE_URL": "http://127.0.0.1:%d" % port,
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


@pytest.fixture
def live_site(tmp_path):
    db_path = tmp_path / "waitlist.db"
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-c", LOCAL_SERVER, str(port)],
        cwd=ROOT,
        env=server_env(db_path, port),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = "http://127.0.0.1:%d" % port
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            if proc.poll() is not None:
                pytest.fail("local site exited early: " + proc.stdout.read())
            try:
                with urllib.request.urlopen(base + "/healthz", timeout=1) as answer:
                    if answer.status == 200:
                        break
            except Exception:
                time.sleep(0.2)
        else:
            pytest.fail("local site did not answer")
        yield base, db_path
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def run_smoke(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )


def rows(db_path: Path, table: str) -> list[tuple]:
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute("select * from %s" % table).fetchall()
        except sqlite3.OperationalError:
            return []


def test_all_steps_pass_against_a_local_start(live_site):
    base, db_path = live_site

    answer = run_smoke(base)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 11, lines
    for line, name in zip(
        lines,
        [
            "Address answers",
            "Health path",
            "Signup page",
            "Test signup",
            "Leave link",
            "Confirm page",
            "404 page",
            "Robots file",
            "Sitemap file",
            "Public words",
            "Security headers",
        ],
    ):
        assert line.startswith("PASS %s:" % name), lines
    assert "smoke+" in answer.stdout
    assert "@example.com" in answer.stdout
    assert "FAIL" not in answer.stdout
    assert "Traceback" not in answer.stdout + answer.stderr
    assert rows(db_path, "waitlist") == []
    assert rows(db_path, "leave_tokens") == []


def test_dead_address_fails_at_step_1_with_its_line():
    port = free_port()
    answer = run_smoke("http://127.0.0.1:%d" % port)

    assert answer.returncode == 1
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL Address answers:")
    assert "Traceback" not in answer.stdout + answer.stderr


def test_wrong_health_path_fails_with_path_and_code(live_site):
    base, db_path = live_site

    answer = run_smoke(base, "--health-path", "/wrong-health")

    assert answer.returncode == 1
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 2, lines
    assert lines[0].startswith("PASS Address answers:")
    assert lines[1].startswith("FAIL Health path:")
    assert "/wrong-health" in lines[1]
    assert "404" in lines[1]
    assert "Traceback" not in answer.stdout + answer.stderr
    assert rows(db_path, "waitlist") == []


@pytest.mark.parametrize(
    "email",
    [
        "reader@example.com",
        "smoke+test@real-domain.com",
        "not-an-email",
    ],
)
def test_refused_test_address_fails_clearly(live_site, email):
    base, db_path = live_site

    answer = run_smoke(base, "--email", email)

    assert answer.returncode == 1
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("FAIL Test signup:")
    assert "refused" in lines[0]
    assert "no signup was posted" in lines[0]
    assert "Traceback" not in answer.stdout + answer.stderr
    assert rows(db_path, "waitlist") == []


def test_dry_run_checks_steps_without_posting(live_site):
    base, db_path = live_site

    answer = run_smoke(base, "--dry-run")

    assert answer.returncode == 0, answer.stdout + answer.stderr
    lines = answer.stdout.strip().splitlines()
    assert len(lines) == 11, lines
    assert all(line.startswith("PASS ") for line in lines), lines
    assert lines[3].startswith("PASS Test signup:")
    assert "dry run" in lines[3]
    assert "not posted" in lines[3]
    assert lines[4].startswith("PASS Leave link:")
    assert "dry run" in lines[4]
    assert lines[5].startswith("PASS Confirm page:")
    assert lines[8].startswith("PASS Sitemap file:")
    assert lines[9].startswith("PASS Public words:")
    assert lines[10].startswith("PASS Security headers:")
    assert rows(db_path, "waitlist") == []
    assert rows(db_path, "leave_tokens") == []
