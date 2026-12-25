"""Tests and one break case for the browser visual pass.

The clean-tree test runs the real command. The break test copies the repo to a
temporary folder, puts a wide fixed-width block into one page copy, requires the
overflow check to fail with a plain line, then removes the block and requires
the same run to pass. It uses a local server and a temporary SQLite store only.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "visual_check.py"
BREAK_BLOCK = '<div class="break-block">Wide break</div>'
BREAK_CSS = "\n.break-block{width: 2000px;}\n"
PAGE_MARK = "<p class=\"status\">"


def load_visual_check():
    spec = importlib.util.spec_from_file_location("visual_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


visual_check = load_visual_check()


def local_only_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("VACUA_", "PG"))
        and key not in (
            "DATABASE_URL",
            "TEST_DATABASE_URL",
            "REQUIRE_DATABASE",
            "GITHUB_REPOSITORY",
            "GH_TOKEN",
        )
    }


def run_visual(root: Path, timeout: int = 180):
    return subprocess.run(
        [sys.executable, str(root / "scripts" / "visual_check.py")],
        cwd=str(root),
        env=local_only_env(),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )


def copy_repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(
        ROOT,
        target,
        ignore=shutil.ignore_patterns(
            ".git",
            ".venv",
            "tests",
            "docs",
            "reports",
            "build",
            "__pycache__",
            ".pytest_cache",
            "*.pyc",
            "*.db",
            "*.log",
        ),
    )
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, (path, old)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def lines_of(answer) -> list[str]:
    return [line.strip() for line in answer.stdout.splitlines() if line.strip()]


def test_visual_check_passes_on_clean_tree_and_saves_every_screenshot():
    answer = run_visual(ROOT)

    combined = (answer.stdout or "") + "\n" + (answer.stderr or "")
    assert answer.returncode == 0, combined
    assert "Traceback" not in combined
    lines = lines_of(answer)
    pass_lines = [line for line in lines if line.startswith("PASS ")]
    assert len(pass_lines) == 135 + 1, (len(pass_lines), lines[-3:])
    assert not any(line.startswith("FAIL") for line in lines), lines[-3:]
    assert lines[-1].startswith(
        "PASS visual check: 46 pages at 3 widths (135 views), screenshots in build/visual."
    ), lines[-1]
    for width in (320, 768, 1280):
        for route in ("/", "/services", "/fix/flaky-timeout", "/contact", "/privacy"):
            relative = visual_check._screenshot_path(
                route, width, ROOT / "build" / "visual"
            )
            assert relative.is_file(), relative
            assert relative.stat().st_size > 0, relative
    assert any(line.startswith("PASS / at 320px:") for line in lines)
    assert any(line.startswith("PASS /fix/flaky-timeout at 1280px:") for line in lines)


def test_break_wide_block_fails_overflow_then_removing_it_passes(tmp_path):
    repo = copy_repo(tmp_path)
    index = repo / "app" / "templates" / "index.html"
    style = repo / "app" / "static" / "style.css"
    original = index.read_text(encoding="utf-8")
    original_css = style.read_text(encoding="utf-8")
    assert PAGE_MARK in original
    edit(index, PAGE_MARK, BREAK_BLOCK + "\n  " + PAGE_MARK)
    style.write_text(original_css + BREAK_CSS, encoding="utf-8")

    broken = run_visual(repo)

    combined = (broken.stdout or "") + "\n" + (broken.stderr or "")
    assert broken.returncode != 0, combined
    assert "Traceback" not in combined
    lines = lines_of(broken)
    failures = [line for line in lines if line.startswith("FAIL / at ")]
    assert failures, lines
    assert any("320px" in line for line in failures), failures
    assert any("horizontal scroll" in line for line in failures), failures
    assert any("element wider than viewport" in line for line in failures), failures
    assert any("2000px" in line for line in failures), failures
    assert lines[-1].startswith("FAIL visual check:"), lines[-1]

    # Remove the break from the page copy and require the run to pass again.
    index.write_text(original, encoding="utf-8")
    style.write_text(original_css, encoding="utf-8")
    fixed = run_visual(repo)

    combined = (fixed.stdout or "") + "\n" + (fixed.stderr or "")
    assert fixed.returncode == 0, combined
    assert "Traceback" not in combined
    fixed_lines = lines_of(fixed)
    assert not any(line.startswith("FAIL") for line in fixed_lines), fixed_lines[-3:]
    assert any(line.startswith("PASS / at 320px:") for line in fixed_lines)
    assert fixed_lines[-1].startswith("PASS visual check: 46 pages at 3 widths")


def test_bad_flag_unit():
    lines: list[str] = []
    status = visual_check.main(["--bad"], out=lines.append)

    assert status == 1
    assert len(lines) == 1
    assert lines[0].startswith("Error:")
