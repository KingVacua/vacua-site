"""Adversarial tests for the live-check scripts.

All network calls in this module use fake transports. No real network is used.
"""
from __future__ import annotations

import io
import importlib.util
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

from app import emailer

ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str):
    path = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name + "_hardening", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


watch = load_script("live_watch")
smoke = load_script("smoke_live")
mail_script = load_script("send_test_mail")

OWNER = "owner@example.com"
SENDER = "hello@example.com"
SECRET = "re_secret_key_12345"
DB_PATH = "/private/var/db/waitlist-secret.db"


def assert_one_error_line(status: int, lines: list[str], forbidden=()):
    assert status == 1, lines
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("Error:"), lines
    assert "Traceback" not in line
    assert "\n" not in line
    for word in forbidden:
        assert word not in line, lines


def test_bad_args_give_one_error_line_and_exit_one():
    env = os.environ.copy()
    cases = [
        ("live_watch.py", ["--bogus", SECRET]),
        ("smoke_live.py", ["--bogus", SECRET]),
        ("smoke_live.py", []),
        ("send_test_mail.py", ["--bogus", SECRET]),
        ("send_test_mail.py", []),
        ("send_test_mail.py", [OWNER, "second@example.com"]),
    ]
    for script, args in cases:
        answer = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / script), *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert answer.returncode == 1, (script, answer.stdout, answer.stderr)
        assert answer.stderr == "", (script, answer.stderr)
        lines = answer.stdout.strip().splitlines()
        assert len(lines) == 1, (script, lines)
        assert lines[0].startswith("Error:"), (script, lines)
        assert SECRET not in lines[0], (script, lines)


# Live watch tests


class FakeHealth:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, base_url, timeout):
        self.calls.append((base_url, timeout))
        return self.answers.pop(0)


class FakePages:
    def __init__(self, answers=None):
        self.calls = []
        self.answers = answers or {}

    def __call__(self, base_url, path, timeout):
        self.calls.append((base_url, path, timeout))
        return self.answers.get(path, (True, "HTTP 200"))


class FakeGitHub:
    def __init__(self, issues=None):
        self.issues = list(issues or [])
        self.opened = []
        self.closed = []
        self.next_number = 10

    def open_issues(self, title=None, prefix=None):
        found = []
        for item in self.issues:
            item_title = item.get("title", "")
            if title is not None and item_title != title:
                continue
            if prefix is not None and not item_title.startswith(prefix):
                continue
            if item.get("state", "open") == "open":
                found.append(item)
        return sorted(found, key=lambda item: item.get("number", 0))

    def create_issue(self, body, title=watch.ISSUE_TITLE):
        number = self.next_number
        self.next_number += 1
        issue = {"number": number, "title": title, "body": body, "state": "open"}
        self.issues.append(issue)
        self.opened.append(issue)
        return issue

    def close_issue(self, number, note):
        self.closed.append((number, note))
        for item in self.issues:
            if item.get("number") == number:
                item["state"] = "closed"


class FakeUrlResponse:
    def __init__(self, body=b"[]", status=200):
        self.body = body
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            return self.body
        return self.body[:size]


class FakeMailResponse:
    def __init__(self, status=200, body=b'{"id": "msg_1"}', exc=None):
        self.status = status
        self.body = body
        self.exc = exc

    def __enter__(self):
        if self.exc is not None:
            raise self.exc
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            return self.body
        return self.body[:size]


@pytest.fixture
def watch_env():
    return {"VACUA_BASE_URL": "https://example.com"}


def base_watch_env(server="https://example.com"):
    return {
        "VACUA_BASE_URL": server,
        "GITHUB_REPOSITORY": "KingVacua/vacua-site",
        "GH_TOKEN": "test-token",
        "GITHUB_API_URL": "https://api.github.com",
    }


def test_watch_missing_url_fails_with_one_line_and_no_network(tmp_path):
    launch = tmp_path / "LAUNCH.md"
    launch.write_text("# Launch\n\nNo address here.\n", encoding="utf-8")
    lines = []
    health = FakeHealth([])
    status = watch.run(
        env={},
        out=lines.append,
        sleep=lambda seconds: None,
        health=health,
        launch_path=launch,
    )
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "is not set" in lines[0], lines
    assert "Traceback" not in lines[0]
    assert health.calls == []


@pytest.mark.parametrize("kind", ["missing", "empty", "dir", "huge", "symlink"])
def test_watch_refuses_bad_launch_file(tmp_path, kind):
    launch = tmp_path / "LAUNCH.md"
    outside = tmp_path / "outside.md"
    secret_path = "SECRET-token-" + str(tmp_path)
    if kind == "empty":
        launch.write_text("", encoding="utf-8")
    elif kind == "dir":
        launch.mkdir()
    elif kind == "huge":
        launch.write_bytes(b"x" * (watch.MAX_LAUNCH_BYTES + 1))
    elif kind == "symlink":
        outside.write_text("VACUA_BASE_URL https://example.com\n", encoding="utf-8")
        launch.symlink_to(outside)
    lines = []
    health = FakeHealth([])
    status = watch.run(
        env={},
        out=lines.append,
        sleep=lambda seconds: None,
        health=health,
        launch_path=launch,
    )
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in lines[0]
    assert health.calls == []
    assert secret_path not in lines[0]
    if kind == "missing":
        assert "missing" in lines[0]
    elif kind == "empty":
        assert "empty" in lines[0]
    elif kind == "dir":
        assert "not a file" in lines[0]
    elif kind == "huge":
        assert "large" in lines[0]
    elif kind == "symlink":
        assert "symlink" in lines[0]


@pytest.mark.parametrize(
    "value",
    [
        123,
        b"https://example.com",
        "https://example.com/" + "a" * 5000,
        "https://exa mple.com",
        "https://[bad",
    ],
)
def test_watch_refuses_bad_type_or_huge_url_setting(value):
    lines = []
    health = FakeHealth([])
    status = watch.run(
        env={"VACUA_BASE_URL": value},
        out=lines.append,
        sleep=lambda seconds: None,
        health=health,
        github=FakeGitHub(),
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in lines[0]
    if isinstance(value, str) and len(value) > 100:
        assert value not in lines[0]
    assert health.calls == []


def test_watch_missing_github_token_fails_before_network(watch_env):
    lines = []
    health = FakeHealth([(True, "HTTP 200"), (True, "HTTP 200")])
    status = watch.run(
        env=watch_env,
        out=lines.append,
        sleep=lambda seconds: None,
        health=health,
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "Error:" in lines[0] or lines[0].startswith("Error:")
    assert "GitHub" in lines[0]
    assert health.calls == []


@pytest.mark.parametrize(
    "key, value, secret",
    [
        ("GITHUB_REPOSITORY", "bad repo/name/extra", "bad repo/name/extra"),
        ("GITHUB_REPOSITORY", 42, "42"),
        ("GH_TOKEN", "bad token with spaces", "bad token with spaces"),
        ("GH_TOKEN", "token\nX-Injected: yes", "X-Injected"),
        ("GH_TOKEN", "t" * 10000, "tttt"),
        ("GITHUB_API_URL", "ftp://api.example.com", "ftp://api.example.com"),
        ("GITHUB_API_URL", "https://user:pass@api.example.com", "user:pass"),
        ("GITHUB_API_URL", "https://api.example.com/?token=secret", "secret"),
        ("GITHUB_API_URL", 99, "99"),
    ],
)
def test_watch_refuses_bad_github_settings_without_echo(watch_env, key, value, secret):
    env = dict(watch_env)
    env.update(
        {
            "GITHUB_REPOSITORY": "KingVacua/vacua-site",
            "GH_TOKEN": "test-token",
            "GITHUB_API_URL": "https://api.github.com",
        }
    )
    env[key] = value
    lines = []
    health = FakeHealth([])
    status = watch.run(
        env=env,
        out=lines.append,
        sleep=lambda seconds: None,
        health=health,
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in lines[0]
    assert secret not in lines[0]
    assert health.calls == []


@pytest.mark.parametrize("key, value", [("interval", -1), ("interval", float("nan")), ("interval", float("inf")), ("timeout", 0), ("timeout", -5), ("timeout", float("inf"))])
def test_watch_refuses_bad_timing_settings(watch_env, key, value):
    lines = []
    health = FakeHealth([])
    kwargs = {
        "env": base_watch_env(),
        "out": lines.append,
        "sleep": lambda seconds: None,
        "health": health,
        "page_check": FakePages(),
        "github": FakeGitHub(),
        "launch_path": ROOT / "missing.md",
        "interval": 0,
        "timeout": 1,
    }
    kwargs[key] = value
    status = watch.run(**kwargs)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in lines[0]
    assert health.calls == []


def test_watch_bad_interval_arg_gives_one_error_line():
    lines = []
    status = watch.main(["--base-url", "https://example.com", "--interval", "nan"], out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines


def test_watch_health_exception_reports_failure_not_traceback(watch_env):
    def broken(base_url, timeout):
        raise RuntimeError("Traceback SECRET-token /full/db/path")

    lines = []
    status = watch.run(
        env=watch_env,
        out=lines.append,
        sleep=lambda seconds: None,
        health=broken,
        github=FakeGitHub(),
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    assert all("Traceback" not in line for line in lines)
    assert all("SECRET-token" not in line for line in lines)
    assert all("/full/db/path" not in line for line in lines)


def test_watch_checker_wrong_type_is_a_failure(watch_env):
    lines = []
    status = watch.run(
        env=watch_env,
        out=lines.append,
        sleep=lambda seconds: None,
        health=lambda base_url, timeout: None,
        github=FakeGitHub(),
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    assert all("Traceback" not in line for line in lines)


def test_watch_down_site_still_returns_failure_after_opening_issue(watch_env):
    client = FakeGitHub()
    lines = []
    status = watch.run(
        env=watch_env,
        out=lines.append,
        sleep=lambda seconds: None,
        health=FakeHealth([(False, "HTTP 503"), (False, "HTTP 503")]),
        github=client,
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    assert len(client.opened) == 1


def test_watch_github_huge_response_fails_plain(monkeypatch):
    client = watch.GitHub("KingVacua/vacua-site", "test-token")
    limit = getattr(watch, "MAX_RESPONSE_BYTES", 1_000_000)
    monkeypatch.setattr(
        watch.urllib.request,
        "urlopen",
        lambda *a, **k: FakeUrlResponse(b"x" * (limit + 1), status=200),
    )
    with pytest.raises(watch.GitHubError) as info:
        client.open_issues()
    text = str(info.value)
    assert "large" in text.lower()
    assert "Traceback" not in text
    assert "test-token" not in text


@pytest.mark.parametrize(
    "body, status",
    [
        (b"", 200),
        (b"{broken", 200),
        (b'{"message": "not a list"}', 200),
        (b'["not an issue"]', 200),
        (b'{"message": "hidden"}', 500),
        (b"", 500),
    ],
)
def test_watch_github_odd_responses_fail_not_empty(monkeypatch, body, status):
    client = watch.GitHub("KingVacua/vacua-site", "test-token")
    monkeypatch.setattr(
        watch.urllib.request,
        "urlopen",
        lambda *a, **k: FakeUrlResponse(body, status=status),
    )
    with pytest.raises(watch.GitHubError) as info:
        client.open_issues()
    text = str(info.value)
    assert "Traceback" not in text
    assert "hidden" not in text
    assert "test-token" not in text


def test_watch_github_network_error_is_plain_no_traceback(monkeypatch):
    client = watch.GitHub("KingVacua/vacua-site", "test-token")

    def fail(*a, **k):
        raise TimeoutError("SECRET-token")

    monkeypatch.setattr(watch.urllib.request, "urlopen", fail)
    with pytest.raises(watch.GitHubError) as info:
        client.open_issues()
    assert "timed out" in str(info.value).lower() or "did not answer" in str(info.value).lower()
    assert "SECRET-token" not in str(info.value)


def test_watch_github_create_issue_missing_number_fails(monkeypatch):
    client = watch.GitHub("KingVacua/vacua-site", "test-token")
    monkeypatch.setattr(
        watch.urllib.request,
        "urlopen",
        lambda *a, **k: FakeUrlResponse(b"{}", status=201),
    )
    with pytest.raises(watch.GitHubError):
        client.create_issue("body")


def test_watch_github_close_issue_bad_response_fails(monkeypatch):
    client = watch.GitHub("KingVacua/vacua-site", "test-token")
    monkeypatch.setattr(
        watch.urllib.request,
        "urlopen",
        lambda *a, **k: FakeUrlResponse(b"{}", status=200),
    )
    with pytest.raises(watch.GitHubError):
        client.close_issue(3, "note")


def test_watch_github_error_does_not_print_token_or_body_secret(monkeypatch, watch_env):
    body = json.dumps({"message": "bad token " + SECRET}).encode()

    def fail(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(body))

    monkeypatch.setattr(watch.urllib.request, "urlopen", fail)
    lines = []
    status = watch.run(
        env=base_watch_env(),
        out=lines.append,
        sleep=lambda seconds: None,
        health=FakeHealth([(False, "HTTP 503"), (False, "HTTP 503")]),
        launch_path=ROOT / "missing.md",
    )
    assert status == 1, lines
    text = "\n".join(lines)
    assert "Traceback" not in text
    assert SECRET not in text
    assert "test-token" not in text
    assert "401" in text


def test_watch_open_issue_order_is_deterministic(monkeypatch):
    client = watch.GitHub("KingVacua/vacua-site", "test-token")
    payload = json.dumps(
        [
            {"number": 8, "title": "Site did not answer 2 times in a row"},
            {"number": 2, "title": "Site did not answer 2 times in a row"},
        ]
    ).encode()
    monkeypatch.setattr(
        watch.urllib.request,
        "urlopen",
        lambda *a, **k: FakeUrlResponse(payload, status=200),
    )
    items = client.open_issues(title=watch.ISSUE_TITLE)
    assert [item["number"] for item in items] == [2, 8]


def test_watch_repeated_failure_output_is_deterministic(watch_env):
    def output_for_one_run():
        client = FakeGitHub()
        lines = []
        status = watch.run(
            env=watch_env,
            out=lines.append,
            sleep=lambda seconds: None,
            health=FakeHealth([(False, "HTTP 503"), (False, "HTTP 503")]),
            github=client,
            launch_path=ROOT / "missing.md",
            now=lambda: "2026-12-19T00:00:00Z",
        )
        return status, lines

    first = output_for_one_run()
    second = output_for_one_run()
    assert first == second


# Smoke live tests


class FakeResponse:
    def __init__(self, status=200, body=b"ok", headers=None, read_error=None):
        self.status = status
        self.body = body
        self.headers = headers or {}
        self.read_error = read_error

    def read(self, size=-1):
        if self.read_error is not None:
            raise self.read_error
        if size is None or size < 0:
            return self.body
        return self.body[:size]

    def getheaders(self):
        return list(self.headers.items())


class FakeConnection:
    def __init__(self, response=None, request_error=None, response_error=None):
        self.response = response
        self.request_error = request_error
        self.response_error = response_error
        self.closed = False
        self.calls = []

    def request(self, method, path, body=None, headers=None):
        self.calls.append((method, path, body, headers))
        if self.request_error is not None:
            raise self.request_error

    def getresponse(self):
        if self.response_error is not None:
            raise self.response_error
        return self.response

    def close(self):
        self.closed = True


def patch_connection(monkeypatch, connection):
    monkeypatch.setattr(smoke.http.client, "HTTPConnection", lambda *a, **k: connection)
    monkeypatch.setattr(smoke.http.client, "HTTPSConnection", lambda *a, **k: connection)


@pytest.mark.parametrize(
    "site",
    [
        "",
        None,
        123,
        "example.com",
        "ftp://example.com",
        "https://user:pass@example.com",
        "https://example.com:notaport",
        "https://example.com/?x=1",
        "https://example.com/#part",
        "https://example.com/" + "a" * 5000,
        "https://exa mple.com",
        "https://[bad",
    ],
)
def test_smoke_bad_site_refused_plainly_without_echo_or_network(monkeypatch, site):
    def no_network(*a, **k):
        raise AssertionError("network called")

    monkeypatch.setattr(smoke, "fetch", no_network)
    lines = []
    status = smoke.run(site, None, True, out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "Traceback" not in lines[0]
    if isinstance(site, str) and len(site) > 50:
        assert site not in lines[0]


@pytest.mark.parametrize(
    "email",
    [
        "secret-token-/private/db/path",
        "not-an-email",
        "reader@example.com",
        "smoke+test@real-domain.com",
        "smoke+a@example.com\nBcc: secret",
        "smoke+" + "a" * 400 + "@example.com",
        123,
    ],
)
def test_smoke_bad_recipient_refused_without_echo(monkeypatch, email):
    def no_network(*a, **k):
        raise AssertionError("network called")

    monkeypatch.setattr(smoke, "fetch", no_network)
    lines = []
    status = smoke.run("https://example.com", email, True, out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "refused" in lines[0]
    assert "Traceback" not in lines[0]
    if isinstance(email, str):
        assert email not in lines[0]
    assert "secret-token" not in lines[0]


@pytest.mark.parametrize(
    "path",
    ["", "healthz", "/x?token=secret", "/x#part", "/x y", "/" + "a" * 5000, 123],
)
def test_smoke_bad_health_path_refused_without_echo(monkeypatch, path):
    def no_network(*a, **k):
        raise AssertionError("network called")

    monkeypatch.setattr(smoke, "fetch", no_network)
    lines = []
    status = smoke.run("https://example.com", None, True, out=lines.append, health_path=path)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in lines[0]
    if isinstance(path, str) and path:
        assert path not in lines[0]


def test_smoke_huge_response_body_fails_plain_one_line(monkeypatch):
    limit = getattr(smoke, "MAX_RESPONSE_BYTES", 1_000_000)
    connection = FakeConnection(response=FakeResponse(200, b"x" * (limit + 1)))
    patch_connection(monkeypatch, connection)
    lines = []
    status = smoke.run("https://example.test", None, True, out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "large" in lines[0].lower()
    assert "Traceback" not in lines[0]
    assert connection.closed is True


@pytest.mark.parametrize("body", [b"", None, "text"])
def test_smoke_wrong_type_or_empty_response_body_fails(monkeypatch, body):
    connection = FakeConnection(response=FakeResponse(200, body))
    patch_connection(monkeypatch, connection)
    with pytest.raises(smoke.StepFailed) as info:
        smoke.fetch_once("GET", "https://example.test/healthz")
    assert "Traceback" not in str(info.value)
    if body == b"":
        assert smoke.fetch_once
    else:
        assert "bad answer" in str(info.value).lower() or "empty" in str(info.value).lower()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timed out SECRET"),
        ConnectionRefusedError("refused SECRET"),
        OSError("failed SECRET " + DB_PATH),
        smoke.http.client.BadStatusLine("bad SECRET"),
    ],
)
def test_smoke_network_errors_are_plain_no_secret(monkeypatch, error):
    connection = FakeConnection(request_error=error)
    patch_connection(monkeypatch, connection)
    with pytest.raises(smoke.StepFailed) as info:
        smoke.fetch_once("GET", "https://example.test/")
    text = str(info.value)
    assert "Traceback" not in text
    assert "SECRET" not in text
    assert DB_PATH not in text
    assert text.count("\n") == 0


def test_smoke_timeout_through_run_is_one_fail_line(monkeypatch):
    connection = FakeConnection(request_error=TimeoutError("SECRET"))
    patch_connection(monkeypatch, connection)
    lines = []
    status = smoke.run("https://example.test", None, True, out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "timed out" in lines[0]
    assert "SECRET" not in lines[0]
    assert "Traceback" not in lines[0]


def test_smoke_redirect_loop_is_bounded(monkeypatch):
    calls = []

    def fake_fetch_once(method, url, body=None, headers=None):
        calls.append(url)
        return 302, {"location": "/again"}, ""

    monkeypatch.setattr(smoke, "fetch_once", fake_fetch_once)
    with pytest.raises(smoke.StepFailed, match="redirected too many times"):
        smoke.fetch("GET", "https://example.test/")
    assert len(calls) == 6


def test_smoke_odd_status_and_headers_fail_plain(monkeypatch):
    connection = FakeConnection(response=FakeResponse("200", b"ok"))
    patch_connection(monkeypatch, connection)
    with pytest.raises(smoke.StepFailed):
        smoke.fetch_once("GET", "https://example.test/")

    bad_headers = FakeResponse(200, b"ok")
    bad_headers.getheaders = lambda: [("not-a-pair",)]
    connection = FakeConnection(response=bad_headers)
    patch_connection(monkeypatch, connection)
    with pytest.raises(smoke.StepFailed):
        smoke.fetch_once("GET", "https://example.test/")


def test_smoke_health_body_secret_not_echoed(monkeypatch):
    secret = "SECRET-token-0123456789"
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {}, secret))
    with pytest.raises(smoke.StepFailed) as info:
        smoke.check_health("https://example.test")
    text = str(info.value)
    assert secret not in text
    assert "not ok" in text


def test_smoke_header_and_sitemap_values_not_echoed(monkeypatch):
    secret = "SECRET-token-0123456789"
    headers = {name: secret for name in smoke.EXPECTED_SECURITY_HEADERS}
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, headers, ""))
    with pytest.raises(smoke.StepFailed) as info:
        smoke.check_security_headers("https://example.test")
    assert secret not in str(info.value)

    monkeypatch.setattr(
        smoke,
        "fetch",
        lambda *a, **k: (
            200,
            {"content-type": secret},
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://example.test/" + secret + "</loc></url></urlset>",
        ),
    )
    with pytest.raises(smoke.StepFailed) as info:
        smoke.check_sitemap("https://example.test")
    assert secret not in str(info.value)


def test_smoke_location_secret_not_echoed(monkeypatch):
    secret = "SECRET-token-0123456789"
    form = '<input name="form_started" value="abc">'
    queue = iter(
        [
            (200, {}, form),
            (303, {"location": "/?joined=1&mail=sent&token=" + secret}, "Check your email."),
        ]
    )
    monkeypatch.setattr(smoke, "FORM_MIN_WAIT_SECONDS", 0)
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: next(queue))
    with pytest.raises(smoke.StepFailed) as info:
        smoke.check_signup("https://example.test", "smoke+x@example.com", {})
    assert secret not in str(info.value)

    monkeypatch.setattr(
        smoke, "fetch", lambda *a, **k: (303, {"location": "/?error=" + secret}, "")
    )
    with pytest.raises(smoke.StepFailed) as info:
        smoke.check_confirm_page("https://example.test")
    assert secret not in str(info.value)


def test_smoke_unexpected_exception_does_not_echo_or_traceback(monkeypatch):
    secret = "SECRET-token /full/db/path"

    def fail(*a, **k):
        raise RuntimeError(secret)

    monkeypatch.setattr(smoke, "fetch", fail)
    lines = []
    status = smoke.run("https://example.test", None, True, out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert "Traceback" not in lines[0]
    assert secret not in lines[0]


def test_smoke_sitemap_doctype_is_refused(monkeypatch):
    body = '<!DOCTYPE x [<!ENTITY a "boom">]><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>'
    monkeypatch.setattr(smoke, "fetch", lambda *a, **k: (200, {"content-type": "application/xml"}, body))
    with pytest.raises(smoke.StepFailed):
        smoke.check_sitemap("https://example.test")


def test_smoke_bad_dry_run_options_do_not_echo(monkeypatch):
    lines = []
    secret = "SECRET-token"
    status = smoke.main(["https://example.com", "--bogus", secret], out=lines.append)
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert secret not in lines[0]


# Send test mail tests


@pytest.fixture
def mail_env(monkeypatch):
    monkeypatch.setenv("VACUA_EMAIL_SENDER", SENDER)
    monkeypatch.setenv("RESEND_API_KEY", SECRET)
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "resend")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("VACUA_EMAIL_LOG", raising=False)
    monkeypatch.setattr(emailer, "_reserve", lambda count: True)
    emailer.LOG.clear()
    yield
    emailer.LOG.clear()


@pytest.mark.parametrize(
    "value",
    [
        "secret-token-/private/db/path",
        "not-an-email",
        "a@b",
        OWNER + "\nBcc: x@example.com",
        "a" * 400 + "@example.com",
        "smoke+<bad>@example.com",
    ],
)
def test_mail_bad_recipient_refused_without_echo_or_send(mail_env, monkeypatch, capsys, value):
    calls = []
    monkeypatch.setitem(emailer.SENDERS, "resend", lambda to, msg: calls.append(to) or {"id": "x"})
    status = mail_script.main([value])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines, [value, OWNER, SECRET, "SECRET-token"])
    assert calls == []


@pytest.mark.parametrize("missing", ["VACUA_EMAIL_SENDER", "RESEND_API_KEY"])
def test_mail_missing_setting_one_error_line(mail_env, monkeypatch, capsys, missing):
    monkeypatch.delenv(missing)
    calls = []
    monkeypatch.setitem(emailer.SENDERS, "resend", lambda to, msg: calls.append(to) or {"id": "x"})
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines, [OWNER])
    assert missing in lines[0]
    assert calls == []


def test_mail_lists_all_missing_settings_in_order(mail_env, monkeypatch, capsys):
    monkeypatch.delenv("VACUA_EMAIL_SENDER")
    monkeypatch.delenv("RESEND_API_KEY")
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines)
    assert "VACUA_EMAIL_SENDER" in lines[0]
    assert "RESEND_API_KEY" in lines[0]
    assert lines[0].index("VACUA_EMAIL_SENDER") < lines[0].index("RESEND_API_KEY")


def test_mail_empty_settings_are_missing(mail_env, monkeypatch, capsys):
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "   ")
    monkeypatch.setenv("RESEND_API_KEY", "\t")
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines)
    assert "VACUA_EMAIL_SENDER" in lines[0]
    assert "RESEND_API_KEY" in lines[0]


@pytest.mark.parametrize(
    "sender",
    ["bad sender", "not-an-email", SENDER + "\nBcc: x@example.com", "a" * 400 + "@example.com", 42],
)
def test_mail_bad_sender_refused_without_echo(mail_env, monkeypatch, capsys, sender):
    monkeypatch.setenv("VACUA_EMAIL_SENDER", sender if isinstance(sender, str) else SENDER)
    if not isinstance(sender, str):
        monkeypatch.setattr(emailer, "sender", lambda: sender)
    calls = []
    monkeypatch.setitem(emailer.SENDERS, "resend", lambda to, msg: calls.append(to) or {"id": "x"})
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines, [OWNER, SECRET, "bad sender", "Bcc:"])
    assert "VACUA_EMAIL_SENDER" in lines[0]
    assert calls == []


@pytest.mark.parametrize(
    "key",
    ["bad key", "short", "notre_secret_key", SECRET + "\nX: y", "re_" + "a" * 800, "re_replace_me", "re_your_api_key", 42],
)
def test_mail_bad_key_refused_without_echo(mail_env, monkeypatch, capsys, key):
    monkeypatch.setenv("RESEND_API_KEY", key if isinstance(key, str) else SECRET)
    if not isinstance(key, str):
        monkeypatch.setattr(emailer, "api_key", lambda: key)
    calls = []
    monkeypatch.setitem(emailer.SENDERS, "resend", lambda to, msg: calls.append(to) or {"id": "x"})
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines, [OWNER, SECRET, "bad key", "replace_me", "your_api_key"])
    assert "RESEND_API_KEY" in lines[0]
    assert calls == []


@pytest.mark.parametrize("provider", ["log", "unknown", "resend\n", 42])
def test_mail_bad_provider_refused_before_send(mail_env, monkeypatch, capsys, provider):
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", provider if isinstance(provider, str) else "resend")
    if not isinstance(provider, str):
        monkeypatch.setattr(emailer, "provider", lambda: provider)
    calls = []
    monkeypatch.setitem(emailer.SENDERS, "resend", lambda to, msg: calls.append(to) or {"id": "x"})
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(status, lines, [OWNER, SECRET])
    assert "VACUA_EMAIL_PROVIDER" in lines[0]
    assert calls == []
    assert emailer.LOG == []


def test_mail_good_answer_with_fake_transport(mail_env, monkeypatch, capsys):
    requests = []
    monkeypatch.setattr(
        emailer.urllib.request,
        "urlopen",
        lambda request, timeout=0: requests.append(request) or FakeMailResponse(200, b'{"id": "msg_1"}'),
    )
    status = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert status == 0, lines
    assert lines == ["Accepted: yes", "Message id: msg_1", "Status code: 200"]
    assert len(requests) == 1
    assert OWNER not in "\n".join(lines)
    assert SECRET not in "\n".join(lines)


@pytest.mark.parametrize(
    "status, body, expect",
    [
        (200, b"", "empty"),
        (200, b"{broken", "bad answer"),
        (200, b"[]", "bad answer"),
        (200, b'"text"', "bad answer"),
        (200, b"{}", "bad answer"),
        (200, b'{"id": ""}', "bad answer"),
        (200, b'{"id": "   "}', "bad answer"),
        (200, b'{"id": 123}', "bad answer"),
        (200, b'{"id": "msg\\nX: y"}', "bad answer"),
        (200, b'{"id": "' + b"a" * 400 + b'"}', "bad answer"),
        (204, b"", "200"),
        (201, b'{"id": "msg_1"}', "200"),
        (500, b'{"message": "SECRET"}', "500"),
        ("200", b'{"id": "msg_1"}', "bad status"),
    ],
)
def test_mail_bad_provider_responses_fail_plain(mail_env, monkeypatch, capsys, status, body, expect):
    monkeypatch.setattr(
        emailer.urllib.request,
        "urlopen",
        lambda request, timeout=0: FakeMailResponse(status, body),
    )
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    text = "\n".join(lines)
    assert result == 1, lines
    assert "Accepted: yes" not in lines
    assert lines[0] == "Accepted: no"
    assert len(lines) == 3, lines
    assert "Traceback" not in text
    assert SECRET not in text
    assert OWNER not in text
    assert expect.lower() in text.lower()


def test_mail_huge_provider_response_fails_plain(mail_env, monkeypatch, capsys):
    limit = getattr(emailer, "MAX_PROVIDER_BYTES", 65536)
    body = b"{" + b" " * (limit + 10) + b"}"
    monkeypatch.setattr(
        emailer.urllib.request,
        "urlopen",
        lambda request, timeout=0: FakeMailResponse(200, body),
    )
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    text = "\n".join(lines)
    assert result == 1, lines
    assert lines[0] == "Accepted: no"
    assert "large" in text.lower()
    assert "Traceback" not in text
    assert SECRET not in text
    assert OWNER not in text


def test_mail_huge_error_response_fails_plain_no_traceback(mail_env, monkeypatch, capsys):
    limit = getattr(emailer, "MAX_PROVIDER_BYTES", 65536)
    body = b"{" + b" " * (limit + 10) + b"}"

    def fail(request, timeout=0):
        raise urllib.error.HTTPError(
            request.full_url, 403, "Forbidden", {}, io.BytesIO(body)
        )

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fail)
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    text = "\n".join(lines)
    assert result == 1, lines
    assert lines[0] == "Accepted: no"
    assert "large" in text.lower()
    assert "Status code: 403" in lines
    assert "Traceback" not in text


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("SECRET timeout"),
        urllib.error.URLError(TimeoutError("SECRET timeout")),
        ConnectionRefusedError("SECRET refused"),
        OSError("failed SECRET " + DB_PATH),
        smoke.http.client.BadStatusLine("bad SECRET"),
    ],
)
def test_mail_network_errors_are_plain_no_secret(mail_env, monkeypatch, capsys, error):
    def fail(request, timeout=0):
        raise error

    monkeypatch.setattr(emailer.urllib.request, "urlopen", fail)
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    text = "\n".join(lines)
    assert result == 1, lines
    assert lines[0] == "Accepted: no"
    assert len(lines) == 3, lines
    assert "Traceback" not in text
    assert "SECRET" not in text
    assert DB_PATH not in text
    assert SECRET not in text
    assert len([line for line in lines if line.startswith("Message: ")]) == 1


def test_mail_error_scrubs_key_sender_recipient_and_db_path(mail_env, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:dbpass@db.example.com:5432/vacua")
    message = (
        "refused for "
        + OWNER
        + " from "
        + SENDER
        + " key "
        + SECRET
        + " path "
        + DB_PATH
        + " url postgresql://user:dbpass@db.example.com:5432/vacua"
    )

    def refuse(to, payload):
        raise emailer.MailSendError(message, 422)

    monkeypatch.setitem(emailer.SENDERS, "resend", refuse)
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    text = "\n".join(lines)
    assert result == 1, lines
    assert lines[0] == "Accepted: no"
    for secret in (OWNER, SENDER, SECRET, DB_PATH, "dbpass", "postgresql://"):
        assert secret not in text, (secret, lines)
    assert "Status code: 422" in lines
    assert "Traceback" not in text
    assert emailer.LOG == []


def test_mail_unexpected_send_exception_is_one_error_line(mail_env, monkeypatch, capsys):
    monkeypatch.setattr(
        emailer,
        "send_test_mail",
        lambda address: (_ for _ in ()).throw(RuntimeError("SECRET " + DB_PATH)),
    )
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(result, lines, [SECRET, DB_PATH, OWNER, "SECRET"])


def test_mail_malformed_result_is_one_error_line(mail_env, monkeypatch, capsys):
    monkeypatch.setattr(emailer, "send_test_mail", lambda address: None)
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(result, lines, [SECRET, OWNER])


def test_mail_sent_result_without_id_is_error(mail_env, monkeypatch, capsys):
    monkeypatch.setattr(
        emailer,
        "send_test_mail",
        lambda address: {"status": "sent", "id": "", "status_code": 200},
    )
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert result == 1, lines
    assert len(lines) == 1, lines
    assert "Accepted: yes" not in lines[0]
    assert "Traceback" not in lines[0]
    assert SECRET not in lines[0]
    assert OWNER not in lines[0]


def test_mail_provider_failure_does_not_retry(mail_env, monkeypatch, capsys):
    calls = []

    def refuse(to, payload):
        calls.append(to)
        raise emailer.MailSendError("Domain is not set up.", 403)

    monkeypatch.setitem(emailer.SENDERS, "resend", refuse)
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert result == 1, lines
    assert len(calls) == 1
    assert lines == ["Accepted: no", "Message: Domain is not set up.", "Status code: 403"]


def test_mail_log_provider_never_writes_recipient(mail_env, monkeypatch, tmp_path, capsys):
    log_path = tmp_path / "mail.log"
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(log_path))
    result = mail_script.main([OWNER])
    lines = capsys.readouterr().out.splitlines()
    assert_one_error_line(result, lines, [OWNER, SECRET])
    assert emailer.LOG == []
    assert not log_path.exists()
