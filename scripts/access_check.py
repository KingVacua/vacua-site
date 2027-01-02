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

OWNER_TOKEN_CANARY = "access-owner-token-0123456789abcdef"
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
        "/read",
        "/productions",
        "/productions/submit",
        "/sponsor",
        "/pricing",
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
        "/fix/push-to-protected-main",
        "/fix/concurrency-cancel",
        "/fix/missing-permission",
        "/fix/pinned-tool-too-new",
        "/fix/flaky-network-step",
        "/fix/cve-strict-audit",
        "/fix/dead-model-id",
        "/fix/empty-table-regression",
        "/fix/one-timeout-in-a-large-suite",
        "/fix/leftover-node-warning",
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
        "/guides",
        "/guides/scheduled-workflow-fails",
        "/guides/unused-workflow-permissions",
        "/guides/workflow-concurrency",
        "/guides/workflow-queued-billing",
    }
)
PUBLIC_SUPPORT = frozenset(
    {
        "/healthz",
        "/robots.txt",
        "/ads.txt",
        "/sitemap.xml",
        "/structured-data.json",
        "/llms.txt",
        "/feed.xml",
        "/.well-known/security.txt",
        "/game/play/",
    }
)
PUBLIC_FORMS = frozenset({"/join", "/services/request", "/fix-log", "/read", "/productions/submit", "/csp-report"})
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
PUBLIC_FORM_STATUSES = frozenset({200, 204, 303, 400, 413, 422, 429})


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
        if path == "/fixes/{slug}":
            return "public redirect"
        if path in PUBLIC_PAGES:
            return "public page"
        if path in PUBLIC_SUPPORT:
            return "public support"
        if path in TOKEN_LINKS:
            return "public token link"
        if path in PUBLIC_STATIC:
            return "public static"
        if path in OWNER_PAGES:
            return "private owner"
    if method == "POST":
        if path in PUBLIC_FORMS:
            return "public form"
        if path in OWNER_ACTIONS:
            return "private owner action"
    return "private default"


def real_route_keys(app_main) -> list[tuple[str, str]]:
    """Return every real app route as (method, path), including mounts."""
    keys: list[tuple[str, str]] = []
    for route in app_main.app.routes:
        path = getattr(route, "path", "")
        if not path:
            continue
        methods = getattr(route, "methods", None)
        if methods:
            for method in sorted(methods):
                if method.upper() in ("HEAD", "OPTIONS"):
                    continue
                key = (method.upper(), path)
                if key not in keys:
                    keys.append(key)
        else:
            key = ("GET", path)
            if key not in keys:
                keys.append(key)
    return keys


def route_inventory(app_main) -> list[RouteSpec]:
    """Return every real route with a public or private access label."""
    return [
        RouteSpec(method, path, classify_route(method, path))
        for method, path in real_route_keys(app_main)
    ]


def public_file_findings() -> list[str]:
    """Return one FAIL line for each unsafe public template or static file."""
    findings = [
        "FAIL Access check: file=%s" % problem
        for problem in guard_files.public_file_problems(ROOT)
    ]
    return sorted(findings)


def _load_app():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import main as app_main
    from app import store, tokens
    from app.content import CONTENT

    return app_main, store, tokens, CONTENT


@contextmanager
def check_environment():
    """Use a temporary SQLite file and fake settings for the check."""
    with tempfile.TemporaryDirectory(prefix="vacua-access-check-") as folder:
        overrides = dict(CHECK_ENV)
        overrides["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "access.db")
        overrides["VACUA_EMAIL_LOG"] = os.path.join(folder, "mail.log")
        previous = {key: os.environ.get(key) for key in overrides}
        os.environ.update(overrides)
        logger = logging.getLogger("app.main")
        old_level = logger.level
        logger.setLevel(logging.ERROR)
        try:
            yield folder
        finally:
            logger.setLevel(old_level)
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _seed_private_data(app_main, store, tokens) -> tuple[dict, list[str]]:
    store.ensure_table()
    if store.add(WAITLIST_CANARY_EMAIL) != "ok":
        raise RuntimeError("could not seed the waitlist canary")
    if store.add(REMOVAL_EMAIL) != "ok":
        raise RuntimeError("could not seed the removal row")
    leave_token = tokens.make_leave_token()
    if not store.set_leave_token(
        REMOVAL_EMAIL, tokens.fingerprint(leave_token)
    ):
        raise RuntimeError("could not seed the leave token")
    confirm_token = tokens.make(CONFIRM_EMAIL)
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=tokens.TTL_SECONDS
    )
    status = store.begin(
        CONFIRM_EMAIL,
        tokens.fingerprint(confirm_token),
        expires_at,
        "landing",
        verified=True,
    )
    if status != "new":
        raise RuntimeError("could not seed the confirm row")
    expired_token = tokens.make(
        CONFIRM_EMAIL, now=time.time() - 3 * 86400
    )
    status, request_id = store.add_service_request_with_id(
        REQUEST_NAME,
        REQUEST_EMAIL,
        REQUEST_REPOSITORY,
        REQUEST_NOTE,
        verified=True,
        mail_status="",
    )
    if status != "ok" or request_id is None:
        raise RuntimeError("could not seed the service request")
    if not store.set_service_request_owner_note(request_id, OWNER_NOTE):
        raise RuntimeError("could not seed the owner note")

    app_main._owner_customers = lambda: (
        [
            {
                "repository": CUSTOMER_REPOSITORY,
                "state": CUSTOMER_STATE,
                "updated": "2026-12-18T00:00:00Z",
            }
        ],
        False,
    )
    seeded = {
        "request_id": request_id,
        "leave_token": leave_token,
        "confirm_token": confirm_token,
        "expired_token": expired_token,
    }
    markers = [
        WAITLIST_CANARY_EMAIL,
        REMOVAL_EMAIL,
        CONFIRM_EMAIL,
        REQUEST_NAME,
        REQUEST_EMAIL,
        REQUEST_REPOSITORY,
        REQUEST_NOTE,
        OWNER_NOTE,
        CUSTOMER_REPOSITORY,
        CUSTOMER_STATE,
        OWNER_TOKEN_CANARY,
        SECRET_KEY_CANARY,
        RESEND_KEY_CANARY,
        leave_token,
        confirm_token,
        expired_token,
        os.environ.get("DATABASE_URL", ""),
        os.environ.get("VACUA_EMAIL_LOG", ""),
    ]
    return seeded, [marker for marker in markers if marker]


def _request_path(spec: RouteSpec, request_id: int) -> str:
    path = re.sub(
        r"\{[^}]*request_id[^}]*\}", str(request_id), spec.path
    )
    return re.sub(r"\{[^}]+\}", "1", path)


def _client(app_main):
    from fastapi.testclient import TestClient

    return TestClient(app_main.app)


def _headers_with_ip(index: int, extra: dict | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    headers["X-Forwarded-For"] = "198.51.100.%d" % (10 + index % 200)
    return headers


def _call(client, index, method, path, headers=None, data=None):
    client.cookies.clear()
    return client.request(
        method,
        path,
        headers=_headers_with_ip(index, headers),
        data=data,
        follow_redirects=False,
    )


def _call_follow(client, index, path, headers=None):
    client.cookies.clear()
    request_headers = _headers_with_ip(index, headers)
    first = client.get(path, headers=request_headers, follow_redirects=False)
    final = first
    if first.status_code in REDIRECT_STATUSES:
        location = first.headers.get("location", "")
        if location.startswith("/"):
            final = client.get(
                location, headers=request_headers, follow_redirects=False
            )
        else:
            final = None
    return first, final


def _response_text_for_leaks(response) -> str:
    parts = [response.text or ""]
    for name, value in response.headers.items():
        parts.append("%s: %s" % (name, value))
    return "\n".join(parts)


def _leak_findings(label: str, response, markers: list[str]) -> list[str]:
    if response is None:
        return ["FAIL Access check: %s had no safe response" % label]
    text = _response_text_for_leaks(response)
    findings: list[str] = []
    for marker in markers:
        if marker and marker in text:
            findings.append(
                "FAIL Access check: %s leaked a seeded private value or token"
                % label
            )
            break
    body = response.text or ""
    if any(
        probe and probe in body
        for probe in (BAD_OWNER_COOKIE, BAD_LEAVE_COOKIE, MADE_UP_TOKEN)
    ):
        findings.append(
            "FAIL Access check: %s echoed a supplied probe value" % label
        )
    if "owner_form" in body:
        findings.append(
            "FAIL Access check: %s leaked the owner form field" % label
        )
    return findings


def _is_refusal_or_redirect(response) -> bool:
    status = response.status_code
    return 400 <= status < 500 or status in REDIRECT_STATUSES


def _validate_route_case(
    spec: RouteSpec,
    mode: str,
    response,
    markers: list[str],
    content: dict,
) -> list[str]:
    label = "%s %s [%s] (%s)" % (spec.method, spec.path, spec.access, mode)
    findings = _leak_findings(label, response, markers)
    status = response.status_code
    content_type = response.headers.get("content-type", "").lower()

    if spec.access == "public page":
        if status != 200:
            findings.append(
                "FAIL Access check: %s answered HTTP %d, expected 200"
                % (label, status)
            )
        elif "text/html" not in content_type:
            findings.append(
                "FAIL Access check: %s did not answer HTML" % label
            )
        elif "<main" not in response.text:
            findings.append(
                "FAIL Access check: %s has no main content" % label
            )
    elif spec.access == "public redirect":
        if status != 301 or response.headers.get("location") != "/fix/1":
            findings.append("FAIL Access check: %s did not redirect to the canonical fix" % label)
    elif spec.access == "public support":
        if status != 200:
            findings.append(
                "FAIL Access check: %s answered HTTP %d, expected 200"
                % (label, status)
            )
        elif not response.text.strip():
            findings.append(
                "FAIL Access check: %s answered with an empty body" % label
            )
    elif spec.access == "public static":
        if status not in (200,) and status not in REDIRECT_STATUSES:
            findings.append(
                "FAIL Access check: %s answered HTTP %d, expected 200 or a redirect"
                % (label, status)
            )
    elif spec.access == "public form":
        if status not in PUBLIC_FORM_STATUSES:
            findings.append(
                "FAIL Access check: %s answered HTTP %d, expected a safe form answer"
                % (label, status)
            )
        elif status != 204 and not (response.text or "").strip():
            findings.append(
                "FAIL Access check: %s answered with an empty body" % label
            )
    elif spec.access == "public token link":
        if spec.path == "/leave":
            expected = content["leave_result"]["invalid"]["heading"]
            if status == 200:
                if expected not in response.text:
                    findings.append(
                        "FAIL Access check: %s showed no plain invalid-link message"
                        % label
                    )
            elif not _is_refusal_or_redirect(response):
                findings.append(
                    "FAIL Access check: %s answered HTTP %d without a token"
                    % (label, status)
                )
        elif spec.path == "/confirm":
            if status == 200:
                expected = content["home"]["errors"]["link"]
                if expected not in response.text:
                    findings.append(
                        "FAIL Access check: %s showed no plain error message"
                        % label
                    )
            elif status in REDIRECT_STATUSES:
                location = response.headers.get("location", "")
                if not location.startswith("/?error="):
                    findings.append(
                        "FAIL Access check: %s redirected to %r without a token"
                        % (label, location)
                    )
            elif not _is_refusal_or_redirect(response):
                findings.append(
                    "FAIL Access check: %s answered HTTP %d without a token"
                    % (label, status)
                )
    elif spec.access in ("private owner", "private owner action", "private default"):
        if not _is_refusal_or_redirect(response):
            findings.append(
                "FAIL Access check: %s answered HTTP %d without valid access"
                % (label, status)
            )
        if response.headers.get("set-cookie"):
            findings.append(
                "FAIL Access check: %s set a cookie without valid access" % label
            )
    return findings


def _row_confirmed(store, email: str) -> bool:
    for row in store.owner_waitlist(100):
        if row.get("email") == email:
            return bool(row.get("confirmed"))
    return False


def _row_exists(store, email: str) -> bool:
    return any(
        row.get("email") == email for row in store.owner_waitlist(100)
    )


def _service_request_state(store, request_id: int) -> tuple[bool, str]:
    for row in store.owner_service_requests(100):
        if row.get("id") == request_id:
            return bool(row.get("handled")), str(row.get("owner_note", ""))
    return True, "missing"


def _token_link_cases(
    client,
    store,
    content,
    markers: list[str],
    seeded: dict,
    start_index: int,
) -> tuple[list[str], int]:
    findings: list[str] = []
    cases = 0
    index = start_index

    def next_index() -> int:
        nonlocal index
        value = index
        index += 1
        return value

    def check_plain(
        label: str,
        path: str,
        expected_phrase: str,
        state_ok,
        state_message: str,
    ) -> None:
        nonlocal cases
        cases += 1
        first, final = _call_follow(client, next_index(), path)
        findings.extend(_leak_findings(label, first, markers))
        if final is not first:
            findings.extend(_leak_findings(label, final, markers))
        if final is None:
            findings.append(
                "FAIL Access check: %s redirected outside this site" % label
            )
        elif final.status_code != 200:
            findings.append(
                "FAIL Access check: %s answered HTTP %d, expected a plain 200 message"
                % (label, final.status_code)
            )
        elif expected_phrase not in final.text:
            findings.append(
                "FAIL Access check: %s showed no plain message" % label
            )
        if not state_ok():
            findings.append(
                "FAIL Access check: %s %s" % (label, state_message)
            )

    confirm_token = seeded["confirm_token"]
    expired_token = seeded["expired_token"]
    leave_token = seeded["leave_token"]

    # Confirm link: invalid tokens first, then one valid use and one reuse.
    if _row_confirmed(store, CONFIRM_EMAIL):
        findings.append(
            "FAIL Access check: seeded confirm row was already confirmed"
        )
    check_plain(
        "GET /confirm [public token link] (wrong token)",
        "/confirm?token=" + quote(MADE_UP_TOKEN),
        content["home"]["errors"]["link"],
        lambda: not _row_confirmed(store, CONFIRM_EMAIL),
        "confirmed the row with a wrong token",
    )
    check_plain(
        "GET /confirm [public token link] (empty token)",
        "/confirm?token=",
        content["home"]["errors"]["link"],
        lambda: not _row_confirmed(store, CONFIRM_EMAIL),
        "confirmed the row with an empty token",
    )
    check_plain(
        "GET /confirm [public token link] (expired token)",
        "/confirm?token=" + quote(expired_token),
        content["home"]["errors"]["expired"],
        lambda: not _row_confirmed(store, CONFIRM_EMAIL),
        "confirmed the row with an expired token",
    )
    check_plain(
        "GET /confirm [public token link] (valid token)",
        "/confirm?token=" + quote(confirm_token),
        content["home"]["states"]["confirmed"]["heading"],
        lambda: _row_confirmed(store, CONFIRM_EMAIL),
        "did not confirm the row with a valid token",
    )
    check_plain(
        "GET /confirm [public token link] (reused token)",
        "/confirm?token=" + quote(confirm_token),
        content["home"]["states"]["already"]["body"],
        lambda: _row_confirmed(store, CONFIRM_EMAIL),
        "changed the row when a used token was sent again",
    )

    # Leave link: invalid tokens first, then one valid use and one reuse.
    if not _row_exists(store, REMOVAL_EMAIL):
        findings.append(
            "FAIL Access check: seeded removal row is missing"
        )
    for mode, value in (
        ("wrong token", MADE_UP_TOKEN),
        ("empty token", ""),
        ("expired token", expired_token),
    ):
        check_plain(
            "GET /leave [public token link] (%s)" % mode,
            "/leave?token=" + quote(value),
            content["leave_result"]["invalid"]["heading"],
            lambda: _row_exists(store, REMOVAL_EMAIL),
            "removed the row without a valid token",
        )
    check_plain(
        "GET /leave [public token link] (valid token)",
        "/leave?token=" + quote(leave_token),
        content["leave_result"]["removed"]["heading"],
        lambda: not _row_exists(store, REMOVAL_EMAIL),
        "did not remove the row with a valid token",
    )
    check_plain(
        "GET /leave [public token link] (reused token)",
        "/leave?token=" + quote(leave_token),
        content["leave_result"]["invalid"]["heading"],
        lambda: not _row_exists(store, REMOVAL_EMAIL),
        "changed the row when a used token was sent again",
    )
    return findings, cases


def check_site(app_main, store, tokens, content) -> tuple[list[str], int, int]:
    """Run every route case and return (findings, routes_checked, cases)."""
    inventory = route_inventory(app_main)
    findings: list[str] = []
    seeded, markers = _seed_private_data(app_main, store, tokens)
    client = _client(app_main)
    cases = 0
    index = 1

    for spec in inventory:
        path = _request_path(spec, seeded["request_id"])
        for mode in ("no cookie", "bad cookie", "made-up token"):
            index += 1
            cases += 1
            headers: dict[str, str] = {}
            data = None
            request_path = path
            if mode == "bad cookie":
                headers["Cookie"] = (
                    "vacua_owner=%s; vacua_leave=%s"
                    % (BAD_OWNER_COOKIE, BAD_LEAVE_COOKIE)
                )
            elif mode == "made-up token":
                separator = "&" if "?" in request_path else "?"
                request_path = (
                    request_path
                    + separator
                    + "token="
                    + quote(MADE_UP_TOKEN)
                )
            if spec.method == "POST":
                if spec.access == "private owner action":
                    data = {
                        "owner_form": MADE_UP_TOKEN,
                        "note": MADE_UP_TOKEN,
                    }
                else:
                    data = {}
            try:
                response = _call(
                    client,
                    index,
                    spec.method,
                    request_path,
                    headers=headers,
                    data=data,
                )
            except Exception as error:  # noqa: BLE001 - report plainly
                findings.append(
                    "FAIL Access check: %s %s [%s] (%s) request failed: %s"
                    % (
                        spec.method,
                        spec.path,
                        spec.access,
                        mode,
                        type(error).__name__,
                    )
                )
                continue
            findings.extend(
                _validate_route_case(spec, mode, response, markers, content)
            )

    handled, note = _service_request_state(store, seeded["request_id"])
    if handled or note != OWNER_NOTE:
        findings.append(
            "FAIL Access check: an unauthorized owner action changed the saved request"
        )
    if store.count_service_requests() != 1:
        findings.append(
            "FAIL Access check: an anonymous form call changed the stored request count"
        )
    if not _row_exists(store, WAITLIST_CANARY_EMAIL):
        findings.append(
            "FAIL Access check: the seeded waitlist canary row was changed"
        )

    token_findings, token_cases = _token_link_cases(
        client, store, content, markers, seeded, index + 1
    )
    findings.extend(token_findings)
    cases += token_cases
    if not inventory:
        findings.append("FAIL Access check: no routes were checked")
    return findings, len(inventory), cases


def run(out=print) -> int:
    with check_environment() as _folder:
        try:
            file_findings = public_file_findings()
        except Exception as error:  # noqa: BLE001
            out(
                "FAIL Access check: could not check public files (%s)"
                % type(error).__name__
            )
            return 1
        if file_findings:
            for finding in file_findings:
                out(finding)
            return 1
        app_main, store, tokens, content = _load_app()
        template_findings = [
            "FAIL Access check: file=%s" % problem
            for problem in guard_files.template_env_problems(
                app_main.templates.env, ROOT
            )
        ]
        if template_findings:
            for finding in sorted(template_findings):
                out(finding)
            return 1
        original_customers = app_main._owner_customers
        try:
            findings, route_count, case_count = check_site(
                app_main, store, tokens, content
            )
        except Exception as error:
            out(
                "FAIL Access check: could not run the check (%s)"
                % type(error).__name__
            )
            return 1
        finally:
            app_main._owner_customers = original_customers
        findings = sorted(dict.fromkeys(findings))
        for finding in findings:
            out(finding)
        if findings:
            out(
                "FAIL Access check: %d routes and %d cases checked, %d problem(s) found."
                % (route_count, case_count, len(findings))
            )
            return 1
        out(
            "PASS Access check: %d routes and %d cases checked, no private data leaks."
            % (route_count, case_count)
        )
        return 0


def list_routes(out=print) -> int:
    with check_environment() as _folder:
        app_main, _store, _tokens, _content = _load_app()
        for line in sorted(spec.line() for spec in route_inventory(app_main)):
            out(line)
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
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
