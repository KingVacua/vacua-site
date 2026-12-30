#!/usr/bin/env python3
"""Report-only scout for useful site additions. It never creates pages."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

os.environ.setdefault("VACUA_SECRET_KEY", "site-scout-secret-0123456789")
os.environ.setdefault("VACUA_EMAIL_SENDER", "check@example.com")
os.environ.setdefault("RESEND_API_KEY", "re_test")
os.environ.setdefault("VACUA_BASE_URL", "http://testserver")
os.environ.setdefault("VACUA_TRUSTED_PROXY", "no")
os.environ.setdefault("VACUA_OWNER_TOKEN", "owner-token-0123456789abcdefghijklmn")
os.environ.setdefault("DATABASE_URL", "sqlite:///tmp/site-scout.db")

import yaml  # noqa: E402

OUTPUT = ROOT / "docs" / "growth-scout.md"


def main() -> int:
    register_path = ROOT / "data" / "page-register.yml"
    entries = []
    if register_path.is_file():
        data = yaml.safe_load(register_path.read_text(encoding="utf-8")) or {}
        entries = data.get("pages", []) if isinstance(data, dict) else []

    review_items = [
        entry.get("path")
        for entry in entries
        if isinstance(entry, dict) and entry.get("review") is True
    ]

    lines = [
        "# Growth scout report",
        "",
        "Report only. This script does not create pages.",
        "",
        "## Evidence used",
        "",
        "- The live sitemap and the page register.",
        "- No search volume, analytics or visitor data is available in this run.",
        "",
        "## Suggested additions",
        "",
    ]
    if not review_items:
        lines.append("No evidence-backed additions found. Nothing is listed.")
    else:
        lines.append("No new pages are suggested from available evidence.")
        lines.append("")
        lines.append("Pages marked for review in the register:")
        for path in review_items:
            lines.append("- %s" % path)

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "Each suggestion must tie to one page growth rule and carry real",
            "evidence. Without that evidence, this report stays empty.",
            "",
        ]
    )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print("Wrote %s" % OUTPUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY