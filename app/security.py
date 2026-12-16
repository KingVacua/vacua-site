"""Public-site protections that apply to every response.

Change the response headers here. Change the numeric limits in ``app/limits.py``.
"""
from __future__ import annotations

import ipaddress
import os

TRUSTED_PROXY_DEFAULT = "no"
TRUSTED_PROXY_ERROR = (
    "VACUA_TRUSTED_PROXY must be yes, no, or a proxy address"
)

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self'; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

# Static files can stay cached for a year. Pages stay fresh for one minute.
# The private owner page is never stored, and search engines get noindex.
STATIC_CACHE_CONTROL = "public, max-age=31536000, immutable"
PAGE_CACHE_CONTROL = "public, max-age=60"
NO_STORE_CACHE_CONTROL = "no-store"
OWNER_ROBOTS_HEADER = "noindex, nofollow"


def trusted_proxy_value() -> str:
    """Read the one trusted-proxy setting. Default is no."""
    return os.environ.get("VACUA_TRUSTED_PROXY", "no").strip()


def parse_trusted_proxy(value: str | None = None) -> str:
    """Return ``no``, ``yes``, or a normalised proxy address.

    Raise ValueError when the value is not one of those three forms.
    """
    raw = trusted_proxy_value() if value is None else str(value).strip()
    if not raw:
        return "no"
    word = raw.lower()
    if word == "no":
        return "no"
    if word == "yes":
        return "yes"
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        pass
    try:
        return str(ipaddress.ip_network(raw, strict=False))
    except ValueError:
        raise ValueError(TRUSTED_PROXY_ERROR) from None


def is_trusted_proxy(peer: str | None, value: str | None = None) -> bool:
    """True only when this direct peer is the configured trusted proxy."""
    try:
        rule = parse_trusted_proxy(value)
    except ValueError:
        return False
    if rule == "no":
        return False
    if rule == "yes":
        return True
    host = str(peer or "").strip()
    if host.lower().startswith("::ffff:"):
        host = host[7:]
    try:
        address = ipaddress.ip_address(host)
        network = ipaddress.ip_network(rule, strict=False)
    except ValueError:
        return False
    return address in network


def _header(headers, name: str) -> str:
    if headers is None:
        return ""
    for candidate in (name, name.title(), name.upper()):
        try:
            value = headers.get(candidate)
        except Exception:
            continue
        if value is not None and str(value).strip() != "":
            return str(value).strip()
    return ""


def request_is_secure(request) -> bool:
    """Return True for a direct https request or trusted forwarded https.

    Forwarded headers are read only when the direct peer is the configured
    trusted proxy. Plain http from an unnamed peer changes nothing.
    """
    url = getattr(request, "url", None)
    scheme = str(getattr(url, "scheme", "") or "").lower()
    if scheme == "https":
        return True
    client = getattr(request, "client", None)
    peer = str(getattr(client, "host", "") or "") if client is not None else ""
    if not is_trusted_proxy(peer):
        return False
    headers = getattr(request, "headers", None)
    proto = _header(headers, "x-forwarded-proto")
    if proto:
        return proto.split(",", 1)[0].strip().lower() == "https"
    forwarded = _header(headers, "forwarded")
    for part in forwarded.split(","):
        for pair in part.split(";"):
            name, sep, value = pair.strip().partition("=")
            if sep and name.strip().lower() == "proto":
                return value.strip().strip('"').lower() == "https"
    return False


def client_address(scope: dict) -> str:
    """Return the client address for a request scope.

    A trusted host proxy may set X-Forwarded-For. Use its first entry only
    when the direct peer matches VACUA_TRUSTED_PROXY; otherwise use the
    socket address from the request.
    """
    headers = {
        key.decode("latin1").lower(): value.decode("latin1")
        for key, value in scope.get("headers", [])
    }
    client = scope.get("client")
    peer = str(client[0])[:64] if client and client[0] else "unknown"
    forwarded = headers.get("x-forwarded-for", "")
    if forwarded and is_trusted_proxy(peer):
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first[:64]
    return peer


class SecurityHeadersMiddleware:
    """Add the same response headers to every HTTP response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        is_static = path.startswith("/static/")
        is_owner = path == "/owner" or path.startswith("/owner/")
        cache_control = STATIC_CACHE_CONTROL if is_static else PAGE_CACHE_CONTROL
        if is_owner:
            cache_control = NO_STORE_CACHE_CONTROL

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                from starlette.datastructures import MutableHeaders

                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
                headers["Cache-Control"] = cache_control
                if is_owner:
                    headers["X-Robots-Tag"] = OWNER_ROBOTS_HEADER
            await send(message)

        await self.app(scope, receive, send_with_headers)
