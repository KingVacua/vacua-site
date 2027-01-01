#!/usr/bin/env python3
"""Check every public link, asset, anchor, form and closed path.

Render every public page state through the app test client, then walk every
href, src, form action and form method. Each link must work: internal paths
answer with a success status, static files answer 200 with the right content
type, anchors exist, form posts reach an existing route, and outside links use
https and stay on the allowed set.

The check also probes paths that are not public. Each must answer 404 or a
safe redirect without auth, and no public page may link to one.

Usage:
    python scripts/link_check.py

It prints one plain line per finding and exits non-zero. When clean, it prints
one plain line with the number of pages and links checked.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import guard_files

CHECK_ENV = {
    "VACUA_SECRET_KEY": "public-words-check-key",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
    "VACUA_EMAIL_PROVIDER": "log",
    "VACUA_OWNER_TOKEN": "",
    "VACUA_INTAKE_URL": "",
    "VACUA_INTAKE_TOKEN": "",
    "VACUA_BASE_URL": "",
}

# The site has no outside web links today. Keep this set empty unless a later
# change adds an approved outside address. The contact mailto address comes
# from the site content, so no new address is added here.
ALLOWED_EXTERNAL_URLS = frozenset(
    {
        "https://paypal.me/Jermontpowell",
        "https://cash.app/$Jermontpowell6",
        "https://open.spotify.com/track/67iwvByqBnLRyAR9KmFHK6",
        "https://policies.google.com/technologies/partner-sites",
    }
)
ALLOWED_EXTERNAL_HOSTS = frozenset()

PUBLIC_SUPPORT_PATHS = frozenset(
    {
        "/healthz",
        "/robots.txt",
        "/sitemap.xml",
        "/structured-data.json",
        "/llms.txt",
        "/feed.xml",
        "/.well-known/security.txt",
        "/ads.txt",
        "/game/play/",
        "/join",
        "/services/request",
        "/leave",
        "/confirm",
    }
)

REDIRECT_STATUSES = (301, 302, 303, 307, 308)
STATIC_TYPES = {
    ".css": ("text/css",),
    ".js": ("text/javascript", "application/javascript"),
    ".mjs": ("text/javascript", "application/javascript"),
    ".png": ("image/png",),
    ".jpg": ("image/jpeg",),
    ".jpeg": ("image/jpeg",),
    ".gif": ("image/gif",),
    ".svg": ("image/svg+xml",),
    ".webp": ("image/webp",),
    ".ico": ("image/x-icon", "image/vnd.microsoft.icon"),
    ".woff": ("font/woff",),
    ".woff2": ("font/woff2",),
    ".ttf": ("font/ttf",),
}

# Explicit paths outside the app route table that a visitor must never reach.
# Route discovery below adds every non-public app route too.
NON_PUBLIC_PROBES = (
    ("GET", "/owner"),
    ("GET", "/owner/"),
    ("GET", "/owner?token=not-a-real-token"),
    ("GET", "/owner/secret-token"),
    ("GET", "/owner/token/secret-token"),
    ("POST", "/owner/requests/1/start-audit"),
    ("POST", "/owner/requests/1/handled"),
    ("POST", "/owner/requests/1/note"),
    ("GET", "/health"),
    ("GET", "/docs"),
    ("GET", "/docs/"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
    ("GET", "/scripts/"),
    ("GET", "/scripts/link_check.py"),
    ("GET", "/scripts/public_words_check.py"),
    ("GET", "/reports/"),
    ("GET", "/reports/guard-breaks-2026-12-17.md"),
    ("GET", "/customers/"),
    ("GET", "/customers/index.json"),
    ("GET", "/KingVacua/vacua-site"),
    ("GET", "/KingVacua/pre-push-audit"),
    ("GET", "/Stocks-Financial"),
    ("GET", "/apollyon-core"),
    ("GET", "/app/"),
    ("GET", "/app/main.py"),
    ("GET", "/.git/config"),
    ("GET", "/render.yaml"),
    ("GET", "/README.md"),
    ("GET", "/LAUNCH.md"),
    ("GET", "/token/secret-token"),
    ("GET", "/reports/token-secret"),
    ("GET", "/anything-token/secret"),
    ("GET", "/static/../app/main.py"),
    ("GET", "/static/%2e%2e/app/main.py"),
)


class Page:
    def __init__(self, label: str, url: str, html: str):
        self.label = label
        self.url = url
        self.html = html


class PageParser(HTMLParser):
    """Collect links, forms and anchors from one page HTML string."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.forms = []
        self.anchors = set()

    def _handle(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        if values.get("id", "").strip():
            self.anchors.add(values["id"].strip())
        if tag == "a" and values.get("name", "").strip():
            self.anchors.add(values["name"].strip())
        for attr in ("href", "src"):
            if attr in values:
                self.links.append((tag, attr, values.get(attr, "").strip()))
        if tag == "form":
            self.forms.append(
                {
                    "action": values.get("action", "").strip(),
                    "method": values.get("method", "get").strip().lower(),
                }
            )

    def handle_starttag(self, tag, attrs):
        self._handle(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._handle(tag, attrs)


def parse_page(html: str) -> PageParser:
    parser = PageParser()
    parser.feed(html)
    return parser


def anchors_in(html: str) -> set[str]:
    return parse_page(html).anchors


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
    with tempfile.TemporaryDirectory(prefix="vacua-link-check-") as folder:
        overrides = dict(CHECK_ENV)
        overrides["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "links.db")
        previous = {key: os.environ.get(key) for key in overrides}
        os.environ.update(overrides)
        logger = logging.getLogger("app.main")
        old_level = logger.level
        logger.setLevel(logging.ERROR)
        try:
            yield
        finally:
            logger.setLevel(old_level)
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def public_paths(app_main) -> frozenset[str]:
    return frozenset(app_main.PUBLIC_PAGES) | PUBLIC_SUPPORT_PATHS


def _public_state_pages(
    client, app_main, store, tokens, errors: list[str] | None = None
) -> list[Page]:
    client.cookies.clear()
    pages: list[Page] = []
    local_errors: list[str] = []
    if errors is None:
        errors = local_errors

    def add(label: str, url: str) -> None:
        try:
            answer = client.get(url, follow_redirects=False)
        except Exception as error:  # noqa: BLE001 - report instead of crashing
            errors.append(
                "FAIL: page=%s url=%s could not be loaded: %s"
                % (label, url, _error_detail(error))
            )
            return
        if answer.status_code >= 500:
            errors.append(
                "FAIL: page=%s url=%s answered HTTP %d"
                % (label, url, answer.status_code)
            )
            return
        pages.append(Page(label, url, answer.text))

    add("page: /", "/")
    for error in ("bad", "offline", "link", "expired"):
        add("page: /?error=%s" % error, "/?error=" + error)
    add("page: /?confirmed=1", "/?confirmed=1")
    add("page: /?already=1", "/?already=1")
    add("page: /?joined=1&mail=sent", "/?joined=1&mail=sent")
    add("page: /?joined=1&mail=pending", "/?joined=1&mail=pending")
    add("page: /?joined=1&mail=off", "/?joined=1&mail=off")
    add("page: /?joined=1&mail=failed", "/?joined=1&mail=failed")
    for path in app_main.PUBLIC_PAGES:
        if path != "/":
            add("page: %s" % path, path)
    add("page: /no-such-page", "/no-such-page")

    client.cookies.clear()
    client.cookies.set("vacua_leave", "sampleLeaveToken0123456789")
    add("signup link: check email", "/?joined=1&mail=sent")
    client.cookies.clear()

    add("leave result: invalid", "/leave")
    leave_token = "sampleLeaveToken0123456789"
    try:
        store.ensure_table()
        if store.add("link-check@example.com") != "ok":
            raise RuntimeError("could not seed the leave row")
        if not store.set_leave_token(
            "link-check@example.com", tokens.fingerprint(leave_token)
        ):
            raise RuntimeError("could not seed the leave token")
        add("leave result: removed", "/leave?token=" + leave_token)
    except Exception as error:  # noqa: BLE001 - report instead of skipping
        errors.append(
            "FAIL: page=leave result: removed could not be loaded: %s"
            % _error_detail(error)
        )
    return pages


def _static_type_problem(path: str, headers) -> str | None:
    expected = STATIC_TYPES.get(Path(path).suffix.lower())
    if expected is None:
        return "static file has an unknown type"
    actual = (headers.get("content-type", "") or "").split(";", 1)[0].strip().lower()
    if actual not in expected:
        return "static file content type is %r, expected %s" % (
            actual or "missing",
            " or ".join(expected),
        )
    return None


def _is_allowed_external(url: str) -> bool:
    if url in ALLOWED_EXTERNAL_URLS:
        return True
    host = (urlsplit(url).hostname or "").lower()
    return bool(host and host in ALLOWED_EXTERNAL_HOSTS)


SENSITIVE_QUERY_NAMES = frozenset(
    {
        "token",
        "key",
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "auth",
        "access_token",
        "owner_form",
        "email",
        "code",
        "signature",
        "sig",
    }
)
ALLOWED_LEAVE_QUERY = re.compile(r"^token=[A-Za-z0-9_-]+$")
TOKEN_VALUE_RE = re.compile(
    r"(?i)(?:ghp_|github_pat_|re_|sk-|bearer\s+)[A-Za-z0-9._-]{6,}"
    r"|(?<![A-Za-z0-9])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])[0-9a-f]{32,}(?![A-Za-z0-9])"
)


def _query_secret_problem(path: str, query: str, fragment: str) -> str | None:
    """Reject query or fragment values that carry a secret or token."""
    if path == "/leave" and query and ALLOWED_LEAVE_QUERY.match(query) and not fragment:
        return None
    for part in (query, fragment):
        if not part:
            continue
        if TOKEN_VALUE_RE.search(part):
            return "link has a token or secret value"
        for name, value in parse_qsl(part, keep_blank_values=True):
            lower = name.strip().lower()
            if lower in SENSITIVE_QUERY_NAMES or lower.endswith("_token"):
                return "link has a query token or secret"
            if value and TOKEN_VALUE_RE.search(value):
                return "link has a token or secret value"
    return None


def public_file_findings() -> list[str]:
    """Return one FAIL line for each unsafe public template or static file."""
    findings = []
    for problem in guard_files.public_file_problems(
        ROOT,
        frozenset(STATIC_TYPES),
        guard_files.TEMPLATE_SUFFIXES,
    ):
        findings.append("FAIL: file=%s" % problem)
    return sorted(findings)


def _error_detail(error: Exception) -> str:
    name = getattr(error, "name", None) or getattr(error, "filename", None)
    if name:
        return "%s (%s)" % (type(error).__name__, name)
    return type(error).__name__


def _fetch(client, path: str):
    try:
        return client.get(path, follow_redirects=False), None
    except Exception as error:  # noqa: BLE001 - report instead of crashing
        return None, "%s: %s" % (type(error).__name__, " ".join(str(error).split()))


def _check_internal(
    page: Page,
    target_path: str,
    target_query: str,
    fragment: str,
    raw: str,
    client,
    app_main,
    content,
) -> list[str]:
    found: list[str] = []
    path = target_path or "/"
    allowed = public_paths(app_main)
    request_path = path + (("?" + target_query) if target_query else "")

    if raw.startswith("#"):
        if unquote(fragment) not in anchors_in(page.html):
            return ["anchor #%s was not found on %s" % (fragment, path)]
        return []

    if path.startswith("/static/"):
        static_problem = guard_files.static_file_problem(
            path, ROOT, frozenset(STATIC_TYPES)
        )
        if static_problem:
            return [static_problem]
        answer, error = _fetch(client, request_path)
        if error:
            return ["static file request failed: %s" % error]
        if answer.status_code != 200:
            return ["static file answered HTTP %d, expected 200" % answer.status_code]
        problem = _static_type_problem(path, answer.headers)
        if problem:
            found.append(problem)
        return found

    answer, error = _fetch(client, request_path)
    if error:
        return ["internal link request failed: %s" % error]
    status = answer.status_code
    target_html = answer.text

    if path not in allowed:
        if status == 200:
            found.append("links to a non-public path")
        else:
            found.append("links to a non-public path (HTTP %d)" % status)
        return found

    if not (200 <= status < 400):
        found.append("internal link answered HTTP %d, expected 200" % status)
        return found

    if fragment:
        if unquote(fragment) not in anchors_in(target_html):
            found.append("anchor #%s was not found on %s" % (fragment, path))
    return found


def check_link(
    page: Page,
    raw: str,
    client,
    app_main,
    content,
) -> list[str]:
    value = raw.strip()
    if not value:
        return ["link is empty"]

    current_path = urlsplit(page.url).path or "/"
    parts = urlsplit(value)
    scheme = parts.scheme.lower()

    if scheme in ("http", "https"):
        host = (parts.hostname or "").lower()
        own_hosts = {
            (content["site"]["domain"].split("://")[-1].split("/")[0] or "").lower()
        }
        if not host:
            return ["link has no host"]
        if parts.username or parts.password:
            return ["link has credentials or a secret"]
        if host in own_hosts:
            if scheme != "https":
                return ["link to this site must use https"]
            secret_problem = _query_secret_problem(
                parts.path or "/", parts.query, parts.fragment
            )
            if secret_problem:
                return [secret_problem]
            return _check_internal(
                page,
                parts.path or "/",
                parts.query,
                parts.fragment,
                value,
                client,
                app_main,
                content,
            )
        if scheme != "https":
            return ["external link must use https"]
        if not _is_allowed_external(value):
            return ["external link is not in the allowed set"]
        return []

    if scheme == "mailto":
        secret_problem = _query_secret_problem("", parts.query, parts.fragment)
        if secret_problem:
            return [secret_problem]
        address = parts.path.strip().lower()
        allowed = {content["contact"]["address"].strip().lower()}
        if address in allowed:
            return []
        return ["email link is not in the allowed set"]

    if scheme:
        return ["unsupported link scheme: %s" % scheme]

    if value.startswith("//"):
        return ["external link must use https"]

    if value.startswith("#"):
        secret_problem = _query_secret_problem(current_path, "", parts.fragment)
        if secret_problem:
            return [secret_problem]
        return _check_internal(
            page, current_path, "", parts.fragment, value, client, app_main, content
        )

    if value.startswith("?"):
        secret_problem = _query_secret_problem(
            current_path, parts.query, parts.fragment
        )
        if secret_problem:
            return [secret_problem]
        return _check_internal(
            page,
            current_path,
            parts.query,
            parts.fragment,
            value,
            client,
            app_main,
            content,
        )

    if value.startswith("/"):
        path = parts.path or "/"
        query = parts.query
    else:
        joined = urlsplit(urljoin("http://testserver" + current_path, value))
        path = joined.path or "/"
        query = joined.query
    secret_problem = _query_secret_problem(path, query, parts.fragment)
    if secret_problem:
        return [secret_problem]
    return _check_internal(
        page, path, query, parts.fragment, value, client, app_main, content
    )


def _check_form(page: Page, form: dict, client, app_main) -> list[str]:
    reasons: list[str] = []
    action = form.get("action", "")
    method = form.get("method", "get").strip().lower()

    if method != "post":
        reasons.append("form method must be post, found %r" % (method or "get"))
    if not action:
        reasons.append("form has no action")
        return reasons

    parts = urlsplit(action)
    if parts.scheme or parts.netloc or action.startswith("//"):
        reasons.append("form action must be an internal path")
        return reasons

    path = parts.path or "/"
    allowed = public_paths(app_main)
    if path not in allowed:
        reasons.append("form action points to a non-public path")
    secret_problem = _query_secret_problem(path, parts.query, parts.fragment)
    if secret_problem:
        reasons.append("form action has a query token or secret")

    request_path = path + (("?" + parts.query) if parts.query else "")
    try:
        answer = client.post(request_path, data={}, follow_redirects=False)
    except Exception as error:  # noqa: BLE001 - report instead of crashing
        reasons.append(
            "form action request failed: %s: %s"
            % (type(error).__name__, " ".join(str(error).split()))
        )
        return reasons
    if answer.status_code in (404, 405) or answer.status_code >= 500:
        reasons.append(
            "form action answered HTTP %d, expected an existing route"
            % answer.status_code
        )
    return reasons


def check_page(
    page: Page,
    client,
    app_main=None,
    content=None,
) -> tuple[list[str], int]:
    """Return (findings, links_checked) for one rendered page."""
    if app_main is None or content is None:
        loaded_main, _, _, loaded_content = _load_app()
        app_main = app_main or loaded_main
        content = content or loaded_content
    parser = parse_page(page.html)
    findings: list[str] = []
    checked = 0

    for _tag, _attr, raw in parser.links:
        checked += 1
        for reason in check_link(page, raw, client, app_main, content):
            findings.append(
                "FAIL: page=%s link=%s reason=%s" % (page.label, raw, reason)
            )

    for form in parser.forms:
        checked += 1
        link = form.get("action") or "form method=%s" % form.get("method", "get")
        for reason in _check_form(page, form, client, app_main):
            findings.append(
                "FAIL: page=%s link=%s reason=%s" % (page.label, link, reason)
            )
    return findings, checked


def check_pages(
    pages,
    client,
    app_main=None,
    content=None,
) -> tuple[list[str], int, int]:
    """Check a list of pages. Return (findings, pages_checked, links_checked)."""
    if app_main is None or content is None:
        loaded_main, _, _, loaded_content = _load_app()
        app_main = app_main or loaded_main
        content = content or loaded_content
    findings: list[str] = []
    links_checked = 0
    for page in pages:
        page_findings, page_links = check_page(
            page, client, app_main=app_main, content=content
        )
        findings.extend(page_findings)
        links_checked += page_links
    return findings, len(pages), links_checked


def non_public_probes(app_main) -> list[tuple[str, str]]:
    """Return (method, path) pairs for closed routes and known internal paths."""
    allowed = public_paths(app_main)
    probes: list[tuple[str, str]] = list(NON_PUBLIC_PROBES)
    for route in app_main.app.routes:
        path = getattr(route, "path", "")
        if not path or path == "/static" or path.startswith("/static/"):
            continue
        if path == "/csp-report":
            continue
        if "webhook" in path.lower():
            continue
        if path in allowed:
            continue
        methods = getattr(route, "methods", None) or set()
        candidate = re.sub(r"\{[^}]+\}", "1", path)
        if "GET" in methods:
            probes.append(("GET", candidate))
        if "POST" in methods:
            probes.append(("POST", candidate))
    seen = set()
    unique: list[tuple[str, str]] = []
    for method, path in probes:
        key = (method.upper(), path)
        if key not in seen:
            seen.add(key)
            unique.append(key)
    return unique


def _probe_is_closed(client, method: str, path: str, allowed: frozenset[str]):
    try:
        answer = client.request(method, path, follow_redirects=False)
    except Exception as error:  # noqa: BLE001 - report instead of crashing
        return "request failed: %s: %s" % (
            type(error).__name__,
            " ".join(str(error).split()),
        )
    if answer.status_code == 404:
        return None
    if answer.status_code in REDIRECT_STATUSES:
        location = answer.headers.get("location", "")
        target = urlsplit(urljoin("http://testserver" + path, location))
        target_path = target.path or "/"
        if target_path in allowed or target_path.startswith("/static/"):
            return None
        try:
            final = client.request(method, path, follow_redirects=True)
        except Exception as error:  # noqa: BLE001 - report instead of crashing
            return "redirect request failed: %s: %s" % (
                type(error).__name__,
                " ".join(str(error).split()),
            )
        if final.status_code == 404:
            return None
        return "HTTP %d redirect to non-public %s then HTTP %d" % (
            answer.status_code,
            target_path,
            final.status_code,
        )
    return "HTTP %d, expected 404 or safe redirect" % answer.status_code


def _clear_owner_tries(app_main) -> None:
    """Give each closed-route probe its own owner-try budget."""
    store_obj = getattr(app_main, "store", None)
    if store_obj is None or not getattr(store_obj, "enabled", lambda: False)():
        return
    try:
        with store_obj._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "delete from address_attempts where scope = 'owner'"
                )
            conn.commit()
    except Exception:
        return


def check_non_public(client, app_main) -> list[str]:
    """Return findings for any non-public route that can be reached without auth."""
    client.cookies.clear()
    allowed = public_paths(app_main)
    findings: list[str] = []
    for method, path in non_public_probes(app_main):
        _clear_owner_tries(app_main)
        reason = _probe_is_closed(client, method, path, allowed)
        if reason:
            findings.append(
                "FAIL: page=internal link=%s reason=%s" % (path, reason)
            )
    return findings


def run(
    out=print,
    pages=None,
    client=None,
    app_main=None,
    store=None,
    tokens=None,
    content=None,
) -> int:
    """Check the public site and print plain result lines.

    Tests may pass custom pages, client, or app objects. With no arguments, the
    check uses a temporary SQLite database and the real app test client.
    """
    def execute() -> int:
        loaded_main, loaded_store, loaded_tokens, loaded_content = _load_app()
        app_obj = app_main or loaded_main
        store_obj = store or loaded_store
        tokens_obj = tokens or loaded_tokens
        content_obj = content or loaded_content
        if client is None:
            from fastapi.testclient import TestClient

            active_client = TestClient(app_obj.app)
        else:
            active_client = client
        setup_findings = public_file_findings()
        if pages is None and not setup_findings:
            setup_findings.extend(
                "FAIL: file=%s" % problem
                for problem in guard_files.template_env_problems(
                    app_obj.templates.env, ROOT
                )
            )
        if pages is None:
            page_list = _public_state_pages(
                active_client,
                app_obj,
                store_obj,
                tokens_obj,
                errors=setup_findings,
            )
        else:
            page_list = list(pages)
        if not page_list:
            setup_findings.append("FAIL: no pages were checked")
        findings, page_count, link_count = check_pages(
            page_list,
            active_client,
            app_main=app_obj,
            content=content_obj,
        )
        findings = setup_findings + findings
        if pages is None:
            findings.extend(check_non_public(active_client, app_obj))
        findings = sorted(dict.fromkeys(findings))
        for finding in findings:
            out(finding)
        if findings:
            out(
                "FAIL: %d pages and %d links checked, %d problem(s) found."
                % (page_count, link_count, len(findings))
            )
            return 1
        out(
            "PASS: %d pages and %d links checked, no problems."
            % (page_count, link_count)
        )
        return 0

    try:
        if client is not None or pages is not None:
            return execute()
        with check_environment():
            return execute()
    except Exception as error:  # noqa: BLE001 - never print a traceback
        out("FAIL: link check could not run (%s)" % _error_detail(error))
        return 1


def main(argv=None, out=print) -> int:
    if argv:
        out("Error: link_check takes no arguments")
        return 1
    return run(out=out)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
