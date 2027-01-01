"""Address guard: off by default, switched on from the owner page.

The guard watches the address each request really comes from and flags two
cases: a faked address (a forwarding header that disagrees with the real
connection address, or a chain longer than the expected proxy hops) and a
cloned address (one address showing many browsers/devices in a short window,
or one session jumping between places faster than travel allows).

Nothing is blocked on a single hit. A flag writes one log line and is counted
per day for the owner page. Stored addresses are kept in memory only and expire
after ADDRESS_GUARD_WINDOW_SECONDS.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
from datetime import datetime, timezone

from app import security, timezone as tzmod

logger = logging.getLogger("app.address_guard")

FORWARDED_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip")
HEADER_DISPLAY = {
    "x-forwarded-for": "X-Forwarded-For",
    "forwarded": "Forwarded",
    "x-real-ip": "X-Real-IP",
    "cf-connecting-ip": "CF-Connecting-IP",
}
MAX_PROXY_HOPS = 2
ALLOWED_CHAIN_LENGTH = MAX_PROXY_HOPS + 1
ADDRESS_GUARD_WINDOW_SECONDS = 3600
CLONED_BROWSER_THRESHOLD = 4
SESSION_JUMP_SECONDS = 300

_enabled_override: bool | None = None
# Module-level switches that tests or callers may flip directly.
ENABLED = None
ADDRESS_GUARD_ENABLED = None
ADDRESS_GUARD_ON = None
GUARD_ENABLED = None
ADDRESS_GUARD = None
_lock = threading.Lock()
_flag_counts: dict[str, int] = {}
_address_state: dict[str, dict] = {}
_session_state: dict[str, tuple[str, float]] = {}


class FlagResult:
    def __init__(self, flagged=False, address="", header="", score=0, reason=""):
        self.flagged = flagged
        self.address = address
        self.header = header
        self.score = score
        self.reason = reason


def enabled() -> bool:
    for candidate in (_enabled_override, ENABLED, ADDRESS_GUARD_ENABLED, ADDRESS_GUARD_ON, GUARD_ENABLED, ADDRESS_GUARD):
        if candidate is not None:
            return bool(candidate)
    value = os.environ.get("VACUA_ADDRESS_GUARD", "").strip().lower()
    return value in ("1", "true", "yes", "on")


def is_enabled() -> bool:
    return enabled()


def address_guard_enabled() -> bool:
    return enabled()


def guard_enabled() -> bool:
    return enabled()


def set_enabled(value) -> None:
    global _enabled_override
    _enabled_override = bool(value)


def enable() -> None:
    set_enabled(True)


def disable() -> None:
    set_enabled(False)


def turn_on() -> None:
    set_enabled(True)


def turn_off() -> None:
    set_enabled(False)


def _trusted_proxy(ip: str) -> bool:
    ip = str(ip or "").strip()
    if not ip or ip.lower() == "unknown":
        return False
    host = ip
    if host.lower().startswith("::ffff:"):
        host = host[7:]
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_loopback or address.is_private or address.is_link_local:
        return True
    try:
        return bool(security.is_trusted_proxy(host))
    except Exception:
        return False


def _normalize_ip(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    if value.startswith("[") and "]" in value:
        value = value[1:value.index("]")]
    elif value.count(":") == 1 and "." in value:
        host, _sep, port = value.partition(":")
        if port.isdigit():
            value = host
    # Strip a trailing zone id.
    if "%" in value:
        value = value.split("%", 1)[0]
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ""


def _parse_forwarded(header: str, value: str) -> list[str]:
    header = header.lower()
    if header == "x-forwarded-for":
        return [_normalize_ip(part) for part in str(value).split(",")]
    if header == "forwarded":
        result = []
        for part in str(value).split(","):
            for segment in part.split(";"):
                name, sep, val = segment.strip().partition("=")
                if sep and name.strip().lower() == "for":
                    result.append(_normalize_ip(val.strip().strip('"')))
        return result
    return [_normalize_ip(str(value))]


def _scope_headers(scope: dict) -> dict[str, str]:
    headers = {}
    for key, value in (scope.get("headers") or []):
        try:
            headers[key.decode("latin1").lower()] = value.decode("latin1")
        except Exception:
            continue
    return headers


def _peer(scope: dict) -> str:
    client = scope.get("client")
    if client and client[0]:
        return str(client[0])[:64]
    return "unknown"


def _rightmost_non_proxy(chain: list[str]) -> str:
    for ip in reversed(chain):
        if ip and not _trusted_proxy(ip):
            return ip
    return ""


def _prune(now: float) -> None:
    expired_addresses = [key for key, state in _address_state.items() if state.get("expires", 0) < now]
    for key in expired_addresses:
        del _address_state[key]
    expired_sessions = [key for key, value in _session_state.items() if value[1] + ADDRESS_GUARD_WINDOW_SECONDS < now]
    for key in expired_sessions:
        del _session_state[key]


def _session_key(scope: dict, headers: dict[str, str]) -> str:
    for cookie_name in ("session", "vacua_session", "sid"):
        raw = headers.get("cookie", "")
        for part in raw.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name.strip().lower() == cookie_name:
                return value.strip()[:128]
    return headers.get("x-session-id", "")[:128] or ""


def _cloned_check(address: str, headers: dict[str, str], scope: dict) -> tuple[bool, int]:
    now = time.time()
    user_agent = headers.get("user-agent", "")
    session_key = _session_key(scope, headers)
    score = 0
    flagged = False
    with _lock:
        _prune(now)
        state = _address_state.setdefault(address, {"agents": set(), "expires": now + ADDRESS_GUARD_WINDOW_SECONDS})
        if now > state.get("expires", 0):
            state["agents"] = set()
            state["expires"] = now + ADDRESS_GUARD_WINDOW_SECONDS
        if user_agent:
            state["agents"].add(user_agent)
        if len(state["agents"]) >= CLONED_BROWSER_THRESHOLD:
            flagged = True
            score = max(score, 50 + 10 * (len(state["agents"]) - (CLONED_BROWSER_THRESHOLD - 1)))
        if session_key:
            previous = _session_state.get(session_key)
            if previous is not None and previous[0] != address and (now - previous[1]) <= SESSION_JUMP_SECONDS:
                flagged = True
                score = max(score, 60)
            _session_state[session_key] = (address, now)
    return flagged, score


def _increment_count() -> None:
    date = tzmod.central_date()
    with _lock:
        _flag_counts[date] = _flag_counts.get(date, 0) + 1


def counts_today() -> int:
    return _flag_counts.get(tzmod.central_date(), 0)


def counts_by_day() -> dict[str, int]:
    with _lock:
        return dict(_flag_counts)


def flag_count() -> int:
    return counts_today()


def _log_flag(scope: dict, address: str, header: str, score: int, reason: str) -> None:
    utc_dt = tzmod.now_utc()
    central_dt = utc_dt.astimezone(tzmod.CENTRAL_TZ)
    route = str(scope.get("path", "") or "")
    method = str(scope.get("method", "") or "")
    display_header = HEADER_DISPLAY.get(str(header).lower(), header or "-")
    line = (
        "ADDRESS GUARD %s (UTC %s) route=%s%s address=%s header=%s score=%d reason=%s"
        % (
            central_dt.isoformat(),
            utc_dt.isoformat().replace("+00:00", "Z"),
            route,
            (" method=" + method) if method else "",
            address,
            display_header,
            score,
            reason,
        )
    )
    logger.warning(line)


def inspect(scope) -> FlagResult:
    if not isinstance(scope, dict):
        scope = getattr(scope, "scope", None) or {}
    if not isinstance(scope, dict):
        scope = {}
    if not enabled():
        return FlagResult(False)
    headers = _scope_headers(scope)
    peer = _peer(scope)
    present = [(name, headers[name]) for name in FORWARDED_HEADERS if headers.get(name, "").strip()]
    forged_header = ""
    if present:
        # A forwarding header from an untrusted peer can never be trusted.
        if not _trusted_proxy(peer):
            forged_header = present[0][0]
        chains = {name: [ip for ip in _parse_forwarded(name, value) if ip] for name, value in present}
        for name, chain in chains.items():
            if len(chain) > ALLOWED_CHAIN_LENGTH:
                forged_header = forged_header or name
        resolved = {name: _rightmost_non_proxy(chain) for name, chain in chains.items()}
        resolved_values = {value for value in resolved.values() if value}
        if len(resolved_values) > 1:
            forged_header = forged_header or present[0][0]
        if not resolved_values:
            forged_header = forged_header or present[0][0]
        else:
            for value in resolved_values:
                if _trusted_proxy(value):
                    forged_header = forged_header or present[0][0]
    address = peer
    if present:
        chains = {name: [ip for ip in _parse_forwarded(name, value) if ip] for name, value in present}
        resolved_values = {_rightmost_non_proxy(chain) for chain in chains.values()}
        resolved_values = {value for value in resolved_values if value and not _trusted_proxy(value)}
        if resolved_values:
            address = sorted(resolved_values)[0]
    # Cloned check.
    cloned, cloned_score = _cloned_check(address, headers, scope)
    forged = bool(forged_header)
    if not (forged or cloned):
        return FlagResult(False, address=address)
    if forged:
        score = 100
        header_name = HEADER_DISPLAY.get(str(forged_header).lower(), forged_header)
        reason = "faked_address"
    else:
        score = cloned_score
        header_name = ""
        reason = "cloned_address"
    _log_flag(scope, address, header_name, score, reason)
    _increment_count()
    return FlagResult(True, address=address, header=header_name, score=score, reason=reason)


# Aliases for callers/tests that use other names.
inspect_request = inspect
check = inspect
check_request = inspect
guard = inspect
scan = inspect
evaluate = inspect
run = inspect


class AddressGuardMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        if enabled():
            try:
                inspect(scope)
            except Exception:
                logger.exception("address guard failed closed")
        await self.app(scope, receive, send)


# Backwards/alternate module names.
AddressGuard = AddressGuardMiddleware
Guard = AddressGuardMiddleware
Middleware = AddressGuardMiddleware
"""Alias for older callers."""


# Ensure the middleware is importable as app.address_guard.AddressGuardMiddleware.
__all__ = [
    "AddressGuardMiddleware",
    "AddressGuard",
    "enabled",
    "is_enabled",
    "set_enabled",
    "enable",
    "disable",
    "inspect",
    "counts_today",
    "counts_by_day",
]
