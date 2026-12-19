"""Host readiness: startup settings, health, and the Render start command.

These tests use a temporary SQLite file and fake local settings. They need no
database service, no network, and no real secrets.
"""
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, startup, store

ROOT = Path(__file__).resolve().parent.parent
KEY = "test-key-0123456789abcdef"

REQUIRED_VALUES = {
    "VACUA_EMAIL_SENDER": "hello@example.com",
    "RESEND_API_KEY": "re_test",
    "VACUA_SECRET_KEY": KEY,
    "VACUA_BASE_URL": "http://testserver",
}


def set_required(monkeypatch, db_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(db_path))
    for name, value in REQUIRED_VALUES.items():
        monkeypatch.setenv(name, value)


def render_start_command() -> str:
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    match = re.search(r"^\s*startCommand:\s*(.+?)\s*$", text, re.MULTILINE)
    assert match, "render.yaml has no startCommand"
    return match.group(1).strip()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def uvicorn_executable() -> str:
    beside_python = Path(sys.executable).with_name("uvicorn")
    if beside_python.exists():
        return str(beside_python)
    found = shutil.which("uvicorn")
    assert found, "uvicorn is not installed"
    return found


def server_env(db_path: Path, port: int) -> dict[str, str]:
    env = os.environ.copy()
    env.update(REQUIRED_VALUES)
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    env["PORT"] = str(port)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def test_health_answers_200_when_database_works(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    set_required(monkeypatch, db_path)

    with TestClient(main.app) as client:
        store.ensure_table()
        answer = client.get("/healthz")

    assert answer.status_code == 200
    assert answer.text.strip() == "ok"
    assert str(db_path) not in answer.text
    assert KEY not in answer.text


def test_health_answers_503_when_database_is_closed(monkeypatch, tmp_path):
    db_path = tmp_path / "waitlist.db"
    set_required(monkeypatch, db_path)

    def closed():
        raise sqlite3.OperationalError("database is closed")

    with TestClient(main.app) as client:
        monkeypatch.setattr(store, "_connect", closed)
        answer = client.get("/healthz")

    assert answer.status_code == 503
    assert answer.text.strip() == "not available"
    assert "database" not in answer.text.lower()
    assert str(db_path) not in answer.text
    assert KEY not in answer.text


@pytest.mark.parametrize(
    "missing",
    ["DATABASE_URL", "VACUA_EMAIL_SENDER", "RESEND_API_KEY", "VACUA_SECRET_KEY"],
)
def test_missing_setting_stops_startup_with_its_name(
    monkeypatch, tmp_path, missing
):
    set_required(monkeypatch, tmp_path / "waitlist.db")
    monkeypatch.delenv(missing)

    with pytest.raises(RuntimeError) as stopped:
        with TestClient(main.app):
            pass

    assert str(stopped.value) == "Error: missing required setting: %s" % missing


def test_short_signing_key_stops_startup_with_its_name(monkeypatch, tmp_path):
    set_required(monkeypatch, tmp_path / "waitlist.db")
    monkeypatch.setenv("VACUA_SECRET_KEY", "too-short")

    with pytest.raises(RuntimeError) as stopped:
        with TestClient(main.app):
            pass

    assert str(stopped.value) == "Error: missing required setting: VACUA_SECRET_KEY"


def test_unknown_mail_provider_stops_startup_with_its_name(monkeypatch, tmp_path):
    set_required(monkeypatch, tmp_path / "waitlist.db")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "smtp")

    with pytest.raises(RuntimeError) as stopped:
        with TestClient(main.app):
            pass

    assert str(stopped.value) == "Error: missing required setting: VACUA_EMAIL_PROVIDER"


def test_readme_documents_the_render_start_command():
    command = render_start_command()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert command in readme


def test_render_start_command_starts_with_sqlite(tmp_path):
    command = render_start_command()
    port = free_port()
    db_path = tmp_path / "waitlist.db"
    parts = shlex.split(command.replace("$PORT", str(port)))
    proc = subprocess.Popen(
        [uvicorn_executable(), *parts[1:]],
        cwd=ROOT,
        env=server_env(db_path, port),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    status = None
    body = ""
    last_error = None
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            if proc.poll() is not None:
                pytest.fail("start command exited early: " + proc.stdout.read())
            try:
                with urllib.request.urlopen(
                    "http://127.0.0.1:%d/healthz" % port, timeout=1
                ) as answer:
                    status = answer.status
                    body = answer.read().decode()
                    break
            except Exception as error:  # server is still starting
                last_error = error
                time.sleep(0.2)
        assert status == 200, "health did not answer: %r" % last_error
        assert body.strip() == "ok"
        assert str(db_path) not in body
        assert KEY not in body
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def test_render_start_command_stops_with_named_missing_setting(tmp_path):
    command = render_start_command()
    port = free_port()
    db_path = tmp_path / "waitlist.db"
    env = server_env(db_path, port)
    env.pop("DATABASE_URL", None)
    parts = shlex.split(command.replace("$PORT", str(port)))

    result = subprocess.run(
        [uvicorn_executable(), *parts[1:]],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode != 0
    assert result.stderr.strip().splitlines() == [
        startup.SETTING_ERROR_MARKER,
        "Error: missing required setting: DATABASE_URL",
    ]
    assert result.stdout == ""
