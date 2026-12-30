"""Content fingerprints and watermarks.

A short fingerprint is derived from the content, the site name and the date.
It is exposed in a header, a meta tag and a hidden ownership line.
"""
from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from datetime import date

SITE_NAME = "VacuaInterval"

# PNG chunk helpers for an invisible text mark in PNG files.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _today() -> str:
    from app import timezone as clock

    return clock.central_date()


def fingerprint(content) -> str:
    if isinstance(content, str):
        data = content.encode("utf-8")
    elif isinstance(content, (bytes, bytearray)):
        data = bytes(content)
    else:
        data = str(content).encode("utf-8")
    today = _today()
    digest = hashlib.sha256(data + SITE_NAME.encode("utf-8") + today.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:22]


def content_fingerprint(content="vacuainterval") -> str:
    return fingerprint(content)


def _chunk(chunk_type: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + chunk_type
        + data
        + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    )


def watermark_png(png_bytes: bytes, mark: str | None = None) -> bytes:
    """Add an invisible text mark to a PNG. Returns the bytes unchanged if not a PNG."""
    if not isinstance(png_bytes, (bytes, bytearray)) or not bytes(png_bytes).startswith(_PNG_SIGNATURE):
        return bytes(png_bytes) if isinstance(png_bytes, (bytes, bytearray)) else png_bytes
    data = bytes(png_bytes)
    # Find IEND and insert a tEXt chunk before it.
    idx = data.rfind(b"IEND")
    if idx < 0:
        return data
    # chunk starts 4 bytes (length) before chunk type
    insert_at = idx - 4
    if insert_at < 8:
        return data
    value = mark if mark is not None else fingerprint(data)
    text = ("Content-Fingerprint\0" + value).encode("latin-1", "replace")
    chunk = _chunk(b"tEXt", text)
    return data[:insert_at] + chunk + data[insert_at:]


def has_watermark_png(png_bytes: bytes) -> bool:
    if not isinstance(png_bytes, (bytes, bytearray)):
        return False
    data = bytes(png_bytes)
    needle = b"Content-Fingerprint"
    return needle in data


def has_fingerprint_text(text: str, expected: str | None = None) -> bool:
    if not isinstance(text, str):
        return False
    if "Content fingerprint:" not in text:
        return False
    if expected is None:
        return True
    return expected in text
