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

PUBLIC_PATHS = (
    "/",
    "/universe",
    "/novel",
    "/game",
    "/services",
    "/services/sample",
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
    return "answered HTTP %d" % status


def check_health(base: str) -> str:
    status, _, body = fetch("GET", base + "/healthz")
    if status != 200:
        raise StepFailed("answered HTTP %d, expected 200 with ok" % status)
    if body.strip() != "ok":
        said = short_text(body) or "an empty body"
        raise StepFailed("answered HTTP 200 but said %r, not ok" % said)
    return "HTTP 200, ok"


def check_page(base: str) -> str:
    status, _, body = fetch("GET", base + "/")
    if status != 200:
        raise StepFailed("answered HTTP %d, expected 200" % status)
    if 'action="/join"' not in body and "action='/join'" not in body:
        raise StepFailed("loaded but has no signup form")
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
    body = urlencode({"email": email}).encode("utf-8")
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
                "answered HTTP %d to %s, expected HTTP 303 to /?joined=1&mail=sent"
                % (status, location)
            )
        raise StepFailed(
            "answered HTTP %d, expected HTTP 303 to /?joined=1&mail=sent" % status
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
        raise StepFailed("was accepted but gave no removal link")
    state["leave_url"] = urljoin(base + "/", leave_path)
    return "%s accepted, removal link found" % email


def check_leave(state: dict[str, str]) -> str:
    leave_url = state.get("leave_url", "")
    if not leave_url:
        raise StepFailed("no removal link was found from the signup step")
    status, _, body = fetch("GET", leave_url)
    if status != 200:
        raise StepFailed("answered HTTP %d, expected 200" % status)
    if "That link is not valid." in body:
        raise StepFailed("the site said the removal link is not valid")
    if "You are off the list." not in body:
        raise StepFailed("the page did not say You are off the list.")
    return "test row removed"


def check_confirm_page(base: str) -> str:
    status, headers, _ = fetch(
        "GET", base + "/confirm?token=not-a-valid-token", follow=False
    )
    location = headers.get("location", "")
    if status != 303 or location != "/?error=link":
        if location:
            raise StepFailed(
                "answered HTTP %d to %s, expected HTTP 303 to /?error=link"
                % (status, location)
            )
        raise StepFailed(
            "answered HTTP %d, expected HTTP 303 to /?error=link" % status
        )
    page_status, _, body = fetch("GET", base + "/?error=link")
    if page_status != 200:
        raise StepFailed("the error page answered HTTP %d, expected 200" % page_status)
    if "That link is not valid." not in body:
        raise StepFailed("the page did not say That link is not valid.")
    return "bad token sent to error=link, page says the link is not valid"


def check_not_found(base: str) -> str:
    status, _, body = fetch("GET", base + "/no-such-page")
    if status != 404:
        raise StepFailed("answered HTTP %d, expected 404" % status)
    has_home = 'href="/"' in body or "href='/'" in body
    if not has_home:
        raise StepFailed("the 404 page has no link home")
    return "HTTP 404 with a link home"


def check_robots(base: str) -> str:
    status, _, body = fetch("GET", base + "/robots.txt")
    if status != 200:
        raise StepFailed("answered HTTP %d, expected 200" % status)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    expected = ["User-agent: *"] + ["Allow: " + path for path in PUBLIC_PATHS]
    if lines[: len(expected)] != expected:
        raise StepFailed("did not list User-agent: * and Allow for each public page")
    sitemap_lines = [line for line in lines if line.startswith("Sitemap: ")]
    if len(sitemap_lines) != 1 or not sitemap_lines[0].endswith("/sitemap.xml"):
        raise StepFailed("expected exactly one Sitemap line ending /sitemap.xml")
    if len(lines) != len(expected) + 1:
        raise StepFailed("listed unexpected lines beyond allows and one sitemap")
    return "allows %d public pages and names one sitemap" % len(PUBLIC_PATHS)


def check_sitemap(base: str) -> str:
    status, headers, body = fetch("GET", base + "/sitemap.xml")
    if status != 200:
        raise StepFailed("answered HTTP %d, expected 200" % status)
    content_type = headers.get("content-type", "")
    if "xml" not in content_type.lower():
        raise StepFailed("answered with content type %r, expected XML" % content_type)
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise StepFailed("did not return valid XML") from None
    namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    paths = [
        urlsplit(loc.text or "").path for loc in root.iter(namespace + "loc")
    ]
    expected = list(PUBLIC_PATHS)
    if paths != expected:
        raise StepFailed("listed %s, expected %s" % (paths, expected))
    return "XML lists the %d public pages" % len(expected)


def check_public_words(base: str) -> str:
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from public_words_check import find_banned_words

    pages = [(path, 200) for path in PUBLIC_PATHS]
    pages += [("/no-such-page", 404), ("/leave", 200)]
    checked = 0
    for path, wanted in pages:
        status, _, body = fetch("GET", base + path)
        if status != wanted:
            raise StepFailed(
                "%s answered HTTP %d, expected %d" % (path, status, wanted)
            )
        found = find_banned_words(body)
        if found:
            raise StepFailed(
                "%s shows an internal word: %s" % (path, ", ".join(found))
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


def run(site: str, email: str | None, dry_run: bool, out=print) -> int:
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
    if not perform_step(STEP_HEALTH, lambda: check_health(base), out):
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
    args = parser.parse_args(argv)
    return run(args.site, args.email, args.dry_run, out=out)


if __name__ == "__main__":
    sys.exit(main())
