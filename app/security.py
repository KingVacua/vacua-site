"""Public-site protections that apply to every response.

Change the response headers here. Change the numeric limits in ``app/limits.py``.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import secrets

logger = logging.getLogger(__name__)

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

ADSENSE_SCRIPT_SRC = "https://pagead2.googlesyndication.com"
ADSENSE_IMG_SRC = "https://pagead2.googlesyndication.com https://googleads.g.doubleclick.net"
ADSENSE_CONNECT_SRC = "https://pagead2.googlesyndication.com https://ep1.adtrafficquality.google"
ADSENSE_FRAME_SRC = "https://googleads.g.doubleclick.net https://tpc.googlesyndication.com"


def content_security_policy(nonce=None, ads=False):
    if ads:
        policy = (
            "default-src 'self'; "
            "script-src 'self' " + ("'nonce-%s' " % nonce if nonce else "") + ADSENSE_SCRIPT_SRC + "; "
            "style-src 'self' " + ("'nonce-%s'; " % nonce if nonce else "; ") +
            "img-src 'self' " + ADSENSE_IMG_SRC + "; "
            "font-src 'self'; "
            "connect-src 'self' " + ADSENSE_CONNECT_SRC + "; "
            "frame-src " + ADSENSE_FRAME_SRC + "; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
    else:
        policy = CONTENT_SECURITY_POLICY
        if nonce:
            policy = policy.replace("script-src 'self';", "script-src 'self' 'nonce-%s';" % nonce, 1)
            policy = policy.replace("style-src 'self';", "style-src 'self' 'nonce-%s';" % nonce, 1)
    return policy

# The Godot web export needs WebAssembly compilation and its own external
# bootstrap files. It never gets inline scripts, inline styles, eval or remote
# sources. This policy applies only under /game/play/ when an export is ready.
GAME_WEB_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval'; "
    "style-src 'self'; "
    "img-src 'self' blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)
GAME_WEB_CACHE_CONTROL = "public, max-age=60"
GAME_WEB_ASSET_CACHE_CONTROL = "public, max-age=3600"
GAME_WEB_ASSET_SUFFIXES = (
    ".wasm",
    ".pck",
    ".js",
    ".css",
    ".png",
    ".svg",
    ".ico",
    ".webp",
    ".ogg",
    ".mp3",
    ".wav",
)
GAME_WEB_PATH = "/game/play"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=(), "
        "accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()"
    ),
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Permitted-Cross-Domain-Policies": "none",
}

# HSTS is added only for a direct https request or an https request trusted
# through the configured proxy. Plain http answers never carry it.
STRICT_TRANSPORT_SECURITY = "max-age=31536000; includeSubDomains"

# Static files can stay cached for a year. Public information pages stay fresh
# for one minute. Owner, form, token and form-response paths are never stored.
STATIC_CACHE_CONTROL = "public, max-age=31536000, immutable"
PAGE_CACHE_CONTROL = "public, max-age=60"
NO_STORE_CACHE_CONTROL = "no-store"
NO_CACHE_PRAGMA = "no-cache"
NO_STORE_PATHS = frozenset(
    {
        "/",
        "/services",
        "/join",
        "/services/request",
        "/leave",
        "/confirm",
        "/healthz",
    }
)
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


def _forwarded_proto_https(headers) -> bool:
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


def _scope_headers(scope: dict) -> dict[str, str]:
    return {
        key.decode("latin1").lower(): value.decode("latin1")
        for key, value in scope.get("headers", [])
    }


def scope_is_secure(scope: dict) -> bool:
    """Return True for a direct https scope or trusted forwarded https.

    Forwarded headers are read only when the direct peer is the configured
    trusted proxy. Plain http from an unnamed peer changes nothing.
    """
    scheme = str(scope.get("scheme", "") or "").lower()
    if scheme == "https":
        return True
    client = scope.get("client")
    peer = str(client[0] or "") if client else ""
    if not is_trusted_proxy(peer):
        return False
    return _forwarded_proto_https(_scope_headers(scope))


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
    return _forwarded_proto_https(getattr(request, "headers", None))


def _forwarded_ip(value: str) -> str:
    """Return the first forwarded entry when it is one valid IP address."""
    if not isinstance(value, str) or not value:
        return ""
    first = value.split(",", 1)[0].strip()
    if not first:
        return ""
    if first.startswith("[") and "]" in first:
        first = first[1 : first.index("]")]
    elif first.count(":") == 1 and "." in first:
        host, _sep, port = first.partition(":")
        if port.isdigit():
            first = host
    try:
        return str(ipaddress.ip_address(first))
    except ValueError:
        return ""


def client_address(scope: dict) -> str:
    """Return the client address for a request scope.

    A trusted host proxy may set X-Forwarded-For. Use its first entry only
    when the direct peer matches VACUA_TRUSTED_PROXY and the entry is one IP
    address; otherwise use the socket address from the request.
    """
    headers = {
        key.decode("latin1").lower(): value.decode("latin1")
        for key, value in scope.get("headers", [])
    }
    client = scope.get("client")
    peer = str(client[0])[:64] if client and client[0] else "unknown"
    forwarded = headers.get("x-forwarded-for", "")
    if forwarded and is_trusted_proxy(peer):
        forwarded_ip = _forwarded_ip(forwarded)
        if forwarded_ip:
            return forwarded_ip[:64]
    return peer


class SecurityHeadersMiddleware:
    """Add the same response headers to every HTTP response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", "") or "")
        is_static = path.startswith("/static/")
        is_owner = path == "/owner" or path.startswith("/owner/")
        is_status = path == "/status" or path.startswith("/status/")
        is_token = path.startswith("/job") or path.startswith("/api/job")
        is_payment = path.startswith("/invoice") or path.startswith("/payment")
        is_game_web_path = path == GAME_WEB_PATH or path.startswith(GAME_WEB_PATH + "/")
        is_ad_page = (
            path == "/fix" or path.startswith("/fix/") or path.startswith("/fixes")
            or path == "/guides" or path.startswith("/guides/")
            or path == "/checks" or path.startswith("/checks/")
        )
        game_web_ready = False
        if is_game_web_path:
            from app import game_web

            game_web_ready = game_web.export_ready()
        secure = scope_is_secure(scope)
        nonce = secrets.token_urlsafe(16)
        try:
            scope.setdefault("state", {})["csp_nonce"] = nonce
        except Exception:
            pass
        response_started = False

        async def send_with_headers(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                from starlette.datastructures import MutableHeaders

                raw_headers = list(message.get("headers", []))
                has_set_cookie = any(
                    key.lower() == b"set-cookie" for key, _value in raw_headers
                )
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
                if game_web_ready:
                    headers["Content-Security-Policy"] = GAME_WEB_CONTENT_SECURITY_POLICY
                else:
                    headers["Content-Security-Policy"] = content_security_policy(nonce, ads=is_ad_page)
                if (
                    is_owner
                    or is_status
                    or is_token
                    or is_payment
                    or has_set_cookie
                    or path in NO_STORE_PATHS
                ):
                    headers["Cache-Control"] = NO_STORE_CACHE_CONTROL
                    headers["Pragma"] = NO_CACHE_PRAGMA
                elif is_static:
                    headers["Cache-Control"] = STATIC_CACHE_CONTROL
                elif game_web_ready:
                    if path.lower().endswith(GAME_WEB_ASSET_SUFFIXES):
                        headers["Cache-Control"] = GAME_WEB_ASSET_CACHE_CONTROL
                    else:
                        headers["Cache-Control"] = GAME_WEB_CACHE_CONTROL
                else:
                    headers["Cache-Control"] = PAGE_CACHE_CONTROL
                if secure:
                    headers["Strict-Transport-Security"] = STRICT_TRANSPORT_SECURITY
                try:
                    from app import watermark as _watermark
                    headers["X-Content-Fingerprint"] = _watermark.content_fingerprint()
                except Exception:
                    pass
                if is_owner or is_status:
                    headers["X-Robots-Tag"] = OWNER_ROBOTS_HEADER
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            if response_started:
                raise
            logger.error("unexpected server error")
            from starlette.responses import PlainTextResponse

            response = PlainTextResponse(
                "Something went wrong. Try again later.", status_code=500
            )
            await response(scope, receive, send_with_headers)
