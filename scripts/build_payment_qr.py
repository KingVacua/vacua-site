#!/usr/bin/env python3
"""Build one small QR image per payment link from the host settings.

Reads VACUA_PAYPAL_LINK and VACUA_SQUARE_LINK, checks them with the same
rules the app uses, and writes two static SVG files under app/static. The
library runs locally: no QR service is called.

Usage:
    VACUA_PAYPAL_LINK=... VACUA_SQUARE_LINK=... python scripts/build_payment_qr.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import qrcode
from qrcode.constants import ERROR_CORRECT_L

from app import payments

BORDER = 2
VERSION = 3
TARGETS = (
    ("paypal", "payment-paypal-qr.svg", "PayPal payment link QR code"),
    ("cashapp", "payment-cashapp-qr.svg", "Cash App payment link QR code"),
)


def svg_for(url: str, label: str) -> str:
    """Return a small SVG QR image for one https link."""
    qr = qrcode.QRCode(
        version=VERSION,
        error_correction=ERROR_CORRECT_L,
        border=BORDER,
        box_size=1,
    )
    qr.add_data(url)
    qr.make(fit=False)
    matrix = qr.get_matrix()
    size = len(matrix)
    rects = []
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                rects.append('<rect x="%d" y="%d" width="1" height="1"/>' % (x, y))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        'width="132" height="132" role="img" aria-label="{label}">'
        '<rect width="{size}" height="{size}" fill="white"/>'
        '<g fill="black">{rects}</g></svg>\n'
    ).format(size=size, label=label, rects="".join(rects))


def build(output_dir: Path | None = None, env_links: dict | None = None) -> list[Path]:
    """Write the QR SVGs for the current settings. Return written paths."""
    target_dir = Path(output_dir) if output_dir is not None else ROOT / "app" / "static"
    target_dir.mkdir(parents=True, exist_ok=True)
    links = env_links if env_links is not None else payments.links()
    written = []
    for key, filename, label in TARGETS:
        url = links.get(key, "")
        path = target_dir / filename
        if not url:
            if path.exists():
                path.unlink()
            continue
        path.write_text(svg_for(url, label), encoding="utf-8")
        written.append(path)
    return written


def main() -> int:
    written = build()
    if len(written) < len(TARGETS):
        missing = []
        links = payments.links()
        for key, _filename, _label in TARGETS:
            if not links.get(key):
                name = "VACUA_PAYPAL_LINK" if key == "paypal" else "VACUA_SQUARE_LINK"
                missing.append(name)
        print("FAIL: missing or invalid payment link setting: " + ", ".join(missing))
        return 1
    for path in written:
        print("Wrote %s" % path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
