"""Tests for the Godot web build tool, its CSP check and its size budget."""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, SCRIPTS)

import game_build  # noqa: E402
import godot_check  # noqa: E402

FAKE_GODOT = """#!{python}
import os
import pathlib
import sys

args = sys.argv[1:]
if "--export-release" not in args:
    sys.exit(2)
index = args.index("--export-release")
target = pathlib.Path(args[index + 2])
out = target.parent
out.mkdir(parents=True, exist_ok=True)
mode = os.environ.get("FAKE_MODE", "clean")
if mode == "shell":
    head = "<style>body { background: #000; }</style>"
    body = "<script>start_game();</script>"
else:
    head = ""
    body = '<script src="index.js"></script>'
if mode == "inline":
    body += '<button onclick="bad()">bad</button>'
(out / "index.html").write_text(
    '<!doctype html><html><head>' + head + '</head><body>'
    '<canvas id="canvas"></canvas>' + body + "</body></html>",
    encoding="utf-8",
)
(out / "index.js").write_text("// engine loader\\n", encoding="utf-8")
(out / "index.wasm").write_bytes(b"\\x00asm" + b"0" * 64)
(out / "index.pck").write_bytes(b"GDPC" + b"1" * 64)
sys.exit(0)
"""


def make_fake_godot(tmp_path: Path) -> Path:
    path = tmp_path / "fake-godot"
    path.write_text(FAKE_GODOT.replace("{python}", sys.executable), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def make_templates(tmp_path: Path) -> Path:
    directory = tmp_path / "templates" / "4.5.1.stable"
    directory.mkdir(parents=True)
    (directory / "web_nothreads_release.zip").write_bytes(b"PK-test-template")
    return directory


def test_html_csp_check_finds_inline_code_and_accepts_external_files():
    clean = (
        '<!doctype html><html><head><link rel="stylesheet" href="game.css"></head>'
        '<body><canvas id="canvas"></canvas><script src="index.js"></script></body></html>'
    )
    assert game_build.html_csp_problems(clean) == []
    assert "inline script tag" in game_build.html_csp_problems("<script>alert(1)</script>")
    assert "inline script tag" in game_build.html_csp_problems(
        '<script>alert(1)</script foo="bar">'
    )
    assert "inline style tag" in game_build.html_csp_problems("<style>body{}</style>")
    assert "inline event handler" in game_build.html_csp_problems('<img onclick="x()">')
    assert "inline style attribute" in game_build.html_csp_problems('<div style="color:red">')
    assert "javascript URL" in game_build.html_csp_problems('<a href="javascript:x()">')


def test_harden_html_moves_inline_code_to_external_files(tmp_path):
    html = (
        '<!doctype html><html><head><style>body { color: white; }</style></head>'
        '<body><script src="index.js"></script>'
        "<script>const engine = new Engine({});</script></body></html>"
    )
    hardened, extracted = game_build.harden_export_html(html, tmp_path)
    assert extracted == ["index.css", "godot_boot.js"]
    assert game_build.html_csp_problems(hardened) == []
    assert '<link rel="stylesheet" href="index.css">' in hardened
    assert '<script src="index.js"></script>' in hardened
    assert '<script src="godot_boot.js"></script>' in hardened
    css = (tmp_path / "index.css").read_text(encoding="utf-8")
    js = (tmp_path / "godot_boot.js").read_text(encoding="utf-8")
    assert "color: white" in css
    assert "new Engine" in js
    assert "inline script" not in hardened


def test_budget_problems_checks_wasm_pck_total_and_assets():
    budget = godot_check.load_budget()
    mb = 1024 * 1024
    small = {
        "index.html": {"bytes": 1000},
        "index.js": {"bytes": 1000},
        "index.wasm": {"bytes": 1 * mb},
        "index.pck": {"bytes": 1 * mb},
    }
    assert game_build.budget_problems(small, budget) == []

    heavy_wasm = dict(small, **{"index.wasm": {"bytes": 46 * mb}})
    assert any("index.wasm" in line for line in game_build.budget_problems(heavy_wasm, budget))

    heavy_pck = dict(small, **{"index.pck": {"bytes": 13 * mb}})
    assert any("index.pck" in line for line in game_build.budget_problems(heavy_pck, budget))

    total = dict(small, **{"index.wasm": {"bytes": 44 * mb}, "index.pck": {"bytes": 11 * mb}, "index.png": {"bytes": 9 * mb}})
    messages = game_build.budget_problems(total, budget)
    assert any("total" in line for line in messages)
    assert any("index.png" in line for line in messages)


def test_build_without_templates_fails_with_install_steps(tmp_path, capsys):
    fake = make_fake_godot(tmp_path)
    out = tmp_path / "out"
    code = game_build.main(
        [
            "--godot-bin",
            str(fake),
            "--templates-dir",
            str(tmp_path / "missing-templates"),
            "--skip-tests",
            "--out",
            str(out),
        ]
    )
    output = capsys.readouterr().out
    assert code == 1
    assert "export templates are not installed" in output
    assert "export_templates/4.5.1.stable" in output
    assert not out.exists()


def test_build_cleans_slot_checks_html_and_writes_manifest(tmp_path, capsys):
    fake = make_fake_godot(tmp_path)
    templates = make_templates(tmp_path)
    out = tmp_path / "slot"
    out.mkdir()
    (out / "README.md").write_text("# slot note\n", encoding="utf-8")
    (out / "old-file.txt").write_text("stale\n", encoding="utf-8")
    (out / "old-dir").mkdir()
    (out / "old-dir" / "junk").write_text("stale\n", encoding="utf-8")

    code = game_build.main(
        [
            "--godot-bin",
            str(fake),
            "--templates-dir",
            str(templates),
            "--skip-tests",
            "--out",
            str(out),
        ]
    )
    output = capsys.readouterr().out
    assert code == 0, output
    assert "PASS: Godot web export saved" in output
    assert (out / "README.md").read_text(encoding="utf-8") == "# slot note\n"
    assert not (out / "old-file.txt").exists()
    assert not (out / "old-dir").exists()
    for name in ("index.html", "index.js", "index.wasm", "index.pck", "build_manifest.json"):
        assert (out / name).is_file(), name
    manifest = json.loads((out / "build_manifest.json").read_text(encoding="utf-8"))
    assert manifest["godot_version"] == "4.5.1-stable"
    assert manifest["export_preset"] == "Web"
    assert manifest["files"]["index.wasm"]["bytes"] == 68
    assert len(manifest["files"]["index.pck"]["sha256"]) == 64
    assert manifest["totals"]["bytes"] > 0


def test_build_hardens_a_shell_with_inline_style_and_script(tmp_path, monkeypatch, capsys):
    fake = make_fake_godot(tmp_path)
    templates = make_templates(tmp_path)
    monkeypatch.setenv("FAKE_MODE", "shell")
    out = tmp_path / "slot-shell"
    code = game_build.main(
        [
            "--godot-bin",
            str(fake),
            "--templates-dir",
            str(templates),
            "--skip-tests",
            "--out",
            str(out),
        ]
    )
    output = capsys.readouterr().out
    assert code == 0, output
    html = (out / "index.html").read_text(encoding="utf-8")
    assert game_build.html_csp_problems(html) == []
    assert '<link rel="stylesheet" href="index.css">' in html
    assert '<script src="godot_boot.js"></script>' in html
    assert "start_game" in (out / "godot_boot.js").read_text(encoding="utf-8")
    manifest = json.loads((out / "build_manifest.json").read_text(encoding="utf-8"))
    assert "index.css" in manifest["files"]
    assert "godot_boot.js" in manifest["files"]


def test_build_refuses_inline_handler_export(tmp_path, monkeypatch, capsys):
    fake = make_fake_godot(tmp_path)
    templates = make_templates(tmp_path)
    monkeypatch.setenv("FAKE_MODE", "inline")
    out = tmp_path / "slot-inline"
    code = game_build.main(
        [
            "--godot-bin",
            str(fake),
            "--templates-dir",
            str(templates),
            "--skip-tests",
            "--out",
            str(out),
        ]
    )
    output = capsys.readouterr().out
    assert code == 1
    assert "not CSP clean" in output
    assert "inline event handler" in output
    assert not (out / "build_manifest.json").exists()
