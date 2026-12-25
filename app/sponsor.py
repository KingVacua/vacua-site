"""Sponsor slots: one config file, strict checks and a date window.

The config file holds the two rates and one block for each slot. A slot renders
only when its block is valid, its enabled flag is true, its address is http or
https, and today is between its start and end dates, both days included. Any
missing, empty or invalid value returns nothing at all.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "data" / "site_sponsor.json"
SLOTS = ("header", "footer")
MAX_NAME = 80
MAX_LINE = 160
MAX_URL = 500
MAX_RATE = 40


def _clean_text(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if not text or len(text) > limit:
        return ""
    if any(ord(char) < 32 or char == "\x7f" for char in text):
        return ""
    return text


def valid_url(value) -> bool:
    """Return True only for a plain http or https address with a host."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or len(text) > MAX_URL:
        return False
    if any(char.isspace() or ord(char) < 32 or char == "\x7f" for char in text):
        return False
    try:
        parts = urlsplit(text)
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    if not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return True


def _parse_date(value) -> date | None:
    if not isinstance(value, str):
        return None
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return None
    digits = value[:4] + value[5:7] + value[8:]
    if not digits.isdigit():
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def load(path=None) -> dict:
    """Read the config file. Return {} for any missing or broken file."""
    target = Path(path) if path is not None else CONFIG_PATH
    try:
        raw = target.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def slot(name: str, today: date | None = None, path=None, config=None) -> dict | None:
    """Return the sponsor for one slot today, or None when it must not show."""
    if name not in SLOTS:
        return None
    data = load(path) if config is None else config
    if not isinstance(data, dict):
        return None
    slots = data.get("slots")
    if not isinstance(slots, dict):
        return None
    block = slots.get(name)
    if not isinstance(block, dict):
        return None
    if block.get("enabled") is not True:
        return None
    sponsor_name = _clean_text(block.get("name"), MAX_NAME)
    line = _clean_text(block.get("line"), MAX_LINE)
    url = block.get("url")
    if not sponsor_name or not line or not valid_url(url):
        return None
    start = _parse_date(block.get("start"))
    end = _parse_date(block.get("end"))
    if start is None or end is None or end < start:
        return None
    day = today if isinstance(today, date) else date.today()
    if not (start <= day <= end):
        return None
    return {
        "slot": name,
        "name": sponsor_name,
        "url": url.strip(),
        "line": line,
    }


def rates(path=None) -> dict:
    """Return the rate text for each slot, or {} when the config is not valid."""
    data = load(path)
    table = data.get("rates")
    if not isinstance(table, dict):
        return {}
    found = {}
    for name in SLOTS:
        text = _clean_text(table.get(name), MAX_RATE)
        if text:
            found[name] = text
    return found
