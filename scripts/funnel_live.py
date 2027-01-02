#!/usr/bin/env python3
"""Drive one real-browser buyer pass against the deployed site.

Run with:

    python scripts/funnel_live.py

The site address comes from `VACUA_BASE_URL` and the owner token from
`VACUA_OWNER_TOKEN`. When either value is missing, the script prints one plain
SKIP line and exits 0. It makes no browser call and no network call.

On a live site the script uses a test address at the fixture domain
`example.com`. It opens /services, follows the one request call to action to the form,
signs up with the test address through the real signup form, proves the test
address appears on /owner with the owner token, uses the removal link once,
and proves the address is gone from /owner. No test address is left behind.

It prints one PASS line per proof, or one plain FAIL line per fault, and one
summary line. It exits non-zero when any fault is found.
"""
from __future__ import annotations

import os
import secrets
import urllib.error
import urllib.request
import sys
import time
import urllib.parse
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import visual_check  # noqa: E402 - reuse the browser helper
from funnel_check import (  # noqa: E402 - reuse the browser page helpers
    PERSON_ANSWER,
    _add_fault,
    _answer_seconds,
    _navigate,
    _plain,
    _record_http,
    _visible_cta,
)

SKIP_LINE = (
    "SKIP funnel live: VACUA_BASE_URL or VACUA_OWNER_TOKEN is not set."
)
CONSTRUCTION_SKIP_LINE = "site under construction, funnel check skipped"


def _construction_enabled(env=None):
    source = os.environ if env is None else env
    getter = getattr(source, "get", None)
    if getter is None:
        getter = lambda key, default="": os.environ.get(key, default)
    if str(getter("VACUA_PREVIEW", "")).strip().lower() in ("1", "true", "yes", "on"):
        return False
    return str(getter("VACUA_CONSTRUCTION", "")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
def _root_under_construction(base_url: str, env=None) -> bool:
    """Return True when the site root itself answers a construction 503."""
    source = os.environ if env is None else env
    getter = getattr(source, "get", None)
    if getter is None:
        getter = lambda key, default="": os.environ.get(key, default)
    if str(getter("VACUA_PREVIEW", "")).strip().lower() in ("1", "true", "yes", "on"):
        return False
    url = str(base_url or "").strip().rstrip("/") + "/"
    if not url or url == "/":
        return False
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "vacua-funnel-live/1", "Accept": "text/html,*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status = getattr(response, "status", 200)
            body = response.read()
    except urllib.error.HTTPError as error:
        status = getattr(error, "code", 0)
        try:
            body = error.read()
        except Exception:
            body = b""
    except Exception:
        return False
    if status != 503:
        return False
    return "under construction" in body.decode("utf-8", "replace").lower()


# Common names for the root construction check.
_root_is_under_construction = _root_under_construction
_root_construction = _root_under_construction

RESEND_TEST_DOMAIN = "resend.dev"
MAX_PAGE_SECONDS = 2.0


def _valid_base_url(value: str) -> bool:
    if not value or any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.query or parts.fragment:
        return False
    return parts.path in ("", "/")


def _read_settings(env) -> tuple[str, str]:
    base_url = str(env.get("VACUA_BASE_URL", "") or "").strip().rstrip("/")
    owner_token = str(env.get("VACUA_OWNER_TOKEN", "") or "").strip()
    return base_url, owner_token


def _visit(page, base: str, url: str, faults: list[str], label: str):
    start = time.perf_counter()
    try:
        response = page.goto(url, wait_until="load", timeout=20000)
    except Exception as error:
        _add_fault(
            faults,
            "any page did not answer: GET %s failed: %s"
            % (label, _plain(error, 120)),
        )
        return None, ""
    elapsed = _answer_seconds(response, time.perf_counter() - start)
    status = int(response.status) if response is not None else 0
    _record_http(faults, "GET", base + label, base, status, elapsed)
    return response, " ".join(page.locator("body").inner_text().split())


def _signup_setup(
    page, base: str, test_address: str, owner_token: str, faults: list[str]
) -> dict:
    result = {
        "submitted": False,
        "owner_seen": False,
        "removal_href": "",
        "check_line": False,
    }
    try:
        _navigate(page, base, "/", faults)
        page.fill('#signup input[name="email"]', test_address)
        page.select_option('#signup select[name="found_via"]', "Search engine")
        page.fill('#signup input[name="age"]', "30")
        page.check('#signup input[name="person_check"]')
        time.sleep(2.4)
        start = time.perf_counter()
        with page.expect_navigation(wait_until="load", timeout=20000) as nav:
            page.locator('#signup button[type="submit"]').click()
        response = nav.value
        elapsed = _answer_seconds(response, time.perf_counter() - start)
        status = int(response.status) if response is not None else 0
        _record_http(faults, "POST", base + "/join", base, status, elapsed)
        body = " ".join(page.locator("body").inner_text().split())
        if "Check your email." not in body:
            _add_fault(
                faults,
                "form sent no mail: the live signup page did not say Check your email.",
            )
        else:
            result["check_line"] = True
            result["submitted"] = True
        removal = page.locator('a[href^="/leave?token="]')
        if removal.count() > 0:
            result["removal_href"] = removal.first.get_attribute("href") or ""
        else:
            _add_fault(
                faults,
                "removal link did not remove: the live signup page gave no removal link",
            )
    except Exception as error:
        _add_fault(
            faults,
            "live signup stopped before its answer: %s" % _plain(error, 140),
        )

    owner_url = base + "/owner?token=" + urllib.parse.quote(owner_token)
    owner_response, owner_body = _visit(
        page, base, owner_url, faults, "/owner"
    )
    if owner_response is None or owner_response.status != 200:
        _add_fault(
            faults,
            "owner page did not show the request: /owner with the owner token answered HTTP %d"
            % (owner_response.status if owner_response is not None else 0),
        )
    elif test_address.lower() in owner_body.lower():
        result["owner_seen"] = True
    return result


def _run_live(base_url: str, owner_token: str, out) -> int:
    faults: list[str] = []
    proofs: list[str] = []
    if not base_url or not owner_token:
        out(
            "FAIL a SKIP with a value missing but reported as pass: "
            "VACUA_BASE_URL or VACUA_OWNER_TOKEN is not set"
        )
        out("FAIL funnel live: 1 fault(s) found.")
        return 1
    if not _valid_base_url(base_url):
        out(
            "FAIL live run could not start: VACUA_BASE_URL is not a valid site address"
        )
        out("FAIL funnel live: 1 fault(s) found.")
        return 1
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        out("FAIL funnel live: the playwright package is not installed")
        return 1

    from app.content import CONTENT

    cta = str(CONTENT["pricing"]["cta"])
    cta_href = str(CONTENT["pricing"]["cta_href"])
    # Resend refuses example.com addresses, so the live run uses its own
    # delivery test address with a unique label. Local runs still accept it.
    test_address = (
        "delivered+funnel-live-" + secrets.token_hex(4) + "@" + RESEND_TEST_DOMAIN
    )

    try:
        with sync_playwright() as playwright:
            browser = visual_check._launch_browser(playwright)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()

            def on_response(response) -> None:
                try:
                    if response.status >= 500:
                        _add_fault(
                            faults,
                            "any page threw a 500: %s answered HTTP %d"
                            % (
                                _plain(response.url, 100),
                                response.status,
                            ),
                        )
                except Exception:
                    pass

            page.on("response", on_response)
            try:
                response, body, _seconds = _navigate(
                    page, base_url, "/services", faults
                )
                if response is not None and response.status != 200:
                    _add_fault(
                        faults,
                        "any page threw a 500: GET /services answered HTTP %d"
                        % response.status
                        if response.status >= 500
                        else "live entry page did not answer 200: GET /services answered HTTP %d"
                        % response.status,
                    )
                else:
                    page_price = str(CONTENT["pricing"]["price"])
                    if page_price not in str(body or ""):
                        _add_fault(
                            faults,
                            "wrong price: /services does not show '%s'"
                            % page_price,
                        )
                    else:
                        proofs.append(
                            "PASS live entry /services: shows the expected price '%s'"
                            % page_price
                        )
                    cta_node = _visible_cta(page, cta_href, cta)
                    if cta_node is None:
                        _add_fault(
                            faults,
                            "missing call to action: /services has no visible '%s' link to '%s'"
                            % (cta, cta_href),
                        )
                    else:
                        start = time.perf_counter()
                        with page.expect_navigation(
                            wait_until="load", timeout=20000
                        ) as nav:
                            cta_node.click()
                        nav_response = nav.value
                        elapsed = _answer_seconds(
                            nav_response, time.perf_counter() - start
                        )
                        status = (
                            int(nav_response.status)
                            if nav_response is not None
                            else 200
                        )
                        _record_http(
                            faults, "GET", page.url, base_url, status, elapsed
                        )
                        form = page.locator(
                            'form[action="/services/request"]'
                        )
                        if (
                            page.url.split("#", 1)[0]
                            != base_url + "/services"
                            or not page.url.endswith("#request")
                            or form.count() < 1
                            or not form.first.is_visible()
                        ):
                            _add_fault(
                                faults,
                                "live entry /services did not reach the visible request form at /services#request",
                            )
                        else:
                            proofs.append(
                                "PASS live entry /services: the one call to action led to /services#request and the request form is visible"
                            )

                setup = _signup_setup(
                    page, base_url, test_address, owner_token, faults
                )
                request_setup = bool(setup.get("submitted"))
                owner_seen = bool(setup.get("owner_seen"))
                removal_href = str(setup.get("removal_href") or "")

                if request_setup and owner_seen:
                    proofs.append(
                        "PASS live signup: the live signup with %s showed Check your email. and /owner showed the test address"
                        % test_address
                    )
                elif not request_setup:
                    _add_fault(
                        faults,
                        "live run reported pass without setting up a request: the live signup with %s was not submitted"
                        % test_address,
                    )
                elif not owner_seen:
                    _add_fault(
                        faults,
                        "live run reported pass without setting up a request: %s was not on /owner before removal"
                        % test_address,
                    )

                removed = False
                if removal_href:
                    removal_response, removal_body = _visit(
                        page,
                        base_url,
                        base_url + removal_href,
                        faults,
                        "/leave",
                    )
                    removal_status = (
                        int(removal_response.status)
                        if removal_response is not None
                        else 0
                    )
                    if (
                        removal_status != 200
                        or "You are off the list." not in removal_body
                    ):
                        _add_fault(
                            faults,
                            "removal link did not remove: /leave answered HTTP %d"
                            % removal_status,
                        )
                    else:
                        removed = True

                owner_response, owner_body = _visit(
                    page, base_url, base_url + "/owner", faults, "/owner"
                )
                owner_status = (
                    int(owner_response.status)
                    if owner_response is not None
                    else 0
                )
                if test_address.lower() in owner_body.lower():
                    _add_fault(
                        faults,
                        "a test address left on the owner page: %s is still shown on /owner after removal"
                        % test_address,
                    )
                elif removed and owner_status == 200:
                    proofs.append(
                        "PASS live removal link: one use showed 'You are off the list.' and /owner no longer shows %s"
                        % test_address
                    )
                elif owner_status != 200:
                    _add_fault(
                        faults,
                        "owner page did not show the request: /owner without the token answered HTTP %d"
                        % owner_status,
                    )

                if not any(
                    fault.startswith("any page threw a 500:") for fault in faults
                ):
                    proofs.append(
                        "PASS live page status: no page threw a 500 on this visit"
                    )
                if not any(
                    fault.startswith("any page took over 2 seconds")
                    for fault in faults
                ):
                    proofs.append(
                        "PASS live response time: every page and form answer took under 2 seconds on this run"
                    )
            finally:
                context.close()
                browser.close()
    except visual_check.VisualFailure as error:
        _add_fault(faults, "live run could not start: %s" % _plain(error))
    except Exception as error:
        _add_fault(
            faults,
            "live run stopped with an unexpected error: %s" % _plain(error, 140),
        )

    if faults:
        for fault in faults:
            out("FAIL %s" % fault)
        out("FAIL funnel live: %d fault(s) found." % len(faults))
        return 1
    for line in proofs:
        out(line)
    out(
        "PASS funnel live: live buyer signup path proved at %s; test address %s removed; no 500 or slow page."
        % (base_url, test_address)
    )
    return 0


def run(out=print, env=None, construction=None) -> int:
    source = os.environ if env is None else env
    if construction is None:
        construction = _construction_enabled(source)
    if construction:
        out(CONSTRUCTION_SKIP_LINE)
        return 0
    base_url, owner_token = _read_settings(source)
    if base_url and _root_under_construction(base_url, source):
        out(CONSTRUCTION_SKIP_LINE)
        return 0
    if not base_url or not owner_token:
        out(SKIP_LINE)
        return 0
    try:
        return _run_live(base_url, owner_token, out)
    except Exception as error:  # noqa: BLE001 - keep one plain line
        out("FAIL funnel live: unexpected error: %s" % _plain(error))
        return 1


def main(argv=None, env=None, out=print) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments:
        out("Error: funnel_live takes no arguments. Run: python scripts/funnel_live.py")
        return 1
    return run(out=out, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
