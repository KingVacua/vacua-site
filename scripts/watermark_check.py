#!/usr/bin/env python3
"""Report whether a copied page or image carries our mark or fingerprint."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import watermark


def main(argv) -> int:
    if len(argv) != 2:
        print("usage: watermark_check.py <file>")
        return 2
    path = Path(argv[1])
    if not path.is_file():
        print("FAIL: file not found")
        return 1
    data = path.read_bytes()
    if path.suffix.lower() == ".png":
        present = watermark.has_watermark_png(data)
    else:
        try:
            text = data.decode("utf-8", "replace")
        except Exception:
            text = ""
        present = watermark.has_fingerprint_text(text)
    if present:
        print("PASS: mark or fingerprint found")
        return 0
    print("FAIL: no mark or fingerprint found")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
