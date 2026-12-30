"""Guard rails for public requests.

This module is the one place for request limiting, body caps, field
validation and output escaping.  Other code imports it instead of
reimplementing these checks.
"""

from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import xml.sax.saxutils as _xml
from collections import defaultdict
from typing import Any, Callable, Mapping, Optional

try:
    from jinja2.utils import htmlsafe_json_dumps as _htmlsafe_json_dumps
except Exception:  # pragma: no cover - jinja2 is required by the app
    _htmlsafe_json_dumps = None


# ---------------------------------------------------------------------------
# Guard rail defaults.  Change these numbers here.
# ---------------------------------------------------------------------------
REQUESTS_PER_IP_PER_WINDOW = 60
REQUESTS_GLOBAL_PER_WINDOW = 600
GUARD_WINDOW_SECONDS = 60

DEFAULT_ROUTE_LIMIT = 30
DEFAULT_ROUTE_WINDOW_SECONDS = 60

# Hard ceiling for any request body, checked before the body is read.
HARD_BODY_LIMIT_BYTES = 1024 * 1024
DEFAULT_BODY_LIMIT_BYTES = 65536

# Field limits.
EMAIL_MAX_LENGTH = 254
NAME_MAX_LENGTH = 100
REPOSITORY_MAX_LENGTH = 300
NOTE_MAX_LENGTH = 500
SOURCE_MAX_LENGTH = 100
FOUND_MAX_LENGTH = 80

# Allow lists.
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9 .,'&()\-/]{1,100}$")
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9._/\-]{1,300}$")
_SOURCE_RE = re.compile(r"^[A-Za-z0-9 .,'&()\-/]{1,100}$")
_FOUND_RE = re.compile(r"^[A-Za-z0-9 .,'&()\-/]{1,80}$")
_PLAN_VALUES = frozenset({"monthly", "one_time", "pack", "hard_problem"})
_PERSON_ANSWERS = frozenset({"yes", "on", "true", "blue"})
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")

_lock = threading.Lock()
_ip_windows: dict[tuple[str, str, int], list[float]] = defaultdict(list)
_global_windows: dict[tuple[str, int], list[float]] = defaultdict(list)
_route_limits: dict[str, int] = {}


def reset() -> None:
    """Clear all in-memory counters.  Called on startup and in tests."""
    with _lock:
        _ip_windows.clear()
        _global_windows.clear()


def _window_start(now: float, window: int) -> int:
    return int(now // window) * window


def _prune(timestamps: list[float], cutoff: float) -> list[float]:
    return [stamp for stamp in timestamps if stamp > cutoff]


def check_rate_limit(
    route: str,
    client: str,
    *,
    limit: int | None = None,
    window: int | None = None,
    global_limit: int | None = None,
) -> tuple[bool, int]:
    """Return ``(allowed, retry_after_seconds)`` for one request."""
    route = str(route or "default")
    client = str(client or "unknown")
    if limit is None:
        limit = _route_limits.get(route, DEFAULT_ROUTE_LIMIT)
    if window is None:
        window = DEFAULT_ROUTE_WINDOW_SECONDS
    if global_limit is None:
        global_limit = REQUESTS_GLOBAL_PER_WINDOW
    if limit <= 0 or window <= 0 or global_limit <= 0:
        return False, window

    now = time.time()
    start = _window_start(now, window)
    ip_key = (route, client, start)
    global_key = (route, start)
    retry_after = max(1, window - int(now - start))

    with _lock:
        ip_hits = _prune(_ip_windows[ip_key], start - 1)
        global_hits = _prune(_global_windows[global_key], start - 1)
        if len(ip_hits) >= limit:
            _ip_windows[ip_key] = ip_hits
            return False, retry_after
        if len(global_hits) >= global_limit:
            _global_windows[global_key] = global_hits
            return False, retry_after
        ip_hits.append(now)
        global_hits.append(now)
        _ip_windows[ip_key] = ip_hits
        _global_windows[global_key] = global_hits
    return True, 0


def set_route_limit(route: str, limit: int) -> None:
    _route_limits[str(route)] = int(limit)


def client_address(scope_or_request: Any) -> str:
    """Best-effort client address from a scope or request."""
    scope = getattr(scope_or_request, "scope", scope_or_request)
    if not isinstance(scope, Mapping):
        return "unknown"
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client:
        return str(client[0])
    headers = scope.get("headers", [])
    try:
        from app import security as _security

        return _security.client_address(scope)
    except Exception:
        return "unknown"


def _header_value(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    if isinstance(headers, Mapping):
        for key, value in headers.items():
            if str(key).lower() == name.lower():
                return str(value)
        return None
    try:
        for key, value in headers:
            if bytes(key).decode("latin1").lower() == name.lower() if isinstance(key, (bytes, bytearray)) else str(key).lower() == name.lower():
                return value.decode("latin1") if isinstance(value, (bytes, bytearray)) else str(value)
    except Exception:
        return None
    return None


def body_too_large(headers: Any, max_bytes: int | None = None) -> bool:
    """True when a declared Content-Length exceeds the cap."""
    if max_bytes is None:
        max_bytes = DEFAULT_BODY_LIMIT_BYTES
    value = _header_value(headers, "content-length")
    if value is None:
        return False
    try:
        declared = int(str(value).strip())
    except (TypeError, ValueError):
        return False
    return declared > max_bytes


def hard_body_too_large(headers: Any) -> bool:
    return body_too_large(headers, HARD_BODY_LIMIT_BYTES)


# ---------------------------------------------------------------------------
# Validation helpers: one per field, explicit allow lists and length limits.
# ---------------------------------------------------------------------------
def _as_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value


def validate_email(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip().lower()
    if not text or len(text) > EMAIL_MAX_LENGTH:
        return None
    if not _EMAIL_RE.fullmatch(text):
        return None
    return text


def validate_name(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip()
    if not text or len(text) > NAME_MAX_LENGTH:
        return None
    if not _NAME_RE.fullmatch(text):
        return None
    return text


def validate_repository(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip()
    if not text or len(text) > REPOSITORY_MAX_LENGTH:
        return None
    if not _REPOSITORY_RE.fullmatch(text):
        return None
    return text


def validate_note(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip()
    if len(text) > NOTE_MAX_LENGTH:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        return None
    return text


def validate_source(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip() or "landing"
    if len(text) > SOURCE_MAX_LENGTH:
        return None
    if not _SOURCE_RE.fullmatch(text):
        return None
    return text


def validate_found_via(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip()
    if not text:
        return ""
    if len(text) > FOUND_MAX_LENGTH:
        return None
    if not _FOUND_RE.fullmatch(text):
        return None
    return text


def validate_age(value: Any) -> int | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip()
    if not text:
        return 0
    if not text.isascii() or not text.isdigit() or len(text) > 3:
        return None
    number = int(text)
    if number < 1 or number > 120:
        return None
    return number


def validate_plan(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip().lower()
    if text not in _PLAN_VALUES:
        return None
    return text


def validate_person_check(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    text = text.strip().lower()
    if text not in _PERSON_ANSWERS:
        return None
    return text


def validate_form_token(value: Any) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    if not text or len(text) > 4096 or not _TOKEN_RE.fullmatch(text):
        return None
    return text


def validate_token(value: Any) -> str | None:
    return validate_form_token(value)


def validate_text(value: Any, max_length: int = 500) -> str | None:
    text = _as_str(value)
    if text is None:
        return None
    if len(text) > max_length:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        return None
    return text


# Aliases used by callers and tests.
is_valid_email = lambda value: validate_email(value) is not None
is_valid_name = lambda value: validate_name(value) is not None
is_valid_repository = lambda value: validate_repository(value) is not None


# ---------------------------------------------------------------------------
# Output escaping.
# ---------------------------------------------------------------------------
def escape_html(value: Any) -> str:
    return html.escape(str(value), quote=True)


def escape_attr(value: Any) -> str:
    return escape_html(value)


def escape_meta(value: Any) -> str:
    return escape_html(value)


def escape_title(value: Any) -> str:
    return escape_html(value)


def escape_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def escape_jsonld(value: Any) -> str:
    if _htmlsafe_json_dumps is not None:
        return _htmlsafe_json_dumps(value, separators=(",", ":"))
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def escape_sitemap(value: Any) -> str:
    return _xml.escape(str(value), {"'": "&apos;", '"': "&quot;"})


def escape_email(value: Any) -> str:
    return escape_html(value)


html_escape = escape_html
json_escape = escape_json
meta_escape = escape_meta
title_escape = escape_title
sitemap_escape = escape_sitemap
email_escape = escape_email


# ---------------------------------------------------------------------------
# Reusable limiter object.
# ---------------------------------------------------------------------------
class Limiter:
    def __init__(
        self,
        ip_limit: int = REQUESTS_PER_IP_PER_WINDOW,
        global_limit: int = REQUESTS_GLOBAL_PER_WINDOW,
        window: int = GUARD_WINDOW_SECONDS,
    ) -> None:
        self.ip_limit = int(ip_limit)
        self.global_limit = int(global_limit)
        self.window = int(window)

    def allow(
        self,
        key: str,
        route: str = "default",
        limit: int | None = None,
        window: int | None = None,
        global_limit: int | None = None,
    ) -> bool:
        allowed, _ = check_rate_limit(
            route,
            key,
            limit=limit if limit is not None else self.ip_limit,
            window=window if window is not None else self.window,
            global_limit=global_limit if global_limit is not None else self.global_limit,
        )
        return allowed

    def check(
        self,
        scope_or_request: Any,
        route: str | None = None,
        limit: int | None = None,
        window: int | None = None,
        body_limit: int | None = None,
        headers: Any = None,
    ) -> Any:
        """Return None when allowed, otherwise a response object."""
        scope = getattr(scope_or_request, "scope", scope_or_request)
        if route is None:
            route = str(scope.get("path", "default")) if isinstance(scope, Mapping) else "default"
        ip = client_address(scope)
        allowed, retry = check_rate_limit(
            route,
            ip,
            limit=limit if limit is not None else self.ip_limit,
            window=window if window is not None else self.window,
            global_limit=self.global_limit,
        )
        if not allowed:
            try:
                from starlette.responses import PlainTextResponse

                return PlainTextResponse("Too many requests", status_code=429, headers={"Retry-After": str(retry)})
            except Exception:
                return (429, retry)
        if headers is not None and body_limit is not None and body_too_large(headers, body_limit):
            try:
                from starlette.responses import PlainTextResponse

                return PlainTextResponse("Request too large", status_code=413)
            except Exception:
                return (413, None)
        return None


Guard = Limiter
RateLimiter = Limiter


_default_limiter = Limiter()


def allow(key: str, route: str = "default", **kwargs: Any) -> bool:
    return _default_limiter.allow(key, route, **kwargs)


def check(scope_or_request: Any, *args: Any, **kwargs: Any) -> Any:
    return _default_limiter.check(scope_or_request, *args, **kwargs)


def limit(*args: Any, **kwargs: Any) -> Any:
    return check(*args, **kwargs)


def guard(scope_or_request: Any, *args: Any, **kwargs: Any) -> Any:
    return check(scope_or_request, *args, **kwargs)


def rate_limit(*args: Any, **kwargs: Any) -> Any:
    return check_rate_limit(*args, **kwargs)


__all__ = [
    "Limiter",
    "Guard",
    "RateLimiter",
    "reset",
    "check_rate_limit",
    "set_route_limit",
    "client_address",
    "body_too_large",
    "hard_body_too_large",
    "validate_email",
    "validate_name",
    "validate_repository",
    "validate_note",
    "validate_source",
    "validate_found_via",
    "validate_age",
    "validate_plan",
    "validate_person_check",
    "validate_form_token",
    "validate_token",
    "validate_text",
    "escape_html",
    "escape_attr",
    "escape_meta",
    "escape_title",
    "escape_json",
    "escape_jsonld",
    "escape_sitemap",
    "escape_email",
    "html_escape",
    "json_escape",
    "meta_escape",
    "title_escape",
    "sitemap_escape",
    "email_escape",
    "allow",
    "check",
    "limit",
    "guard",
    "rate_limit",
    "REQUESTS_PER_IP_PER_WINDOW",
    "REQUESTS_GLOBAL_PER_WINDOW",
    "GUARD_WINDOW_SECONDS",
    "DEFAULT_ROUTE_LIMIT",
    "DEFAULT_ROUTE_WINDOW_SECONDS",
    "HARD_BODY_LIMIT_BYTES",
    "DEFAULT_BODY_LIMIT_BYTES",
]
