"""Privacy-safe request signal helpers."""
from __future__ import annotations

import urllib.parse


def referrer_host(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parsed = urllib.parse.urlsplit(value)
        return (parsed.hostname or "").lower()[:253]
    except Exception:
        return ""


def coarse_country(headers: dict) -> str:
    for name in ("cf-ipcountry", "x-country", "x-geo-country", "x-country-code"):
        value = headers.get(name, "")
        if isinstance(value, str) and value.strip():
            code = value.strip().upper()[:2]
            if code.isalpha():
                return code
    return "unknown"


_BOT_TOKENS = (
    "bot", "crawler", "spider", "slurp", "curl", "wget", "python-requests",
    "httpclient", "fetch", "scrapy", "headless", "lighthouse", "uptime",
)


def is_bot(user_agent: str) -> bool:
    text = (user_agent or "").lower()
    return any(token in text for token in _BOT_TOKENS)
PY