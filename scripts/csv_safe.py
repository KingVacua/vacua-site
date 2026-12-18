"""Shared CSV safety helpers for the private export scripts."""
from __future__ import annotations

import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
STATIC_DIR = APP_DIR / "static"
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value) -> str:
    """Return one CSV cell safe for a spreadsheet.

    Control characters are removed except for a newline, which keeps notes
    readable. The CR in a CRLF newline stays with its newline. A leading
    formula trigger gets one single quote, even when the trigger was a tab or
    carriage return that cleaning removes.
    """
    text = "" if value is None else str(value)
    guarded = text.startswith(FORMULA_STARTS)
    kept = []
    for index, char in enumerate(text):
        if char == "\n":
            kept.append(char)
        elif char == "\r" and index + 1 < len(text) and text[index + 1] == "\n":
            kept.append(char)
        elif unicodedata.category(char) != "Cc":
            kept.append(char)
    cleaned = "".join(kept)
    if cleaned.startswith(FORMULA_STARTS):
        guarded = True
    return ("'" + cleaned) if guarded else cleaned


def public_path_refusal(target: Path) -> str:
    """Return one plain refusal when target is inside app/ or app/static/."""
    if target == STATIC_DIR or target.is_relative_to(STATIC_DIR):
        return "Refused: the output path is inside the public static folder."
    if target == APP_DIR or target.is_relative_to(APP_DIR):
        return "Refused: the output path is inside app/."
    return ""
