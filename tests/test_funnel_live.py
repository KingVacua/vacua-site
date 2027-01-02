"""Tests and break cases for the live buyer funnel check.

The clean tests use a local server, a temporary SQLite store and the file
mailer. Each break test copies the repo to a temporary folder, breaks one thing
in the copy, starts the local site from that copy, and requires funnel_live to
print a plain FAIL line for the fault. A real deployed site is not touched.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from test_funnel_check import (
    copy_repo,
    edit,
    local_only_env,
    lines_of,
)

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import funnel_check  # noqa: E402
import funnel_live  # noqa: E402
import visual_check  # noqa: E402


def assert_live_failure(answer, fault_prefix: str) -> str:
    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode != 0, combined
    assert "Traceback" not in combined, combined
    lines = lines_of(answer)
    faults = [line for line in lines if line.startswith("FAIL ")]
    assert faults, lines
    assert lines[-1].startswith("FAIL funnel live:"), lines[-3:]
    match = next(
        (line for line in faults if line.startswith("FAIL " + fault_prefix)), None
    )
    assert match is not None, lines
    return match


def run_live(root: Path, extra_env: dict[str, str] | None = None, timeout: int = 180):
    env = local_only_env()
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "funnel_live.py")],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )


def start_local(root: Path, tmp_path: Path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    port = visual_check._free_port()
    base = "http://127.0.0.1:%d" % port
    env = funnel_check._server_env(base, tmp_path)
    proc = visual_check._start_server(root, base, env, tmp_path)
    return proc, base, funnel_check.OWNER_TOKEN


def stop_local(proc) -> None:
    visual_check._stop_server(proc)


def test_live_skips_with_one_plain_line_when_settings_are_missing():
    for extra in (
        {},
        {"VACUA_BASE_URL": "https://example.com"},
        {"VACUA_OWNER_TOKEN": "owner-token-0123456789abcdef"},
    ):
        answer = run_live(ROOT, extra)

        combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
        assert answer.returncode == 0, combined
        assert "Traceback" not in combined
        lines = lines_of(answer)
        assert len(lines) == 1, lines
        assert lines[0] == funnel_live.SKIP_LINE, lines


def test_live_passes_against_a_local_site(tmp_path):
    proc, base, token = start_local(ROOT, tmp_path / "server")
    try:
        answer = run_live(
            ROOT, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode == 0, combined
    assert "Traceback" not in combined
    assert token not in combined
    lines = lines_of(answer)
    assert any(line.startswith("PASS live entry /services:") for line in lines), lines
    assert any(line.startswith("PASS live signup:") for line in lines), lines
    assert any(line.startswith("PASS live removal link:") for line in lines), lines
    assert lines[-1].startswith("PASS funnel live:"), lines[-1]


def test_break_skip_reported_as_pass_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "funnel_live.py",
        "    if not base_url or not owner_token:\n        out(SKIP_LINE)\n        return 0\n",
        "    if False:\n        out(SKIP_LINE)\n        return 0\n",
    )

    answer = run_live(repo)

    assert_live_failure(
        answer, "a SKIP with a value missing but reported as pass:"
    )


def test_break_pass_without_setup_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "scripts" / "funnel_live.py",
        "                setup = _signup_setup(\n"
        "                    page, base_url, test_address, owner_token, faults\n"
        "                )\n",
        "                setup = {\n"
        "                    \"submitted\": False,\n"
        "                    \"owner_seen\": False,\n"
        "                    \"removal_href\": \"\",\n"
        "                }\n",
    )
    proc, base, token = start_local(repo, tmp_path / "server")
    try:
        answer = run_live(
            repo, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    assert_live_failure(
        answer, "live run reported pass without setting up a request:"
    )


def test_break_address_left_on_owner_page_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "store.py",
        '                cur.execute("delete from waitlist where email = %s", (owner,))\n'
        "                removed = cur.rowcount\n",
        "                removed = 1\n",
    )
    proc, base, token = start_local(repo, tmp_path / "server")
    try:
        answer = run_live(
            repo, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    failure = assert_live_failure(
        answer, "a test address left on the owner page:"
    )
    assert "@resend.dev" in failure


def test_break_slow_page_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "_main_base.py",
        '    leave_token = request.cookies.get("vacua_leave", "")\n',
        '    time.sleep(2.1)\n    leave_token = request.cookies.get("vacua_leave", "")\n',
    )
    proc, base, token = start_local(repo, tmp_path / "server")
    try:
        answer = run_live(
            repo, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    assert_live_failure(
        answer, "any page took over 2 seconds to answer on this machine:"
    )


def test_break_missing_buy_link_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "templates" / "partials" / "pricing.html",
        '<p class="cta"><a class="button" href="{{ content.pricing.cta_href }}">{{ content.pricing.cta }}</a></p>',
        "<p class=\"cta\">No buy link here.</p>",
    )
    edit(
        repo / "app" / "templates" / "services.html",
        "  {{ cta_link() }}\n",
        "",
    )
    proc, base, token = start_local(repo, tmp_path / "server")
    try:
        answer = run_live(
            repo, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    assert_live_failure(answer, "missing call to action:")


def test_break_wrong_price_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "templates" / "partials" / "pricing.html",
        '<p class="price">{{ content.pricing.price }}</p>',
        '<p class="price">$999 a month for each repository</p>',
    )
    proc, base, token = start_local(repo, tmp_path / "server")
    try:
        answer = run_live(
            repo, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    assert_live_failure(answer, "wrong price:")


def test_break_server_error_turns_live_check_red(tmp_path):
    repo = copy_repo(tmp_path)
    edit(
        repo / "app" / "_main_base.py",
        '        if template_name == "services.html":\n            context["request"] = request\n',
        '        if template_name == "services.html":\n            raise RuntimeError("boom")\n            context["request"] = request\n',
    )
    proc, base, token = start_local(repo, tmp_path / "server")
    try:
        answer = run_live(
            repo, {"VACUA_BASE_URL": base, "VACUA_OWNER_TOKEN": token}
        )
    finally:
        stop_local(proc)

    assert_live_failure(answer, "any page threw a 500:")


def test_funnel_live_skips_when_construction_flag_set():
    out = []
    answer_code = funnel_live.run(
        out=out.append, env={"VACUA_CONSTRUCTION": "1"}
    )
    assert answer_code == 0
    assert out == [funnel_live.CONSTRUCTION_SKIP_LINE]


def test_funnel_live_does_not_skip_when_construction_flag_off(monkeypatch):
    monkeypatch.setattr(funnel_live, "_run_live", lambda base_url, owner_token, out: 0)
    out = []
    answer_code = funnel_live.run(
        out=out.append,
        env={"VACUA_BASE_URL": "http://example.com", "VACUA_OWNER_TOKEN": "token"},
    )
    assert answer_code == 0


def test_funnel_live_skips_when_root_returns_construction_503(monkeypatch):
    monkeypatch.setattr(
        funnel_live, "_root_under_construction", lambda base_url, env=None: True
    )
    out = []
    answer_code = funnel_live.run(
        out=out.append,
        env={"VACUA_BASE_URL": "http://example.com", "VACUA_OWNER_TOKEN": "token"},
    )
    assert answer_code == 0
    assert out == [funnel_live.CONSTRUCTION_SKIP_LINE]


def test_funnel_live_runs_when_root_returns_200(monkeypatch):
    monkeypatch.setattr(
        funnel_live, "_root_under_construction", lambda base_url, env=None: False
    )
    monkeypatch.setattr(funnel_live, "_run_live", lambda base_url, owner_token, out: 0)
    out = []
    answer_code = funnel_live.run(
        out=out.append,
        env={"VACUA_BASE_URL": "http://example.com", "VACUA_OWNER_TOKEN": "token"},
    )
    assert answer_code == 0
    assert out == [] or out[-1] != funnel_live.CONSTRUCTION_SKIP_LINE


def test_funnel_live_does_not_skip_when_root_returns_500(monkeypatch):
    monkeypatch.setattr(
        funnel_live, "_root_under_construction", lambda base_url, env=None: False
    )
    monkeypatch.setattr(funnel_live, "_run_live", lambda base_url, owner_token, out: 1)
    out = []
    answer_code = funnel_live.run(
        out=out.append,
        env={"VACUA_BASE_URL": "http://example.com", "VACUA_OWNER_TOKEN": "token"},
    )
    assert answer_code == 1
    assert funnel_live.CONSTRUCTION_SKIP_LINE not in out
