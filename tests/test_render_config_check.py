"""Tests for the Render blueprint safety check."""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "render_config_check.py"
BLUEPRINT = ROOT / "render.yaml"


def load_checker():
    if "render_config_check" in sys.modules:
        return sys.modules["render_config_check"]
    spec = importlib.util.spec_from_file_location("render_config_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checker = load_checker()


def blueprint_text() -> str:
    return BLUEPRINT.read_text(encoding="utf-8")


def remove_service_block(text: str, key: str) -> str:
    if key == "type":
        return text.replace("  - type: web\n", "  - name: vacua-site\n", 1)
    lines = text.splitlines(keepends=True)
    output = []
    skipping = False
    for line in lines:
        if re.match(r"^    %s:" % re.escape(key), line):
            skipping = True
            continue
        if skipping:
            if line.startswith("      "):
                continue
            skipping = False
        output.append(line)
    return "".join(output)


def with_build_filter(ignored: list[str] | None = None, paths: list[str] | None = None) -> str:
    text = blueprint_text()
    start = text.index("    buildFilter:\n")
    end = text.index("    envVars:\n", start)
    block = "    buildFilter:\n"
    if paths is not None:
        block += "      paths:\n" + "".join("        - %s\n" % item for item in paths)
    if ignored is not None:
        block += "      ignoredPaths:\n" + "".join(
            '        - "%s"\n' % item for item in ignored
        )
    return text[:start] + block + text[end:]


def test_the_repository_render_yaml_passes():
    lines = []
    status = checker.run(blueprint_text=blueprint_text(), out=lines.append)
    assert status == 0, lines
    assert lines == ["PASS: render.yaml site service is safe."]


def test_site_service_has_free_plan_oregon_region_and_expected_build_filter():
    blueprint = checker.parse_blueprint(blueprint_text())
    assert len(blueprint["services"]) == 1
    service = blueprint["services"][0]
    assert service["plan"] == "free"
    assert service["region"] == "oregon"
    ignored = service["buildFilter"]["ignoredPaths"]
    assert ".github/**" in ignored
    assert "reports/**" in ignored
    assert any("build" in item or "pycache" in item or "pytest" in item for item in ignored)


@pytest.mark.parametrize("key", checker.REQUIRED_KEYS)
def test_each_missing_required_key_is_refused(key):
    text = remove_service_block(blueprint_text(), key)
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert (
        "FAIL: render.yaml: service vacua-site is missing required key: %s." % key
        in lines
    ), lines


def test_missing_plan_is_refused():
    text = remove_service_block(blueprint_text(), "plan")
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert lines == [
        "FAIL: render.yaml: service vacua-site must set plan: free; a missing "
        "plan lets Render make a paid service."
    ], lines


def test_missing_region_is_refused():
    text = remove_service_block(blueprint_text(), "region")
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert lines == [
        "FAIL: render.yaml: service vacua-site must set region: oregon; a missing "
        "region lets Render pick another place."
    ], lines


def test_paid_plan_is_refused():
    text = blueprint_text().replace("    plan: free\n", "    plan: starter\n")
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert lines == [
        "FAIL: render.yaml: service vacua-site must keep plan: free; a paid plan "
        "costs Jermont money."
    ], lines


def test_other_region_is_refused():
    text = blueprint_text().replace("    region: oregon\n", "    region: frankfurt\n")
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert lines == [
        "FAIL: render.yaml: service vacua-site must keep region: oregon; another "
        "region moves the service out of oregon."
    ], lines


def test_auto_deploy_false_is_refused():
    text = blueprint_text().replace(
        "    runtime: python\n", "    runtime: python\n    autoDeploy: false\n"
    )
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert (
        "FAIL: render.yaml: service vacua-site must keep autoDeploy as it is; "
        "remove it or set it to true." in lines
    ), lines


def test_auto_deploy_trigger_off_is_refused():
    text = blueprint_text().replace(
        "    runtime: python\n", "    runtime: python\n    autoDeployTrigger: off\n"
    )
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert (
        "FAIL: render.yaml: service vacua-site must keep autoDeployTrigger as it "
        "is; remove it or set it to commit." in lines
    ), lines


def test_auto_deploy_true_and_commit_are_allowed():
    for line in ("    autoDeploy: true\n", "    autoDeployTrigger: commit\n"):
        text = blueprint_text().replace("    runtime: python\n", "    runtime: python\n" + line)
        lines = []
        assert checker.run(blueprint_text=text, out=lines.append) == 0, lines


@pytest.mark.parametrize(
    "protected", ["app/", "scripts/", "spec/", "templates/", "requirements.txt"]
)
def test_build_filter_skipping_a_protected_path_is_refused(protected):
    pattern = protected + "**" if protected.endswith("/") else protected
    text = with_build_filter(ignored=[".github/**", "reports/**", pattern])
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    assert (
        "FAIL: render.yaml: build filter would skip a commit touching %s."
        % protected in lines
    ), lines


def test_build_filter_allowlist_must_cover_every_protected_path():
    text = with_build_filter(paths=["scripts/**", "requirements.txt"])
    lines = []
    status = checker.run(blueprint_text=text, out=lines.append)
    assert status == 1, lines
    for protected in ("app/", "spec/", "templates/"):
        assert (
            "FAIL: render.yaml: build filter would skip a commit touching %s."
            % protected in lines
        ), lines


def test_build_filter_ignoring_only_bot_paths_passes():
    text = with_build_filter(
        ignored=[
            ".github/**",
            "reports/**",
            "build/**",
            "dist/**",
            "__pycache__/**",
            "**/__pycache__/**",
            ".pytest_cache/**",
            ".venv/**",
        ]
    )
    lines = []
    assert checker.run(blueprint_text=text, out=lines.append) == 0, lines


def test_required_keys_match_the_site_start_command_and_health_path():
    blueprint = checker.parse_blueprint(blueprint_text())
    service = blueprint["services"][0]
    for key in checker.REQUIRED_KEYS:
        assert key in service, key

    start = service["startCommand"]
    assert start == "uvicorn app.main:app --host 0.0.0.0 --port $PORT"
    assert "app.main:app" in start
    main_source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    base_source = (ROOT / "app" / "_main_base.py").read_text(encoding="utf-8")
    combined_source = main_source + base_source
    assert "app = FastAPI(" in combined_source
    assert 'uvicorn app.main:app --host 0.0.0.0 --port $PORT' in (
        ROOT / "Dockerfile"
    ).read_text(encoding="utf-8")

    health_path = service["healthCheckPath"]
    assert health_path == "/healthz"
    assert '@app.get("/healthz"' in combined_source

    assert service["buildCommand"] == "pip install -r requirements.txt"
    assert (ROOT / "requirements.txt").is_file()

    env_keys = {entry.get("key") for entry in service["envVars"]}
    assert {"DATABASE_URL", "VACUA_SECRET_KEY", "VACUA_EMAIL_SENDER"} <= env_keys


def test_launch_check_runs_the_render_config_check(tmp_path, monkeypatch):
    launch_check = load_checker_from("launch_check")
    bad = tmp_path / "render.yaml"
    bad.write_text(remove_service_block(blueprint_text(), "plan"), encoding="utf-8")
    monkeypatch.setattr(checker, "BLUEPRINT_PATH", bad)
    monkeypatch.setattr(launch_check.render_config_check, "BLUEPRINT_PATH", bad)
    lines = []
    status = launch_check.run(out=lines.append, allow_marked=True)
    assert status == 1, lines
    assert any("must set plan: free" in line for line in lines), lines


def load_checker_from(name: str):
    if name in sys.modules:
        return sys.modules[name]
    path = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
