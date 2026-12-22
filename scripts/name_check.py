#!/usr/bin/env python3
"""Check that the old game name does not appear in user-facing text.

Run with:

    python scripts/name_check.py

It scans the README, the structured content module and every public template.
A hit prints one plain line naming the file and the line number and exits 1.
GitHub repository identifiers and URLs that still use the old name are allowed.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

OLD_NAMES = ("RiftWardens", "Rift Wardens", "riftwardens", "Riftwardens")


def user_facing_files(root: Path = ROOT) -> list[Path]:
    files: list[Path] = []
    readme = root / "README.md"
    content = root / "app" / "content.py"
    if readme.is_file():
        files.append(readme)
    if content.is_file():
        files.append(content)
    template_dir = root / "app" / "templates"
    if template_dir.is_dir():
        files.extend(sorted(template_dir.rglob("*.html")))
    return files


def _allowed(line: str) -> bool:
    low = line.lower()
    return "github.com" in low or "vacuainterval-riftwardens" in low


def scan_file(path: Path) -> list[str]:
    findings: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return findings
    try:
        rel = path.relative_to(ROOT)
    except ValueError:
        rel = path
    for index, line in enumerate(lines, 1):
        if _allowed(line):
            continue
        low = line.lower()
        for old in OLD_NAMES:
            if old.lower() in low:
                findings.append("%s:%d: old name %r" % (rel, index, old))
                break
    return findings


def scan(paths=None) -> list[str]:
    if paths is None:
        paths = user_facing_files()
    findings: list[str] = []
    for path in paths:
        findings.extend(scan_file(Path(path)))
    return findings


def main(argv=None, paths=None, out=None) -> int:
    if out is None:
        out = print
    if paths is None:
        paths = user_facing_files()
    findings = scan(paths)
    if findings:
        out("FAIL: " + findings[0])
        return 1
    out("PASS: no old name in user-facing text")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
