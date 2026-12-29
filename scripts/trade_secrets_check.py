#!/usr/bin/env python3
"""Release checklist: fail if a keep-out term leaks into the public tree."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

DEFAULT_ALLOWLIST = Path(__file__).resolve().parent / "trade_secret_allowlist.json"
SKIP_DIRS = {
    ".git",
    "private",
    ".private",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "node_modules",
    "build",
}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".json",
    ".html",
    ".css",
    ".js",
    ".yml",
    ".yaml",
    ".toml",
    ".ini",
    ".cfg",
    ".env",
    ".sh",
}


def _load_allowlist(path: Path) -> list[tuple[str, int]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SystemExit("FAIL: allowlist could not be read: %s" % exc)
    terms = data.get("terms", []) if isinstance(data, dict) else []
    result = []
    for item in terms:
        if not isinstance(item, dict):
            continue
        value = item.get("hash")
        length = item.get("length")
        if isinstance(value, str) and isinstance(length, int) and length > 0:
            result.append((value, length))
    return result


def _is_text(path: Path) -> bool:
    if path.suffix.lower() in TEXT_SUFFIXES:
        return True
    try:
        chunk = path.read_bytes()[:2048]
    except OSError:
        return False
    return b"\x00" not in chunk


def _scan_file(path: Path, terms: list[tuple[str, int]]) -> list[str]:
    findings = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, UnicodeError):
        return findings
    for line_number, line in enumerate(lines, 1):
        lowered = line.lower()
        for digest, length in terms:
            if length > len(lowered):
                continue
            for start in range(len(lowered) - length + 1):
                if hashlib.sha256(lowered[start : start + length].encode("utf-8")).hexdigest() == digest:
                    findings.append("%s:%d" % (path, line_number))
                    break
            if findings and findings[-1].endswith(":%d" % line_number):
                break
    return findings


def run(root: Path, allowlist: Path) -> int:
    terms = _load_allowlist(allowlist)
    if not terms:
        print("FAIL: no keep-out terms in allowlist")
        return 1
    failures = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        for filename in filenames:
            path = Path(dirpath) / filename
            if path.resolve() == allowlist.resolve():
                continue
            if not _is_text(path):
                continue
            failures.extend(_scan_file(path, terms))
    if failures:
        for item in failures:
            print("FAIL: %s" % item)
        return 1
    print("PASS: no keep-out terms found")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Release checklist for trade secrets.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--allowlist", type=Path, default=DEFAULT_ALLOWLIST)
    args = parser.parse_args(argv)
    return run(args.root.resolve(), args.allowlist.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
