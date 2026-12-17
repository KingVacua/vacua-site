#!/usr/bin/env python3
"""One-command smoke check for a live VacuaInterval site.

Usage:
  python scripts/smoke_live.py https://vacua-site.onrender.com
  python scripts/smoke_live.py https://vacua-site.onrender.com --dry-run

The check uses only a reserved test address. It posts one signup, opens the
removal link from that signup, and leaves the list clean again.
"""
from __future__ import annotations

import argparse
import http.client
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

TIMEOUT_SECONDS = 30
RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_SUFFIXES = (".test", ".invalid", ".example")
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
TEST_LOCAL_RE = re.compile(r"^smoke(?:\+[A-Za-z0-9._-]+)?$")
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
    "content-security-policy": (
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
    ),
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()",
}

PUBLIC_PATHS = (
    "/",
    "/universe",
    "/novel",
    "/game",
    "/workforce",
    "/services",
    "/services/sample",
    "/sample-report",
    "/privacy",
    "/contact",
)


class StepFailed(Exception):
    """One step failed; the message is a plain reason for the user."""


def make_test_address() -> str:
    """Return a clearly reserved test address, for example smoke+a1b2@example.com."""
    return "smoke+" + secrets.token_hex(4) + "@example.com"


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


def validate_test_address(email: str) -> tuple[bool, str]:
    """Accept only addresses that clearly belong to a smoke test."""
    value = (email or "").strip().lower()
    if not value or not EMAIL_RE.fullmatch(value):
        return False, "that is not an email address"
    local, _, domain = value.rpartition("@")
    if not TEST_LOCAL_RE.fullmatch(local):
        return False, "the name must start with smoke or smoke+"
    if not is_reserved_test_domain(domain):
        return False, "the domain must be a reserved test domain such as example.com"
    return True, value


def validate_site_url(site: str) -> tuple[bool, str]:
    value = (site or "").strip()
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False, "the address must start with http:// or https://"
    if parts.query or parts.fragment:
        return False, "the address must not have a query or fragment"
    try:
        parts.port
    except ValueError:
        return False, "the port in the address is not valid"
    return True, value.rstrip("/")


def plain_network_reason(error: Exception) -> str:
    if isinstance(error, (TimeoutError, socket.timeout)):
        return "the request timed out"
    if isinstance(error, ConnectionRefusedError):
        return "the connection was refused"
    if isinstance(error, socket.gaierror):
        return "the host name did not resolve"
    text = str(error).strip()
    return text or error.__class__.__name__


def fetch_once(
    method: str,
    url: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise StepFailed("the address must start with http:// or https://")
    try:
        port = parts.port
    except ValueError:
        raise StepFailed("the port in the address is not valid") from None
    if parts.scheme == "https":
        connection = http.client.HTTPSConnection(
            parts.hostname, port=port, timeout=TIMEOUT_SECONDS
        )
    else:
        connection = http.client.HTTPConnection(
            parts.hostname, port=port, timeout=TIMEOUT_SECONDS
        )
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    request_headers = {
        "User-Agent": "vacua-site-smoke/1",
        "Accept": "text/html,text/plain,*/*",
    }
    if headers:
        request_headers.update(headers)
    try:
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        data = response.read()
        response_headers = {
            key.lower(): value for key, value in response.getheaders()
        }
        return response.status, response_headers, data.decode("utf-8", "replace")
    except (OSError, TimeoutError, http.client.HTTPException, ssl.SSLError) as error:
        raise StepFailed("could not reach the site: " + plain_network_reason(error)) from None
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
    for _ in range(6):
        status, response_headers, text = fetch_once(method, current, body, headers)
        location = response_headers.get("location", "")
        if follow and status in (301, 302, 303, 307, 308) and location:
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
        said = short_text(body) or "an empty body"
        raise StepFailed(
            "GET %s answered HTTP %d but said %r, not ok"
            % (health_path, status, said)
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
    query = parse_qs(urlsplit(location).query)
    accepted = (
        status == 303
        and query.get("joined") == ["1"]
        and query.get("mail") == ["sent"]
    )
    if not accepted:
        if location:
            raise StepFailed(
                "POST /join answered HTTP %d to %s, expected HTTP 303 to /?joined=1&mail=sent"
                % (status, location)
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
                "GET /confirm answered HTTP %d to %s, expected HTTP 303 to /?error=link"
                % (status, location)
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
    if "xml" not in content_type.lower():
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d with content type %r, expected XML"
            % (status, content_type)
        )
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d but did not return valid XML" % status
        ) from None
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    paths = [
        urlsplit(loc.text or "").path for loc in root.iter(namespace + "loc")
    ]
    expected = list(PUBLIC_PATHS)
    if paths != expected:
        raise StepFailed(
            "GET /sitemap.xml answered HTTP %d and listed %s, expected %s"
            % (status, paths, expected)
        )
    return "XML lists the %d public pages" % len(expected)


def check_security_headers(base: str) -> str:
    status, headers, _ = fetch("GET", base + "/")
    if status != 200:
        raise StepFailed("GET / answered HTTP %d, expected 200" % status)
    for name, expected in EXPECTED_SECURITY_HEADERS.items():
        actual = headers.get(name.lower(), "")
        if actual != expected:
            raise StepFailed(
                "GET / answered HTTP %d with %s=%r, expected %r"
                % (status, name, actual, expected)
            )
    return "HTTP 200, security headers present"


def check_public_words(base: str) -> str:
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from public_words_check import find_banned_words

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
        found = find_banned_words(body)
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
    except Exception as error:  # never leave a stack trace alone
        reason = short_text(str(error)) or error.__class__.__name__
        out("FAIL %s: unexpected error: %s" % (name, reason))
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
                "FAIL %s: refused %r: %s; no signup was posted"
                % (STEP_SIGNUP, email, value)
            )
            return 1
        test_email = value

    ok, value = validate_site_url(site)
    if not ok:
        out("FAIL %s: %s; no signup was posted" % (STEP_ADDRESS, value))
        return 1
    base = value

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
    parser = argparse.ArgumentParser(
        description="Check a live VacuaInterval site with a reserved test signup."
    )
    parser.add_argument(
        "site",
        help="site address, for example https://vacua-site.onrender.com",
    )
    parser.add_argument(
        "--email",
        default=None,
        help="test address to use; must start with smoke and use a reserved test domain",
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
    args = parser.parse_args(argv)
    return run(
        args.site,
        args.email,
        args.dry_run,
        out=out,
        health_path=args.health_path,
    )


if __name__ == "__main__":
    sys.exit(main())
