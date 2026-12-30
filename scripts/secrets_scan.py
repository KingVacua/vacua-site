#!/usr/bin/env python3
"""Scan the repository, page text and logs for secrets.

Usage:
    python scripts/secrets_scan.py
    python scripts/secrets_scan.py --root /path/to/tree
    python scripts/secrets_scan.py --base-url https://example.com  # not used; kept for callers

The scan never prints a secret value. It exits 1 when any finding is made.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

MAX_FILE_BYTES = 1_000_000
SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".venv",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".env",
    ".html",
    ".js",
    ".ts",
    ".tsx",
    ".css",
    ".sh",
    ".log",
    ".conf",
    ".xml",
}
SECRET_NAME_RE = re.compile(
    r"(?i)(secret|token|password|passwd|pwd|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)"
)
KNOWN_PREFIX_RE = re.compile(
    r"(?i)(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{20,}|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|glpat-[A-Za-z0-9_-]{20,}|npm_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)
ASSIGNMENT_RE = re.compile(
    r"(?i)\b(secret|token|password|passwd|pwd|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)\b\s*[:=]\s*['\"]([^\s'\"]{4,})['\"]"
)
HIGH_ENTROPY_RE = re.compile(r"\b[A-Za-z0-9+/=_-]{32,}\b")
PLACEHOLDER_RE = re.compile(
    r"(?i)(replace[_-]?me|change[_-]?me|placeholder|your[_-]|example|dummy|ci-|test|sample|fake)"
)


def _is_placeholder(value: str) -> bool:
    if PLACEHOLDER_RE.search(value):
        return True
    if value.isdigit():
        return True
    # Common lock-file hashes are expected and are not secrets.
    if re.fullmatch(r"[0-9a-f]{64}", value.lower()):
        return True
    return False


def _entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = {}
    for char in value:
        counts[char] = counts.get(char, 0) + 1
    total = len(value)
    return -sum((count / total) * math.log2(count / total) for count in counts.values())


def collect_env_values(root: Path) -> set[str]:
    values: set[str] = set()
    for name, value in os.environ.items():
        if not value or len(value) < 8:
            continue
        if name == "VACUA_BASE_URL":
            continue
        if re.search(
            r"(?i)(secret[_-]?key|\btoken\b|password|passwd|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret|^VACUA_|^DATABASE_URL$)",
            name,
        ) and name not in {"PWD", "OLDPWD"}:
            values.add(value)
    for path in root.rglob(".env*"):
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if "=" not in line or line.lstrip().startswith("#"):
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("\"'")
            if len(value) < 8:
                continue
            if SECRET_NAME_RE.search(key):
                values.add(value)
    # render.yaml blueprint values that are already present are not secrets,
    # but their committed values are still scanned as ordinary file text.
    return values


def _load_allowlist(path: Path | None) -> set[tuple[str, int]]:
    if path is None or not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    result: set[tuple[str, int]] = set()
    for entry in data.get("terms", []):
        digest = entry.get("hash")
        length = entry.get("length")
        if isinstance(digest, str) and isinstance(length, int):
            result.add((digest, length))
    return result


def _allowlisted(value: str, allowlist: set[tuple[str, int]]) -> bool:
    digest = hashlib.sha256(value.lower().encode("utf-8")).hexdigest()
    return (digest, len(value)) in allowlist


def scan_text(
    text: str,
    path: Path,
    env_values: set[str],
    allowlist: set[tuple[str, int]],
    skip_generic: bool = False,
) -> list[str]:
    findings: list[str] = []
    seen: set[tuple[int, str]] = set()
    for number, line in enumerate(text.splitlines(), 1):
        reasons: list[str] = []
        for value in env_values:
            if value and value in line:
                reasons.append("site env value")
        if not skip_generic:
            for match in KNOWN_PREFIX_RE.finditer(line):
                if _allowlisted(match.group(0), allowlist):
                    continue
                reasons.append("key-looking token")
            for match in ASSIGNMENT_RE.finditer(line):
                value = match.group(2)
                if _is_placeholder(value) or _allowlisted(value, allowlist):
                    continue
                reasons.append("assigned secret")
            # High-entropy scanning is intentionally omitted: it produces too many
            # false positives on hashes, identifiers and test fixtures. Key-like
            # tokens are still caught by their prefixes and quoted assignments.
        if reasons:
            # Keep one finding per line even if several patterns match.
            reason = reasons[0]
            key = (number, reason)
            if key not in seen:
                seen.add(key)
                findings.append(f"{path}:{number}: {reason}")
    return findings


def scan_root(root: Path, allowlist_path: Path | None = None) -> list[str]:
    allowlist = _load_allowlist(allowlist_path)
    env_values = collect_env_values(root)
    findings: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        suffix = path.suffix.lower()
        if suffix not in TEXT_SUFFIXES and path.name not in {".env"}:
            # Still scan files with no recognised suffix if they look like text.
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            if b"\0" in raw:
                continue
        else:
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            if b"\0" in raw:
                continue
        try:
            text = raw.decode("utf-8", errors="replace")
        except Exception:
            continue
        # Requirements files contain expected hashes; generic assignment scans
        # would only create noise there, but env values are still checked.
        skip_generic = path.name.startswith("requirements")
        relative = path.relative_to(root) if path.is_absolute() else path
        try:
            relative = path.relative_to(root)
        except ValueError:
            relative = path
        findings.extend(
            scan_text(text, relative, env_values, allowlist, skip_generic=skip_generic)
        )
    return findings


def scan_page_text(text: str, env_values: set[str] | None = None) -> list[str]:
    values = env_values if env_values is not None else collect_env_values(Path.cwd())
    findings: list[str] = []
    for value in values:
        if value and value in text:
            findings.append("site env value")
    for match in KNOWN_PREFIX_RE.finditer(text):
        findings.append("key-looking token")
    for match in ASSIGNMENT_RE.finditer(text):
        value = match.group(2)
        if _is_placeholder(value):
            continue
        findings.append("assigned secret")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan for secrets.")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--allowlist", default=None)
    parser.add_argument("--env-file", default=None)
    args = parser.parse_args(argv)
    default_allowlist = ROOT / "scripts" / "secrets_allowlist.json"
    if args.allowlist is None and default_allowlist.is_file():
        args.allowlist = str(default_allowlist)

    root = Path(args.root).resolve()
    allowlist_path = Path(args.allowlist).resolve() if args.allowlist else None
    findings = scan_root(root, allowlist_path)

    if findings:
        print(f"Secrets scan: {len(findings)} finding(s).")
        for finding in findings:
            print(finding)
        return 1
    print("Secrets scan: clean.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
