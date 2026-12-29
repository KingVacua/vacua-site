"""One clock for the site.

Every timestamp the site writes comes through this module. It uses
America/Chicago (Minneapolis, Central) and keeps the matching UTC value.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc
CENTRAL_TZ = ZoneInfo("America/Chicago")


def now_utc() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def now_central() -> datetime:
    """Return the current time in Central time (America/Chicago)."""
    return now_utc().astimezone(CENTRAL_TZ)


def to_utc(value) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    raise TypeError("expected a datetime")


def to_central(value) -> datetime:
    return to_utc(value).astimezone(CENTRAL_TZ)


def utc_iso(value=None) -> str:
    dt = now_utc() if value is None else to_utc(value)
    return dt.isoformat().replace("+00:00", "Z")


def central_iso(value=None) -> str:
    dt = now_central() if value is None else to_central(value)
    return dt.isoformat()


def central_date(value=None) -> str:
    dt = now_central() if value is None else to_central(value)
    return dt.date().isoformat()


def central_display(value=None) -> str:
    dt = now_central() if value is None else to_central(value)
    return dt.strftime("%B %d, %Y %I:%M %p %Z").strip()


def pair(value=None):
    """Return (utc_datetime, central_datetime) for one moment."""
    dt = now_utc() if value is None else to_utc(value)
    return dt, dt.astimezone(CENTRAL_TZ)


# Aliases for callers that prefer other names.
now = now_utc
utc_now = now_utc
central_now = now_central