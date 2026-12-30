"""Request time log.

Every HTTP request writes one line with the Central timestamp, the UTC value,
the path and the status. No secret, email body or token is written.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app import timezone as clock

_ENV_NAMES = (
    "VACUA_REQUEST_LOG",
    "VACUA_REQUEST_LOG_PATH",
    "VACUA_LOG_PATH",
    "VACUA_LOG_DESTINATION",
    "VACUA_REQUEST_LOG_DEST",
)


def destination() -> str:
    for name in _ENV_NAMES:
        value = os.environ.get(name)
        if value is not None and str(value).strip() != "":
            return str(value).strip()
    return "stderr"


def _stream():
    name = destination().lower()
    if name in ("stdout", "std", "-"):
        return sys.stdout
    if name in ("stderr",):
        return sys.stderr
    return None


def _write_line(line: str) -> None:
    path = destination()
    if path.lower() in ("stdout", "std", "-"):
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        return
    if path.lower() == "stderr":
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()


def format_line(method: str, path: str, status: int, now=None) -> str:
    utc = clock.now_utc() if now is None else clock.to_utc(now)
    central = utc.astimezone(clock.CENTRAL_TZ)
    return "%s (Central) | %s (UTC) | %s %s | %d" % (
        central.isoformat(),
        utc.isoformat().replace("+00:00", "Z"),
        method,
        path,
        status,
    )


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        try:
            line = format_line(
                request.method,
                request.url.path,
                getattr(response, "status_code", 0),
            )
            _write_line(line)
        except Exception:
            pass
        return response
