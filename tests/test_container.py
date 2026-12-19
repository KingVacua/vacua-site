"""Checks for the container image, its ignore file and its CI job."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
RENDER = ROOT / "render.yaml"


def test_base_image_is_pinned_and_final_stage_is_not_root():
    text = DOCKERFILE.read_text(encoding="utf-8")
    froms = re.findall(r"^FROM\s+(\S+)", text, re.MULTILINE)
    assert len(froms) >= 2, "expected a builder and a final stage"
    for image in froms:
        assert image.startswith("python:3.12"), image
        assert re.search(r"@sha256:[0-9a-f]{64}$", image), image
    final_stage = text[text.rfind("\nFROM ") + 1 :]
    users = re.findall(r"^USER\s+(\S+)", final_stage, re.MULTILINE)
    assert users, "final stage has no USER line"
    assert users[-1] not in ("root", "0", "0:0"), users[-1]


def test_start_command_matches_blueprint_from_same_working_directory():
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    render = RENDER.read_text(encoding="utf-8")
    start = re.search(r"^\s*startCommand:\s*(.+?)\s*$", render, re.MULTILINE)
    assert start, "render.yaml has no startCommand"
    command = start.group(1).strip()
    assert command in dockerfile, (command, dockerfile)
    assert "WORKDIR /app" in dockerfile
    assert re.search(r"\bPORT\b", dockerfile)


def test_final_stage_has_no_build_tools():
    text = DOCKERFILE.read_text(encoding="utf-8")
    final_stage = text[text.rfind("\nFROM ") + 1 :].lower()
    for tool in ("apt-get", "gcc", "g++", "build-essential", "python3-dev"):
        assert tool not in final_stage, tool


def test_dockerfile_copies_the_runtime_backup_library():
    text = DOCKERFILE.read_text(encoding="utf-8")
    copies = re.findall(r"^\s*(?:COPY|ADD)\s+(.+)$", text, re.MULTILINE)
    assert any("scripts/store_backup_lib.py" in line for line in copies), copies


def test_dockerfile_does_not_copy_tests_docs_or_local_databases():
    text = DOCKERFILE.read_text(encoding="utf-8")
    copies = re.findall(r"^\s*(?:COPY|ADD)\s+(.+)$", text, re.MULTILINE)
    assert copies, "Dockerfile has no COPY lines"
    joined = "\n".join(copies)
    for forbidden in ("tests", "docs", ".git", ".db", ".sqlite"):
        assert forbidden not in joined, forbidden
    for line in copies:
        if line.startswith("--from="):
            continue
        assert not re.search(r"\bCOPY\s+\.\s+\.", line), line


def test_dockerignore_keeps_tests_docs_git_and_local_databases_out():
    lines = {
        line.strip().lstrip("/")
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    def covered(name: str) -> bool:
        return name in lines or (name + "/") in lines or any(
            line.startswith("*") and line.endswith(name.lstrip("*"))
            for line in lines
        )

    assert covered(".git")
    assert covered("tests")
    assert covered("docs")
    assert any(line in (".git", ".git/", "**/.git") for line in lines)
    assert any("db" in line or "sqlite" in line for line in lines)


def test_ci_container_job_builds_starts_checks_smoke_and_reports_metrics():
    text = WORKFLOW.read_text(encoding="utf-8")
    job = text[text.index("\n  container:") :]
    for needle in (
        "postgres:16-alpine",
        "docker build",
        "docker run",
        ".container.env",
        "parse_blueprint",
        "/healthz",
        "scripts/smoke_live.py",
        "STARTUP SETTING ERROR",
        "check_bad",
        "GITHUB_STEP_SUMMARY",
        "Image size:",
        "Start time:",
        "VACUA_TRUSTED_PROXY",
        "Check owner cookie behind proxy",
        "with proxy header",
        "without proxy header",
        "Check form guard with real and script posts",
        "real post",
        "script post",
        "VACUA_FORM_HOURLY_LIMIT",
        "VACUA_MAIL_HOURLY_LIMIT",
        "Check owner page guards",
        "no-store",
        "noindex",
        "owner_form",
        "OWNER_TRY_LIMIT",
        "owner_wait",
    ):
        assert needle in job, needle


def test_ci_container_job_checks_bad_startup_settings_plainly():
    text = WORKFLOW.read_text(encoding="utf-8")
    job = text[text.index("\n  container:") :]
    assert "check_bad" in job
    assert "Traceback" in job
    assert "ci-bad-secret" in job
    assert job.count("check_bad \"") >= 3


def test_ci_container_job_matches_marker_not_startup_sentences():
    text = WORKFLOW.read_text(encoding="utf-8")
    job = text[text.index("\n  container:") :]
    assert job.count('grep -F "STARTUP SETTING ERROR"') >= 2
    assert "missing required setting:" not in job
    assert "invalid setting:" not in job


def test_ci_unit_job_runs_phone_layout_check():
    text = WORKFLOW.read_text(encoding="utf-8")
    unit_job = text[text.index("\n  test:") : text.index("\n  postgres:")]
    assert "Check public pages at phone width" in unit_job
    assert "scripts/check_phone_layout.py" in unit_job


def test_ci_unit_job_runs_load_test():
    text = WORKFLOW.read_text(encoding="utf-8")
    unit_job = text[text.index("\n  test:") : text.index("\n  postgres:")]
    assert "Load test" in unit_job
    assert "tests/test_load.py" in unit_job
    assert re.search(r"pytest[^\n]*tests/test_load\.py", unit_job)


def test_smoke_expected_headers_match_app_security_headers():
    from app.security import SECURITY_HEADERS

    spec = importlib.util.spec_from_file_location(
        "smoke_live_for_headers", ROOT / "scripts" / "smoke_live.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = {
        name.lower(): value for name, value in SECURITY_HEADERS.items()
    }
    assert module.EXPECTED_SECURITY_HEADERS == expected
