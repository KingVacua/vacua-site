"""Adversarial startup and environment tests.

These tests start real uvicorn processes for each setting and working-directory
case, use a silent TCP listener for a slow database, and keep every secret
marker fake. No network service or real secret is needed.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, startup, store
from app.content import CONTENT

ROOT = Path(__file__).resolve().parent.parent
SECRET_KEY = "startup-signing-key-XYZ-0123456789"
OWNER_TOKEN = "startup-owner-token-XYZ-0123456789abcdef"
SENDER = "startup-sender@example.net"
REQUEST_EMAIL = "startup-request@example.net"
MAIL_KEY = "re_startup_SECRET_mail_key_1234567890"
INTAKE_TOKEN = "startup-intake-SECRET-token-0123456789"

REQUIRED = (
    "DATABASE_URL",
    "VACUA_SECRET_KEY",
    "VACUA_EMAIL_SENDER",
    "RESEND_API_KEY",
)
APP_KEYS = (
    *REQUIRED,
    "VACUA_BASE_URL",
    "VACUA_OWNER_TOKEN",
    "VACUA_EMAIL_PROVIDER",
    "VACUA_REQUEST_EMAIL",
    "VACUA_EMAIL_LOG",
    "VACUA_TRUSTED_PROXY",
    "VACUA_FORM_HOURLY_LIMIT",
    "VACUA_FORM_DAILY_LIMIT",
    "VACUA_MAIL_HOURLY_LIMIT",
    "VACUA_FORM_MIN_SECONDS",
    "VACUA_INTAKE_URL",
    "VACUA_INTAKE_TOKEN",
    "VACUA_INTAKE_REPO",
)


def free_port() -> int:
    from port_helpers import free_port as next_port

    return next_port()


def clean_env(port: int, db_path: Path | None = None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("VACUA_")
        and key not in ("DATABASE_URL", "RESEND_API_KEY", "PYTHONPATH")
    }
    env.update(
        {
            "DATABASE_URL": "sqlite://" + str(db_path or Path("/tmp/startup-missing.db")),
            "VACUA_SECRET_KEY": SECRET_KEY,
            "VACUA_EMAIL_SENDER": SENDER,
            "RESEND_API_KEY": MAIL_KEY,
            "VACUA_EMAIL_PROVIDER": "log",
            "VACUA_OWNER_TOKEN": OWNER_TOKEN,
            "VACUA_BASE_URL": "http://127.0.0.1:%d" % port,
            "PORT": str(port),
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def startup_command(port: int) -> list[str]:
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]


def run_failure(env: dict[str, str], timeout: float = 2.5) -> subprocess.CompletedProcess:
    port = int(env.get("PORT", "8000"))
    proc = subprocess.Popen(
        startup_command(port),
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        raise AssertionError("startup did not stop for a bad environment")
    return subprocess.CompletedProcess(
        proc.args, proc.returncode, stdout=stdout, stderr=stderr
    )


def output_text(result: subprocess.CompletedProcess) -> str:
    return (result.stdout or "") + "\n" + (result.stderr or "")


def assert_one_error_line(result: subprocess.CompletedProcess, setting: str) -> str:
    assert result.returncode != 0
    output = output_text(result)
    lines = [line for line in output.splitlines() if line.strip()]
    assert len(lines) == 2, lines
    assert lines[0] == startup.SETTING_ERROR_MARKER, lines[0]
    assert lines[1].startswith("Error: "), lines[1]
    assert setting in lines[1], lines[1]
    assert "Traceback" not in output
    return lines[1]


def assert_no_secrets(text: str, secrets: dict[str, str]) -> None:
    for label, value in secrets.items():
        if value:
            assert value not in text, label


def wait_for_health(proc: subprocess.Popen, port: int, timeout: float = 15.0) -> int:
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            raise AssertionError("server exited early: " + output)
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            conn.request("GET", "/healthz")
            answer = conn.getresponse()
            body = answer.read()
            conn.close()
            if answer.status == 200 and body.strip() == b"ok":
                return answer.status
        except Exception as error:
            last_error = error
        time.sleep(0.15)
    raise AssertionError("server did not become ready: %r" % (last_error,))


def start_server(env: dict[str, str], cwd: Path = ROOT):
    port = int(env["PORT"])
    proc = subprocess.Popen(
        startup_command(port),
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        wait_for_health(proc, port)
    except Exception:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        raise
    return proc, port


def stop_server(proc: subprocess.Popen) -> str:
    proc.terminate()
    try:
        output, _ = proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate()
    return output or ""


def http_request(port: int, method: str, path: str, body: str | None = None, headers=None):
    headers = dict(headers or {})
    if body is not None:
        headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=body, headers=headers)
    answer = conn.getresponse()
    data = answer.read().decode("utf-8", "replace")
    all_headers = {key.lower(): value for key, value in answer.getheaders()}
    status = answer.status
    conn.close()
    return status, all_headers, data


# 1. Missing and empty environment


@pytest.mark.parametrize("missing", REQUIRED)
@pytest.mark.parametrize("mode", ["unset", "empty"])
def test_missing_or_empty_required_setting_stops_with_one_error_line(
    tmp_path, missing, mode
):
    port = free_port()
    env = clean_env(port, tmp_path / "waitlist.db")
    env["VACUA_EMAIL_PROVIDER"] = "resend"
    if mode == "unset":
        env.pop(missing, None)
    else:
        env[missing] = ""

    result = run_failure(env)

    line = assert_one_error_line(result, missing)
    assert "missing required setting" in line
    assert "Traceback" not in output_text(result)


def test_no_environment_stops_with_one_error_line_naming_all_required():
    port = free_port()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("VACUA_")
        and key not in ("DATABASE_URL", "RESEND_API_KEY", "PYTHONPATH")
    }
    env["PORT"] = str(port)
    env["PYTHONUNBUFFERED"] = "1"

    result = run_failure(env)

    assert result.returncode != 0
    output = output_text(result)
    lines = [line for line in output.splitlines() if line.strip()]
    assert len(lines) == 2, lines
    assert lines[0] == startup.SETTING_ERROR_MARKER, lines[0]
    assert lines[1].startswith("Error: "), lines[1]
    for name in REQUIRED:
        assert name in lines[1], (name, lines[1])
    assert "Traceback" not in output


def test_startup_error_prints_stable_marker_with_unchanged_human_sentence(tmp_path):
    assert startup.SETTING_ERROR_MARKER == "STARTUP SETTING ERROR"
    port = free_port()
    env = clean_env(port, tmp_path / "missing.db")
    env.pop("DATABASE_URL", None)
    result = run_failure(env)
    lines = [line for line in output_text(result).splitlines() if line.strip()]
    assert lines == [
        startup.SETTING_ERROR_MARKER,
        "Error: missing required setting: DATABASE_URL",
    ]

    env = clean_env(port, tmp_path / "bad.db")
    env["VACUA_BASE_URL"] = "not-a-url"
    result = run_failure(env)
    lines = [line for line in output_text(result).splitlines() if line.strip()]
    assert lines == [
        startup.SETTING_ERROR_MARKER,
        "Error: invalid setting: VACUA_BASE_URL",
    ]


def test_missing_base_url_and_owner_token_serve_reduced_public_site(tmp_path):
    port = free_port()
    db_path = tmp_path / "waitlist.db"
    env = clean_env(port, db_path)
    env["VACUA_EMAIL_PROVIDER"] = "log"
    env.pop("VACUA_BASE_URL", None)
    env.pop("VACUA_OWNER_TOKEN", None)
    proc, port = start_server(env)
    try:
        for path in (
            "/",
            "/universe",
            "/novel",
            "/game",
            "/workforce",
            "/services",
            "/services/sample",
            "/sample-report",
            "/sample-work",
            "/faq",
            "/limits",
            "/privacy",
            "/contact",
            "/fix",
            "/fix/scheduled-workflow-never-runs",
            "/fix/scheduled-workflow-runs-at-wrong-time",
            "/fix/job-works-on-pr-but-fails-on-main",
            "/fix/write-permission-at-top-level",
            "/fix/action-not-pinned-to-full-version",
            "/fix/missing-workflow-permissions",
            "/fix/actions-billing-limit",
            "/fix/duplicate-workflow-runs",
            "/fix/render-deploy-exits",
            "/fix/deploy-health-check-fails",
            "/fix/flaky-timeout",
            "/fix/cache-restore-miss",
            "/guides/scheduled-workflow-fails",
            "/guides/unused-workflow-permissions",
            "/guides/workflow-concurrency",
        ):
            status, _, body = http_request(port, "GET", path)
            assert status == 200, (path, status)
            assert "<title>" in body
        status, _, home = http_request(port, "GET", "/")
        assert 'action="/join"' in home
        status, _, services = http_request(port, "GET", "/services")
        assert 'action="/services/request"' in services
        status, _, owner = http_request(port, "GET", "/owner")
        assert status == 404
        assert "vacua_owner" not in owner
        status, _, sitemap = http_request(port, "GET", "/sitemap.xml")
        assert status == 200
        assert ("http://127.0.0.1:%d/" % port) in sitemap
        status, _, robots = http_request(port, "GET", "/robots.txt")
        assert status == 200
        assert ("http://127.0.0.1:%d/" % port) in robots
        action_status, headers, _ = http_request(
            port,
            "POST",
            "/join",
            body="email=reduced-mode@example.com",
        )
        assert action_status == 303
        assert headers.get("location") == "/?joined=1&mail=off"
    finally:
        stop_server(proc)


# 2. Bad values


@pytest.mark.parametrize(
    "key,value,setting,secret",
    [
        (
            "DATABASE_URL",
            "postgresql://vacua:db-secret-XYZ@[bad/db",
            "DATABASE_URL",
            "db-secret-XYZ",
        ),
        (
            "VACUA_BASE_URL",
            "vacua-site.onrender.com",
            "VACUA_BASE_URL",
            "vacua-site.onrender.com",
        ),
        (
            "VACUA_BASE_URL",
            "ftp://vacua-site.onrender.com",
            "VACUA_BASE_URL",
            "ftp://vacua-site.onrender.com",
        ),
        (
            "VACUA_OWNER_TOKEN",
            "short-owner-secret-XYZ",
            "VACUA_OWNER_TOKEN",
            "short-owner-secret-XYZ",
        ),
        (
            "VACUA_EMAIL_SENDER",
            "not-an-address-XYZ",
            "VACUA_EMAIL_SENDER",
            "not-an-address-XYZ",
        ),
    ],
)
def test_bad_setting_stops_with_one_error_line_and_no_value(
    tmp_path, key, value, setting, secret
):
    port = free_port()
    env = clean_env(port, tmp_path / "waitlist.db")
    env[key] = value

    result = run_failure(env)

    assert_one_error_line(result, setting)
    assert secret not in output_text(result)
    assert "Traceback" not in output_text(result)


def test_sqlite_path_in_read_only_folder_stops_plainly(tmp_path):
    locked = tmp_path / "read-only-folder-SECRET"
    locked.mkdir()
    locked.chmod(0o555)
    port = free_port()
    db_path = locked / "waitlist.db"
    env = clean_env(port, tmp_path / "unused.db")
    env["DATABASE_URL"] = "sqlite://" + str(db_path)
    try:
        result = run_failure(env)
    finally:
        locked.chmod(0o700)

    line = assert_one_error_line(result, "DATABASE_URL")
    assert "invalid setting" in line
    output = output_text(result)
    assert str(locked) not in output
    assert "SECRET" not in output
    assert "Traceback" not in output


# 3. Cold and slow start


class SilentServer:
    """A TCP listener that accepts a connection and never answers."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(20)
        self.port = self.sock.getsockname()[1]
        self.accepted = []
        self.running = True
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    def _accept(self):
        while self.running:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                break
            self.accepted.append(conn)

    def close(self):
        self.running = False
        try:
            self.sock.close()
        except OSError:
            pass
        for conn in self.accepted:
            try:
                conn.close()
            except OSError:
                pass


def test_cold_database_start_is_bounded_and_public_pages_still_work(
    monkeypatch, caplog, tmp_path
):
    silent = SilentServer()
    port = free_port()
    secret_db = "postgresql://vacua:slow-db-secret-XYZ@127.0.0.1:%d/vacua" % silent.port
    monkeypatch.setenv("DATABASE_URL", secret_db)
    monkeypatch.setenv("VACUA_SECRET_KEY", SECRET_KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", MAIL_KEY)
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_OWNER_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("VACUA_BASE_URL", "http://127.0.0.1:%d" % port)
    monkeypatch.setattr(store, "CONNECT_TIMEOUT_SECONDS", 1, raising=False)
    monkeypatch.setattr(store, "CONNECT_OPEN_ATTEMPTS", 1, raising=False)
    monkeypatch.setattr(store, "CONNECT_RETRY_DELAY_SECONDS", 0.01, raising=False)
    calls = []
    real_connect = psycopg.connect

    def spy(*args, **kwargs):
        calls.append(kwargs.get("connect_timeout"))
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(store.psycopg, "connect", spy)
    started = time.monotonic()
    try:
        with caplog.at_level(logging.WARNING, logger="app.main"):
            with TestClient(main.app) as client:
                startup_elapsed = time.monotonic() - started
                assert calls, "startup did not check the database"
                assert all(value == 1 for value in calls[:1]), calls
                assert startup_elapsed < 5
                home_answer = client.get("/")
                assert home_answer.status_code == 200
                home = home_answer.text
                assert CONTENT["home"]["headline_line_one"] in home
                assert client.get("/services").status_code == 200
                health = client.get("/healthz")
                assert health.status_code == 503
                assert health.text.strip() == CONTENT["responses"]["health_down"]
        elapsed = time.monotonic() - started
        assert elapsed < 10
        assert "slow-db-secret-XYZ" not in caplog.text
        assert secret_db not in caplog.text
        assert "not available" in caplog.text or "database" in caplog.text.lower()
    finally:
        silent.close()


def test_default_database_wait_constants_are_bounded():
    assert 0 < store.CONNECT_TIMEOUT_SECONDS <= 10
    assert 1 <= store.CONNECT_OPEN_ATTEMPTS <= 3
    assert 0 <= store.CONNECT_RETRY_DELAY_SECONDS <= 1
    total = (
        store.CONNECT_TIMEOUT_SECONDS * store.CONNECT_OPEN_ATTEMPTS
        + store.CONNECT_RETRY_DELAY_SECONDS * (store.CONNECT_OPEN_ATTEMPTS - 1)
    )
    assert total <= 20


# 4. Wrong working directory


def test_app_started_from_temp_folder_finds_templates_and_static(tmp_path):
    port = free_port()
    db_path = tmp_path / "data" / "waitlist.db"
    db_path.parent.mkdir()
    env = clean_env(port, db_path)
    env["VACUA_EMAIL_PROVIDER"] = "log"
    env["PYTHONPATH"] = str(ROOT)
    workdir = tmp_path / "not-the-repo"
    workdir.mkdir()
    proc, port = start_server(env, cwd=workdir)
    try:
        status, _, home = http_request(port, "GET", "/")
        assert status == 200
        assert CONTENT["home"]["headline_line_one"] in home
        assert 'href="/static/style.css?v=' in home
        status, headers, css = http_request(port, "GET", "/static/style.css")
        assert status == 200
        assert css.strip()
        assert "text/css" in headers.get("content-type", "")
        status, _, report = http_request(port, "GET", "/services/sample")
        assert status == 200
        assert CONTENT["services_sample"]["repository"] in report
        status, _, canon = http_request(port, "GET", "/")
        assert status == 200
        assert "canon-panel" in canon or "canon" in canon.lower()
    finally:
        stop_server(proc)


# 5. Hostile environment text


def test_newline_in_known_setting_stops_plain_without_echo(tmp_path):
    port = free_port()
    env = clean_env(port, tmp_path / "waitlist.db")
    env["VACUA_BASE_URL"] = "http://127.0.0.1:%d\nVACUA_FAKE=SECRET-NEWLINE-XYZ" % port

    result = run_failure(env)

    line = assert_one_error_line(result, "VACUA_BASE_URL")
    assert "invalid setting" in line
    output = output_text(result)
    assert "SECRET-NEWLINE-XYZ" not in output
    assert "VACUA_FAKE" not in output
    assert "Traceback" not in output


def test_huge_known_setting_stops_plain_without_echo(monkeypatch):
    env = {
        "DATABASE_URL": "sqlite:///:memory:",
        "VACUA_SECRET_KEY": SECRET_KEY,
        "VACUA_EMAIL_SENDER": SENDER,
        "RESEND_API_KEY": MAIL_KEY,
        "VACUA_EMAIL_PROVIDER": "log",
        "VACUA_OWNER_TOKEN": "A" * 100000 + "SECRET-HUGE-XYZ" + "B" * 99000,
    }
    monkeypatch.setattr(os, "environ", env)

    started = time.monotonic()
    with pytest.raises(RuntimeError) as stopped:
        main.check_settings()

    line = str(stopped.value)
    assert line == "Error: invalid setting: VACUA_OWNER_TOKEN"
    assert len(line) < 200
    assert "SECRET-HUGE-XYZ" not in line
    assert "A" * 100 not in line
    assert "Traceback" not in line
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(
    "key",
    [
        "DATABASE_URL",
        "VACUA_SECRET_KEY",
        "VACUA_EMAIL_SENDER",
        "VACUA_BASE_URL",
        "VACUA_OWNER_TOKEN",
    ],
)
def test_nul_in_known_setting_fails_plain_without_echo(monkeypatch, key):
    env = {
        "DATABASE_URL": "sqlite:///:memory:",
        "VACUA_SECRET_KEY": SECRET_KEY,
        "VACUA_EMAIL_SENDER": SENDER,
        "RESEND_API_KEY": MAIL_KEY,
        "VACUA_EMAIL_PROVIDER": "log",
        "VACUA_BASE_URL": "http://127.0.0.1:8000",
        "VACUA_OWNER_TOKEN": OWNER_TOKEN,
    }
    valid = env[key]
    if key == "VACUA_OWNER_TOKEN":
        env[key] = "x" * 40 + "\x00SECRET-NUL-XYZ"
    else:
        env[key] = valid + "\x00SECRET-NUL-XYZ"
    monkeypatch.setattr(os, "environ", env)

    with pytest.raises(RuntimeError) as stopped:
        main.check_settings()

    line = str(stopped.value)
    assert line.startswith("Error: "), line
    assert key in line, line
    assert "SECRET-NUL-XYZ" not in line
    assert "\x00" not in line
    assert "Traceback" not in line


def test_unexpected_extra_vacua_setting_is_ignored_and_not_echoed(tmp_path):
    port = free_port()
    db_path = tmp_path / "waitlist.db"
    env = clean_env(port, db_path)
    env["VACUA_EMAIL_PROVIDER"] = "log"
    env["VACUA_EXTRA_FUTURE_SETTING"] = (
        "SECRET-EXTRA-XYZ\nVACUA_OWNER_TOKEN=SHOULD-NOT-APPEAR"
    )
    proc, port = start_server(env)
    try:
        status, _, home = http_request(port, "GET", "/")
        assert status == 200
        assert CONTENT["home"]["headline_line_one"] in home
        status, _, health = http_request(port, "GET", "/healthz")
        assert status == 200
        output = stop_server(proc)
        proc = None
        combined = output + home + health
        assert "SECRET-EXTRA-XYZ" not in combined
        assert "SHOULD-NOT-APPEAR" not in combined
        assert "VACUA_EXTRA_FUTURE_SETTING" not in combined
    finally:
        if proc is not None:
            stop_server(proc)


def test_unknown_vacua_setting_with_nul_does_not_crash_startup(monkeypatch):
    env = {
        "DATABASE_URL": "sqlite:///:memory:",
        "VACUA_SECRET_KEY": SECRET_KEY,
        "VACUA_EMAIL_SENDER": SENDER,
        "RESEND_API_KEY": MAIL_KEY,
        "VACUA_EMAIL_PROVIDER": "log",
        "VACUA_EXTRA_FUTURE_SETTING": "x\x00SECRET-EXTRA-NUL",
        "VACUA_EXTRA_HUGE": "Z" * 200000 + "SECRET-EXTRA-HUGE",
    }
    monkeypatch.setattr(os, "environ", env)

    assert main.missing_settings() == []
    main.check_settings()


# 6. Recovery and bounded connection retry


class FakeCursor:
    def __init__(self, fail_query=False):
        self.fail_query = fail_query

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=()):
        if self.fail_query:
            raise psycopg.OperationalError("query failed secret-db-XYZ")

    def fetchone(self):
        return (1,)


class FakeConnection:
    def __init__(self, fail_query=False):
        self.fail_query = fail_query

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return FakeCursor(self.fail_query)


def test_connection_open_retries_once_then_succeeds(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com/vacua")
    monkeypatch.setattr(store, "CONNECT_OPEN_ATTEMPTS", 2)
    monkeypatch.setattr(store, "CONNECT_RETRY_DELAY_SECONDS", 0.01)
    calls = []
    sleeps = []
    sentinel = FakeConnection()

    def open_connection(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise psycopg.OperationalError("database is not ready yet")
        return sentinel

    monkeypatch.setattr(store.psycopg, "connect", open_connection)
    monkeypatch.setattr(store.time, "sleep", sleeps.append)

    assert store._connect() is sentinel
    assert len(calls) == 2
    assert sleeps == [0.01]
    assert 0 < calls[0].get("connect_timeout", 0) <= 10


def test_second_connection_open_failure_still_fails_plainly(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com/vacua")
    monkeypatch.setattr(store, "CONNECT_OPEN_ATTEMPTS", 2)
    monkeypatch.setattr(store, "CONNECT_RETRY_DELAY_SECONDS", 0.01)
    calls = []
    sleeps = []

    def always_fail(*args, **kwargs):
        calls.append(kwargs)
        raise psycopg.OperationalError(
            "connection failed for postgresql://user:secret-pass-XYZ@db.example.com/vacua"
        )

    monkeypatch.setattr(store.psycopg, "connect", always_fail)
    monkeypatch.setattr(store.time, "sleep", sleeps.append)

    with pytest.raises(psycopg.OperationalError):
        store._connect()
    assert len(calls) == 2
    assert sleeps == [0.01]
    assert store.ping() is False
    assert len(calls) == 4


def test_query_failure_does_not_retry_the_connection_open(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com/vacua")
    monkeypatch.setattr(store, "CONNECT_OPEN_ATTEMPTS", 2)
    calls = []

    def open_connection(*args, **kwargs):
        calls.append(kwargs)
        return FakeConnection(fail_query=True)

    monkeypatch.setattr(store.psycopg, "connect", open_connection)

    assert store.ping() is False
    assert len(calls) == 1


def test_first_request_fails_then_second_succeeds_without_restart(
    monkeypatch, caplog
):
    monkeypatch.setenv("DATABASE_URL", "postgresql://vacua:secret-db-pass-XYZ@db.example.com/vacua")
    monkeypatch.setenv("VACUA_SECRET_KEY", SECRET_KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", MAIL_KEY)
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setattr(store, "CONNECT_OPEN_ATTEMPTS", 2)
    monkeypatch.setattr(store, "CONNECT_RETRY_DELAY_SECONDS", 0.01)
    state = {"ready": False}
    calls = []

    def open_connection(*args, **kwargs):
        calls.append(kwargs)
        if not state["ready"]:
            raise psycopg.OperationalError("database is not ready yet")
        return FakeConnection()

    monkeypatch.setattr(store.psycopg, "connect", open_connection)
    with caplog.at_level(logging.WARNING, logger="app.main"):
        with TestClient(main.app) as client:
            after_startup = len(calls)
            first = client.get("/healthz")
            assert first.status_code == 503
            assert first.text.strip() == CONTENT["responses"]["health_down"]
            assert "secret-db-pass-XYZ" not in first.text
            first_calls = len(calls) - after_startup
            assert first_calls == 2
            state["ready"] = True
            second = client.get("/healthz")
            assert second.status_code == 200
            assert second.text.strip() == CONTENT["responses"]["health_ok"]
            assert len(calls) - after_startup == 3
    assert "secret-db-pass-XYZ" not in caplog.text
    assert "Traceback" not in caplog.text


# 7. Secrets never in logs or error pages


def test_secrets_never_appear_in_logs_error_pages_or_startup_output(tmp_path):
    port = free_port()
    secret_dir = tmp_path / "secret-db-folder-XYZ"
    secret_dir.mkdir()
    db_path = secret_dir / "waitlist.db"
    env = clean_env(port, db_path)
    env.update(
        {
            "DATABASE_URL": "sqlite://" + str(db_path),
            "VACUA_SECRET_KEY": SECRET_KEY,
            "VACUA_OWNER_TOKEN": OWNER_TOKEN,
            "VACUA_EMAIL_SENDER": SENDER,
            "VACUA_REQUEST_EMAIL": REQUEST_EMAIL,
            "RESEND_API_KEY": MAIL_KEY,
            "VACUA_BASE_URL": "http://vacua-public.example",
            "VACUA_EMAIL_PROVIDER": "log",
            "VACUA_INTAKE_TOKEN": INTAKE_TOKEN,
            "VACUA_EXTRA_SECRET": "SECRET-EXTRA-ENV-XYZ",
        }
    )
    secrets = {
        "database url": env["DATABASE_URL"],
        "database path": str(db_path),
        "database folder": str(secret_dir),
        "secret key": SECRET_KEY,
        "owner token": OWNER_TOKEN,
        "sender": SENDER,
        "request email": REQUEST_EMAIL,
        "mail key": MAIL_KEY,
        "intake token": INTAKE_TOKEN,
        "extra env": env["VACUA_EXTRA_SECRET"],
    }
    query_secrets = "SECRET-QUERY-XYZ-0123456789"
    proc, port = start_server(env)
    responses = []
    try:
        for path in (
            "/",
            "/universe",
            "/novel",
            "/game",
            "/workforce",
            "/services",
            "/services/sample",
            "/sample-report",
            "/sample-work",
            "/faq",
            "/limits",
            "/privacy",
            "/contact",
            "/fix",
            "/fix/scheduled-workflow-never-runs",
            "/fix/scheduled-workflow-runs-at-wrong-time",
            "/fix/job-works-on-pr-but-fails-on-main",
            "/fix/write-permission-at-top-level",
            "/fix/action-not-pinned-to-full-version",
            "/fix/missing-workflow-permissions",
            "/fix/actions-billing-limit",
            "/fix/duplicate-workflow-runs",
            "/fix/render-deploy-exits",
            "/fix/deploy-health-check-fails",
            "/fix/flaky-timeout",
            "/fix/cache-restore-miss",
            "/guides/scheduled-workflow-fails",
            "/guides/unused-workflow-permissions",
            "/guides/workflow-concurrency",
            "/robots.txt",
            "/sitemap.xml",
            "/healthz",
            "/owner?token=" + OWNER_TOKEN,
            "/owner?token=" + query_secrets,
            "/no-such-page?key=" + query_secrets,
            "/no-such-page?token=" + query_secrets,
            "/confirm?token=" + query_secrets,
            "/leave?token=" + query_secrets,
        ):
            status, headers, body = http_request(port, "GET", path)
            responses.append((path, status, json.dumps(headers), body))
        output = stop_server(proc)
        proc = None
        assert_no_secrets(output, secrets)
        assert env["VACUA_BASE_URL"] not in output
        assert query_secrets not in output
        for path, status, headers, body in responses:
            answer_text = headers + "\n" + body
            assert_no_secrets(answer_text, secrets)
            assert query_secrets not in answer_text
            if status >= 400 or path.startswith("/owner"):
                assert env["VACUA_BASE_URL"] not in answer_text, path
        assert "Traceback" not in output
    finally:
        if proc is not None:
            stop_server(proc)


def test_bad_environment_output_never_echoes_any_setting_value(tmp_path):
    cases = [
        {
            "DATABASE_URL": "postgresql://vacua:db-pass-SECRET@[broken/db",
        },
        {"VACUA_BASE_URL": "no-scheme-SECRET.example"},
        {"VACUA_OWNER_TOKEN": "too-short-SECRET"},
        {"VACUA_EMAIL_SENDER": "sender-SECRET-not-email"},
        {"VACUA_SECRET_KEY": "short-SECRET"},
    ]
    forbidden = [
        "db-pass-SECRET",
        "no-scheme-SECRET",
        "too-short-SECRET",
        "sender-SECRET",
        "short-SECRET",
        SECRET_KEY,
        OWNER_TOKEN,
        SENDER,
        REQUEST_EMAIL,
        MAIL_KEY,
        INTAKE_TOKEN,
        str(tmp_path),
    ]
    for override in cases:
        port = free_port()
        env = clean_env(port, tmp_path / "waitlist.db")
        env.update(override)
        result = run_failure(env)
        output = output_text(result)
        assert result.returncode != 0
        assert "Error: " in output
        assert "Traceback" not in output
        for secret in forbidden:
            assert secret not in output, (override, secret)
