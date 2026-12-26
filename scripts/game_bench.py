#!/usr/bin/env python3
"""Run the Godot benchmark scene and check the frame-rate budget.

This starts the real game scene. On a machine with a display and GPU it
measures real frame times. In headless mode the report says
``gpu_measured: false`` and the tool prints SKIP unless ``--require-gpu`` is
set. No frame-rate claim is made from a headless or software-only run.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import godot_check

ROOT = godot_check.ROOT
GAME_DIR = godot_check.GAME_DIR
DEFAULT_OUT = ROOT / "game" / "build" / "benchmark_report.json"
MIN_AVG_FPS = 55.0
MAX_P95_MS = 20.0


def _report_problem(report: dict, budget: dict) -> str:
    for key in ("avg_fps", "p95_frame_ms", "max_frame_ms", "frames", "seconds", "target_fps", "gpu_measured"):
        if key not in report:
            return "benchmark report is missing %s" % key
    if int(report["frames"]) <= 0 or float(report["seconds"]) <= 0:
        return "benchmark report has no measured frames"
    if int(report["target_fps"]) != int(budget["target_fps"]):
        return "benchmark target is %s, budget target is %s" % (report["target_fps"], budget["target_fps"])
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot-bin", default="", help="path to Godot 4.5.1")
    parser.add_argument("--seconds", type=int, default=6, help="measured seconds (1 to 60)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="report path")
    parser.add_argument("--headless", action="store_true", help="run without a window (no GPU measurement)")
    parser.add_argument("--require-gpu", action="store_true", help="fail when the frame rate was not measured on a GPU")
    parser.add_argument("--min-avg-fps", type=float, default=MIN_AVG_FPS)
    parser.add_argument("--max-p95-ms", type=float, default=MAX_P95_MS)
    args = parser.parse_args(argv)

    budget = godot_check.load_budget()
    godot = godot_check.find_godot(args.godot_bin)
    if godot is None:
        print("FAIL: Godot binary not found. Set GODOT_BIN or pass --godot-bin.")
        return 1
    seconds = max(1, min(60, int(args.seconds)))
    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        out_path.unlink()
    except FileNotFoundError:
        pass
    command = [str(godot)]
    if args.headless:
        command.append("--headless")
    command.extend(
        [
            "--path",
            str(GAME_DIR),
            "res://scenes/main.tscn",
            "--",
            "--benchmark",
            "--benchmark-seconds=%d" % seconds,
            "--benchmark-out=%s" % out_path,
        ]
    )
    try:
        answer = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=seconds + 60,
        )
    except subprocess.TimeoutExpired:
        print("FAIL: benchmark timed out after %s seconds" % (seconds + 60))
        return 1
    except OSError as error:
        print("FAIL: could not start Godot (%s)" % type(error).__name__)
        return 1
    output = (answer.stdout or "") + "\n" + (answer.stderr or "")
    error_line = godot_check._check_script_errors(output)
    if answer.returncode != 0 or error_line:
        print("FAIL: benchmark run failed (exit %d) %s" % (answer.returncode, error_line))
        return 1
    try:
        report = json.loads(out_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("FAIL: benchmark report was not written or is not valid JSON")
        return 1
    if not isinstance(report, dict):
        print("FAIL: benchmark report is not a JSON object")
        return 1
    problem = _report_problem(report, budget)
    if problem:
        print("FAIL: %s" % problem)
        return 1
    avg_fps = float(report["avg_fps"])
    p95_ms = float(report["p95_frame_ms"])
    gpu_measured = bool(report["gpu_measured"])
    if not gpu_measured:
        if args.require_gpu:
            print("FAIL: GPU frame rate was not measured (display_server=%s adapter=%r)." % (report.get("display_server", ""), report.get("adapter", "")))
            return 1
        print(
            "SKIP: benchmark ran without a measured GPU (display_server=%s, adapter=%r, avg_fps=%.2f, p95_ms=%.2f)."
            % (report.get("display_server", ""), report.get("adapter", ""), avg_fps, p95_ms)
        )
        return 0
    if avg_fps < args.min_avg_fps or p95_ms > args.max_p95_ms:
        print(
            "FAIL: frame rate outside budget (avg_fps=%.2f, min=%.1f; p95_ms=%.2f, max=%.1f)."
            % (avg_fps, args.min_avg_fps, p95_ms, args.max_p95_ms)
        )
        return 1
    print(
        "PASS: benchmark measured on %s (avg_fps=%.2f, p95_ms=%.2f, max_ms=%.2f, draw_calls=%s, primitives=%s)."
        % (
            report.get("adapter", "GPU"),
            avg_fps,
            p95_ms,
            float(report["max_frame_ms"]),
            report.get("draw_calls", "?"),
            report.get("primitives", "?"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
