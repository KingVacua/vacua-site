#!/usr/bin/env python3
"""One-command smoke check for a live VacuaInterval site.

Usage:
  python scripts/smoke_live.py https://vacua-site.onrender.com
  python scripts/smoke_live.py https://vacua-site.onrender.com --dry-run

The check uses only a safe test address. By default it uses Resend's delivery
test address (delivered+smoke-...@resend.dev), which Resend accepts and does
not send to a real inbox. A reserved address such as smoke+a1b2@example.com
still works with `--email` for local checks without Resend. It posts one
signup, opens the removal link from that signup, and leaves the list clean
again.
"""
from __future__ import annotations

import argparse
import http.client
import os
import re
import secrets
import socket
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(SCRIPTS_DIR),):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from launch_files import BadArguments, PlainArgumentParser

TIMEOUT_SECONDS = 30
BYPASS_TOKEN = ""
MAX_RESPONSE_BYTES = 2_000_000
MAX_URL_LENGTH = 2048
MAX_REQUEST_URL_LENGTH = 4096
MAX_HEALTH_PATH_LENGTH = 512
MAX_EMAIL_LENGTH = 254
MAX_REDIRECTS = 6
RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_SUFFIXES = (".test", ".invalid", ".example")
RESEND_TEST_DOMAIN = "resend.dev"
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
TEST_LOCAL_RE = re.compile(r"^smoke(?:\+[A-Za-z0-9._-]+)?$")
RESEND_TEST_LOCAL_RE = re.compile(r"^delivered\+smoke(?:[._-][A-Za-z0-9._-]+)?$")
LEAVE_LINK_RE = re.compile(
    r'href=["\'](/leave\?token=[A-Za-z0-9_-]+)["\']'
)
LEAVE_LINK_FALLBACK_RE = re.compile(r"(/leave\?token=[A-Za-z0-9_-]+)")
FORM_STARTED_RE = re.compile(
    r'name=["\']form_started["\'][^>]*value=["\']([^"\']+)["\']'
)
PERSON_CHECK_ANSWER = "blue"
FORM_MIN_WAIT_SECONDS = 2.2

STEP_ADDRESS = "Address answers"
STEP_HEALTH = "Health path"
STEP_PAGE = "Signup page"
STEP_SIGNUP = "Test signup"
STEP_LEAVE = "Leave link"
STEP_CONFIRM = "Confirm page"
STEP_NOT_FOUND = "404 page"
STEP_ROBOTS = "Robots file"
STEP_SITEMAP = "Sitemap file"
STEP_WORDS = "Public words"
STEP_HEADERS = "Security headers"

DEFAULT_HEALTH_PATH = "/healthz"
EXPECTED_SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), accelerometer=(), gyroscope=(), magnetometer=(), interest-cohort=()",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "x-permitted-cross-domain-policies": "none",
}


PUBLIC_PATHS = (
    "/",
    "/universe",
    "/novel",
    "/game",
    "/services",
    "/report",
    "/pack",
    "/checks",
    "/checks/github-actions-failures",
    "/services/sample",
    "/sample-report",
    "/sample-work",
    "/faq",
    "/limits",
    "/privacy",
    "/terms",
    "/security",
    "/contact",
    "/fix",
    "/fixes",
    "/music",
    "/fix-log",
    "/sponsor",
    "/pricing",
    "/read",
    "/productions",
    "/productions/submit",
    "/fix/scheduled-workflow-never-runs",
    "/fix/scheduled-workflow-runs-at-wrong-time",
    "/fix/job-works-on-pr-but-fails-on-main",
    "/fix/write-permission-at-top-level",
    "/fix/action-not-pinned-to-full-version",
    "/fix/missing-workflow-permissions",
    "/fix/actions-billing-limit",
    "/fix/duplicate-workflow-runs",
    "/fix/render-deploy-exits",
    "/fix/deploy-health-check-fails",
    "/fix/flaky-timeout",
    "/fix/cache-restore-miss",
    "/fixes/push-to-protected-main",
    "/fixes/concurrency-cancel",
    "/fixes/missing-permission",
    "/fixes/pinned-tool-too-new",
    "/fixes/flaky-network-step",
    "/fixes/cve-strict-audit",
    "/fixes/dead-model-id",
    "/fixes/empty-table-regression",
    "/fixes/one-timeout-in-a-large-suite",
    "/fixes/leftover-node-warning",
    "/guides/scheduled-workflow-fails",
    "/guides/unused-workflow-permissions",
    "/guides/workflow-concurrency",
    "/guides/workflow-queued-billing",
    "/guides",
)


class StepFailed(Exception):
    """One step failed; the message is a plain reason for the user."""


def make_test_address() -> str:
    """Return a safe Resend test address, delivered+smoke-a1b2@resend.dev.

    Resend refuses example.com addresses, so the default must use its own
    delivery test address. A label after the plus sign keeps each run unique.
    """
    return "delivered+smoke-" + secrets.token_hex(4) + "@resend.dev"


def is_reserved_test_domain(domain: str) -> bool:
    domain = domain.lower().strip(".")
    if not domain:
        return False
    if domain in RESERVED_DOMAINS:
        return True
    if any(domain.endswith("." + base) for base in RESERVED_DOMAINS):
        return True
    return any(
        domain.endswith(suffix) and len(domain) > len(suffix)
        for suffix in RESERVED_SUFFIXES
    )


def is_resend_test_address(local: str, domain: str) -> bool:
    """Return True for the Resend delivery test address with a smoke label."""
    return domain == RESEND_TEST_DOMAIN and bool(RESEND_TEST_LOCAL_RE.fullmatch(local))


def validate_test_address(email: str) -> tuple[bool, str]:
    """Accept only addresses that clearly belong to a smoke test."""
    if not isinstance(email, str):
        return False, "that is not an email address"
    raw = email.strip()
    if (
        not raw
        or len(raw) > MAX_EMAIL_LENGTH
        or any(ord(ch) <= 32 or ord(ch) == 127 for ch in raw)
    ):
        return False, "that is not an email address"
    value = raw.lower()
    if not EMAIL_RE.fullmatch(value):
        return False, "that is not an email address"
    local, _, domain = value.rpartition("@")
    if is_resend_test_address(local, domain):
        return True, value
    if not TEST_LOCAL_RE.fullmatch(local):
        return False, "the name must start with smoke or smoke+"
    if not is_reserved_test_domain(domain):
        return (
            False,
            "the domain must be a reserved test domain such as example.com or resend.dev",
        )
    return True, value


def validate_site_url(site: str) -> tuple[bool, str]:
    if not isinstance(site, str):
        return False, "the address is not valid"
    value = site.strip()
    if not value or len(value) > MAX_URL_LENGTH:
        return False, "the address is empty or too long"
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        return False, "the address has spaces or control characters"
    try:
        parts = urlsplit(value)
        parts.port
        host = parts.hostname
    except ValueError:
        return False, "the address is not valid"
    if parts.scheme not in ("http", "https") or not parts.netloc or not host:
        return False, "the address must start with http:// or https://"
    if parts.username is not None or parts.password is not None:
        return False, "the address must not have a user name or password"
    if parts.query or parts.fragment:
        return False, "the address must not have a query or fragment"
    if parts.path not in ("", "/"):
        return False, "the address must not have a path"
    return True, value.rstrip("/")


def valid_health_path(path) -> bool:
    if not isinstance(path, str):
        return False
    if not path or len(path) > MAX_HEALTH_PATH_LENGTH:
        return False
    if not path.startswith("/") or path.startswith("//"):
        return False
    if "?" in path or "#" in path:
        return False
    return not any(ord(ch) <= 32 or ord(ch) == 127 for ch in path)


def plain_network_reason(error: Exception) -> str:
    if isinstance(error, (TimeoutError, socket.timeout)):
        return "the request timed out"
    if isinstance(error, ConnectionRefusedError):
        return "the connection was refused"
    if isinstance(error, socket.gaierror):
        return "the host name did not resolve"
    if isinstance(error, ssl.SSLError):
        return "the secure connection failed"
    if isinstance(error, http.client.HTTPException):
        return "the site gave a bad answer"
    if isinstance(error, OSError):
        return "the connection failed"
    return "the request failed"


def fetch_once(
    method: str,
    url: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    if not isinstance(url, str) or not url or len(url) > MAX_REQUEST_URL_LENGTH:
        raise StepFailed("the address is not valid")
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        raise StepFailed("the address is not valid")
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        raise StepFailed("the address is not valid") from None
    if parts.scheme not in ("http", "https") or not host:
        raise StepFailed("the address must start with http:// or https://")
    if parts.username is not None or parts.password is not None:
        raise StepFailed("the address must not have a user name or password")
    if parts.scheme == "https":
        connection = http.client.HTTPSConnection(
            host, port=port, timeout=TIMEOUT_SECONDS
        )
    else:
        connection = http.client.HTTPConnection(
            host, port=port, timeout=TIMEOUT_SECONDS
        )
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    request_headers = {
        "User-Agent": "vacua-site-smoke/1",
        "Accept": "text/html,text/plain,*/*",
    }
    if BYPASS_TOKEN:
        request_headers["X-Vacua-Bypass"] = BYPASS_TOKEN
    if headers:
        request_headers.update(headers)
    try:
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        status = getattr(response, "status", None)
        if isinstance(status, bool) or not isinstance(status, int):
            raise StepFailed("the site gave a bad answer")
        if status < 100 or status > 599:
            raise StepFailed("the site gave a bad answer")
        try:
            raw_headers = response.getheaders()
            response_headers = {
                str(key).lower(): str(value) for key, value in raw_headers
            }
        except (TypeError, ValueError, AttributeError):
            raise StepFailed("the site gave a bad answer") from None
        try:
            data = response.read(MAX_RESPONSE_BYTES + 1)
        except TypeError:
            data = response.read()
        if not isinstance(data, (bytes, bytearray)):
            raise StepFailed("the site gave a bad answer")
        if len(data) > MAX_RESPONSE_BYTES:
            raise StepFailed("the site answer was too large")
        decoded = bytes(data).decode("utf-8", "replace")
        if not decoded.strip() and not (300 <= status < 400):
            raise StepFailed("the site answer was empty")
        return status, response_headers, decoded
    except StepFailed:
        raise
    except (OSError, TimeoutError, http.client.HTTPException, ssl.SSLError) as error:
        raise StepFailed("could not reach the site: " + plain_network_reason(error)) from None
    except ValueError:
        raise StepFailed("the site gave a bad answer") from None
    except Exception:
        raise StepFailed("the site gave a bad answer") from None
    finally:
        connection.close()


def fetch(
    method: str,
    url: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    follow: bool = True,
) -> tuple[int, dict[str, str], str]:
    current = url
    for _ in range(MAX_REDIRECTS):
        status, response_headers, text = fetch_once(method, current, body, headers)
        location = response_headers.get("location", "")
        if follow and status in (301, 302, 303, 307, 308) and location:
            if not isinstance(location, str) or len(location) > MAX_REQUEST_URL_LENGTH:
                raise StepFailed("the redirect address is not valid")
            current = urljoin(current, location)
            continue
        return status, response_headers, text
    raise StepFailed("the site redirected too many times")


def short_text(text: str, limit: int = 120) -> str:
    one_line = " ".join(text.split())
    if len(one_line) <= limit:
        return one_line
    return one_line[: limit - 3] + "..."


def check_address(base: str) -> str:
    status, _, _ = fetch("GET", base + "/")
    if status != 200:
        raise StepFailed("GET / answered HTTP %d, expected 200" % status)
    return "answered HTTP %d" % status


def check_health(base: str, health_path: str = DEFAULT_HEALTH_PATH) -> str:
    status, _, body = fetch("GET", base + health_path)
    if status != 200:
        raise StepFailed(
            "GET %s answered HTTP %d, expected 200 with ok" % (health_path, status)
        )
    if body.strip() != "ok":
        if not body.strip():
            raise StepFailed(
                "GET %s answered HTTP %d with an empty body, not ok"
                % (health_path, status)
            )
        raise StepFailed(
            "GET %s answered HTTP %d but the body was not ok"
            % (health_path, status)
        )
    return "HTTP 200, ok"


def check_page(base: str) -> str:
    status, _, body = fetch("GET", base + "/")
    if status != 200:
        raise StepFailed("GET / answered HTTP %d, expected 200" % status)
    if 'action="/join"' not in body and "action='/join'" not in body:
        raise StepFailed("GET / answered HTTP %d but has no signup form" % status)
    return "HTTP 200, signup form found"


def leave_link_from(body: str) -> str:
    match = LEAVE_LINK_RE.search(body) or LEAVE_LINK_FALLBACK_RE.search(body)
    return match.group(1) if match else ""


def leave_cookie(set_cookie: str) -> str:
    cookie = SimpleCookie()
    try:
        cookie.load(set_cookie)
    except Exception:
        return ""
    morsel = cookie.get("vacua_leave")
    return "vacua_leave=" + morsel.value if morsel else ""


def check_signup(base: str, email: str, state: dict[str, str]) -> str:
    status, _, page = fetch("GET", base + "/")
    if status != 200:
        raise StepFailed("GET / answered HTTP %d, expected 200" % status)
    started = FORM_STARTED_RE.search(page)
    if not started:
        raise StepFailed("GET / answered HTTP %d but has no form open field" % status)
    time.sleep(FORM_MIN_WAIT_SECONDS)
    body = urlencode(
        {
            "email": email,
            "form_started": started.group(1),
            "person_check": PERSON_CHECK_ANSWER,
        }
    ).encode("utf-8")
    status, headers, text = fetch(
        "POST",
        base + "/join",
        body=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow=False,
    )
    location = headers.get("location", "")
    try:
        query = parse_qs(urlsplit(location).query)
    except ValueError:
        query = {}
    accepted = (
        status == 303
        and query.get("joined") == ["1"]
        and query.get("mail") == ["sent"]
    )
    if not accepted:
        if location:
            raise StepFailed(
                "POST /join answered HTTP %d to an unexpected address, expected HTTP 303 to /?joined=1&mail=sent"
                % status
            )
        raise StepFailed(
            "POST /join answered HTTP %d, expected HTTP 303 to /?joined=1&mail=sent"
            % status
        )
    if "Check your email." not in text:
        raise StepFailed(
            "POST /join answered HTTP %d but the signup link page did not say Check your email."
            % status
        )
    leave_path = leave_link_from(text)
    if not leave_path and location:
        cookie_header = leave_cookie(headers.get("set-cookie", ""))
        if cookie_header:
            page_status, _, page_text = fetch(
                "GET",
                urljoin(base + "/", location),
                headers={"Cookie": cookie_header},
            )
            if page_status == 200:
                leave_path = leave_link_from(page_text)
    if not leave_path:
        raise StepFailed(
            "POST /join answered HTTP %d but gave no removal link" % status
        )
    state["leave_url"] = urljoin(base + "/", leave_path)
    return "%s accepted, removal link found" % email


def check_leave(state: dict[str, str]) -> str:
    leave_url = state.get("leave_url", "")
    if not leave_url:
        raise StepFailed("no removal link was found from the signup step")
    status, _, body = fetch("GET", leave_url)
    if status != 200:
        raise StepFailed("GET /leave answered HTTP %d, expected 200" % status)
    if "That link is not valid." in body:
        raise StepFailed(
            "GET /leave answered HTTP %d but said the removal link is not valid"
            % status
        )
    if "You are off the list." not in body:
        raise StepFailed(
            "GET /leave answered HTTP %d but did not say You are off the list."
            % status
        )
    return "test row removed"


def check_confirm_page(base: str) -> str:
    status, headers, _ = fetch(
        "GET", base + "/confirm?token=not-a-valid-token", follow=False
    )
    location = headers.get("location", "")
    if status != 303 or location != "/?error=link":
        if location:
            raise StepFailed(
                "GET /confirm answered HTTP %d to an unexpected address, expected HTTP 303 to /?error=link"
                % status
            )
        raise StepFailed(
            "GET /confirm answered HTTP %d, expected HTTP 303 to /?error=link"
            % status
        )
    page_status, _, body = fetch("GET", base + "/?error=link")
    if page_status != 200:
        raise StepFailed(
            "GET /?error=link answered HTTP %d, expected 200" % page_status
        )
    if "That link is not valid." not in body:
        raise StepFailed(
            "GET /?error=link answered HTTP %d but did not say That link is not valid."
            % page_status
        )
    return "bad token sent to error=link, page says the link is not valid"


def check_not_found(base: str) -> str:
    status, _, body = fetch("GET", base + "/no-such-page")
    if status != 404:
        raise StepFailed("GET /no-such-page answered HTTP %d, expected 404" % status)
    has_home = 'href="/"' in body or "href='/'" in body
    if not has_home:
        raise StepFailed(
            "GET /no-such-page answered HTTP %d but has no link home" % status
        )
    return "HTTP 404 with a link home"


def check_robots(base: str) -> str:
    status, _, body = fetch("GET", base + "/robots.txt")
    if status != 200:
        raise StepFailed("GET /robots.txt answered HTTP %d, expected 200" % status)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    expected = ["User-agent: *"] + ["Allow: " + path for path in PUBLIC_PATHS]
    if lines[: len(expected)] != expected:
        raise StepFailed(
            "GET /robots.txt answered HTTP %d but did not list User-agent: * and Allow for each public page"
            % status
        )
    sitemap_lines = [line for line in lines if line.startswith("Sitemap: ")]
    if len(sitemap_lines) != 1 or not sitemap_lines[0].endswith("/sitemap.xml"):
        raise StepFailed(
            "GET /robots.txt answered HTTP %d but expected exactly one Sitemap line ending /sitemap.xml"
            % status
        )
    if len(lines) != len(expected) + 1:
        raise StepFailed(
            "GET /robots.txt answered HTTP %d but listed unexpected lines beyond allows and one sitemap"
            % status
        )
    return "allows %d public pages and names one sitemap" % len(PUBLIC_PATHS)


def check_sitemap(base: str) -> str:
    status, headers, body = fetch("GET", base + "/sitemap.xml")
    if status != 200:
        raise StepFailed("GET /sitemap.xml answered HTTP %d, expected 200" % status)
    content_type = headers.get("content-type", "")
    if "xml" not in str(content_type).lower():
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d with an unexpected content type, expected XML"
            % status
        )
    upper = body.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d but did not return a safe XML sitemap"
            % status
        )
    try:
        root = ET.fromstring(body)
    except (ET.ParseError, ValueError):
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d but did not return valid XML" % status
        ) from None
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    try:
        paths = [
            urlsplit(loc.text or "").path for loc in root.iter(namespace + "loc")
        ]
    except ValueError:
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d but did not return valid XML" % status
        ) from None
    expected = list(PUBLIC_PATHS)
    if paths != expected:
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d and listed a different set of pages than expected"
            % status
        )
    return "XML lists the %d public pages" % len(expected)


def check_security_headers(base: str) -> str:
    status, headers, _ = fetch("GET", base + "/")
    if status != 200:
        raise StepFailed("GET / answered HTTP %d, expected 200" % status)
    enforced = headers.get("content-security-policy", "")
    if "'nonce-" not in enforced or "unsafe-inline" in enforced:
        raise StepFailed(
            "GET / answered HTTP %d with a different content-security-policy value than expected"
            % status
        )
    for name, expected in EXPECTED_SECURITY_HEADERS.items():
        actual = headers.get(name.lower(), "")
        if actual != expected:
            raise StepFailed(
                "GET / answered HTTP %d with a different %s value than expected"
                % (status, name)
            )
    return "HTTP 200, security headers present"


def check_public_words(base: str) -> str:
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from public_words_check import active_allow_entries, find_banned_words

    allow_entries = active_allow_entries()
    pages = [(path, 200) for path in PUBLIC_PATHS]
    pages += [
        ("/no-such-page", 404),
        ("/leave", 200),
        ("/robots.txt", 200),
        ("/sitemap.xml", 200),
        ("/.well-known/security.txt", 200),
        ("/healthz", 200),
    ]
    checked = 0
    for path, wanted in pages:
        status, _, body = fetch("GET", base + path)
        if status != wanted:
            raise StepFailed(
                "GET %s answered HTTP %d, expected %d" % (path, status, wanted)
            )
        scan_body = body.replace(base.rstrip("/"), "")
        found = find_banned_words(scan_body, allow_entries, path)
        if found:
            raise StepFailed(
                "GET %s answered HTTP %d and shows an internal word: %s"
                % (path, status, ", ".join(found))
            )
        checked += 1
    return "%d pages checked, no internal words" % checked


def perform_step(name: str, action, out) -> bool:
    try:
        detail = action()
    except StepFailed as error:
        out("FAIL %s: %s" % (name, error))
        return False
    except Exception:  # never leave a stack trace or secret alone
        out("FAIL %s: unexpected error" % name)
        return False
    out("PASS %s: %s" % (name, detail))
    return True


def run(
    site: str,
    email: str | None,
    dry_run: bool,
    out=print,
    health_path: str = DEFAULT_HEALTH_PATH,
) -> int:
    if email is None:
        test_email = make_test_address()
    else:
        ok, value = validate_test_address(email)
        if not ok:
            out(
                "FAIL %s: refused this address: %s; no signup was posted"
                % (STEP_SIGNUP, value)
            )
            return 1
        test_email = value

    ok, value = validate_site_url(site)
    if not ok:
        out("FAIL %s: %s; no signup was posted" % (STEP_ADDRESS, value))
        return 1
    base = value
    if not valid_health_path(health_path):
        out("Error: health path is not valid. No check was made.")
        return 1

    if not perform_step(STEP_ADDRESS, lambda: check_address(base), out):
        return 1
    if not perform_step(
        STEP_HEALTH, lambda: check_health(base, health_path), out
    ):
        return 1
    if not perform_step(STEP_PAGE, lambda: check_page(base), out):
        return 1

    if dry_run:
        out(
            "PASS %s: dry run, %s is a reserved test address; not posted"
            % (STEP_SIGNUP, test_email)
        )
        out("PASS %s: dry run, not posted" % STEP_LEAVE)
    else:
        state: dict[str, str] = {}
        if not perform_step(
            STEP_SIGNUP, lambda: check_signup(base, test_email, state), out
        ):
            return 1
        if not perform_step(STEP_LEAVE, lambda: check_leave(state), out):
            return 1

    if not perform_step(STEP_CONFIRM, lambda: check_confirm_page(base), out):
        return 1
    if not perform_step(STEP_NOT_FOUND, lambda: check_not_found(base), out):
        return 1
    if not perform_step(STEP_ROBOTS, lambda: check_robots(base), out):
        return 1
    if not perform_step(STEP_SITEMAP, lambda: check_sitemap(base), out):
        return 1
    if not perform_step(STEP_WORDS, lambda: check_public_words(base), out):
        return 1
    if not perform_step(STEP_HEADERS, lambda: check_security_headers(base), out):
        return 1
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Check a live VacuaInterval site with a reserved test signup."
    )
    parser.add_argument(
        "site",
        help="site address, for example https://vacua-site.onrender.com",
    )
    parser.add_argument(
        "--email",
        default=None,
        help=(
            "test address to use; delivered+smoke-...@resend.dev or a smoke address "
            "on a reserved test domain"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="check the address rule and the first steps without posting a signup",
    )
    parser.add_argument(
        "--health-path",
        default=DEFAULT_HEALTH_PATH,
        help="health path to check (default: /healthz)",
    )
    parser.add_argument(
        "--bypass-token",
        default=None,
        help="secret bypass token for the construction screen",
    )
    try:
        args = parser.parse_args(argv)
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    global BYPASS_TOKEN
    if args.bypass_token is not None:
        BYPASS_TOKEN = args.bypass_token.strip()
    else:
        BYPASS_TOKEN = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
    try:
        return run(
            args.site,
            args.email,
            args.dry_run,
            out=out,
            health_path=args.health_path,
        )
    except Exception:
        out("Error: smoke check failed.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
