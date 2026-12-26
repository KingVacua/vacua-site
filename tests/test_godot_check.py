"""Tests for the Godot static checks, budget checks and toolchain pins."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "godot_check.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("godot_check_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


godot_check = load_checker()


def test_static_checks_pass_and_toolchain_is_pinned():
    failures, checks = godot_check._static_checks()
    assert failures == []
    assert checks >= 20

    toolchain = godot_check.load_toolchain()
    assert toolchain["godot_version"] == "4.5.1-stable"
    assert toolchain["export_preset"] == "Web"
    assert godot_check.template_version_name(toolchain) == "4.5.1.stable"

    budget = godot_check.load_budget()
    assert budget["target_fps"] == 60
    assert budget["max_triangles"] <= 60000


def test_budget_rejects_bad_target_and_sizes(monkeypatch, tmp_path):
    budget = json.loads(godot_check.BUDGET_PATH.read_text(encoding="utf-8"))
    bad = tmp_path / "budget.json"
    monkeypatch.setattr(godot_check, "BUDGET_PATH", bad)

    for key, value in (
        ("target_fps", 30),
        ("max_triangles", 0),
        ("adaptive_low_fps", 61),
        ("max_spot_lights", -1),
    ):
        broken = dict(budget)
        broken[key] = value
        bad.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(godot_check.CheckError):
            godot_check.load_budget()


def test_toolchain_rejects_bad_sha_and_url(monkeypatch, tmp_path):
    toolchain = json.loads(godot_check.TOOLCHAIN_PATH.read_text(encoding="utf-8"))
    target = tmp_path / "toolchain.json"
    monkeypatch.setattr(godot_check, "TOOLCHAIN_PATH", target)

    for key, value in (
        ("download_sha256", "not-a-sha"),
        ("download_url", "https://example.org/godot.zip"),
        ("godot_version", ""),
    ):
        broken = dict(toolchain)
        broken[key] = value
        target.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(godot_check.CheckError):
            godot_check.load_toolchain()


def test_main_without_godot_skips_runtime_and_require_fails(monkeypatch, capsys):
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("GODOT_BIN", raising=False)

    assert godot_check.main([]) == 0
    output = capsys.readouterr().out
    assert "PASS: Godot static checks passed" in output
    assert "runtime skipped" in output

    assert godot_check.main(["--require-godot"]) == 1
    output = capsys.readouterr().out
    assert "FAIL: Godot binary not found" in output


def test_script_error_markers_are_detected():
    assert godot_check._check_script_errors("SCRIPT ERROR: bad") != ""
    assert godot_check._check_script_errors("Parse Error: nope") != ""
    assert godot_check._check_script_errors("ERROR: Failed to load script") != ""
    assert godot_check._check_script_errors("GODOT TESTS PASS (113)\n") == ""


def test_static_checks_reject_scene_changing_door(monkeypatch, tmp_path):
    import shutil

    game_copy = tmp_path / "game"
    shutil.copytree(godot_check.GAME_DIR, game_copy)
    door = game_copy / "scripts" / "door.gd"
    door.write_text(door.read_text(encoding="utf-8") + "\nfunc _leave() -> void:\n\tget_tree().change_scene_to_file(\"res://x\")\n", encoding="utf-8")
    monkeypatch.setattr(godot_check, "GAME_DIR", game_copy)

    failures, _checks = godot_check._static_checks()

    assert any("doors must stay in one world with no loading screen" in line for line in failures)


def test_static_checks_reject_missing_character_rules(monkeypatch, tmp_path):
    import shutil

    game_copy = tmp_path / "game"
    shutil.copytree(godot_check.GAME_DIR, game_copy)
    profile = game_copy / "scripts" / "character_profile.gd"
    profile.write_text(profile.read_text(encoding="utf-8").replace("COMBAT_HOURS_CAP", "UNUSED_CAP"), encoding="utf-8")
    monkeypatch.setattr(godot_check, "GAME_DIR", game_copy)

    failures, _checks = godot_check._static_checks()

    assert any("character choices or combat growth rules are missing" in line for line in failures)


def test_static_checks_reject_missing_movement_rules(monkeypatch, tmp_path):
    import shutil

    game_copy = tmp_path / "game"
    shutil.copytree(godot_check.GAME_DIR, game_copy)
    movement = game_copy / "scripts" / "character_movement.gd"
    movement.write_text(movement.read_text(encoding="utf-8").replace("STAMINA_RECOVER_EXIT", "UNUSED_STAMINA"), encoding="utf-8")
    monkeypatch.setattr(godot_check, "GAME_DIR", game_copy)

    failures, _checks = godot_check._static_checks()

    assert any("movement, stamina or weight rules are missing" in line for line in failures)
