"""Tests for the preflight server setting check."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "preflight.py"
LAUNCH = ROOT / "LAUNCH.md"

REQUIRED_KEYS = (
    "DATABASE_URL",
    "VACUA_SECRET_KEY",
    "VACUA_EMAIL_SENDER",
    "RESEND_API_KEY",
    "VACUA_OWNER_TOKEN",
)
OPTIONAL_KEYS = (
    "VACUA_EMAIL_PROVIDER",
    "VACUA_BASE_URL",
    "VACUA_REQUEST_EMAIL",
    "VACUA_TRUSTED_PROXY",
    "VACUA_EMAIL_LOG",
    "VACUA_FORM_HOURLY_LIMIT",
    "VACUA_FORM_DAILY_LIMIT",
    "VACUA_MAIL_HOURLY_LIMIT",
    "VACUA_FORM_MIN_SECONDS",
)
ALL_KEYS = REQUIRED_KEYS + OPTIONAL_KEYS


def load_preflight():
    spec = importlib.util.spec_from_file_location("preflight", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


preflight = load_preflight()


def good_env() -> dict[str, str]:
    return {
        "DATABASE_URL": "postgresql://vacua:db-secret-password-987@db.example.com:5432/vacua",
        "VACUA_SECRET_KEY": "secret-key-0123456789abcdef",
        "VACUA_EMAIL_SENDER": "hello@example.com",
        "RESEND_API_KEY": "re_secret_provider_key_1234567890",
        "VACUA_EMAIL_PROVIDER": "resend",
        "VACUA_BASE_URL": "https://vacua-site.onrender.com",
        "VACUA_REQUEST_EMAIL": "requests@example.com",
        "VACUA_OWNER_TOKEN": "owner-token-0123456789abcdefghijklmn",
        "VACUA_TRUSTED_PROXY": "yes",
        "VACUA_EMAIL_LOG": "/var/log/vacua-mail.log",
        "VACUA_FORM_HOURLY_LIMIT": "2",
        "VACUA_FORM_DAILY_LIMIT": "10",
        "VACUA_MAIL_HOURLY_LIMIT": "20",
        "VACUA_FORM_MIN_SECONDS": "2",
    }


def test_complete_fake_environment_passes_and_prints_every_setting():
    env = good_env()
    lines = []

    status = preflight.run(env=env, out=lines.append, ping=lambda url: True)

    assert status == 0, lines
    assert len(lines) == len(ALL_KEYS) + 1, lines
    setting_lines = lines[:-1]
    keys = [line.split(":", 1)[0] for line in setting_lines]
    assert keys == [setting.key for setting in preflight.SETTINGS]
    assert set(keys) == set(ALL_KEYS)
    assert "VACUA_SECRET_KEY: set, 16 or more characters" in lines
    assert "VACUA_OWNER_TOKEN: set, 32 or more characters" in lines
    assert "DATABASE_URL: set, Postgres or SQLite address" in lines
    assert lines[-1] == "Database connection: ok"
    output = "\n".join(lines)
    for key in (
        "DATABASE_URL",
        "VACUA_SECRET_KEY",
        "RESEND_API_KEY",
        "VACUA_OWNER_TOKEN",
        "VACUA_EMAIL_SENDER",
        "VACUA_REQUEST_EMAIL",
        "VACUA_BASE_URL",
        "VACUA_EMAIL_LOG",
    ):
        assert env[key] not in output, key


@pytest.mark.parametrize("key", REQUIRED_KEYS)
def test_each_required_setting_missing_fails(key):
    env = good_env()
    del env[key]
    lines = []
    calls = []

    def ping(url):
        calls.append(url)
        return True

    status = preflight.run(env=env, out=lines.append, ping=ping)

    assert status == 1, lines
    assert "%s: missing" % key in lines
    if key == "DATABASE_URL":
        assert calls == []
        assert (
            "Database connection: not checked, DATABASE_URL is missing" in lines
        )
    else:
        assert calls == [env["DATABASE_URL"]]
        assert lines[-1] == "Database connection: ok"


def test_optional_settings_missing_are_shown_but_still_pass():
    env = good_env()
    for key in OPTIONAL_KEYS:
        del env[key]
    lines = []

    status = preflight.run(env=env, out=lines.append, ping=lambda url: True)

    assert status == 0, lines
    for key in OPTIONAL_KEYS:
        assert "%s: missing" % key in lines


@pytest.mark.parametrize(
    "key,value",
    [
        ("DATABASE_URL", "mysql://db.example.com/vacua"),
        ("DATABASE_URL", "postgresql://"),
        ("VACUA_SECRET_KEY", "too-short-key"),
        ("VACUA_OWNER_TOKEN", "too-short-owner-token"),
        ("VACUA_EMAIL_SENDER", "not-an-email"),
        ("VACUA_EMAIL_PROVIDER", "smtp"),
        ("VACUA_BASE_URL", "ftp://example.com"),
        ("VACUA_BASE_URL", "https://example.com/path?x=1"),
        ("VACUA_BASE_URL", "https://user:pass@example.com"),
        ("VACUA_BASE_URL", "https://example.com/#part"),
        ("VACUA_BASE_URL", "https://example.com:notaport"),
        ("VACUA_BASE_URL", "https:///no-host"),
        ("VACUA_REQUEST_EMAIL", "not-an-email"),
        ("VACUA_TRUSTED_PROXY", "perhaps"),
        ("VACUA_FORM_HOURLY_LIMIT", "0"),
        ("VACUA_FORM_DAILY_LIMIT", "ten"),
        ("VACUA_MAIL_HOURLY_LIMIT", "-1"),
        ("VACUA_FORM_MIN_SECONDS", "2.5"),
    ],
)
def test_set_values_must_meet_their_rule(key, value):
    env = good_env()
    env[key] = value
    lines = []
    calls = []

    def ping(url):
        calls.append(url)
        return True

    status = preflight.run(env=env, out=lines.append, ping=ping)

    assert status == 1, lines
    line = next(item for item in lines if item.startswith(key + ":"))
    assert line.startswith("%s: set, fails rule, " % key), line
    if len(value) >= 3:
        assert value not in "\n".join(lines)
    if key == "DATABASE_URL":
        assert calls == []
        assert (
            "Database connection: not checked, DATABASE_URL fails its rule"
            in lines
        )


def test_boundary_lengths_for_secret_key_and_owner_token():
    env = good_env()
    env["VACUA_SECRET_KEY"] = "a" * 15
    env["VACUA_OWNER_TOKEN"] = "b" * 31
    lines = []
    assert preflight.run(env=env, out=lines.append, ping=lambda url: True) == 1

    env["VACUA_SECRET_KEY"] = "a" * 16
    env["VACUA_OWNER_TOKEN"] = "b" * 32
    lines = []
    assert preflight.run(env=env, out=lines.append, ping=lambda url: True) == 0
    assert "VACUA_SECRET_KEY: set, 16 or more characters" in lines
    assert "VACUA_OWNER_TOKEN: set, 32 or more characters" in lines


def test_secret_values_never_appear_when_a_rule_fails():
    env = good_env()
    env["VACUA_BASE_URL"] = "not-a-url-with-secret-value"
    lines = []

    status = preflight.run(env=env, out=lines.append, ping=lambda url: True)

    assert status == 1
    output = "\n".join(lines)
    for key in (
        "DATABASE_URL",
        "VACUA_SECRET_KEY",
        "RESEND_API_KEY",
        "VACUA_OWNER_TOKEN",
        "VACUA_EMAIL_SENDER",
        "VACUA_REQUEST_EMAIL",
    ):
        assert env[key] not in output, key
    assert env["VACUA_BASE_URL"] not in output


def test_database_failure_prints_one_plain_line_without_the_address():
    env = good_env()
    lines = []

    status = preflight.run(env=env, out=lines.append, ping=lambda url: False)

    assert status == 1, lines
    assert lines[-1] == "Database connection: failed"
    output = "\n".join(lines)
    assert env["DATABASE_URL"] not in output
    assert "db-secret-password-987" not in output


def test_database_error_message_is_not_printed():
    env = good_env()
    lines = []

    def broken(url):
        raise RuntimeError("connection failed for " + url)

    status = preflight.run(env=env, out=lines.append, ping=broken)

    assert status == 1
    assert lines[-1] == "Database connection: failed"
    assert "connection failed" not in "\n".join(lines)
    assert env["DATABASE_URL"] not in "\n".join(lines)


def test_default_ping_checks_a_reachable_local_database(tmp_path):
    env = good_env()
    env["DATABASE_URL"] = "sqlite://" + str(tmp_path / "preflight.db")
    lines = []

    status = preflight.run(env=env, out=lines.append)

    assert status == 0, lines
    assert lines[-1] == "Database connection: ok"
    assert env["DATABASE_URL"] not in "\n".join(lines)


def test_main_reads_the_process_environment(monkeypatch):
    env = good_env()
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(preflight, "_ping_database", lambda url: True)
    lines = []

    status = preflight.main([], out=lines.append)

    assert status == 0, lines
    assert lines[-1] == "Database connection: ok"


def test_launch_doc_names_the_preflight_command():
    text = LAUNCH.read_text(encoding="utf-8")

    assert "python scripts/preflight.py" in text
    assert "preflight" in text.lower()
