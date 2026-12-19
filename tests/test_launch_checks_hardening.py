"""Adversarial tests for the launch readiness scripts."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import content as content_module

ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str):
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


launch_report = load_script("launch_report")
launch_doc_check = load_script("launch_doc_check")
launch_check = load_script("launch_check")
env_check = load_script("env_check")
preflight = load_script("preflight")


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


def clean_source() -> str:
    source = (ROOT / "app" / "content.py").read_text(encoding="utf-8")
    import re

    return re.sub(r"#\s*TODO[^\n]*", "# done", source)


def assert_plain_error(status: int, lines: list[str], words=()):
    assert status == 1, lines
    assert len(lines) == 1, lines
    assert lines[0].startswith("Error:"), lines
    assert "Traceback" not in lines[0]
    for word in words:
        assert word in lines[0], lines


def test_bad_args_give_one_error_line_and_exit_one():
    env = os.environ.copy()
    secret = "SECRET-token-/private/path"
    cases = [
        ("preflight.py", ["--bogus", secret]),
        ("env_check.py", ["--bogus", secret]),
        ("launch_check.py", ["--bogus", secret]),
        ("launch_doc_check.py", ["--bogus", secret]),
        ("launch_report.py", ["--bogus", secret]),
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
        assert secret not in lines[0], (script, lines)


@pytest.mark.parametrize("kind", ["missing", "empty", "dir", "symlink", "huge"])
def test_env_check_refuses_bad_blueprint_files(tmp_path, monkeypatch, kind):
    path = tmp_path / "render.yaml"
    outside = tmp_path / "outside.yaml"
    if kind == "empty":
        path.write_text("", encoding="utf-8")
    elif kind == "dir":
        path.mkdir()
    elif kind == "symlink":
        outside.write_text((ROOT / "render.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        path.symlink_to(outside)
    elif kind == "huge":
        with open(path, "wb") as handle:
            handle.truncate(5 * 1024 * 1024)
    before = path.read_bytes() if path.is_file() else None
    monkeypatch.setattr(env_check, "BLUEPRINT_PATH", path)
    lines: list[str] = []
    status = env_check.run(out=lines.append)
    assert_plain_error(status, lines, ["render.yaml"])
    expected = {
        "missing": "missing",
        "empty": "empty",
        "dir": "not a file",
        "symlink": "symlink",
        "huge": "large",
    }[kind]
    assert expected in lines[0], lines
    if before is not None:
        assert path.read_bytes() == before


def test_env_check_refuses_bad_app_source_files(tmp_path, monkeypatch):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / "main.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(env_check, "APP_DIR", app_dir)
    lines: list[str] = []
    status = env_check.run(blueprint_text=(ROOT / "render.yaml").read_text(encoding="utf-8"), out=lines.append)
    assert_plain_error(status, lines, ["app/main.py", "empty"])

    (app_dir / "main.py").write_text("CONTENT = {\n", encoding="utf-8")
    lines = []
    status = env_check.run(blueprint_text=(ROOT / "render.yaml").read_text(encoding="utf-8"), out=lines.append)
    assert_plain_error(status, lines, ["app/main.py", "parsed"])

    (app_dir / "main.py").unlink()
    link = app_dir / "main.py"
    outside = tmp_path / "outside.py"
    outside.write_text("DATABASE_URL = os.environ.get('DATABASE_URL')\n", encoding="utf-8")
    link.symlink_to(outside)
    lines = []
    status = env_check.run(blueprint_text=(ROOT / "render.yaml").read_text(encoding="utf-8"), out=lines.append)
    assert_plain_error(status, lines, ["app/main.py", "symlink"])


def test_env_check_refuses_unreadable_blueprint(tmp_path, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root can read a mode 0 file")
    path = tmp_path / "render.yaml"
    path.write_text((ROOT / "render.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    path.chmod(0)
    try:
        monkeypatch.setattr(env_check, "BLUEPRINT_PATH", path)
        lines: list[str] = []
        status = env_check.run(out=lines.append)
        assert_plain_error(status, lines, ["render.yaml", "could not be read"])
    finally:
        path.chmod(0o600)


def test_env_check_does_not_print_secret_defaults_or_plain_values(tmp_path, monkeypatch):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    secret = "super-secret-default-value-xyz"
    (app_dir / "settings.py").write_text(
        'import os\nVALUE = os.environ.get("DB_PASSWORD", "%s")\n' % secret,
        encoding="utf-8",
    )
    monkeypatch.setattr(env_check, "APP_DIR", app_dir)
    lines: list[str] = []
    assert env_check.main(["--list"], out=lines.append) == 0
    output = "\n".join(lines)
    assert "DB_PASSWORD" in output
    assert secret not in output
    assert "hidden" in output

    blueprint_secret = "re_plain_secret_value_12345"
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    secret_block = (
        "      # Required and secret. Paste the Resend API key. Do not commit it.\n"
        "      - key: RESEND_API_KEY\n"
        "        sync: false\n"
    )
    plain = secret_block.replace("sync: false", "value: " + blueprint_secret)
    monkeypatch.undo()
    lines = []
    status = env_check.run(blueprint_text=text.replace(secret_block, plain), out=lines.append)
    assert status == 1
    assert blueprint_secret not in "\n".join(lines)


@pytest.mark.parametrize("kind", ["missing", "empty", "dir", "symlink", "huge"])
def test_launch_check_refuses_bad_content_file(tmp_path, monkeypatch, kind):
    path = tmp_path / "content.py"
    outside = tmp_path / "outside.py"
    if kind == "empty":
        path.write_text("", encoding="utf-8")
    elif kind == "dir":
        path.mkdir()
    elif kind == "symlink":
        outside.write_text(clean_source(), encoding="utf-8")
        path.symlink_to(outside)
    elif kind == "huge":
        with open(path, "wb") as handle:
            handle.truncate(5 * 1024 * 1024)
    monkeypatch.setattr(launch_check, "CONTENT_PATH", path)
    lines: list[str] = []
    status = launch_check.run(content=copy.deepcopy(content_module.CONTENT), out=lines.append)
    assert_plain_error(status, lines, ["app/content.py"])
    expected = {
        "missing": "missing",
        "empty": "empty",
        "dir": "not a file",
        "symlink": "symlink",
        "huge": "large",
    }[kind]
    assert expected in lines[0], lines


def test_launch_check_refuses_bad_passed_content_source():
    lines: list[str] = []
    status = launch_check.run(
        content=copy.deepcopy(content_module.CONTENT),
        source_text="",
        out=lines.append,
    )
    assert_plain_error(status, lines, ["app/content.py", "empty"])

    lines = []
    status = launch_check.run(
        content=copy.deepcopy(content_module.CONTENT),
        source_text="CONTENT = {\n",
        out=lines.append,
    )
    assert_plain_error(status, lines, ["app/content.py", "parsed"])

    lines = []
    status = launch_check.run(
        content=copy.deepcopy(content_module.CONTENT),
        source_text="OTHER = {}\n",
        out=lines.append,
    )
    assert_plain_error(status, lines, ["app/content.py", "no CONTENT"])


@pytest.mark.parametrize("kind", ["missing", "empty", "dir", "symlink", "huge"])
def test_launch_doc_check_refuses_bad_launch_file(tmp_path, monkeypatch, kind):
    path = tmp_path / "LAUNCH.md"
    outside = tmp_path / "outside.md"
    if kind == "empty":
        path.write_text("", encoding="utf-8")
    elif kind == "dir":
        path.mkdir()
    elif kind == "symlink":
        outside.write_text((ROOT / "LAUNCH.md").read_text(encoding="utf-8"), encoding="utf-8")
        path.symlink_to(outside)
    elif kind == "huge":
        with open(path, "wb") as handle:
            handle.truncate(5 * 1024 * 1024)
    monkeypatch.setattr(launch_doc_check, "LAUNCH_PATH", path)
    lines: list[str] = []
    status = launch_doc_check.run(out=lines.append)
    assert_plain_error(status, lines, ["LAUNCH.md"])
    expected = {
        "missing": "missing",
        "empty": "empty",
        "dir": "not a file",
        "symlink": "symlink",
        "huge": "large",
    }[kind]
    assert expected in lines[0], lines


def test_launch_doc_check_refuses_empty_passed_text():
    lines: list[str] = []
    status = launch_doc_check.run(doc_text="", out=lines.append)
    assert_plain_error(status, lines, ["LAUNCH.md", "empty"])


def make_report_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "app").mkdir(parents=True)
    (root / "app" / "content.py").write_text(
        (ROOT / "app" / "content.py").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (root / "render.yaml").write_text(
        "databases:\n  - name: vacua-waitlist\n    plan: starter\n",
        encoding="utf-8",
    )
    return root


@pytest.mark.parametrize("kind", ["missing", "empty", "dir", "symlink", "huge"])
def test_launch_report_refuses_bad_config_files(tmp_path, kind):
    root = make_report_root(tmp_path)
    target = root / "render.yaml"
    outside = tmp_path / "outside.yaml"
    if kind == "missing":
        target.unlink()
    elif kind == "empty":
        target.write_text("", encoding="utf-8")
    elif kind == "dir":
        target.unlink()
        target.mkdir()
    elif kind == "symlink":
        target.unlink()
        outside.write_text(
            "databases:\n  - name: vacua-waitlist\n    plan: starter\n",
            encoding="utf-8",
        )
        target.symlink_to(outside)
    elif kind == "huge":
        with open(target, "wb") as handle:
            handle.truncate(5 * 1024 * 1024)
    before = target.read_bytes() if target.is_file() else None
    lines: list[str] = []
    status = launch_report.run(root=root, env={}, out=lines.append)
    assert_plain_error(status, lines, ["render.yaml"])
    expected = {
        "missing": "missing",
        "empty": "empty",
        "dir": "not a file",
        "symlink": "symlink",
        "huge": "large",
    }[kind]
    assert expected in lines[0], lines
    if before is not None:
        assert target.read_bytes() == before


@pytest.mark.parametrize("kind", ["missing", "empty", "symlink", "invalid_syntax"])
def test_launch_report_refuses_bad_content_file(tmp_path, kind):
    root = make_report_root(tmp_path)
    target = root / "app" / "content.py"
    outside = tmp_path / "outside.py"
    if kind == "missing":
        target.unlink()
    elif kind == "empty":
        target.write_text("", encoding="utf-8")
    elif kind == "symlink":
        target.unlink()
        outside.write_text("CONTENT = {}\n", encoding="utf-8")
        target.symlink_to(outside)
    elif kind == "invalid_syntax":
        target.write_text("CONTENT = {\n", encoding="utf-8")
    lines: list[str] = []
    status = launch_report.run(root=root, env={}, out=lines.append)
    assert_plain_error(status, lines, ["app/content.py"])


def test_launch_report_never_prints_secret_values_and_is_deterministic(tmp_path):
    root = make_report_root(tmp_path)
    env = good_env()
    secrets = [
        env["DATABASE_URL"],
        env["VACUA_SECRET_KEY"],
        env["RESEND_API_KEY"],
        env["VACUA_OWNER_TOKEN"],
        "db-secret-password-987",
    ]
    first: list[str] = []
    second: list[str] = []
    assert launch_report.run(root=root, env=env, out=first.append) == 0
    assert launch_report.run(root=root, env=env, out=second.append) == 0
    assert first == second
    output = "\n".join(first)
    for secret in secrets:
        assert secret not in output

    first_json: list[str] = []
    second_json: list[str] = []
    assert launch_report.run(root=root, env=env, json_mode=True, out=first_json.append) == 0
    assert launch_report.run(root=root, env=env, json_mode=True, out=second_json.append) == 0
    assert first_json == second_json
    data = json.loads("\n".join(first_json))
    assert set(data) == {"open_count", "open_by_owner", "items"}
    json_text = "\n".join(first_json)
    for secret in secrets:
        assert secret not in json_text


@pytest.mark.parametrize(
    "key,value",
    [
        ("VACUA_SECRET_KEY", "changeme-changeme-changeme"),
        ("RESEND_API_KEY", "<your-resend-api-key>"),
        ("VACUA_OWNER_TOKEN", "placeholder-owner-token-0123456789abcdef"),
        ("DATABASE_URL", "postgresql://user:password@host/db"),
    ],
)
def test_preflight_names_placeholder_env_var_without_value(key, value):
    env = good_env()
    env[key] = value
    lines: list[str] = []
    calls: list[str] = []

    def ping(url):
        calls.append(url)
        return True

    status = preflight.run(env=env, out=lines.append, ping=ping)
    assert status == 1, lines
    line = next(item for item in lines if item.startswith(key + ":"))
    assert "placeholder" in line, line
    output = "\n".join(lines)
    assert value not in output
    if key == "DATABASE_URL":
        assert calls == []
        assert "not checked" in lines[-1]
    assert preflight.run(env=env, out=lambda line: None, ping=ping) == 1


def test_preflight_output_is_deterministic():
    env = good_env()
    env["RESEND_API_KEY"] = "placeholder"
    first: list[str] = []
    second: list[str] = []
    assert preflight.run(env=env, out=first.append, ping=lambda url: True) == 1
    assert preflight.run(env=env, out=second.append, ping=lambda url: True) == 1
    assert first == second


def test_preflight_sqlite_ping_leaves_no_file_and_refuses_bad_store(tmp_path, monkeypatch):
    env = good_env()
    db = tmp_path / "preflight.db"
    env["DATABASE_URL"] = "sqlite://" + str(db)
    lines: list[str] = []
    assert preflight.run(env=env, out=lines.append) == 0, lines
    assert lines[-1] == "Database connection: ok"
    assert not db.exists()

    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    env["DATABASE_URL"] = "sqlite://" + str(empty)
    lines = []
    assert preflight.run(env=env, out=lines.append) == 1
    assert lines[-1] == "Database connection: failed"
    assert empty.read_bytes() == b""

    link = tmp_path / "link.db"
    link.symlink_to(db)
    env["DATABASE_URL"] = "sqlite://" + str(link)
    lines = []
    assert preflight.run(env=env, out=lines.append) == 1
    assert lines[-1] == "Database connection: failed"
