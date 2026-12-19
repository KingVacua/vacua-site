"""Real HTTP load checks for a small host.

Run with:

    python -m pytest tests/test_load.py -v -s

The test starts uvicorn against a temporary SQLite database and sends real
HTTP requests with 50 and 200 worker threads. It prints one measured line per
case, checks plain refusals under load, verifies a concurrent signup batch in
the database, and watches process memory and file handles.
"""
from __future__ import annotations

import http.client
import math
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app import limits, main as app_main

ROOT = Path(__file__).resolve().parent.parent
KEY = "load-test-key-0123456789abcdef"
OWNER_TOKEN = "load-test-owner-token-0123456789abcdef"
MAIL_KEY = "re_load_test_key_1234567890"
SENDER = "hello@example.com"
REQUEST_EMAIL = "owner@example.com"
FORM_HOURLY_LIMIT = 2
FORM_MIN_SECONDS = 2
MAX_SLOWEST_SECONDS = 5.0
MAX_FAILURE_RATE = 0.01
MAX_TOTAL_SECONDS = 180.0
REQUEST_TIMEOUT = 8.0
MAX_CONCURRENCY = 200

FORM_TOKEN_RE = re.compile(r'name="form_started" value="([^"]+)"')


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    body: str | None = None
    headers: dict[str, str] | None = None
    expected: str = "ok"


@dataclass(frozen=True)
class Answer:
    status: int
    elapsed: float
    error: str
    location: str
    body: str


class ResourceMonitor:
    """Sample one server process for peak RSS and peak file descriptors."""

    def __init__(self, pid: int):
        self.pid = pid
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._lock = threading.Lock()
        self.peak_rss = 0
        self.peak_fds = 0

    def start(self) -> None:
        rss, fds = read_process(self.pid)
        self.peak_rss = rss
        self.peak_fds = fds
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(0.02):
            try:
                rss, fds = read_process(self.pid)
            except (OSError, ValueError):
                return
            with self._lock:
                self.peak_rss = max(self.peak_rss, rss)
                self.peak_fds = max(self.peak_fds, fds)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)


def read_process(pid: int) -> tuple[int, int]:
    status = Path("/proc/%d/status" % pid).read_text(encoding="utf-8")
    rss = 0
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            rss = int(line.split()[1]) * 1024
            break
    fds = len(os.listdir("/proc/%d/fd" % pid))
    return rss, fds


def read_peak_rss(pid: int) -> int:
    status = Path("/proc/%d/status" % pid).read_text(encoding="utf-8")
    for line in status.splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024
    return 0


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def load_env(
    port: int, db_path: Path, mail_log: Path, database_url: str | None = None
) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("VACUA_")
        and key not in ("DATABASE_URL", "RESEND_API_KEY", "PYTHONPATH")
    }
    env.update(
        {
            "DATABASE_URL": database_url or ("sqlite://" + str(db_path)),
            "VACUA_SECRET_KEY": KEY,
            "VACUA_EMAIL_SENDER": SENDER,
            "RESEND_API_KEY": MAIL_KEY,
            "VACUA_EMAIL_PROVIDER": "log",
            "VACUA_EMAIL_LOG": str(mail_log),
            "VACUA_OWNER_TOKEN": OWNER_TOKEN,
            "VACUA_REQUEST_EMAIL": REQUEST_EMAIL,
            "VACUA_BASE_URL": "http://127.0.0.1:%d" % port,
            "VACUA_TRUSTED_PROXY": "yes",
            "VACUA_FORM_HOURLY_LIMIT": str(FORM_HOURLY_LIMIT),
            "VACUA_FORM_DAILY_LIMIT": "10",
            "VACUA_MAIL_HOURLY_LIMIT": "20",
            "VACUA_FORM_MIN_SECONDS": str(FORM_MIN_SECONDS),
            "PORT": str(port),
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def start_server(env: dict[str, str], server_log: Path) -> tuple[subprocess.Popen, int]:
    port = int(env["PORT"])
    handle = server_log.open("w", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            text=True,
        )
    finally:
        handle.close()
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError("load server exited early: " + server_log.read_text())
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            conn.request("GET", "/healthz")
            answer = conn.getresponse()
            body = answer.read()
            conn.close()
            if answer.status == 200 and body.strip() == b"ok":
                return proc, port
        except Exception:
            time.sleep(0.1)
    proc.terminate()
    raise AssertionError("load server did not answer /healthz")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def send_request(port: int, call: Call) -> Answer:
    started = time.perf_counter()
    status = 0
    error = ""
    location = ""
    body = ""
    conn = None
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=REQUEST_TIMEOUT)
        headers = {"Connection": "close"}
        if call.headers:
            headers.update(call.headers)
        if call.body is not None:
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        conn.request(call.method, call.path, body=call.body, headers=headers)
        answer = conn.getresponse()
        raw = answer.read()
        status = answer.status
        location = answer.getheader("Location", "") or ""
        body = raw.decode("utf-8", "replace")
    except Exception as exc:
        error = "%s: %s" % (type(exc).__name__, exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return Answer(status, time.perf_counter() - started, error, location, body)


def run_parallel(port: int, calls: list[Call]) -> list[Answer]:
    if not calls:
        return []
    workers = min(MAX_CONCURRENCY, len(calls))
    barrier = threading.Barrier(len(calls)) if len(calls) > 1 and workers == len(calls) else None

    def one(call: Call) -> Answer:
        if barrier is not None:
            barrier.wait(timeout=30)
        return send_request(port, call)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(one, calls))


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    rank = math.ceil(fraction * len(ordered)) - 1
    return ordered[max(0, min(rank, len(ordered) - 1))]


def response_ok(kind: str, answer: Answer) -> bool:
    if answer.error:
        return False
    if kind == "home":
        return answer.status == 200
    if kind == "join":
        return answer.status == 303 and answer.location.startswith("/?joined=1")
    if kind == "health":
        return answer.status == 200 and answer.body.strip() == "ok"
    if kind == "owner_no_token":
        return answer.status == 404
    if kind == "too_long":
        return answer.status == 414 and answer.body.strip() == app_main.LONG_REQUEST_LINE
    if kind == "many_params":
        return answer.status == 400 and answer.body.strip() == app_main.MANY_REQUEST_PARAMS_LINE
    if kind == "flood":
        if answer.status == 303 and answer.location.startswith("/?joined=1"):
            return True
        return answer.status == 429 and answer.body.strip() == limits.TOO_MANY_LINE
    if kind == "db_signup":
        if answer.status == 303 and answer.location.startswith("/?joined=1"):
            return True
        return (
            answer.status in (400, 403, 413, 429, 503)
            and "Traceback" not in answer.body
            and "<html" not in answer.body.lower()
        )
    return answer.status == 200


def summarize(
    name: str,
    calls: list[Call],
    answers: list[Answer],
    note: str = "",
) -> None:
    failures = sum(
        1 for call, answer in zip(calls, answers) if not response_ok(call.expected, answer)
    )
    elapsed = [answer.elapsed for answer in answers]
    slowest = max(elapsed) if elapsed else 0.0
    p95 = percentile(elapsed, 0.95)
    statuses = Counter(
        answer.status if not answer.error else "error" for answer in answers
    )
    status_text = ",".join(
        "%s:%d" % (key, statuses[key]) for key in sorted(statuses, key=str)
    )
    line = (
        "LOAD %-24s requests=%d failures=%d slowest=%.3fs p95=%.3fs statuses=%s%s"
        % (name, len(answers), failures, slowest, p95, status_text, note)
    )
    print(line, flush=True)
    assert slowest <= MAX_SLOWEST_SECONDS, (name, slowest)
    assert failures / len(answers) < MAX_FAILURE_RATE, (name, failures, len(answers))
    assert not any(answer.status == 500 for answer in answers), (name, statuses)
    assert not any("Traceback" in answer.body for answer in answers), name
    return line


def join_body(email: str, token: str) -> str:
    return urlencode(
        {
            "email": email,
            "source": "load",
            "form_started": token,
            "person_check": "blue",
        }
    )


def join_call(
    base_url: str,
    token: str,
    email: str,
    address: str,
    expected: str = "join",
) -> Call:
    return Call(
        "POST",
        "/join",
        join_body(email, token),
        {
            "Origin": base_url,
            "Referer": base_url + "/",
            "X-Forwarded-For": address,
        },
        expected,
    )


def test_load_holds_under_concurrent_requests(tmp_path):
    test_started = time.perf_counter()
    port = free_port()
    base_url = "http://127.0.0.1:%d" % port
    db_path = tmp_path / "waitlist.db"
    mail_log = tmp_path / "mail.log"
    server_log = tmp_path / "server.log"
    env = load_env(port, db_path, mail_log)
    proc, port = start_server(env, server_log)
    try:
        home = send_request(port, Call("GET", "/"))
        assert home.status == 200, (home.status, home.error)
        match = FORM_TOKEN_RE.search(home.body)
        assert match, "home page has no form_started token"
        form_token = match.group(1)
        assert send_request(port, Call("GET", "/healthz")).status == 200
        time.sleep(FORM_MIN_SECONDS + 0.25)

        baseline_rss, baseline_fds = read_process(proc.pid)
        monitor = ResourceMonitor(proc.pid)
        monitor.start()
        try:
            # Public home page, a form post, health, and one protected route
            # without a token, at 50 and 200 concurrent requests.
            matrix = []
            for concurrency, band in ((50, 10), (200, 20)):
                matrix.append(
                    (
                        "home_%d" % concurrency,
                        [Call("GET", "/", expected="home") for _ in range(concurrency)],
                    )
                )
                matrix.append(
                    (
                        "join_%d" % concurrency,
                        [
                            join_call(
                                base_url,
                                form_token,
                                "load-join-%d-%d@example.com" % (concurrency, index),
                                "198.18.%d.%d" % (band + 1, index + 1),
                            )
                            for index in range(concurrency)
                        ],
                    )
                )
                matrix.append(
                    (
                        "health_%d" % concurrency,
                        [Call("GET", "/healthz", expected="health") for _ in range(concurrency)],
                    )
                )
                matrix.append(
                    (
                        "owner_no_token_%d" % concurrency,
                        [
                            Call(
                                "GET",
                                "/owner",
                                headers={"X-Forwarded-For": "198.18.%d.%d" % (band + 3, index + 1)},
                                expected="owner_no_token",
                            )
                            for index in range(concurrency)
                        ],
                    )
                )
            for name, calls in matrix:
                answers = run_parallel(port, calls)
                summarize(name, calls, answers)

            # Form flood limit: 50 simultaneous posts from one address plus one
            # normal visitor from another address at the same time.
            flood_calls = [
                join_call(
                    base_url,
                    form_token,
                    "load-flood-%d@example.com" % index,
                    "203.0.113.10",
                    expected="flood",
                )
                for index in range(50)
            ]
            normal_call = join_call(
                base_url,
                form_token,
                "load-flood-normal@example.com",
                "203.0.113.11",
                expected="join",
            )
            flood_calls.append(normal_call)
            flood_answers = run_parallel(port, flood_calls)
            flood_only = flood_answers[:-1]
            accepted = sum(
                1
                for answer in flood_only
                if answer.status == 303 and answer.location.startswith("/?joined=1")
            )
            refused = sum(
                1
                for answer in flood_only
                if answer.status == 429
                and answer.body.strip() == limits.TOO_MANY_LINE
            )
            summarize(
                "form_flood_50+normal",
                flood_calls,
                flood_answers,
                note=" accepted=%d refused=%d normal=%d"
                % (accepted, refused, flood_answers[-1].status),
            )
            assert flood_answers[-1].status == 303
            assert flood_answers[-1].location.startswith("/?joined=1")
            assert accepted <= FORM_HOURLY_LIMIT, (accepted, FORM_HOURLY_LIMIT)
            assert accepted + refused == len(flood_only), (accepted, refused)

            # The 16,384-byte request target guard with a normal visitor at the
            # same time.
            long_target = "/?pad=" + "a" * 17000
            long_calls = [
                Call("GET", long_target, expected="too_long") for _ in range(50)
            ]
            long_calls.append(Call("GET", "/", expected="home"))
            long_answers = run_parallel(port, long_calls)
            summarize("long_target_50+normal", long_calls, long_answers)
            assert long_answers[-1].status == 200

            # The 64-parameter guard with a normal visitor at the same time.
            many_params_target = "/?" + "&".join(
                "load_param_%d=1" % index for index in range(65)
            )
            param_calls = [
                Call("GET", many_params_target, expected="many_params")
                for _ in range(50)
            ]
            param_calls.append(Call("GET", "/", expected="home"))
            param_answers = run_parallel(port, param_calls)
            summarize("many_params_50+normal", param_calls, param_answers)
            assert param_answers[-1].status == 200

            # 50 signups at once: each distinct email and visitor address must
            # land or refuse plainly. Compare final rows with the accepted
            # answers and check for duplicates or partial rows.
            db_calls = []
            address_by_email = {}
            for index in range(50):
                email = "load-db-%02d@example.com" % index
                address = "198.18.50.%d" % (index + 1)
                address_by_email[email] = address
                db_calls.append(
                    join_call(
                        base_url,
                        form_token,
                        email,
                        address,
                        expected="db_signup",
                    )
                )
            db_answers = run_parallel(port, db_calls)
            db_accepted = {
                "load-db-%02d@example.com" % index
                for index, answer in enumerate(db_answers)
                if answer.status == 303 and answer.location.startswith("/?joined=1")
            }
            db_refused = sum(
                1
                for answer in db_answers
                if answer.status in (400, 403, 413, 429, 503)
                and not answer.error
                and "Traceback" not in answer.body
                and "<html" not in answer.body.lower()
            )
            with sqlite3.connect(db_path) as conn:
                row_count, distinct_count = conn.execute(
                    "select count(*), count(distinct email) from waitlist"
                    " where email like 'load-db-%'"
                ).fetchone()
                rows = conn.execute(
                    "select email, source, address, created_at, verified,"
                    " token_hash, mail_status from waitlist"
                    " where email like 'load-db-%'"
                ).fetchall()
            summarize(
                "db_signups_50",
                db_calls,
                db_answers,
                note=" rows=%d accepted=%d refused=%d duplicate_rows=%d"
                % (
                    row_count,
                    len(db_accepted),
                    db_refused,
                    row_count - distinct_count,
                ),
            )
            assert row_count == distinct_count == len(db_accepted)
            assert len(rows) == len(db_accepted)
            seen = {}
            for email, source, address, created_at, verified, token_hash, mail_status in rows:
                assert email not in seen, email
                seen[email] = address
                assert source == "load", (email, source)
                assert address == address_by_email[email], (email, address)
                assert created_at, email
                assert verified == 1, (email, verified)
                assert (token_hash and token_hash.strip()) or mail_status == "mail not sent", (
                    email,
                    token_hash,
                    mail_status,
                )
            assert set(seen) == db_accepted

            time.sleep(0.5)
            monitor.stop()
            after_rss, after_fds = read_process(proc.pid)
            peak_rss = max(monitor.peak_rss, read_peak_rss(proc.pid))
            peak_fds = monitor.peak_fds
            print(
                "LOAD resources                rss_before=%dMB rss_peak=%dMB"
                " rss_after=%dMB fds_before=%d fds_peak=%d fds_after=%d"
                % (
                    baseline_rss // (1024 * 1024),
                    peak_rss // (1024 * 1024),
                    after_rss // (1024 * 1024),
                    baseline_fds,
                    peak_fds,
                    after_fds,
                ),
                flush=True,
            )
            assert baseline_rss > 0 and baseline_fds > 0
            assert peak_rss <= baseline_rss * 2, (baseline_rss, peak_rss)
            assert after_rss <= baseline_rss * 2, (baseline_rss, after_rss)
            assert after_fds <= baseline_fds + 16, (baseline_fds, after_fds)
        finally:
            monitor.stop()
    finally:
        stop_server(proc)
        # The server log is checked below after the process has flushed it.

    server_text = server_log.read_text(encoding="utf-8", errors="replace")
    assert "Traceback" not in server_text, server_text[-2000:]
    assert "UNIQUE constraint failed" not in server_text, server_text[-2000:]
    assert time.perf_counter() - test_started < MAX_TOTAL_SECONDS
    print(
        "LOAD total_seconds=%.2f" % (time.perf_counter() - test_started),
        flush=True,
    )
