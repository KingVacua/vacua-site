#!/usr/bin/env python3
"""Check the Godot 3D project, its budgets and its headless test suite.

Run with:

    python scripts/godot_check.py
    python scripts/godot_check.py --require-godot --godot-bin /path/to/godot

Without a Godot binary the static checks still run and the runtime checks are
skipped with a clear line. With ``--require-godot`` a missing binary fails.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GAME_DIR = ROOT / "game"
TOOLCHAIN_PATH = GAME_DIR / "config" / "toolchain.json"
BUDGET_PATH = GAME_DIR / "config" / "performance_budget.json"
EXPORT_PRESET_PATH = GAME_DIR / "export_presets.cfg"
WEB_SLOT = ROOT / "app" / "game_web"
DEFAULT_TIMEOUT = 120
MIN_TESTS = 100

REQUIRED_GAME_FILES = (
    "project.godot",
    "icon.svg",
    "export_presets.cfg",
    "config/toolchain.json",
    "config/performance_budget.json",
    "scenes/main.tscn",
    "scenes/world.tscn",
    "scenes/player.tscn",
    "tests/test_runner.tscn",
    "tests/test_runner.gd",
    "tools/build_world_scene.gd",
    "tools/build_world_scene.tscn",
    "scripts/main.gd",
    "scripts/world.gd",
    "scripts/player.gd",
    "scripts/hud.gd",
    "scripts/world_state.gd",
    "scripts/game_state.gd",
    "scripts/avatar_factory.gd",
    "scripts/character_profile.gd",
    "scripts/character_movement.gd",
    "scripts/character_menu.gd",
    "scripts/pylon.gd",
    "scripts/door.gd",
    "scripts/gate.gd",
    "scripts/resident.gd",
    "scripts/tailor.gd",
    "scripts/quality_governor.gd",
    "scripts/virtual_joystick.gd",
)
REQUIRED_WORLD_NODES = (
    "World",
    "Beacon",
    "Gate",
    "DawnHouse",
    "DuskHouse",
    "DawnHouseDoor",
    "DuskHouseDoor",
    "HingeLeft",
    "HingeRight",
    "DoorwayBody",
    "DoorLamp",
    "PylonDawn",
    "PylonNoon",
    "PylonDusk",
    "ResidentAri",
    "ResidentNia",
    "TailorKiosk",
    "DisplayHalo",
)
POSITIVE_BUDGET_KEYS = (
    "target_fps",
    "adaptive_low_fps",
    "adaptive_high_fps",
    "max_directional_lights",
    "max_omni_lights",
    "max_mesh_instances",
    "max_multimesh_instances",
    "max_particles_emitters",
    "max_particles_total",
    "max_triangles",
    "max_world_nodes",
    "web_wasm_max_mb",
    "web_pck_max_mb",
    "web_total_max_mb",
    "asset_file_max_mb",
    "texture_max_px",
)
ZERO_OK_BUDGET_KEYS = ("max_spot_lights", "max_shadow_casters")
SCRIPT_ERROR_MARKERS = (
    "SCRIPT ERROR",
    "Parse Error",
    "Compile Error",
    "ERROR: Failed to load script",
    "ERROR: Failed loading resource",
)


class CheckError(Exception):
    """One plain check failure."""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise CheckError("%s: cannot read file (%s)" % (_display(path), type(error).__name__))


def _display(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _parse_json(path: Path) -> dict:
    text = _read_text(path)
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        raise CheckError("%s: not valid JSON" % _display(path))
    if not isinstance(data, dict):
        raise CheckError("%s: top level must be a JSON object" % _display(path))
    return data


def load_toolchain() -> dict:
    data = _parse_json(TOOLCHAIN_PATH)
    for key in ("godot_version", "godot_binary_name", "download_url", "download_sha256", "export_preset"):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise CheckError("game/config/toolchain.json: missing %s" % key)
    if not re.fullmatch(r"[0-9a-f]{64}", str(data["download_sha256"])):
        raise CheckError("game/config/toolchain.json: download_sha256 must be 64 lowercase hex digits")
    if not str(data["download_url"]).startswith("https://github.com/godotengine/godot/releases/download/"):
        raise CheckError("game/config/toolchain.json: unexpected download_url")
    return data


def load_budget() -> dict:
    data = _parse_json(BUDGET_PATH)
    for key in POSITIVE_BUDGET_KEYS:
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise CheckError("game/config/performance_budget.json: %s must be a positive integer" % key)
    for key in ZERO_OK_BUDGET_KEYS:
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise CheckError("game/config/performance_budget.json: %s must be a non-negative integer" % key)
    if int(data["target_fps"]) != 60:
        raise CheckError("game/config/performance_budget.json: target_fps must be 60")
    low = int(data["adaptive_low_fps"])
    high = int(data["adaptive_high_fps"])
    target = int(data["target_fps"])
    if not (0 < low < high <= target):
        raise CheckError("game/config/performance_budget.json: adaptive FPS values are out of order")
    return data


def template_version_name(toolchain: dict) -> str:
    return str(toolchain["godot_version"]).replace("-stable", ".stable")


def template_dir_candidates(explicit: str = "", toolchain: dict | None = None) -> list[Path]:
    toolchain = load_toolchain() if toolchain is None else toolchain
    version = template_version_name(toolchain)
    candidates: list[Path] = []
    if explicit:
        return [Path(explicit).expanduser()]
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg:
        candidates.append(Path(xdg) / "godot" / "export_templates" / version)
    candidates.append(Path.home() / ".local" / "share" / "godot" / "export_templates" / version)
    candidates.append(Path.home() / "Library" / "Application Support" / "Godot" / "export_templates" / version)
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        candidates.append(Path(appdata) / "Godot" / "export_templates" / version)
    seen: list[Path] = []
    for candidate in candidates:
        if candidate not in seen:
            seen.append(candidate)
    return seen


def find_web_templates(explicit: str = "", toolchain: dict | None = None) -> Path | None:
    for directory in template_dir_candidates(explicit, toolchain):
        archive = directory / "web_nothreads_release.zip"
        try:
            if archive.is_file() and archive.stat().st_size > 0:
                return directory
        except OSError:
            continue
    return None


def _preset_value(text: str, key: str) -> str:
    match = re.search(r"^%s=(.+)$" % re.escape(key), text, re.M)
    if not match:
        return ""
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return value


def _check_script_errors(output: str) -> str:
    for line in output.splitlines():
        stripped = line.strip()
        if any(marker in stripped for marker in SCRIPT_ERROR_MARKERS):
            return stripped[:200]
    return ""


def _static_checks() -> tuple[list[str], int]:
    failures: list[str] = []
    checks = 0

    def check(condition: bool, message: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(message)

    try:
        toolchain = load_toolchain()
        check(True, "")
    except CheckError as error:
        failures.append(str(error))
        toolchain = None
    try:
        budget = load_budget()
        check(True, "")
    except CheckError as error:
        failures.append(str(error))
        budget = None

    if toolchain is not None:
        check(str(toolchain["godot_version"]) == "4.5.1-stable", "game/config/toolchain.json: version must stay pinned to 4.5.1-stable")
        check(str(toolchain["export_preset"]) == "Web", "game/config/toolchain.json: export preset must be Web")

    files_present = True
    for relative in REQUIRED_GAME_FILES:
        if not (GAME_DIR / relative).is_file():
            failures.append("game/%s: file is missing" % relative)
            files_present = False
    check(files_present, "game: required Godot files are present")

    if files_present:
        try:
            project = _read_text(GAME_DIR / "project.godot")
        except CheckError as error:
            failures.append(str(error))
            project = ""
        check('run/main_scene="res://scenes/main.tscn"' in project, "game/project.godot: main scene is not set to res://scenes/main.tscn")
        check('GameState="*res://scripts/game_state.gd"' in project, "game/project.godot: GameState autoload is missing")
        check('renderer/rendering_method="gl_compatibility"' in project, "game/project.godot: web renderer must be gl_compatibility")
        check("run/max_fps=60" in project, "game/project.godot: frame cap must be 60")
        check('config/features=PackedStringArray("4.5"' in project, "game/project.godot: project feature version must be 4.5")

        try:
            preset = _read_text(EXPORT_PRESET_PATH)
        except CheckError as error:
            failures.append(str(error))
            preset = ""
        check(_preset_value(preset, "name") == "Web" and _preset_value(preset, "platform") == "Web", "game/export_presets.cfg: Web preset is missing")
        check(_preset_value(preset, "export_path") == "../app/game_web/index.html", "game/export_presets.cfg: export path must point at app/game_web/index.html")
        check(_preset_value(preset, "variant/thread_support") == "false", "game/export_presets.cfg: thread support must stay off for the site")
        exclude_filter = _preset_value(preset, "exclude_filter")
        check("tests/*" in exclude_filter and "tools/*" in exclude_filter, "game/export_presets.cfg: tests and tools must be excluded from the web build")

        try:
            world_scene = _read_text(GAME_DIR / "scenes" / "world.tscn")
        except CheckError as error:
            failures.append(str(error))
            world_scene = ""
        missing_nodes = [
            name
            for name in REQUIRED_WORLD_NODES
            if not re.search(r'\[node name="%s"' % re.escape(name), world_scene)
        ]
        check(not missing_nodes, "game/scenes/world.tscn: missing nodes %s" % ", ".join(missing_nodes))
        check('OUT_PATH := "res://scenes/world.tscn"' in _read_text(GAME_DIR / "tools" / "build_world_scene.gd"), "game/tools/build_world_scene.gd: output path changed")
        check((GAME_DIR / "scenes" / "world.tscn").stat().st_size < 500_000, "game/scenes/world.tscn: generated scene is too large")

        try:
            state_script = _read_text(GAME_DIR / "scripts" / "world_state.gd")
        except CheckError as error:
            failures.append(str(error))
            state_script = ""
        check(
            'const WALLET_GAME := "game"' in state_script and "func game_wallet_can_fund" in state_script,
            "game/scripts/world_state.gd: game wallet boundary is missing",
        )
        check(
            "WALLET_CASH" not in state_script and '"wallet": "cash"' not in state_script,
            "game/scripts/world_state.gd: game state must not define a cash wallet",
        )
        check(
            "create_character" in state_script and "has_character" in state_script and "record_combat" in state_script,
            "game/scripts/world_state.gd: one character slot or combat growth state is missing",
        )
        check(
            "weight_kg" in state_script and "func equipment_weight_kg" in state_script,
            "game/scripts/world_state.gd: gear weight rule is missing",
        )

        try:
            movement_script = _read_text(GAME_DIR / "scripts" / "character_movement.gd")
        except CheckError as error:
            failures.append(str(error))
            movement_script = ""
        check(
            "STATE_IDLE" in movement_script
            and "STATE_ACTIVE" in movement_script
            and "STAMINA_RECOVER_EXIT" in movement_script
            and "func estimate_body_weight_kg" in movement_script
            and "func step" in movement_script,
            "game/scripts/character_movement.gd: movement, stamina or weight rules are missing",
        )

        try:
            character_script = _read_text(GAME_DIR / "scripts" / "character_profile.gd")
        except CheckError as error:
            failures.append(str(error))
            character_script = ""
        check(
            "COMBAT_HOURS_CAP" in character_script
            and "FEMALE_GROWTH_SCALE" in character_script
            and "func resolve" in character_script,
            "game/scripts/character_profile.gd: character choices or combat growth rules are missing",
        )

        try:
            character_menu_script = _read_text(GAME_DIR / "scripts" / "character_menu.gd")
        except CheckError as error:
            failures.append(str(error))
            character_menu_script = ""
        check(
            "open_for_state" in character_menu_script
            and "1 of 1" in character_menu_script
            and "create_requested" in character_menu_script,
            "game/scripts/character_menu.gd: character selection menu hook is missing",
        )

        try:
            game_state_script = _read_text(GAME_DIR / "scripts" / "game_state.gd")
        except CheckError as error:
            failures.append(str(error))
            game_state_script = ""
        check(
            "HashingContext" in game_state_script
            and "autosave_tick" in game_state_script
            and "NOTIFICATION_APPLICATION_PAUSED" in game_state_script
            and "pagehide" in game_state_script
            and '".bak"' in game_state_script,
            "game/scripts/game_state.gd: automatic save, checksum or backup is missing",
        )

        try:
            quality_script = _read_text(GAME_DIR / "scripts" / "quality_governor.gd")
        except CheckError as error:
            failures.append(str(error))
            quality_script = ""
        check(
            "sample_frame_ms" in quality_script and "HITCH_MS" in quality_script,
            "game/scripts/quality_governor.gd: frame-spike guard is missing",
        )

        try:
            door_script = _read_text(GAME_DIR / "scripts" / "door.gd")
        except CheckError as error:
            failures.append(str(error))
            door_script = ""
        check(
            "set_door_open" in door_script and "_apply_swing" in door_script,
            "game/scripts/door.gd: operable door state or swing hook is missing",
        )
        check(
            "change_scene" not in door_script
            and "reload_current_scene" not in door_script
            and "PackedScene" not in door_script,
            "game/scripts/door.gd: doors must stay in one world with no loading screen",
        )

    if budget is not None:
        check(int(budget["max_directional_lights"]) == 1, "game/config/performance_budget.json: one directional light budget expected")
        check(int(budget["max_particles_emitters"]) <= 2, "game/config/performance_budget.json: particle emitter budget is too high")
        check(int(budget["web_total_max_mb"]) <= 80, "game/config/performance_budget.json: web total size budget is too high")

    slot_readme = WEB_SLOT / "README.md"
    check(slot_readme.is_file(), "app/game_web/README.md: export slot note is missing")
    try:
        ignore_text = _read_text(ROOT / ".gitignore")
    except CheckError as error:
        failures.append(str(error))
        ignore_text = ""
    check("game/.godot/" in ignore_text, ".gitignore: Godot cache folder is not ignored")
    check("app/game_web/*" in ignore_text and "!app/game_web/README.md" in ignore_text, ".gitignore: web export slot rules are missing")
    check((ROOT / "app" / "game_web.py").is_file(), "app/game_web.py: game web slot helper is missing")

    return failures, checks


def find_godot(explicit: str = "") -> Path | None:
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env_value = os.environ.get("GODOT_BIN", "").strip()
    if env_value:
        candidates.append(env_value)
    for name in ("godot", "godot4"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return path
        found = shutil.which(candidate)
        if found:
            return Path(found)
    return None


def _run(argv: list[str], timeout: int) -> tuple[int, str]:
    try:
        answer = subprocess.run(
            argv,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise CheckError("Godot timed out after %s seconds: %s" % (timeout, " ".join(argv[:3])))
    except OSError as error:
        raise CheckError("could not start Godot (%s)" % type(error).__name__)
    return answer.returncode, (answer.stdout or "") + "\n" + (answer.stderr or "")


def runtime_checks(godot: Path, timeout: int = DEFAULT_TIMEOUT) -> tuple[list[str], int, int]:
    """Run version, import and test checks. Return (failures, checks, passed_tests)."""
    failures: list[str] = []
    checks = 0

    def check(condition: bool, message: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(message)

    try:
        toolchain = load_toolchain()
    except CheckError as error:
        return [str(error)], 0, 0

    code, output = _run([str(godot), "--version"], 30)
    version = next((line.strip() for line in output.splitlines() if line.strip()), "")
    expected_prefix = str(toolchain["godot_version"]).replace("-stable", ".stable")
    check(code == 0 and version.startswith(expected_prefix), "Godot version is %r; expected %s" % (version or "unknown", toolchain["godot_version"]))

    code, output = _run([str(godot), "--headless", "--path", str(GAME_DIR), "--import"], max(timeout, 180))
    import_error = _check_script_errors(output)
    check(code == 0 and "ERROR: Failed to load script" not in output, "Godot import failed (exit %d) %s" % (code, import_error))
    check(not import_error or "Failed to load script" in import_error, "Godot import reported: %s" % import_error)

    code, output = _run(
        [str(godot), "--headless", "--path", str(GAME_DIR), "res://tests/test_runner.tscn"],
        timeout,
    )
    script_error = _check_script_errors(output)
    fail_lines = [line.strip() for line in output.splitlines() if line.strip().startswith("FAIL ")]
    summary = re.search(r"GODOT TESTS: (\d+) passed, (\d+) failed", output)
    pass_line = re.search(r"GODOT TESTS PASS \((\d+)\)", output)
    passed = int(pass_line.group(1)) if pass_line else 0
    check(code == 0, "Godot tests exited with code %d" % code)
    check(not script_error, "Godot tests reported: %s" % (script_error or "script error"))
    check(not fail_lines, "Godot tests failed: %s" % (fail_lines[0] if fail_lines else ""))
    check("GODOT TESTS FAIL" not in output, "Godot tests printed the fail marker")
    check(
        summary is not None and pass_line is not None and int(summary.group(2)) == 0 and passed >= MIN_TESTS,
        "Godot test result line is missing or below %d passing tests" % MIN_TESTS,
    )
    return failures, checks, passed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot-bin", default="", help="path to a Godot 4.5.1 editor or template binary")
    parser.add_argument("--require-godot", action="store_true", help="fail when no Godot binary is found")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="headless test timeout in seconds")
    args = parser.parse_args(argv)

    failures, checks = _static_checks()
    if failures:
        for line in failures:
            print("FAIL: %s" % line)
        print("FAILED: %d of %d Godot checks failed." % (len(failures), checks))
        return 1

    godot = find_godot(args.godot_bin)
    if godot is None:
        if args.require_godot:
            print("FAIL: Godot binary not found. Set GODOT_BIN or pass --godot-bin.")
            return 1
        print("PASS: Godot static checks passed (%d checks; runtime skipped, Godot not installed)" % checks)
        return 0

    try:
        runtime_failures, runtime_count, passed = runtime_checks(godot, args.timeout)
    except CheckError as error:
        print("FAIL: %s" % error)
        return 1
    total = checks + runtime_count
    if runtime_failures:
        for line in runtime_failures:
            print("FAIL: %s" % line)
        print("FAILED: %d of %d Godot checks failed." % (len(runtime_failures), total))
        return 1
    try:
        version = str(load_toolchain()["godot_version"])
    except CheckError:
        version = "4.5.1-stable"
    print("PASS: Godot checks passed (%d checks, Godot %s, %d tests)" % (total, version, passed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
