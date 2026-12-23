#!/usr/bin/env python3
"""Check that every route keeps private data private.

List every route in the FastAPI app and mark which routes are public. Call
each route with no cookie, a bad cookie and a made-up token. Public pages must
answer as designed. Owner routes and any route not on the public list must
refuse or redirect by default. Token links must work only with a valid token.
Every response is checked for seeded private data, tokens, emails and notes.

Usage:
    python scripts/access_check.py
    python scripts/access_check.py --list

Without arguments it prints one plain line per finding and exits non-zero.
When clean, it prints one plain line with the route and case counts.
With --list it prints every route and its access label.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import guard_files

OWNER_TOKEN_CANARY_EMAIL = "access-owner-token-0123456789abcdef"
SECRET_KEY_CANARY = "access-secret-key-0123456789abcdef"
RESEND_KEY_CANARY = "re_access_check_canary_98765"
BAD_OWNER_COOKIE = "bad-owner-cookie-canary-0123456789"
BAD_LEAVE_COOKIE = "bad-leave-cookie-canary-0123456789"
MADE_UP_TOKEN = "made-up-token-canary-0123456789abcdef"

WAITLIST_CANARY_EMAIL = "private-waitlist-canary-9f3a@example.com"
REMOVAL_EMAIL = "private-removal-canary-4b7c@example.com"
CONFIRM_EMAIL = "private-confirm-canary-6d2e@example.com"
REQUEST_NAME = "Private Customer Canary"
REQUEST_EMAIL = "private-request-canary-7c1d@example.com"
REQUEST_REPOSITORY = "https://example.org/private-org/private-repo-canary"
REQUEST_NOTE = "Private visitor note 9f3a."
OWNER_NOTE = "Private owner note 7b2c."
CUSTOMER_REPOSITORY = "private-org/private-customer-canary"
CUSTOMER_STATE = "private-state-canary"

CHECK_ENV = {
    "VACUA_SECRET_KEY": SECRET_KEY_CANARY,
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": RESEND_KEY_CANARY,
    "VACUA_EMAIL_PROVIDER": "log",
    "VACUA_OWNER_TOKEN": OWNER_TOKEN_CANARY,
    "VACUA_INTAKE_URL": "",
    "VACUA_INTAKE_TOKEN": "",
    "VACUA_BASE_URL": "http://testserver",
    "VACUA_FORM_HOURLY_LIMIT": "1000",
    "VACUA_FORM_DAILY_LIMIT": "1000",
    "VACUA_MAIL_HOURLY_LIMIT": "1000",
    "VACUA_FORM_MIN_SECONDS": "2",
    "VACUA_TRUSTED_PROXY": "yes",
}

PUBLIC_PAGES = frozenset(
    {
        "/",
        "/universe",
        "/novel",
        "/game",
        "/workforce",
        "/services",
        "/checks",
        "/guides/scheduled-workflow-fails",
        "/guides/unused-workflow-permissions",
        "/guides/workflow-concurrency",
        "/services/sample",
        "/sample-report",
        "/sample-work",
        "/faq",
        "/limits",
        "/privacy",
        "/contact",
        "/fix",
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
    }
)
PUBLIC_SUPPORT = frozenset(
    {
        "/healthz",
        "/robots.txt",
        "/sitemap.xml",
        "/structured-data.json",
        "/llms.txt",
        "/feed.xml",
        "/.well-known/security.txt",
    }
)
PUBLIC_FORMS = frozenset({"/join", "/services/request"})
TOKEN_LINKS = frozenset({"/confirm", "/leave"})
PUBLIC_STATIC = frozenset({"/static"})
OWNER_PAGES = frozenset({"/owner"})
OWNER_ACTIONS = frozenset(
    {
        "/owner/requests/{request_id}/start-audit",
        "/owner/requests/{request_id}/handled",
        "/owner/requests/{request_id}/note",
    }
)

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
PUBLIC_FORM_STATUSES = frozenset({200, 303, 400, 413, 422, 429})


class RouteSpec:
    def __init__(self, method: str, path: str, access: str):
        self.method = method
        self.path = path
        self.access = access

    @property
    def is_public(self) -> bool:
        return not self.access.startswith("private ")

    def line(self) -> str:
        state = "PUBLIC" if self.is_public else "PRIVATE"
        return "%-7s %-6s %-4s %s" % (state, self.access, self.method, self.path)


def classify_route(method: str, path: str) -> str:
    method = method.upper()
    if method == "GET":
        if path in PUBLIC_PAGES:
            return "public page"
        if path in PUBLIC_SUPPORT:
            return "public support"
        if path.startswith("/fix/"):
            return "public fix"
        if path.startswith("/owner/"):
            return "private owner"
        return "private other"
    elif method == "POST":
        if path in PUBLIC_FORMS:
            return "public form"
        if path.startswith("/owner/"):
            return "private owner"
        return "private other"
    elif method == "POL":
        if path in TOKEN_LINKS:
            return "public token link"
        return "private other"
        return "private other"

def _spec_forms(path: str) -> tuple[str, str]:
    result = []
    if path == "/join":
        result.append(("start", "SUBSCRIBE"))
        result.append(("resend", "RESEND"))
    if path == "/services/request":
        result.append(("start", "SUBSCRIBE"))
        result.append(("resend", "RESEND"))
    return tuple(result)


def _spec_tokens(path: str) -> tuple[str, callable[[], any]]:
    result = []
    if path == "/confirm":
        result.append(("valid",  lambda request: store.confirm_address("canary@example.com", 12345)))
        result.append(("invalid", lambda request: None))
    if path.startswith("/leave/ok"):
        result.append(("valid", lambda request: store.create_leave_request("0123456789")))
        result.append(("invalid", lambda request: None))
    return tuple(result)


def _spec_forms_actions(path: str) -> tuple[str, callable[[], any]]:
    result = []
    if path == "/join":
        result.append(("start",  lambda request: store.create_subscriber("9f3a")))
        result.append(("resend",  lambda request: store.create_subscriber("4b7c")))
        result.append(("confirm", lambda request: store.confirm_address("canary@example.com", 12345)))
    if path == "/services/request":
        result.append(("start",  lambda request: store.create_subscriber("9f3a")))
        result.append(("resend",  lambda request: store.create_subscriber("4b7c")))
        result.append(("confirm", lambda request: store.confirm_address("canary@example.com", 12345)))
    return tuple(result)


def route_inventory(app_main) -> list[RouteSpec]:
    result = []
    for route in app_main.app.routes:
        method = "GET"
        if route.methods and route.methods != {"HEAD"}:
            method = sorted(route.methods)[0]
        path = route.path
        access = classify_route(method, path)
        result.append(RouteSpec(method, path, access))
    return result


def check_site(app_main, store, tokens, content):
    ...

def main(argv: list[str] | None = None, out=print) -> int:
    args = list(sys.argv[1: if argv is None else argv)
     if args == ["--list"]:
        return list_routes(out=out)
    if args:
        out("Error: usage: python scripts/access_check.py [--list]")
        return 1
    try:
        return run(out=out)
    except Exception as error:
        out(
            "FAIL Access check: could not start the check (%s)"
            % type(error).__name__
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
