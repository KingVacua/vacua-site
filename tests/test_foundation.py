"""Tests for the project foundation contract and its one-line check."""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

from app import foundation

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "foundation_check.py"


def load_check():
    spec = importlib.util.spec_from_file_location("foundation_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


foundation_check = load_check()


@pytest.fixture
def project(tmp_path):
    """A small copy of the files the foundation check reads."""
    target = tmp_path / "project"
    rels = set(foundation.REQUIRED_PATHS)
    for pillar in foundation.PILLARS:
        rels.update((pillar.source, pillar.guide, pillar.proof))
    for rel in sorted(rels):
        source = ROOT / rel
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    workflow_dir = ROOT / ".github" / "workflows"
    (target / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    for workflow in workflow_dir.glob("*.yml"):
        shutil.copy2(workflow, target / ".github" / "workflows" / workflow.name)
    return target


def test_foundation_check_passes_on_the_project():
    problems, checks = foundation.foundation_problems(ROOT)

    assert problems == []
    assert checks >= 40

    lines: list[str] = []
    assert foundation_check.main([], out=lines.append, root=ROOT) == 0
    assert lines == ["PASS: foundation checks passed (%d checks)" % checks]


def test_foundation_check_bad_flag_prints_one_error_line():
    lines: list[str] = []
    assert foundation_check.main(["--bad"], out=lines.append, root=ROOT) == 1
    assert lines == ["Error: foundation_check takes no arguments"]


def test_missing_required_file_fails(project):
    (project / "app" / "content.py").unlink()

    problems, _checks = foundation.foundation_problems(project)

    assert any("app/content.py" in line and "missing" in line for line in problems)


def test_missing_pillar_source_fails(project):
    (project / "docs" / "LOOK.md").unlink()

    problems, _checks = foundation.foundation_problems(project)

    assert any("pillar design guide" in line for line in problems)


def test_foundation_doc_must_map_every_pillar(project):
    path = project / "docs" / "FOUNDATION.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("app/content.py", "app/other.py"),
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("docs/FOUNDATION.md does not map pillar content" in line for line in problems)


def test_game_link_drift_fails(project):
    path = project / "app" / "content.py"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"/game/play/"', '"/game"', 1),
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("game link must target /game/play/" in line for line in problems)


def test_missing_public_route_fails(project):
    path = project / "app" / "_main_base.py"
    path.write_text(
        path.read_text(encoding="utf-8").replace('("/game", "game.html"),', ""),
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("missing page route /game" in line for line in problems)


def test_export_contract_drift_fails(project):
    path = project / "app" / "game_web.py"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"index.pck"', '"game.pck"'),
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("export file contract changed" in line for line in problems)


def test_cash_wallet_leak_fails(project):
    path = project / "game" / "scripts" / "world_state.gd"
    path.write_text(
        path.read_text(encoding="utf-8") + '\nconst WALLET_CASH := "cash"\n',
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("cash or paid area access" in line for line in problems)


def test_weakened_budget_fails(project):
    path = project / "game" / "config" / "performance_budget.json"
    budget = json.loads(path.read_text(encoding="utf-8"))
    budget["max_directional_lights"] = 2
    path.write_text(json.dumps(budget), encoding="utf-8")

    problems, _checks = foundation.foundation_problems(project)

    assert any("max_directional_lights" in line for line in problems)


def test_unpinned_workflow_action_fails(project):
    path = project / ".github" / "workflows" / "ci.yml"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "\n      - uses: actions/checkout@v4\n",
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("not pinned to a full commit" in line for line in problems)


def test_write_all_permissions_fail(project):
    path = project / ".github" / "workflows" / "ci.yml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("permissions:\n  contents: read", "permissions: write-all", 1),
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("write-all permissions" in line for line in problems)


def test_hardcoded_colour_in_page_stylesheet_fails(project):
    path = project / "app" / "static" / "style.css"
    path.write_text(path.read_text(encoding="utf-8") + "\nbody{color:#fff}\n", encoding="utf-8")

    problems, _checks = foundation.foundation_problems(project)

    assert any("colours must use theme tokens" in line for line in problems)


def test_missing_theme_token_fails(project):
    path = project / "app" / "static" / "css" / "tokens.css"
    path.write_text(
        path.read_text(encoding="utf-8").replace("--radius: 4px;", ""),
        encoding="utf-8",
    )

    problems, _checks = foundation.foundation_problems(project)

    assert any("missing token(s) radius" in line for line in problems)


def test_foundation_check_fails_plainly_on_a_broken_project(project):
    (project / "app" / "foundation.py").unlink()

    lines: list[str] = []
    assert foundation_check.main([], out=lines.append, root=project) == 1
    assert len(lines) == 1
    assert lines[0].startswith("FAIL: ")
