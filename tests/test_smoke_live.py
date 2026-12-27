"""Tests for the post-deploy smoke script.

These tests start the local app with a temporary SQLite file and a fake email
sender. They only talk to 127.0.0.1, so no test touches the outside network.
"""
import importlib.util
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


def load_smoke():
    spec = importlib.util.spec_from_file_location("smoke_live_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = load_smoke()

LOCAL_SERVER = (
    "import sys, uvicorn\n"
    "from app import main\n"
    "main.emailer.send_confirmation = lambda to, link: 'sent'\n"
    "uvicorn.run(main.app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')\n"
)


def free_port() -> int:
    from port_helpers import free_port as next_port

    return next_port()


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
    assert "delivered+smoke-" in answer.stdout
    assert "@resend.dev" in answer.stdout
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
        "delivered@resend.dev",
        "bounced+smoke-a1b2@resend.dev",
        "delivered+smoke-a1b2@real-domain.com",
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


@pytest.mark.parametrize(
    "email",
    [
        "delivered+smoke-a1b2@resend.dev",
        "delivered+smoke-a1b2@RESEND.DEV",
        "smoke+a1b2@example.com",
    ],
)
def test_safe_test_addresses_are_accepted(email):
    ok, value = smoke.validate_test_address(email)
    assert ok, value
    assert value == email.lower()


def test_default_test_address_uses_resend_delivery_sink():
    address = smoke.make_test_address()
    ok, value = smoke.validate_test_address(address)
    assert ok, value
    assert value == address
    assert address.startswith("delivered+smoke-")
    assert address.endswith("@resend.dev")


@pytest.mark.parametrize(
    "site",
    [
        "example.com",
        "ftp://example.com",
        "https://example.com/?x=1",
        "https://example.com/#part",
        "https://example.com:notaport",
    ],
)
def test_bad_site_address_fails_before_network(site):
    lines = []

    status = smoke.run(site, None, True, out=lines.append)

    assert status == 1, lines
    assert lines[0].startswith("FAIL Address answers:")
    assert "no signup was posted" in lines[0]


def test_non_200_address_fails(monkeypatch):
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (500, {}, "error"))
    with pytest.raises(smoke.StepFailed, match="expected 200"):
        smoke.check_address("https://example.test")


def test_health_wrong_body_fails(monkeypatch):
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {}, "not ok"))
    with pytest.raises(smoke.StepFailed, match="not ok"):
        smoke.check_health("https://example.test")


def test_page_without_signup_form_fails(monkeypatch):
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {}, "<html>no form</html>"))
    with pytest.raises(smoke.StepFailed, match="no signup form"):
        smoke.check_page("https://example.test")


def test_signup_breaks_fail_with_reason(monkeypatch):
    form = '<input name="form_started" value="abc">'
    monkeypatch.setattr(smoke, "FORM_MIN_WAIT_SECONDS", 0)

    def responses(items):
        queue = iter(items)
        return lambda *a, **k: next(queue)

    monkeypatch.setattr(
        smoke,
        "fetch",
        responses([(200, {}, form), (200, {}, "no redirect")]),
    )
    with pytest.raises(smoke.StepFailed, match="expected HTTP 303"):
        smoke.check_signup("https://example.test", "smoke+x@example.com", {})

    monkeypatch.setattr(
        smoke,
        "fetch",
        responses(
            [
                (200, {}, form),
                (
                    303,
                    {"location": "/?joined=1&mail=sent"},
                    '<a href="/leave?token=abc">Remove</a>',
                ),
            ]
        ),
    )
    with pytest.raises(smoke.StepFailed, match="Check your email"):
        smoke.check_signup("https://example.test", "smoke+x@example.com", {})

    monkeypatch.setattr(
        smoke,
        "fetch",
        responses(
            [
                (200, {}, form),
                (303, {"location": "/?joined=1&mail=sent"}, "Check your email."),
            ]
        ),
    )
    with pytest.raises(smoke.StepFailed, match="no removal link"):
        smoke.check_signup("https://example.test", "smoke+x@example.com", {})


def test_leave_bad_answer_fails(monkeypatch):
    with pytest.raises(smoke.StepFailed, match="no removal link"):
        smoke.check_leave({})

    monkeypatch.setattr(
        smoke, "fetch", lambda *a, **k: (200, {}, "That link is not valid.")
    )
    with pytest.raises(smoke.StepFailed, match="not valid"):
        smoke.check_leave({"leave_url": "https://example.test/leave?token=abc"})

    monkeypatch.setattr(
        smoke, "fetch", lambda *a, **k: (200, {}, "Something else")
    )
    with pytest.raises(smoke.StepFailed, match="You are off the list"):
        smoke.check_leave({"leave_url": "https://example.test/leave?token=abc"})


def test_confirm_page_break_fails(monkeypatch):
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {}, ""))
    with pytest.raises(smoke.StepFailed, match="expected HTTP 303"):
        smoke.check_confirm_page("https://example.test")

    queue = iter(
        [
            (303, {"location": "/?error=link"}, ""),
            (200, {}, "wrong words"),
        ]
    )
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: next(queue))
    with pytest.raises(smoke.StepFailed, match="did not say That link is not valid"):
        smoke.check_confirm_page("https://example.test")


def test_not_found_page_break_fails(monkeypatch):
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {}, ""))
    with pytest.raises(smoke.StepFailed, match="expected 404"):
        smoke.check_not_found("https://example.test")

    monkeypatch.setattr(
        smoke, "fetch", lambda *a, **k: (404, {}, "<p>No home link</p>")
    )
    with pytest.raises(smoke.StepFailed, match="no link home"):
        smoke.check_not_found("https://example.test")


@pytest.mark.parametrize(
    "body, message",
    [
        ("User-agent: *\nAllow: /\n", "did not list"),
        (
            "\n".join(
                ["User-agent: *"]
                + ["Allow: " + path for path in smoke.PUBLIC_PATHS]
                + [
                    "Sitemap: https://example.test/sitemap.xml",
                    "Disallow: /extra",
                ]
            ),
            "unexpected lines",
        ),
        (
            "\n".join(
                ["User-agent: *"]
                + ["Allow: " + path for path in smoke.PUBLIC_PATHS]
            ),
            "expected exactly one Sitemap",
        ),
    ],
)
def test_robots_file_break_fails(monkeypatch, body, message):
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {}, body))
    with pytest.raises(smoke.StepFailed, match=message):
        smoke.check_robots("https://example.test")


def test_sitemap_file_break_fails(monkeypatch):
    monkeypatch.setattr(
        smoke,
        "fetch",
        lambda *a, **k: (200, {"content-type": "application/xml"}, "<broken"),
    )
    with pytest.raises(smoke.StepFailed, match="valid XML"):
        smoke.check_sitemap("https://example.test")

    bad = (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://example.test/</loc></url></urlset>"
    )
    monkeypatch.setattr(
        smoke,
        "fetch",
        lambda *a, **k: (200, {"content-type": "application/xml"}, bad),
    )
    with pytest.raises(smoke.StepFailed, match="expected"):
        smoke.check_sitemap("https://example.test")


def test_security_headers_break_fails(monkeypatch):
    headers = {name: "wrong" for name in smoke.EXPECTED_SECURITY_HEADERS}
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, headers, ""))
    with pytest.raises(smoke.StepFailed, match="content-security-policy"):
        smoke.check_security_headers("https://example.test")


def test_public_words_break_fails(monkeypatch):
    monkeypatch.setattr(
        smoke, "fetch", lambda *a, **k: (200, {}, "<p>workflow</p>")
    )
    with pytest.raises(smoke.StepFailed, match="internal word"):
        smoke.check_public_words("https://example.test")


def test_too_many_redirects_fails(monkeypatch):
    monkeypatch.setattr(
        smoke, "fetch_once", lambda *a, **k: (302, {"location": "/again"}, "")
    )
    with pytest.raises(smoke.StepFailed, match="redirected too many times"):
        smoke.fetch("GET", "https://example.test/")
