#!/usr/bin/env python3
"""Build the Godot 3D game for the web slot at app/game_web.

The tool runs the Godot checks, exports the Web preset, checks the size
budget, checks the exported HTML for inline scripts and styles, and writes
build_manifest.json. It fails plainly when Godot or the export templates are
not installed. It never serves an incomplete export.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import godot_check

ROOT = godot_check.ROOT
GAME_DIR = godot_check.GAME_DIR
DEFAULT_OUT = ROOT / "app" / "game_web"
REQUIRED_EXPORT_FILES = ("index.html", "index.js", "index.wasm", "index.pck")
ENGINE_FILES = frozenset({"index.html", "index.js", "index.wasm", "index.pck"})
MB = 1024 * 1024


def _mb(size: int) -> float:
    return round(size / MB, 2)


def html_csp_problems(html: str) -> list[str]:
    """Return plain problems for inline script, style or handlers in HTML."""
    problems: list[str] = []
    for match in re.finditer(r"<script\b([^>]*)>(.*?)</script[^>]*>", html, re.I | re.S):
        attrs = match.group(1) or ""
        if not re.search(r"\bsrc\s*=", attrs, re.I):
            problems.append("inline script tag")
    if re.search(r"<style\b", html, re.I):
        problems.append("inline style tag")
    if re.search(r"\son[a-z]+\s*=", html, re.I):
        problems.append("inline event handler")
    if re.search(r"\sstyle\s*=", html, re.I):
        problems.append("inline style attribute")
    if re.search(r"javascript\s*:", html, re.I):
        problems.append("javascript URL")
    return problems


CSS_HEADER = "/* Extracted from the Godot web shell by scripts/game_build.py for the site CSP. */\n"
JS_HEADER = "// Extracted from the Godot web shell by scripts/game_build.py for the site CSP.\n"


def harden_export_html(html: str, out_dir: Path) -> tuple[str, list[str]]:
    """Move the Godot shell's inline style and script into external files."""
    extracted: list[str] = []
    style_count = {"n": 0}

    def replace_style(match: re.Match) -> str:
        style_count["n"] += 1
        name = "index.css" if style_count["n"] == 1 else "index_%d.css" % style_count["n"]
        body = (match.group(1) or "").strip()
        (out_dir / name).write_text(CSS_HEADER + body + "\n", encoding="utf-8")
        extracted.append(name)
        return '<link rel="stylesheet" href="%s">' % name

    html = re.sub(
        r"<style\b[^>]*>\s*(.*?)\s*</style\s*>",
        replace_style,
        html,
        flags=re.I | re.S,
    )
    script_count = {"n": 0}

    def replace_script(match: re.Match) -> str:
        attrs = match.group(1) or ""
        if re.search(r"\bsrc\s*=", attrs, re.I):
            return match.group(0)
        script_count["n"] += 1
        name = "godot_boot.js" if script_count["n"] == 1 else "godot_boot_%d.js" % script_count["n"]
        body = (match.group(2) or "").strip()
        (out_dir / name).write_text(JS_HEADER + body + "\n", encoding="utf-8")
        extracted.append(name)
        return '<script src="%s"></script>' % name

    html = re.sub(
        r"<script\b([^>]*)>(.*?)</script[^>]*>",
        replace_script,
        html,
        flags=re.I | re.S,
    )
    return html, extracted


def _clear_slot(out_dir: Path) -> None:
    if out_dir.exists() and not out_dir.is_dir():
        raise RuntimeError("%s exists and is not a directory" % out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for entry in sorted(out_dir.iterdir(), key=lambda item: item.name):
        if entry.name == "README.md":
            continue
        if entry.is_symlink() or entry.is_file():
            entry.unlink()
        elif entry.is_dir():
            shutil.rmtree(entry)


def _collect_files(out_dir: Path) -> dict[str, dict]:
    files: dict[str, dict] = {}
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(out_dir).as_posix()
        data = path.read_bytes()
        files[relative] = {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    return files


def budget_problems(files: dict[str, dict], budget: dict) -> list[str]:
    problems: list[str] = []
    sizes = {name: int(info["bytes"]) for name, info in files.items()}
    wasm = sizes.get("index.wasm", 0)
    pck = sizes.get("index.pck", 0)
    total = sum(sizes.values())
    if wasm > int(budget["web_wasm_max_mb"]) * MB:
        problems.append(
            "index.wasm is %.2f MB, limit %d MB"
            % (_mb(wasm), int(budget["web_wasm_max_mb"]))
        )
    if pck > int(budget["web_pck_max_mb"]) * MB:
        problems.append(
            "index.pck is %.2f MB, limit %d MB"
            % (_mb(pck), int(budget["web_pck_max_mb"]))
        )
    if total > int(budget["web_total_max_mb"]) * MB:
        problems.append(
            "web export total is %.2f MB, limit %d MB"
            % (_mb(total), int(budget["web_total_max_mb"]))
        )
    asset_limit = int(budget["asset_file_max_mb"]) * MB
    for name, size in sizes.items():
        if name in ENGINE_FILES or name == "build_manifest.json":
            continue
        if size > asset_limit:
            problems.append(
                "%s is %.2f MB, asset limit %d MB"
                % (name, _mb(size), int(budget["asset_file_max_mb"]))
            )
    return problems


def _templates_help(toolchain: dict) -> str:
    version = godot_check.template_version_name(toolchain)
    return (
        "Godot export templates are not installed for %s.\n"
        "Install them once, then run this tool again:\n"
        "  mkdir -p ~/.local/share/godot/export_templates/%s\n"
        "  curl -L --fail -o /tmp/godot_templates.tpz %s\n"
        "  unzip -j /tmp/godot_templates.tpz 'templates/version.txt' "
        "'templates/web_nothreads_release.zip' -d ~/.local/share/godot/export_templates/%s\n"
        % (version, version, toolchain.get("export_templates_url", ""), version)
    )


def _run_tests(godot: Path, timeout: int) -> bool:
    answer = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "godot_check.py"),
            "--godot-bin",
            str(godot),
            "--require-godot",
            "--timeout",
            str(timeout),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        errors="replace",
    )
    output = ((answer.stdout or "") + "\n" + (answer.stderr or "")).strip()
    if answer.returncode != 0:
        for line in output.splitlines():
            if line.strip():
                print("FAIL: %s" % line.strip())
        return False
    for line in output.splitlines():
        if line.strip().startswith("PASS:"):
            print(line.strip())
            break
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot-bin", default="", help="path to Godot 4.5.1")
    parser.add_argument("--templates-dir", default="", help="Godot export templates version folder")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="export output folder")
    parser.add_argument("--skip-tests", action="store_true", help="skip the Godot checks before export")
    parser.add_argument("--timeout", type=int, default=godot_check.DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    try:
        toolchain = godot_check.load_toolchain()
        budget = godot_check.load_budget()
    except godot_check.CheckError as error:
        print("FAIL: %s" % error)
        return 1
    godot = godot_check.find_godot(args.godot_bin)
    if godot is None:
        print("FAIL: Godot binary not found. Set GODOT_BIN or pass --godot-bin.")
        return 1
    templates = godot_check.find_web_templates(args.templates_dir, toolchain)
    if templates is None:
        print("FAIL: %s" % _templates_help(toolchain).rstrip())
        return 1
    if not args.skip_tests and not _run_tests(godot, args.timeout):
        return 1

    out_dir = Path(args.out).expanduser().resolve()
    if out_dir == ROOT or out_dir == Path.home().resolve() or out_dir == Path(out_dir.anchor):
        print("FAIL: refusing to use %s as an export folder" % out_dir)
        return 1
    try:
        _clear_slot(out_dir)
    except (OSError, RuntimeError) as error:
        print("FAIL: cannot prepare export folder (%s)" % error)
        return 1

    preset = str(toolchain["export_preset"])
    command = [
        str(godot),
        "--headless",
        "--path",
        str(GAME_DIR),
        "--export-release",
        preset,
        str(out_dir / "index.html"),
    ]
    try:
        answer = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=max(args.timeout, 180),
        )
    except subprocess.TimeoutExpired:
        print("FAIL: Godot export timed out")
        return 1
    except OSError as error:
        print("FAIL: could not start Godot (%s)" % type(error).__name__)
        return 1
    output = (answer.stdout or "") + "\n" + (answer.stderr or "")
    error_line = godot_check._check_script_errors(output)
    missing = [name for name in REQUIRED_EXPORT_FILES if not (out_dir / name).is_file()]
    if answer.returncode != 0 or error_line or missing:
        if missing:
            print("FAIL: export did not produce %s" % ", ".join(missing))
        if error_line:
            print("FAIL: export reported %s" % error_line)
        if answer.returncode != 0:
            print("FAIL: Godot export exited with code %d" % answer.returncode)
        for line in output.splitlines():
            stripped = line.strip()
            if stripped.startswith(("ERROR:", "SCRIPT ERROR", "WARNING:")):
                print("  %s" % stripped[:220])
        return 1

    try:
        index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        print("FAIL: exported index.html is not readable UTF-8")
        return 1
    try:
        hardened_html, extracted = harden_export_html(index_html, out_dir)
        if extracted:
            (out_dir / "index.html").write_text(hardened_html, encoding="utf-8")
    except OSError as error:
        print("FAIL: cannot harden exported index.html (%s)" % type(error).__name__)
        return 1
    csp_problems = html_csp_problems(hardened_html)
    if csp_problems:
        print("FAIL: exported index.html is not CSP clean: %s" % ", ".join(csp_problems))
        return 1

    files = _collect_files(out_dir)
    size_problems = budget_problems(files, budget)
    if size_problems:
        for line in size_problems:
            print("FAIL: %s" % line)
        return 1
    manifest = {
        "created_by": "scripts/game_build.py",
        "godot_version": str(toolchain["godot_version"]),
        "export_preset": preset,
        "files": files,
        "totals": {
            "bytes": sum(int(info["bytes"]) for info in files.values()),
            "wasm_mb": _mb(int(files.get("index.wasm", {}).get("bytes", 0))),
            "pck_mb": _mb(int(files.get("index.pck", {}).get("bytes", 0))),
        },
    }
    (out_dir / "build_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    wasm_mb = _mb(int(files.get("index.wasm", {}).get("bytes", 0)))
    pck_mb = _mb(int(files.get("index.pck", {}).get("bytes", 0)))
    total_mb = _mb(sum(int(info["bytes"]) for info in files.values()))
    print(
        "PASS: Godot web export saved to %s (wasm %.2f MB, pck %.2f MB, total %.2f MB)."
        % (out_dir, wasm_mb, pck_mb, total_mb)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
