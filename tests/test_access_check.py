"""Tests for the private route access checker."""
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

from app import main

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "access_check.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def load_checker():
    spec = importlib.util.spec_from_file_location("access_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


access_check = load_checker()


def real_routes():
    expected = []
    for route in main.app.routes:
        path = getattr(route, "path", "")
        if not path:
            continue
        methods = getattr(route, "methods", None)
        if methods:
            for method in sorted(methods):
                if method.upper() in ("HEAD", "OPTIONS"):
                    continue
                item = (method.upper(), path)
                if item not in expected:
                    expected.append(item)
        elif ("GET", path) not in expected:
            expected.append(("GET", path))
    return expected


def test_route_list_matches_real_app_routes_and_marks_public_routes():
    inventory = access_check.route_inventory(main)

    assert [(item.method, item.path) for item in inventory] == real_routes()
    by_key = {(item.method, item.path): item for item in inventory}
    for path in main.PUBLIC_PAGES:
        assert by_key[("GET", path)].is_public
    assert by_key[("GET", "/owner")].access == "private owner"
    assert not by_key[("GET", "/owner")].is_public
    for path in access_check.OWNER_ACTIONS:
        assert by_key[("POST", path)].access == "private owner action"
        assert not by_key[("POST", path)].is_public


def test_new_unlisted_route_is_private_by_default_and_leak_fails_check():
    before = list(main.app.router.routes)
    main.app.add_api_route(
        "/reports/new-private",
        lambda: {"secret": access_check.REQUEST_NOTE},
        methods=["GET"],
    )
    try:
        inventory = access_check.route_inventory(main)
        entries = [item for item in inventory if item.path == "/reports/new-private"]
        assert entries, "new route was skipped by the route list"
        assert entries[0].method == "GET"
        assert entries[0].access == "private default"
        assert not entries[0].is_public

        lines = []
        status = access_check.run(out=lines.append)
    finally:
        main.app.router.routes[:] = before

    assert status == 1, lines
    assert any(
        "/reports/new-private" in line and "without valid access" in line
        for line in lines
    ), lines
    assert any(
        "/reports/new-private" in line and "leaked a seeded private value" in line
        for line in lines
    ), lines


def test_list_flag_prints_every_route_and_public_state():
    lines = []
    status = access_check.main(["--list"], out=lines.append)

    assert status == 0
    assert len(lines) == len(access_check.route_inventory(main))
    assert any(
        line.startswith("PRIVATE") and line.endswith("/owner") for line in lines
    ), lines
    assert any(
        line.startswith("PUBLIC") and line.endswith("/confirm") for line in lines
    ), lines


def test_real_site_passes_access_check_with_broad_coverage():
    answer = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert answer.stdout.startswith("PASS Access check:"), answer.stdout
    assert "FAIL" not in answer.stdout
    match = re.search(
        r"PASS Access check: (\d+) routes and (\d+) cases checked",
        answer.stdout,
    )
    assert match, answer.stdout
    assert int(match.group(1)) >= 22
    assert int(match.group(2)) >= 76


def test_ci_unit_job_runs_access_check():
    text = WORKFLOW.read_text(encoding="utf-8")
    unit_job = text[text.index("\n  test:") : text.index("\n  postgres:")]
    assert "Check private route access" in unit_job
    assert "scripts/access_check.py" in unit_job
