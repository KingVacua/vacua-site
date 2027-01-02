"""VacuaInterval landing page and waitlist.

Three routes do the work: "/" shows the page, "/join" takes one email, and
"/confirm" takes the link from the confirmation mail. No accounts and no
payments yet.

A signup saves the address as unconfirmed and sends one link. Only a confirmed
address is on the list. The page never says an address is on the list before
that, and never says a mail went out when it did not.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import stat
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, unquote_to_bytes, urlsplit

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from xml.sax.saxutils import escape as xml_escape

from app import address_guard, assets, audit, audit_health, canon, checks as checks_module, ci_fixes, customers as customer_feed, dates, discovery, emailer, fix_pages, fixes_data, gate as submission_gate, guides, human, intake, limits, mail_events, music_data, owner, page_register, read as read_module, sample_report, security, site_address, startup, status as status_service, store, structured_data, tokens, job_tokens
from app import kalshi_bot
from app.content import CONTENT

BASE = Path(__file__).resolve().parent
_SCRIPTS_DIR = BASE.parent / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
import store_backup_lib as backup_lib

logger = logging.getLogger(__name__)

ACCESS_TOKEN_RE = re.compile(r"(?i)([?&](?:token|email|owner_form)=)[^&\s\"]*")
ACCESS_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
ACCESS_QUERY_PAIR_RE = re.compile(r"([?&])([^=\s&\"']+)=([^&\s\"']*)")
ACCESS_DB_URL_RE = re.compile(r"(?i)\b(?:postgres(?:ql)?|sqlite)://[^\s\"']+")
ACCESS_STATUS_PATH_RE = re.compile(r"(?i)(/status/)([^?#\s\"']+)")
ACCESS_REPO_RE = re.compile(
    r"(?i)\b(?:KingVacua(?:/[A-Za-z0-9_.-]+)?|vacua-site)\b"
)
SECRET_QUERY_NAMES = frozenset(
    {
        "token",
        "email",
        "owner_form",
        "key",
        "api_key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "access_token",
        "refresh_token",
        "authorization",
        "auth",
    }
)
MAX_REQUEST_TARGET_BYTES = 16384
MAX_QUERY_PARAMETERS = 64
MAX_REQUEST_HEADERS = 80
MAX_REQUEST_HEADER_BYTES = 32768
LONG_REQUEST_LINE = "Request is too long."
MANY_REQUEST_PARAMS_LINE = "Bad request."
MANY_REQUEST_HEADERS_LINE = "Too many request headers."
LARGE_REQUEST_HEADERS_LINE = "Request headers are too large."
SUBMIT_NONCE_SECONDS = 60
_SUBMIT_NONCE_LOCK = threading.Lock()
_SUBMIT_NONCES: dict[str, float] = {}


def _claim_submit_nonce(value) -> bool:
    """True on the first use of a form nonce, False on a double submit."""
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 128
        or not value.isascii()
    ):
        return True
    now = time.monotonic()
    with _SUBMIT_NONCE_LOCK:
        for key, seen in list(_SUBMIT_NONCES.items()):
            if now - seen > SUBMIT_NONCE_SECONDS:
                _SUBMIT_NONCES.pop(key, None)
        if value in _SUBMIT_NONCES:
            return False
        _SUBMIT_NONCES[value] = now
    return True


def _scrub_query_pair(match) -> str:
    prefix, name, _value = match.groups()
    try:
        decoded = unquote(name).strip().lower()
    except Exception:
        decoded = name.strip().lower()
    if decoded in SECRET_QUERY_NAMES:
        return prefix + name + "=[redacted]"
    return match.group(0)


def scrub_access_line(text: str) -> str:
    """Remove query secrets, database URLs, repo names and emails from a log line."""
    cleaned = ACCESS_QUERY_PAIR_RE.sub(_scrub_query_pair, str(text))
    cleaned = ACCESS_STATUS_PATH_RE.sub(r"\1[redacted]", cleaned)
    cleaned = ACCESS_DB_URL_RE.sub("[database]", cleaned)
    cleaned = ACCESS_REPO_RE.sub("[repo]", cleaned)
    return ACCESS_EMAIL_RE.sub("[address]", cleaned)


class SafeAccessLogFilter(logging.Filter):
    """Keep tokens and email addresses out of the server access log.

    Uvicorn's access formatter expects its five log arguments. Scrub the
    string arguments in place instead of replacing them, so a cleaned line
    cannot make the formatter raise and print a traceback.
    """

    def filter(self, record):
        try:
            if isinstance(record.args, tuple) and len(record.args) == 5:
                cleaned_args = []
                changed = False
                for value in record.args:
                    if isinstance(value, str):
                        cleaned = scrub_access_line(value)
                        if cleaned != value:
                            changed = True
                            value = cleaned
                    cleaned_args.append(value)
                if changed:
                    record.args = tuple(cleaned_args)
                return True
            message = record.getMessage()
            cleaned = scrub_access_line(message)
            if cleaned != message:
                record.msg = cleaned
                record.args = ()
        except Exception:
            return True
        return True


def _install_access_log_filter() -> None:
    access_log = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, SafeAccessLogFilter) for item in access_log.filters):
        access_log.addFilter(SafeAccessLogFilter())


_install_access_log_filter()

REQUEST_LOGGER_NAME = "site.request"
request_logger = logging.getLogger(REQUEST_LOGGER_NAME)

APP_LOG_FORMAT = "%(asctime)sZ %(levelname)s %(name)s %(message)s"
APP_LOG_DATEFMT = "%Y-%m-%dT%H:%M:%S"


def configure_app_logging() -> None:
    """Send app logs to stderr with one line per event, in UTC.

    The stream handler is added once. Every log line shows a level, a logger
    and plain fields. No log line shows a setting value, a token or an email.
    """
    app_logger = logging.getLogger("app")
    handler = next(
        (
            item
            for item in app_logger.handlers
            if getattr(item, "_vacua_app_log", False)
        ),
        None,
    )
    if handler is None:
        handler = logging.StreamHandler(sys.stderr)
        handler._vacua_app_log = True
        formatter = logging.Formatter(APP_LOG_FORMAT, datefmt=APP_LOG_DATEFMT)
        formatter.converter = time.gmtime
        handler.setFormatter(formatter)
        handler.addFilter(SafeAccessLogFilter())
        app_logger.addHandler(handler)
    if app_logger.level == logging.NOTSET or app_logger.level > logging.INFO:
        app_logger.setLevel(logging.INFO)
    request_logger = logging.getLogger(REQUEST_LOGGER_NAME)
    if handler not in request_logger.handlers:
        request_logger.addHandler(handler)
    request_logger.setLevel(logging.INFO)


configure_app_logging()


class RequestLogMiddleware:
    """Log one safe line for each request with an id, a status and a time."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request_id = secrets.token_hex(3) + "-" + secrets.token_hex(3)
        started = time.perf_counter()
        method = str(scope.get("method") or "GET").upper()[:16]
        path = scrub_access_line(str(scope.get("path") or "/"))[:512]
        seen = {"status": 0}

        async def send_with_id(message):
            if message.get("type") == "http.response.start":
                seen["status"] = int(message.get("status") or 0)
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as error:
            elapsed = (time.perf_counter() - started) * 1000.0
            request_logger.error(
                "request id=%s method=%s path=%s status=500 duration_ms=%.1f error=%s",
                request_id,
                method,
                path,
                elapsed,
                type(error).__name__,
            )
            try:
                from app import request_log as _request_log
                _request_log._write_line(_request_log.format_line(method, path, 500))
            except Exception:
                pass
            raise
        elapsed = (time.perf_counter() - started) * 1000.0
        status = seen["status"]
        try:
            from app import metrics as _metrics
            from app import store as _store

            _headers = {}
            for key, value in (scope.get("headers") or []):
                try:
                    _headers[key.decode("latin1").lower()] = value.decode("latin1")
                except Exception:
                    pass
            _store.record_request_event(
                path,
                status,
                _metrics.referrer_host(_headers.get("referer", "")),
                _metrics.coarse_country(_headers),
                _metrics.is_bot(_headers.get("user-agent", "")),
            )
            _query = scope.get("query_string", b"").decode("latin1", "replace")
            for _key, _value in parse_qsl(_query, keep_blank_values=False):
                if _key.lower() in ("q", "query", "search") and _value.strip():
                    _store.record_search_event(_value.strip(), found=False)
        except Exception:
            pass
        try:
            from app import request_log as _request_log
            _request_log._write_line(_request_log.format_line(method, path, status))
        except Exception:
            pass
        line = (
            "request id=%s method=%s path=%s status=%s duration_ms=%.1f"
        )
        fields = (request_id, method, path, status, elapsed)
        if status >= 500 or elapsed >= 1000.0:
            request_logger.warning(line, *fields)
        else:
            request_logger.info(line, *fields)


@pass_context
def _fact_text(context, text):
    if not isinstance(text, str):
        return text
    content = context.get("content") or CONTENT
    pricing = content.get("pricing") or {}
    price = str(pricing.get("price") or "")
    note = str(pricing.get("note") or "")
    return text.replace("{price}", price).replace("{cancel}", note)

templates = Jinja2Templates(directory=str(BASE / "templates"))

class _HardProblemPriceProxy:
    """Read HARD_PROBLEM_PRICE live so tests and env changes are seen."""

    def _value(self) -> str:
        return (os.environ.get("HARD_PROBLEM_PRICE", "") or "").strip()

    def __str__(self) -> str:
        return self._value()

    def __bool__(self) -> bool:
        return bool(self._value())

    def __repr__(self) -> str:
        return self._value()

    def __eq__(self, other) -> bool:
        return self._value() == other

    def __ne__(self, other) -> bool:
        return self._value() != other

    def __len__(self) -> int:
        return len(self._value())


templates.env.globals["HARD_PROBLEM_PRICE"] = _HardProblemPriceProxy()
templates.env.filters["facts"] = _fact_text
templates.env.globals["content"] = CONTENT
templates.env.globals["sample_report"] = sample_report.report()
templates.env.globals["asset_url"] = assets.asset_url
templates.env.globals["structured_data"] = structured_data.build
# Offline renders (tests, word checks) have no request. Templates read
# request.state.csp_nonce for the enforced CSP, so provide a stand-in that a
# real request shadows when present.
class _OfflineCspRequestState:
    csp_nonce = "offline-csp-nonce"


class _OfflineCspRequest:
    state = _OfflineCspRequestState()


templates.env.globals.setdefault("request", _OfflineCspRequest())
templates.env.globals["guide_article"] = structured_data.guide_article
templates.env.globals["guide_faq"] = structured_data.guide_faq
templates.env.globals["organization_jsonld"] = structured_data.organization_jsonld
templates.env.globals["website_jsonld"] = structured_data.website_jsonld
templates.env.globals["service_jsonld"] = structured_data.service_jsonld
templates.env.globals["book_jsonld"] = structured_data.book_jsonld
templates.env.globals["webpage_jsonld"] = structured_data.webpage_jsonld
try:
    from jinja2.utils import htmlsafe_json_dumps as _htmlsafe_json_dumps
    templates.env.filters["compact_json"] = lambda value: _htmlsafe_json_dumps(
        value, separators=(",", ":")
    )
except Exception:
    pass
templates.env.globals["last_updated"] = dates.LAST_UPDATED
try:
    import json as _json
    _vh = _json.loads((BASE / "data" / "version_history.json").read_text(encoding="utf-8"))
    templates.env.globals["version_history"] = _vh if isinstance(_vh, list) else []
except Exception:
    templates.env.globals["version_history"] = []
try:
    from app import timezone as _clock
    templates.env.globals["legal_date_iso"] = _clock.central_date()
    templates.env.globals["legal_updated_central"] = _clock.central_display()
except Exception:
    templates.env.globals["legal_date_iso"] = ""
    templates.env.globals["legal_updated_central"] = ""
try:
    from app import watermark as _watermark
    templates.env.globals["content_fingerprint"] = _watermark.content_fingerprint()
except Exception:
    templates.env.globals["content_fingerprint"] = ""
templates.env.globals["service_limits"] = limits.SERVICE_LIMITS
templates.env.globals["fix_index"] = fix_pages.INDEX
templates.env.globals["fix_groups"] = fix_pages.grouped()
templates.env.globals["fixes"] = fixes_data.FIXES
templates.env.globals["fixes_index"] = fixes_data.INDEX
templates.env.globals["fixes_families"] = ci_fixes.grouped()
templates.env.globals["fixes_last_checked"] = ci_fixes.LAST_CHECKED
templates.env.globals["music"] = music_data.RELEASES
templates.env.globals["checks"] = checks_module.CHECKS
templates.env.globals["guides"] = guides.GUIDES
templates.env.globals["guides_index"] = guides.INDEX
templates.env.globals["page_adds"] = page_register.page_adds

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
REPOSITORY_RE = re.compile(r"^(?:https?://)?[^\s/]+/\S+$")

STATE_FOR_MAIL = {
    "sent": "check",
    "pending": "waiting",
    "off": "unsent",
    "failed": "unreachable",
}

PAGE_ROUTES = (
    ("/", "index.html"),
    ("/universe", "universe.html"),
    ("/novel", "novel.html"),
    ("/game", "game.html"),
    ("/services", "services.html"),
    ("/report", "report.html"),
    ("/pack", "pack.html"),
    ("/checks", "checks.html"),
    ("/checks/github-actions-failures", "checks_github_actions_failures.html"),
    ("/services/sample", "services_sample.html"),
    ("/sample-report", "sample_report.html"),
    ("/sample-work", "sample_work.html"),
    ("/faq", "faq.html"),
    ("/limits", "limits.html"),
    ("/privacy", "privacy.html"),
    ("/terms", "terms.html"),
    ("/security", "security.html"),
    ("/contact", "contact.html"),
    ("/fix", "fix_index.html"),
    ("/fixes", "fixes.html"),
    ("/music", "music.html"),
    ("/fix-log", "fix_log.html"),
    ("/read", "read.html"),
    ("/productions", "productions.html"),
    ("/productions/submit", "productions_submit.html"),
) + tuple(("/fix/" + page["slug"], "fix_page.html") for page in fix_pages.PAGES) + tuple(("/fix/" + page["slug"], "fixes.html") for page in fixes_data.FIXES) + tuple(("/guides/" + page["slug"], "guide.html") for page in guides.GUIDES) + (("/guides", "guides_index.html"),)
PUBLIC_PAGES = tuple(path for path, _ in PAGE_ROUTES)


def _record_refusal(scope_name: str) -> None:
    try:
        store.record_form_refusal(scope_name)
    except Exception:
        pass


class SafeStaticFiles(StaticFiles):
    """Serve only regular files whose real path stays under the static root."""

    def __init__(self, *, directory, **kwargs):
        super().__init__(directory=directory, **kwargs)
        self._safe_root = Path(directory).resolve()

    def lookup_path(self, path: str):
        try:
            if not isinstance(path, str) or not path:
                return "", None
            if path.startswith(("/", "\\")) or "\\" in path:
                return "", None
            if any(ord(char) < 32 or ord(char) == 127 for char in path):
                return "", None
            parts = path.split("/")
            if any(part in ("", ".", "..") for part in parts):
                return "", None
            # A hashed asset name such as style.<hash>.css resolves to the
            # original file. The hash must match the file bytes.
            hashed_match = re.match(
                r"^(.*)\.([0-9a-f]{6})(\.[^.]+)$", parts[-1]
            )
            if hashed_match:
                from app import assets

                stem, digest, suffix = hashed_match.groups()
                base_name = stem + suffix
                candidate_parts = list(parts[:-1]) + [base_name]
                if any(part in ("", ".", "..") for part in candidate_parts):
                    return "", None
                resolved = self._safe_root.joinpath(*candidate_parts).resolve(strict=True)
                resolved.relative_to(self._safe_root)
                info = resolved.stat()
                if not stat.S_ISREG(info.st_mode):
                    return "", None
                if assets.asset_hash(resolved) != digest:
                    return "", None
                return str(resolved), info
            resolved = self._safe_root.joinpath(*parts).resolve(strict=True)
            resolved.relative_to(self._safe_root)
            info = resolved.stat()
        except (OSError, RuntimeError, ValueError):
            return "", None
        if not stat.S_ISREG(info.st_mode):
            return "", None
        return str(resolved), info


class RequestGuardMiddleware:
    """Refuse very long request targets and too many query keys before routing."""

    def __init__(self, app):
        self.app = app

    async def _plain(self, scope, receive, send, line: str, status_code: int):
        response = PlainTextResponse(
            line, status_code=status_code, headers={"connection": "close"}
        )
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw_path = scope.get("raw_path")
        if isinstance(raw_path, (bytes, bytearray)):
            path_length = len(raw_path)
        else:
            path_length = len(str(scope.get("path", "") or "").encode("utf-8"))
        query = scope.get("query_string", b"") or b""
        if not isinstance(query, (bytes, bytearray)):
            query = b""
        target_length = path_length + (1 if query else 0) + len(query)
        if target_length > MAX_REQUEST_TARGET_BYTES:
            await self._plain(scope, receive, send, LONG_REQUEST_LINE, 414)
            return
        if query and (
            query.count(b"&") + query.count(b";") + 1 > MAX_QUERY_PARAMETERS
        ):
            await self._plain(scope, receive, send, MANY_REQUEST_PARAMS_LINE, 400)
            return
        raw_headers = scope.get("headers", []) or []
        if not isinstance(raw_headers, (list, tuple)):
            raw_headers = []
        if len(raw_headers) > MAX_REQUEST_HEADERS:
            await self._plain(scope, receive, send, MANY_REQUEST_HEADERS_LINE, 400)
            return
        header_bytes = 0
        for key, value in raw_headers:
            if isinstance(key, (bytes, bytearray)):
                header_bytes += len(key)
            if isinstance(value, (bytes, bytearray)):
                header_bytes += len(value)
        if header_bytes > MAX_REQUEST_HEADER_BYTES:
            await self._plain(scope, receive, send, LARGE_REQUEST_HEADERS_LINE, 431)
            return
        await self.app(scope, receive, send)


class ConstructionScreenMiddleware:
    """Show the public 503 construction screen unless the request is allowed through."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        if not _construction_enabled() and not _read_only_enabled():
            await self.app(scope, receive, send)
            return
        # Render's own health check and the well-known security contact must
        # answer 200 even while the public site is under construction, so the
        # construction screen never intercepts /healthz or /.well-known/*.
        # Owner backup routes also stay reachable through the public domain,
        # because they carry the owner token and are not public pages.
        path = str(scope.get("path") or "")
        if path == "/healthz" or path.startswith("/.well-known/"):
            await self.app(scope, receive, send)
            return
        if _read_only_enabled():
            if _read_only_public_path(path) and str(scope.get("method") or "GET").upper() in ("GET", "HEAD"):
                await self.app(scope, receive, send)
                return
            if _construction_allows(scope):
                await self.app(scope, receive, send)
                return
            response = PlainTextResponse(
                "Under construction.\n",
                status_code=503,
                headers={"retry-after": "3600", "X-Robots-Tag": "noindex, nofollow"},
            )
            await response(scope, receive, send)
            return
        if (
            path == "/security"
            or path == "/owner"
            or path == "/owner/export"
        ):
            await self.app(scope, receive, send)
            return
        if _construction_allows(scope):
            await self.app(scope, receive, send)
            return
        response = PlainTextResponse(
            "Under construction.\n",
            status_code=503,
            headers={"retry-after": "3600", "X-Robots-Tag": "noindex, nofollow"},
        )
        await response(scope, receive, send)


READ_ONLY_ROUTES = frozenset({"/", "/fix", "/guides", "/security", "/terms", "/privacy"})
READ_ONLY_FIX_SLUGS = frozenset(page["slug"] for page in fix_pages.PAGES) | frozenset(
    page["slug"] for page in fixes_data.FIXES
)
READ_ONLY_GUIDE_SLUGS = frozenset(page["slug"] for page in guides.GUIDES)


def _read_only_enabled() -> bool:
    return os.environ.get("VACUA_READ_ONLY", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _read_only_public_path(path: str) -> bool:
    """True only for the small public read-only set: home, fixes, guides, trust pages."""
    if path in READ_ONLY_ROUTES:
        return True
    if path.startswith("/static/"):
        return ".." not in path and "\\" not in path
    if path.startswith("/fix/"):
        return path[len("/fix/"):] in READ_ONLY_FIX_SLUGS
    if path.startswith("/guides/"):
        return path[len("/guides/"):] in READ_ONLY_GUIDE_SLUGS
    return False


def _construction_enabled() -> bool:
    if os.environ.get("VACUA_PREVIEW", "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    return os.environ.get("VACUA_CONSTRUCTION", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _construction_allows(scope) -> bool:
    headers = {}
    for key, value in scope.get("headers", []) or []:
        if isinstance(key, (bytes, bytearray)) and isinstance(value, (bytes, bytearray)):
            headers[key.decode("latin-1").lower()] = value.decode("latin-1")
    host = headers.get("host", "").split(":")[0].strip().lower()
    if host == "vacua-site.onrender.com":
        return True
    token = os.environ.get("VACUA_BYPASS_TOKEN", "").strip()
    if token and headers.get("x-vacua-bypass", "").strip() == token:
        return True
    return False


class FormBodyLimitMiddleware:
    """Refuse form POSTs early: origin, address limits, then body size."""

    def __init__(self, app, rules: dict | None = None):
        self.app = app
        self.rules = (
            {
                "/join": (
                    limits.MAX_SIGNUP_BODY_BYTES,
                    limits.TOO_BIG_LINE,
                    "waitlist",
                    limits.TOO_MANY_LINE,
                ),
                "/services/request": (
                    limits.MAX_REQUEST_BODY_BYTES,
                    limits.REQUEST_TOO_BIG_LINE,
                    "request",
                    limits.REQUEST_TOO_MANY_LINE,
                ),
                "/csp-report": (
                    4096,
                    limits.TOO_BIG_LINE,
                    "csp",
                    limits.TOO_MANY_LINE,
                ),
            }
            if rules is None
            else rules
        )

    async def _plain(self, scope, receive, send, line: str, status_code: int, extra=None):
        headers = {"connection": "close"}
        if extra:
            headers.update(extra)
        response = PlainTextResponse(line, status_code=status_code, headers=headers)
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        rule = None
        if scope["type"] == "http" and scope.get("method") == "POST":
            rule = self.rules.get(scope.get("path", ""))
        if rule is None:
            await self.app(scope, receive, send)
            return
        max_bytes, too_big_line, scope_name, too_many_line = rule
        if not _scope_same_origin(scope):
            line = (
                limits.BAD_FORM_LINE
                if scope_name == "waitlist"
                else limits.REQUEST_BAD_FORM_LINE
            )
            await self._plain(scope, receive, send, line, 403)
            return
        address = security.client_address(scope)
        try:
            outcome = await asyncio.to_thread(
                store.allow_form_post,
                scope_name,
                address,
                max(limits.form_hourly_limit(), 3) if scope_name == "csp" else limits.form_hourly_limit(),
                limits.form_daily_limit(),
            )
        except Exception:
            outcome = "ok"
        if outcome != "ok":
            await asyncio.to_thread(_record_refusal, scope_name)
            retry = (
                limits.FORM_HOUR_SECONDS
                if outcome == "hourly"
                else limits.FORM_DAY_SECONDS
            )
            await self._plain(
                scope,
                receive,
                send,
                too_many_line,
                429,
                {"Retry-After": str(retry)},
            )
            return
        headers = {
            key.decode("latin1").lower(): value.decode("latin1")
            for key, value in scope.get("headers", [])
        }
        length = headers.get("content-length")
        if length is not None:
            try:
                declared = int(length)
            except ValueError:
                declared = 0
            if declared > max_bytes:
                await asyncio.to_thread(_record_refusal, scope_name)
                await self._plain(scope, receive, send, too_big_line, 413)
                return
        chunks = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > max_bytes:
                await asyncio.to_thread(_record_refusal, scope_name)
                await self._plain(scope, receive, send, too_big_line, 413)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if not _form_body_is_utf8(body, content_type):
            await asyncio.to_thread(_record_refusal, scope_name)
            line = (
                limits.BAD_FORM_LINE
                if scope_name == "waitlist"
                else limits.REQUEST_BAD_FORM_LINE
            )
            await self._plain(scope, receive, send, line, 400)
            return
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


REQUIRED_SETTINGS = (
    "DATABASE_URL",
    "VACUA_EMAIL_SENDER",
    "RESEND_API_KEY",
    "VACUA_SECRET_KEY",
)


def missing_settings() -> list[str]:
    return startup.missing_settings(required=REQUIRED_SETTINGS)


def _startup_line(missing: list[str]) -> str:
    if len(missing) == 1:
        return "missing required setting: %s" % missing[0]
    return "missing required settings: %s" % ", ".join(missing)


def check_settings() -> None:
    """Stop startup before the app can serve with a bad or missing setting."""
    error = startup.settings_error(required=REQUIRED_SETTINGS)
    if error:
        raise RuntimeError(error)


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_settings()
    database_state = "ready"
    if not store.startup_database_ready():
        database_state = "not_ready"
        logger.warning("startup: database not ready")
    else:
        try:
            store.ensure_table()
        except RuntimeError as error:
            if str(error) == store.STORE_SCHEMA_ERROR:
                raise
            database_state = "not_ready"
            logger.warning("startup: database not ready")
    try:
        kalshi_bot.start_timer()
    except Exception:  # noqa: BLE001
        logger.warning("bot timer not started")
    logger.info(
        "boot settings=ok database=%s owner=%s base_url=%s email=%s intake=%s trusted_proxy=%s",
        database_state,
        "enabled" if (os.environ.get("VACUA_OWNER_TOKEN", "") or "").strip() else "disabled",
        "set" if (os.environ.get("VACUA_BASE_URL", "") or "").strip() else "default",
        (os.environ.get("VACUA_EMAIL_PROVIDER", "resend") or "resend").strip() or "resend",
        "on"
        if (os.environ.get("VACUA_INTAKE_URL", "") or "").strip()
        and (os.environ.get("VACUA_INTAKE_TOKEN", "") or "").strip()
        else "off",
        "on"
        if security.trusted_proxy_value().lower() not in ("", "no")
        else "off",
    )
    yield


_startup_error = startup.settings_error(required=REQUIRED_SETTINGS)
if _startup_error:
    # A host imports app.main before uvicorn does anything else. Stopping here
    # gives one fixed CI marker line, one plain human Error line and a non-zero
    # exit, with no half-ready server.
    print(startup.SETTING_ERROR_MARKER, file=sys.stderr, flush=True)
    raise SystemExit(_startup_error)

app = FastAPI(title=CONTENT["site"]["name"], docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(ConstructionScreenMiddleware)
app.add_middleware(FormBodyLimitMiddleware)
app.add_middleware(RequestGuardMiddleware)
app.add_middleware(address_guard.AddressGuardMiddleware)
app.add_middleware(security.SecurityHeadersMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)
app.add_middleware(RequestLogMiddleware)
app.mount("/static", SafeStaticFiles(directory=str(BASE / "static")), name="static")


def _minify_html(html: str) -> str:
    """Collapse whitespace in rendered HTML while keeping pre blocks intact."""
    protected = []

    def _protect(match):
        protected.append(match.group(0))
        return "\x00PRE%d\x00" % (len(protected) - 1)

    html = re.sub(r"<pre\b.*?</pre>", _protect, html, flags=re.S | re.I)
    html = re.sub(r">\s+<", "><", html)
    html = re.sub(r"\s+", " ", html)
    for index, block in enumerate(protected):
        html = html.replace("\x00PRE%d\x00" % index, block)
    return html


def _page_view(template_name: str, form_scope: str = "", fix_slug: str = "", guide_slug: str = "", fixes_slug: str = ""):
    def view(request: Request) -> HTMLResponse:
        context = {}
        if form_scope:
            context["form_started"] = human.form_token(form_scope)
            if form_scope == "request":
                context["form_nonce"] = secrets.token_urlsafe(18)
        if template_name == "sample_report.html":
            context["sample_report"] = sample_report.report()
        if template_name == "fix_page.html":
            context["fix_page"] = fix_pages.page(fix_slug)
        if template_name == "fixes.html" and fixes_slug:
            context["fixes_entry"] = fixes_data.page(fixes_slug)
        if template_name == "fixes.html" and not fixes_slug:
            context["fixes_page"] = ci_fixes.page_for_request(request.query_params)
            context["noindex"] = context["fixes_page"] is not None
        if template_name == "guide.html":
            context["guide"] = guides.page(guide_slug)
        if template_name in ("productions.html", "productions_submit.html"):
            from app import productions as productions_module

            context["productions"] = productions_module.list_entries()
        if template_name == "services.html":
            context["request"] = request
            html = templates.get_template(template_name).render(context)
            html = _minify_html(html)
            return HTMLResponse(html)
        return templates.TemplateResponse(request, template_name, context)
    return view


for _path, _template in PAGE_ROUTES:
    if _path == "/":
        continue
    _fix_slug = _path[len("/fix/"):] if _template == "fix_page.html" else ""
    _fixes_slug = _path[len("/fix/"):] if _template == "fixes.html" and _path != "/fixes" else ""
    _guide_slug = _path[len("/guides/"):] if _template == "guide.html" else ""
    app.add_api_route(
        _path,
        _page_view(
            _template,
            "request" if _path in ("/services", "/report") else "",
            _fix_slug,
            _guide_slug,
            _fixes_slug,
        ),
        methods=["GET"],
        response_class=HTMLResponse,
        name="page_" + _path.strip("/").replace("/", "_"),
    )


@app.get("/fixes/{slug}", include_in_schema=False)
def legacy_fix_redirect(slug: str) -> RedirectResponse:
    return RedirectResponse("/fix/" + quote(slug, safe=""), status_code=301)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return templates.TemplateResponse(request, "404.html", {}, status_code=404)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return templates.TemplateResponse(request, "404.html", {}, status_code=400)


@app.post("/csp-report")
async def csp_report(request: Request):
    try:
        body = await request.json()
    except Exception:
        return PlainTextResponse("Bad request.", status_code=400)
    if not isinstance(body, dict):
        return PlainTextResponse("Bad request.", status_code=400)
    logger.warning("csp report: %s", body)
    return Response(status_code=204)


@app.post("/resend/webhook")
@app.post("/webhooks/resend")
@app.post("/webhook/resend")
@app.post("/resend-webhook")
async def resend_webhook(request: Request):
    """Record Resend bounce, complaint and delay events for the owner."""
    try:
        body = await request.json()
    except Exception:
        return PlainTextResponse("Bad request.", status_code=400)
    if not isinstance(body, dict):
        return PlainTextResponse("Bad request.", status_code=400)
    try:
        mail_events.record_from_webhook(body)
    except Exception:
        pass
    return Response(status_code=204)


def _wiring() -> dict:
    return {
        "waitlist": store.enabled(),
        "email": emailer.configured(),
        "signing": tokens.configured(),
    }


def _base_url(request: Request) -> str:
    fixed = os.environ.get("VACUA_BASE_URL", "").strip().rstrip("/")
    return fixed or str(request.base_url).rstrip("/")


def _cookie_secure(request: Request) -> bool:
    return _base_url(request).lower().startswith("https://") or security.request_is_secure(request)


def _owner_supplied(request: Request) -> str:
    query_token = request.query_params.get("token", "")
    if query_token:
        return query_token
    return request.cookies.get(owner.COOKIE_NAME, "")


class OwnerWait(Exception):
    """The client address used too many owner token tries."""

    def __init__(self, retry_after: int):
        self.retry_after = retry_after


@app.exception_handler(OwnerWait)
async def owner_wait(request: Request, exc: OwnerWait):
    return PlainTextResponse(
        limits.OWNER_WAIT_LINE,
        status_code=429,
        headers={"Retry-After": str(exc.retry_after)},
    )


def _owner_refuse(request: Request):
    address = security.client_address(request.scope)
    try:
        store.record_owner_try(address)
    except Exception:
        pass
    logger.warning("owner visit refused")
    raise StarletteHTTPException(status_code=404)


def _owner_try_limited(request: Request) -> bool:
    address = security.client_address(request.scope)
    try:
        return store.owner_try_limited(
            address, limits.OWNER_TRY_LIMIT, limits.OWNER_TRY_WINDOW_SECONDS
        )
    except Exception:
        return False


def _owner_query_values(request: Request) -> list[str]:
    try:
        return request.query_params.getlist("token")
    except Exception:
        return [""]


def _owner_bearer_token(value: str) -> str:
    scheme, sep, supplied = value.strip().partition(" ")
    if not sep or scheme.lower() != "bearer":
        return ""
    return supplied.strip()


def _owner_guard(request: Request, allow_bearer: bool = False) -> str:
    if _owner_try_limited(request):
        logger.warning("owner visit refused")
        raise OwnerWait(limits.OWNER_TRY_WINDOW_SECONDS)
    if allow_bearer:
        authorization = _header_values(request, "authorization")
        if authorization:
            if len(authorization) != 1:
                _owner_refuse(request)
            supplied = _owner_bearer_token(authorization[0])
            if not supplied or not owner.authorized(supplied):
                _owner_refuse(request)
            return ""
    values = _owner_query_values(request)
    if values:
        if len(values) != 1 or not values[0] or not owner.authorized(values[0]):
            _owner_refuse(request)
        return values[0]
    if not owner.valid_cookie(request.cookies.get(owner.COOKIE_NAME, "")):
        _owner_refuse(request)
    return ""


def _source_host(value: str, origin: bool) -> str:
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https"):
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    if not parsed.netloc:
        return ""
    if origin and (
        parsed.path not in ("", "/") or parsed.query or parsed.fragment
    ):
        return ""
    return parsed.netloc.lower()


def _origin_host(value: str) -> str:
    return _source_host(value, origin=False)


def _raw_header_values(scope: dict, name: str) -> list[str]:
    wanted = name.encode("latin1")
    values = []
    for key, value in scope.get("headers", []):
        if key.lower() == wanted:
            try:
                values.append(value.decode("latin1"))
            except Exception:
                return ["", ""]
    return values


def _header_values(request: Request, name: str) -> list[str]:
    return _raw_header_values(request.scope, name)


def _same_origin_values(
    origin_values: list[str],
    referer_values: list[str],
    allowed: list[str],
    sec_fetch_site_values: list[str] | None = None,
) -> bool:
    if len(origin_values) > 1 or len(referer_values) > 1:
        return False
    if sec_fetch_site_values is not None and len(sec_fetch_site_values) > 1:
        return False
    if origin_values:
        source = origin_values[0].strip()
        if not source:
            return False
        # With Referrer-Policy: no-referrer, Chromium sends Origin: null for
        # a same-origin form post. The browser-set fetch metadata header
        # proves the post came from this origin; scripts cannot set it.
        if source.lower() == "null":
            return bool(
                allowed
                and sec_fetch_site_values
                and len(sec_fetch_site_values) == 1
                and sec_fetch_site_values[0].strip().lower() == "same-origin"
            )
        is_origin = True
    elif referer_values:
        source = referer_values[0].strip()
        if not source:
            return False
        is_origin = False
    else:
        return True
    source_host = _source_host(source, is_origin)
    if not source_host:
        return False
    return source_host in allowed


def _allowed_origin_hosts(request: Request) -> list[str]:
    allowed = []
    for value in _header_values(request, "host"):
        host = value.strip().lower()
        if host:
            allowed.append(host)
            break
    base_host = _origin_host(_base_url(request))
    if base_host and base_host not in allowed:
        allowed.append(base_host)
    return allowed


def _same_origin(request: Request) -> bool:
    return _same_origin_values(
        _header_values(request, "origin"),
        _header_values(request, "referer"),
        _allowed_origin_hosts(request),
        _header_values(request, "sec-fetch-site"),
    )


def _scope_allowed_origin_hosts(scope: dict) -> list[str]:
    allowed = []
    for value in _raw_header_values(scope, "host"):
        host = value.strip().lower()
        if host:
            allowed.append(host)
            break
    fixed = os.environ.get("VACUA_BASE_URL", "").strip().rstrip("/")
    if fixed:
        base_host = _origin_host(fixed)
        if base_host and base_host not in allowed:
            allowed.append(base_host)
    elif not allowed:
        server = scope.get("server")
        if server:
            server_host = str(server[0] or "").strip().lower()
            if server_host:
                try:
                    port = int(server[1]) if len(server) > 1 else 0
                except (TypeError, ValueError):
                    port = 0
                default_port = 443 if scope.get("scheme") == "https" else 80
                if port and port != default_port:
                    server_host = "%s:%d" % (server_host, port)
                allowed.append(server_host)
    return allowed


def _scope_same_origin(scope: dict) -> bool:
    return _same_origin_values(
        _raw_header_values(scope, "origin"),
        _raw_header_values(scope, "referer"),
        _scope_allowed_origin_hosts(scope),
        _raw_header_values(scope, "sec-fetch-site"),
    )


def _form_body_is_utf8(body: bytes, content_type: str) -> bool:
    if content_type == "application/x-www-form-urlencoded":
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return False
        for part in text.split("&"):
            key, sep, value = part.partition("=")
            pieces = (key, value) if sep else (key,)
            for piece in pieces:
                try:
                    unquote_to_bytes(piece).decode("utf-8")
                except (UnicodeDecodeError, ValueError):
                    return False
        return True
    if content_type == "multipart/form-data":
        try:
            body.decode("utf-8")
        except UnicodeDecodeError:
            return False
    return True


def _form_is_ambiguous(form) -> bool:
    try:
        seen = set()
        for key, value in form.multi_items():
            if not isinstance(key, str) or key in seen:
                return True
            seen.add(key)
            if "\ufffd" in key:
                return True
            if isinstance(value, str) and "\ufffd" in value:
                return True
    except Exception:
        return True
    return False


async def _owner_action_guard(request: Request):
    if _owner_try_limited(request):
        logger.warning("owner visit refused")
        raise OwnerWait(limits.OWNER_TRY_WINDOW_SECONDS)
    query_values = _owner_query_values(request)
    if query_values and (
        len(query_values) != 1
        or not query_values[0]
        or not owner.authorized(query_values[0])
    ):
        _owner_refuse(request)
    cookie_value = request.cookies.get(owner.COOKIE_NAME, "")
    if not owner.valid_cookie(cookie_value) or not _same_origin(request):
        _owner_refuse(request)
    try:
        raw_body = await request.body()
    except Exception:
        _owner_refuse(request)
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if not _form_body_is_utf8(raw_body, content_type):
        _owner_refuse(request)
    try:
        form = await request.form()
    except Exception:
        _owner_refuse(request)
    if _form_is_ambiguous(form):
        _owner_refuse(request)
    supplied = form.get(owner.FORM_FIELD, "")
    if not isinstance(supplied, str) or not owner.valid_form_token(cookie_value, supplied):
        _owner_refuse(request)
    return form


def _set_owner_cookie(response, request: Request, value: str):
    if value:
        response.set_cookie(
            owner.COOKIE_NAME,
            value,
            httponly=True,
            secure=_cookie_secure(request),
            samesite="lax",
            path=owner.COOKIE_PATH,
            max_age=owner.COOKIE_MAX_AGE,
        )
    return response


def _owner_customers() -> tuple[list[dict], bool]:
    try:
        return customer_feed.fetch_customers(), False
    except Exception:
        logger.warning("owner customers unavailable")
        return [], True


def _owner_lists() -> tuple[list[dict], int, list[dict], int, bool, int, int, dict]:
    empty_summary = {
        "not_started": 0,
        "queued_or_running": 0,
        "stuck": 0,
        "ready": 0,
    }
    try:
        waitlist = store.owner_waitlist(owner.MAX_ROWS)
        waitlist_total = store.count() or 0
        requests = store.owner_service_requests(owner.MAX_ROWS)
        request_total = store.count_service_requests()
        request_summary = store.service_request_summary()
        refused = store.count_form_refusals()
        unverified = store.count_unverified_entries()
        return (
            waitlist,
            int(waitlist_total),
            requests,
            int(request_total),
            False,
            int(refused),
            int(unverified),
            request_summary,
        )
    except Exception:
        logger.warning("owner lists unavailable")
        return [], 0, [], 0, True, 0, 0, empty_summary


@app.get("/healthz", response_class=PlainTextResponse)
def healthz() -> PlainTextResponse:
    """Say the app is up only when the database answers. Never show settings."""
    if store.ping():
        return PlainTextResponse(CONTENT["responses"]["health_ok"] + "\n", status_code=200)
    return PlainTextResponse(CONTENT["responses"]["health_down"] + "\n", status_code=503)


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    joined: int = 0,
    mail: str = "",
    already: int = 0,
    confirmed: int = 0,
    error: str = "",
):
    leave_token = request.cookies.get("vacua_leave", "")
    if joined and mail == "sent" and leave_token:
        return templates.TemplateResponse(
            request, "signup_link.html", {"token": leave_token}
        )
    state = "form"
    if confirmed:
        state = "confirmed"
    elif already:
        state = "already"
    elif joined:
        state = STATE_FOR_MAIL.get(mail, "check")
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "state": state,
            "error": error,
            "count": store.count_confirmed(),
            "panel": canon.panel(),
            "form_started": human.form_token("waitlist") if state == "form" else "",
        },
    )


@app.post("/join")
async def join(request: Request):
    if not _same_origin(request):
        return PlainTextResponse(limits.BAD_FORM_LINE, status_code=403)
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if content_type not in ("application/x-www-form-urlencoded", "multipart/form-data"):
        await asyncio.to_thread(_record_refusal, "waitlist")
        return PlainTextResponse(limits.BAD_FORM_LINE, status_code=400)
    try:
        form = await request.form()
    except Exception:
        await asyncio.to_thread(_record_refusal, "waitlist")
        return PlainTextResponse(limits.BAD_FORM_LINE, status_code=400)
    return await asyncio.to_thread(_join_submit_serialized, request, form)


def _join_submit_serialized(request: Request, form):
    with store.serialized_request_db():
        return _join_submit(request, form)


def _join_submit(request: Request, form):
    field_limits = {
        "email": limits.EMAIL_MAX_LENGTH,
        "source": limits.SIGNUP_SOURCE_MAX_LENGTH,
        "found_via": limits.FOUND_MAX_LENGTH,
    }
    gate_result = submission_gate.gate(
        form,
        request=request,
        scope="waitlist",
        field_limits=field_limits,
        check_duplicate=False,
    )
    if gate_result == "deny":
        _record_refusal("waitlist")
        reason = getattr(gate_result, "reason_code", "")
        if reason == "rate_limited" or getattr(gate_result, "retry_after", 0):
            return PlainTextResponse(
                limits.TOO_MANY_LINE,
                status_code=429,
                headers={"Retry-After": str(getattr(gate_result, "retry_after", 0) or limits.SIGNUP_WINDOW_SECONDS)},
            )
        if reason == "payload_too_long":
            return PlainTextResponse(limits.TOO_LONG_LINE, status_code=400)
        if reason == "payload_too_big":
            return PlainTextResponse(limits.TOO_BIG_LINE, status_code=400)
        return PlainTextResponse(limits.BAD_FORM_LINE, status_code=400)
    if gate_result == "hold":
        _record_refusal("waitlist")
        return PlainTextResponse(limits.HELD_LINE, status_code=200)
    if _form_is_ambiguous(form):
        _record_refusal("waitlist")
        return PlainTextResponse(limits.BAD_FORM_LINE, status_code=400)

    raw_email = form.get("email", "")
    raw_source = form.get("source", "landing")
    raw_found = form.get("found_via", "")
    raw_age = form.get("age", "")
    if (
        not isinstance(raw_email, str)
        or not isinstance(raw_source, str)
        or not isinstance(raw_found, str)
        or not isinstance(raw_age, str)
    ):
        _record_refusal("waitlist")
        return PlainTextResponse(limits.BAD_FORM_LINE, status_code=400)

    email = raw_email.strip().lower()
    source = raw_source.strip() or "landing"
    found_via = raw_found.strip()
    age_text = raw_age.strip()
    if (
        len(email) > limits.EMAIL_MAX_LENGTH
        or len(source) > limits.SIGNUP_SOURCE_MAX_LENGTH
        or len(found_via) > limits.FOUND_MAX_LENGTH
    ):
        _record_refusal("waitlist")
        return PlainTextResponse(limits.TOO_LONG_LINE, status_code=400)
    if not EMAIL_RE.match(email):
        _record_refusal("waitlist")
        return RedirectResponse("/?error=bad", status_code=303)
    raw_check = form.get("person_check", "")
    checked_human = raw_check.strip().lower() if isinstance(raw_check, str) else ""
    if checked_human in ("yes", "on", "true"):
        if not found_via:
            return RedirectResponse("/?error=found", status_code=303)
        if not age_text:
            return RedirectResponse("/?error=age", status_code=303)
    if found_via and found_via not in limits.FOUND_OPTIONS:
        return RedirectResponse("/?error=found", status_code=303)
    if age_text and (
        not age_text.isascii()
        or not age_text.isdigit()
        or len(age_text) > 3
    ):
        return RedirectResponse("/?error=age", status_code=303)
    age = int(age_text) if age_text else 0
    if age_text and (age < limits.SIGNUP_AGE_MIN or age > limits.SIGNUP_AGE_MAX):
        return RedirectResponse("/?error=age", status_code=303)

    if not store.allow_signup_attempt(
        email, limits.SIGNUP_LIMIT, limits.SIGNUP_WINDOW_SECONDS
    ):
        _record_refusal("waitlist")
        return PlainTextResponse(
            limits.TOO_MANY_LINE,
            status_code=429,
            headers={"Retry-After": str(limits.SIGNUP_WINDOW_SECONDS)},
        )

    human_ok = human.is_human("waitlist", form)
    address = security.client_address(request.scope)
    if not store.waitlist_capacity_allows(
        email,
        address,
        limits.MAX_UNCONFIRMED_WAITLIST_PER_EMAIL,
        limits.MAX_UNCONFIRMED_WAITLIST_PER_ADDRESS,
    ):
        _record_refusal("waitlist")
        return PlainTextResponse(limits.TOO_MANY_LINE, status_code=429)

    mail_configured = tokens.configured() and emailer.configured()
    if (
        human_ok
        and mail_configured
        and store.would_send_confirmation(email)
        and not store.allow_confirmation_mail(
            email, limits.CONFIRM_MAIL_LIMIT, limits.CONFIRM_MAIL_WINDOW_SECONDS
        )
    ):
        _record_refusal("waitlist")
        return PlainTextResponse(
            limits.TOO_MANY_LINE,
            status_code=429,
            headers={"Retry-After": str(limits.CONFIRM_MAIL_WINDOW_SECONDS)},
        )

    token = ""
    expires_at = None
    if tokens.configured() and human_ok:
        token = tokens.make(email)
        expires_at = datetime.fromtimestamp(time.time() + tokens.TTL_SECONDS, timezone.utc)

    status = store.begin(
        email,
        tokens.fingerprint(token) if token else "",
        expires_at,
        source,
        verified=human_ok,
        address=address,
        found_via=found_via,
        age=age,
    )

    if status in ("offline", "bad"):
        return RedirectResponse("/?error=offline", status_code=303)
    if status == "confirmed":
        return RedirectResponse("/?already=1", status_code=303)
    if status == "pending":
        return RedirectResponse("/?joined=1&mail=pending", status_code=303)
    if status == "unverified":
        return RedirectResponse("/?joined=1&mail=off", status_code=303)
    if not token or not emailer.configured():
        store.forget_token(email)
        return RedirectResponse("/?joined=1&mail=off", status_code=303)

    answer = emailer.send_confirmation(email, _base_url(request) + "/confirm?token=" + token)
    if answer == "limited":
        try:
            store.mark_waitlist_mail_not_sent(email)
        except Exception:
            pass
        return RedirectResponse("/?joined=1&mail=off", status_code=303)
    if answer != "sent":
        store.forget_token(email)
        return RedirectResponse("/?joined=1&mail=failed", status_code=303)

    if status in ("new", "resent"):
        leave_token = tokens.make_leave_token()
        if store.set_leave_token(email, tokens.fingerprint(leave_token)):
            response = templates.TemplateResponse(
                request,
                "signup_link.html",
                {"token": leave_token},
                status_code=303,
                headers={"Location": "/?joined=1&mail=sent"},
            )
            response.set_cookie(
                "vacua_leave",
                leave_token,
                httponly=True,
                secure=_cookie_secure(request),
                samesite="lax",
                path="/",
            )
            return response
    return RedirectResponse("/?joined=1&mail=sent", status_code=303)


@app.get("/leave", response_class=HTMLResponse)
def leave(request: Request, token: str = "", email: str = ""):
    removed = False
    if token:
        token_hash = tokens.fingerprint(token)
        if token_hash:
            removed = store.leave_list(token_hash, email)
    return templates.TemplateResponse(
        request, "leave_result.html", {"removed": removed}
    )


@app.get("/confirm")
def confirm(token: str = ""):
    if not tokens.configured():
        return RedirectResponse("/?error=offline", status_code=303)
    try:
        email, _ = tokens.parse(token)
    except tokens.ExpiredToken:
        return RedirectResponse("/?error=expired", status_code=303)
    except tokens.BadToken:
        return RedirectResponse("/?error=link", status_code=303)

    status = store.confirm(email, tokens.fingerprint(token))
    if status == "ok":
        return RedirectResponse("/?confirmed=1", status_code=303)
    if status == "already":
        return RedirectResponse("/?already=1", status_code=303)
    if status == "expired":
        return RedirectResponse("/?error=expired", status_code=303)
    if status == "offline":
        return RedirectResponse("/?error=offline", status_code=303)
    return RedirectResponse("/?error=link", status_code=303)


@app.get("/status", response_class=HTMLResponse, include_in_schema=False)
@app.get("/status/", response_class=HTMLResponse, include_in_schema=False)
def status_missing():
    raise StarletteHTTPException(status_code=404)


@app.get("/status/{key:path}", response_class=HTMLResponse, include_in_schema=False)
def status_page(request: Request, key: str):
    audit = status_service.lookup(key)
    if audit is None:
        raise StarletteHTTPException(status_code=404)
    return templates.TemplateResponse(
        request,
        "status.html",
        {"audit": audit},
        headers={"X-Robots-Tag": security.OWNER_ROBOTS_HEADER},
    )


@app.get("/invoice/{number:path}", response_class=HTMLResponse, include_in_schema=False)
def invoice_page(request: Request, number: str):
    record = store.service_request_by_invoice_number(number)
    if not record:
        raise StarletteHTTPException(status_code=404)
    invoice = dict(record)
    if not invoice.get("due_date"):
        raw = str(invoice.get("date") or invoice.get("invoiced_at") or invoice.get("created_at") or "")[:10]
        try:
            from datetime import date as _date, timedelta as _timedelta

            invoice["due_date"] = (_date.fromisoformat(raw) + _timedelta(days=7)).isoformat()
        except ValueError:
            invoice["due_date"] = "On receipt"
    return templates.TemplateResponse(
        request,
        "invoice.html",
        {"invoice": invoice},
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )


def _start_audit_worker(
    request_id: int, name: str, email: str, repository: str
) -> None:
    """Call the audit intake after the owner page has answered."""
    try:
        ok, status, run_url, reason = audit.start_audit(
            request_id, repository, name, email
        )
        if ok:
            store.set_service_request_audit_outcome(
                request_id,
                status,
                run_url=run_url,
                reason=reason,
                started=True,
            )
            audit_health.record_success()
        else:
            store.set_service_request_audit_outcome(
                request_id, "failed", reason=reason
            )
            audit_health.record_failure(reason)
    except Exception:
        try:
            store.set_service_request_audit_outcome(
                request_id, "failed", reason="the audit runner did not answer"
            )
        except Exception:
            pass
        audit_health.record_failure("the audit runner did not answer")


def _send_intake_request(
    name: str,
    email: str,
    repository: str,
    note: str,
    request_id: int | None,
) -> None:
    """Send one intake dispatch and record its plain outcome for the owner."""
    state, code = "failed", ""
    try:
        state, code = intake.send_request_outcome(
            name,
            email,
            repository,
            note,
            site_reference_id=request_id,
        )
    except Exception:
        logger.warning("service request intake failed: status unknown")
    if request_id is not None:
        try:
            store.set_service_request_intake(request_id, state, code)
        except Exception:
            logger.warning("service request intake record failed")


@app.post("/services/request")
async def service_request(request: Request, background_tasks: BackgroundTasks):
    if not _same_origin(request):
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=403)
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if content_type not in ("application/x-www-form-urlencoded", "multipart/form-data"):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    try:
        form = await request.form()
    except Exception:
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if _form_is_ambiguous(form):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)

    field_limits = {
        "name": limits.REQUEST_NAME_MAX_LENGTH,
        "email": limits.REQUEST_EMAIL_MAX_LENGTH,
        "repository": limits.REQUEST_REPOSITORY_MAX_LENGTH,
        "note": limits.REQUEST_NOTE_MAX_LENGTH,
    }
    gate_result = submission_gate.gate(
        form,
        request=request,
        scope="request",
        field_limits=field_limits,
        check_duplicate=False,
    )
    if gate_result == "deny":
        _record_refusal("request")
        reason = getattr(gate_result, "reason_code", "")
        if reason == "rate_limited" or getattr(gate_result, "retry_after", 0):
            return PlainTextResponse(
                limits.REQUEST_TOO_MANY_LINE,
                status_code=429,
                headers={"Retry-After": str(getattr(gate_result, "retry_after", 0) or limits.REQUEST_WINDOW_SECONDS)},
            )
        if reason == "payload_too_long":
            return PlainTextResponse(limits.REQUEST_TOO_LONG_LINE, status_code=400)
        if reason == "payload_too_big":
            return PlainTextResponse(limits.REQUEST_TOO_BIG_LINE, status_code=400)
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if gate_result == "hold":
        _record_refusal("request")
        return PlainTextResponse(limits.HELD_LINE, status_code=200)

    raw = {
        key: form.get(key, "")
        for key in ("name", "email", "repository", "note")
    }
    if not all(isinstance(value, str) for value in raw.values()):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)

    name = raw["name"].strip()
    email = raw["email"].strip().lower()
    repository = raw["repository"].strip()
    note = raw["note"].strip()
    raw_plan = form.get("plan", "monthly")
    if not isinstance(raw_plan, str):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    plan = raw_plan.strip().lower()
    if plan not in ("monthly", "one_time", "pack", "hard_problem"):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if plan == "pack":
        if not name:
            name = "Pack request"
        if not repository:
            repository = "field-guide-pack/pack"
    if any(
        ord(char) < 32 or ord(char) == 127
        for char in name + email + repository
    ):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if (
        len(name) > limits.REQUEST_NAME_MAX_LENGTH
        or len(email) > limits.REQUEST_EMAIL_MAX_LENGTH
        or len(repository) > limits.REQUEST_REPOSITORY_MAX_LENGTH
        or len(note) > limits.REQUEST_NOTE_MAX_LENGTH
    ):
        _record_refusal("request")
        return PlainTextResponse(limits.REQUEST_TOO_LONG_LINE, status_code=400)
    errors = CONTENT["services"]["errors"]
    if not name:
        _record_refusal("request")
        return PlainTextResponse(errors["name"], status_code=400)
    if not EMAIL_RE.match(email):
        _record_refusal("request")
        return PlainTextResponse(errors["email"], status_code=400)
    if not repository or not REPOSITORY_RE.match(repository):
        _record_refusal("request")
        return PlainTextResponse(errors["repository"], status_code=400)

    human_ok = human.is_human("request", form)
    address = security.client_address(request.scope)
    already_mailed = False
    request_id = None
    try:
        if not store.allow_request_attempt(
            email, limits.REQUEST_LIMIT, limits.REQUEST_WINDOW_SECONDS
        ):
            _record_refusal("request")
            return PlainTextResponse(
                limits.REQUEST_TOO_MANY_LINE,
                status_code=429,
                headers={"Retry-After": str(limits.REQUEST_WINDOW_SECONDS)},
            )
        if not store.allow_request_address_attempt(
            address, limits.REQUEST_ADDRESS_LIMIT, limits.REQUEST_ADDRESS_WINDOW_SECONDS
        ):
            _record_refusal("request")
            return PlainTextResponse(
                limits.REQUEST_TOO_MANY_LINE,
                status_code=429,
                headers={"Retry-After": str(limits.REQUEST_ADDRESS_WINDOW_SECONDS)},
            )
        if not store.request_capacity_allows(
            email,
            address,
            limits.MAX_REQUESTS_PER_EMAIL,
            limits.MAX_REQUESTS_PER_ADDRESS,
            limits.MAX_STORED_REQUESTS,
        ):
            _record_refusal("request")
            return PlainTextResponse(limits.REQUEST_TOO_MANY_LINE, status_code=429)
        submit_nonce = form.get("form_nonce", "")
        if not _claim_submit_nonce(submit_nonce):
            return PlainTextResponse(CONTENT["services"]["sent"], status_code=200)
        already_mailed = store.request_recently_mailed(
            email, repository, limits.REQUEST_MAIL_WINDOW_SECONDS
        )
        status_key = tokens.make_status_key()
        status_key_hash = tokens.fingerprint(status_key)
        status, request_id = store.add_service_request_with_id(
            name,
            email,
            repository,
            note,
            verified=human_ok,
            mail_status="" if human_ok else "mail not sent",
            status_key_hash=status_key_hash,
            plan=plan,
        )
    except Exception:
        status, request_id, status_key = "offline", None, ""
    if status == "ok" and request_id is not None:
        try:
            store.set_service_request_address(request_id, address)
        except Exception:
            pass
    if status != "ok":
        return PlainTextResponse(errors["unavailable"], status_code=503)
    if human_ok and not already_mailed:
        try:
            store.mark_request_mailed(email, repository)
            statuses = emailer.send_request_emails(name, email, repository, note)
            if "limited" in statuses.values():
                try:
                    store.set_latest_request_mail_status(
                        email, repository, "mail not sent"
                    )
                except Exception:
                    pass
        except Exception as error:
            emailer.log_failure("request", error)
    if human_ok and request_id is not None and status_key:
        try:
            status_service.send_link_once(
                request_id,
                status_key,
                _base_url(request) + "/status/" + status_key,
            )
        except Exception:
            pass
    if human_ok and request_id is not None:
        background_tasks.add_task(
            _send_intake_request,
            name,
            email,
            repository,
            note,
            request_id,
        )
    if plan == "pack":
        return PlainTextResponse(CONTENT["pack"]["sent"], status_code=200)
    if plan == "one_time":
        return PlainTextResponse(CONTENT["report"]["sent"], status_code=200)
    return PlainTextResponse(CONTENT["services"]["sent"], status_code=200)


def _payment_links_status() -> dict:
    """Read the last weekly payment link check result for the owner page."""
    path = BASE / "data" / "payment_links_status.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {"ok": None, "checked": "", "lines": [], "failures": []}


@app.api_route("/owner", methods=["GET", "HEAD", "POST"], response_class=HTMLResponse)
def owner_page(request: Request, done: str = ""):
    query_token = _owner_guard(request)
    if request.method == "POST":
        raise StarletteHTTPException(status_code=405)
    session_value = request.cookies.get(owner.COOKIE_NAME, "")
    if query_token:
        session_value = owner.cookie_value()
    (
        waitlist,
        waitlist_total,
        requests,
        request_total,
        load_error,
        refused_count,
        unverified_count,
        request_summary,
    ) = _owner_lists()
    customers, customer_error = _owner_customers()
    response = templates.TemplateResponse(
        request,
        "owner.html",
        {
            "customers": customers,
            "customer_error": customer_error,
            "waitlist": waitlist,
            "waitlist_total": waitlist_total,
            "requests": requests,
            "request_total": request_total,
            "request_summary": request_summary,
            "refused_count": refused_count,
            "unverified_count": unverified_count,
            "done_line": owner.DONE_LINES.get(done, ""),
            "load_error": load_error,
            "intake_on": intake.configured(),
            "address_guard_on": address_guard.enabled(),
            "address_guard_flags": address_guard.counts_today(),
            "note_max": limits.REQUEST_NOTE_MAX_LENGTH,
            "form_token": owner.form_token(session_value),
            "job_tokens": job_tokens.list_tokens(),
            "new_token_plaintext": "",
            "bot_last_run": kalshi_bot.last_run_line(),
            "bot_last_run_stale": (
                kalshi_bot.configured() and kalshi_bot.is_stale(kalshi_bot.latest_run())
            ),
            "payment_links_status": _payment_links_status(),
        },
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )
    if query_token:
        _set_owner_cookie(response, request, session_value)
    return response



@app.api_route("/owner/address-guard", methods=["GET"], response_class=HTMLResponse)
def owner_address_guard_page(request: Request):
    _owner_guard(request)
    session_value = request.cookies.get(owner.COOKIE_NAME, "")
    token_value = owner.form_token(session_value)
    state = "on" if address_guard.enabled() else "off"
    return HTMLResponse(
        "<p>Address guard is %s.</p>"
        "<form method='post' action='/owner/address-guard'>"
        "<input type='hidden' name='owner_form' value='%s'>"
        "<input type='hidden' name='action' value='%s'>"
        "<button type='submit'>Turn address guard %s</button>"
        "</form>"
        % (state, token_value, "off" if address_guard.enabled() else "on", "off" if address_guard.enabled() else "on")
    )


@app.post("/owner/address-guard")
async def owner_toggle_address_guard(request: Request):
    _owner_guard(request)
    try:
        form = await request.form()
    except Exception:
        raise StarletteHTTPException(status_code=400)
    supplied = form.get(owner.FORM_FIELD, "")
    if not isinstance(supplied, str) or not owner.valid_form_token(
        request.cookies.get(owner.COOKIE_NAME, ""), supplied
    ):
        raise StarletteHTTPException(status_code=403)
    action = str(form.get("action", "toggle") or "toggle").strip().lower()
    if action in ("on", "enable", "true", "1"):
        address_guard.set_enabled(True)
    elif action in ("off", "disable", "false", "0"):
        address_guard.set_enabled(False)
    else:
        address_guard.set_enabled(not address_guard.enabled())
    return RedirectResponse("/owner", status_code=303)


@app.api_route("/owner/job-tokens", methods=["GET"], response_class=HTMLResponse)
@app.api_route("/owner/tokens", methods=["GET"], response_class=HTMLResponse)
def owner_job_tokens_page(request: Request, done: str = "", new_token_plaintext: str = ""):
    _owner_guard(request)
    if request.method == "POST":
        raise StarletteHTTPException(status_code=405)
    tokens_list = job_tokens.list_tokens()
    return templates.TemplateResponse(
        request,
        "owner.html",
        {
            "customers": [],
            "customer_error": False,
            "waitlist": [],
            "waitlist_total": 0,
            "requests": [],
            "request_total": 0,
            "request_summary": {
                "not_started": 0,
                "queued_or_running": 0,
                "stuck": 0,
                "ready": 0,
            },
            "refused_count": 0,
            "unverified_count": 0,
            "done_line": "",
            "load_error": False,
            "intake_on": intake.configured(),
            "note_max": limits.REQUEST_NOTE_MAX_LENGTH,
            "form_token": owner.form_token(request.cookies.get(owner.COOKIE_NAME, "")),
            "job_tokens": tokens_list,
            "new_token_plaintext": new_token_plaintext,
        },
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )


@app.post("/owner/job-tokens")
@app.post("/owner/tokens")
async def owner_create_job_token(request: Request):
    _owner_guard(request)
    try:
        form = await request.form()
    except Exception:
        raise StarletteHTTPException(status_code=400)
    name = form.get("name", "")
    scope_raw = form.get("scope", "")
    scopes_raw = form.get("scopes", "")
    expires = form.get("expires_at", "") or form.get("expiry", "")
    if not isinstance(name, str):
        name = str(name)
    # Accept either a single scope field or a list of scopes.
    scopes = []
    if isinstance(scope_raw, str) and scope_raw.strip():
        scopes.append(scope_raw.strip())
    if isinstance(scopes_raw, str) and scopes_raw.strip():
        scopes.extend([s.strip() for s in scopes_raw.replace(",", " ").split() if s.strip()])
    # Also handle multiple form values named scope.
    try:
        for value in form.getlist("scope"):
            if isinstance(value, str) and value.strip():
                scopes.append(value.strip())
        for value in form.getlist("scopes"):
            if isinstance(value, str) and value.strip():
                scopes.extend([s.strip() for s in value.replace(",", " ").split() if s.strip()])
    except Exception:
        pass
    # De-duplicate while preserving order.
    deduped = []
    for s in scopes:
        if s not in deduped:
            deduped.append(s)
    scopes = deduped
    if not scopes:
        raise StarletteHTTPException(status_code=400, detail="Scope is required.")
    expires_at = None
    if isinstance(expires, str) and expires.strip():
        try:
            from datetime import datetime as _dt

            text = expires.strip()
            # Accept date or iso datetime.
            if "T" in text:
                expires_at = _dt.fromisoformat(text.replace("Z", "+00:00"))
            else:
                expires_at = _dt.fromisoformat(text + "T00:00:00+00:00")
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
        except Exception:
            expires_at = None
    try:
        record = job_tokens.create_token(name, scopes, expires_at=expires_at)
    except Exception:
        raise StarletteHTTPException(status_code=400, detail="Could not create token.")
    plaintext = record.get("plaintext", "")
    # Render owner page with the plaintext shown once.
    tokens_list = job_tokens.list_tokens()
    response = templates.TemplateResponse(
        request,
        "owner.html",
        {
            "customers": [],
            "customer_error": False,
            "waitlist": [],
            "waitlist_total": 0,
            "requests": [],
            "request_total": 0,
            "request_summary": {
                "not_started": 0,
                "queued_or_running": 0,
                "stuck": 0,
                "ready": 0,
            },
            "refused_count": 0,
            "unverified_count": 0,
            "done_line": "",
            "load_error": False,
            "intake_on": intake.configured(),
            "note_max": limits.REQUEST_NOTE_MAX_LENGTH,
            "form_token": owner.form_token(request.cookies.get(owner.COOKIE_NAME, "")),
            "job_tokens": tokens_list,
            "new_token_plaintext": plaintext,
        },
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )
    return response


@app.post("/owner/job-tokens/{token_id}/revoke")
@app.post("/owner/tokens/{token_id}/revoke")
async def owner_revoke_job_token(request: Request, token_id: int):
    _owner_guard(request)
    job_tokens.revoke_token(token_id)
    return RedirectResponse("/owner", status_code=303)


# Also support revoke via /owner/job-tokens/{id}/revoke and /owner/tokens/{id}/revoke (above).


@app.get("/owner/metrics")
def owner_metrics(request: Request, days: int = 30):
    record = None
    last_error = None
    for required in ("metrics", "read"):
        try:
            record = job_tokens.require_scope(request, required)
            break
        except StarletteHTTPException as exc:
            last_error = exc
    if record is None:
        if last_error is not None and getattr(last_error, "status_code", None) == 401:
            raise StarletteHTTPException(status_code=404)
        raise last_error or StarletteHTTPException(status_code=404)
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 30
    if days < 1:
        days = 1
    if days > 365:
        days = 365
    from app import store as _store

    data = {"days": days}
    data["top_pages"] = _store.metrics_top_pages(days=days)
    data["top_404s"] = _store.metrics_top_404s(days=days)
    data["search_terms"] = _store.metrics_top_searches(days=days)
    data["waitlist_signups"] = _store.metrics_waitlist_signups(days=days)
    return JSONResponse(data, headers={"X-Robots-Tag": "noindex, nofollow"})


@app.get("/job-check")
@app.get("/job")
@app.get("/jobs")
@app.get("/api/job")
@app.get("/api/jobs")
def job_token_check(request: Request):
    try:
        job_tokens.require_scope(request, "read")
    except StarletteHTTPException as exc:
        if getattr(exc, "status_code", None) == 401:
            raise StarletteHTTPException(status_code=404)
        raise
    return PlainTextResponse("ok\n", status_code=200)


FIX_LOG_MAX_CHARS = 20000
FIX_LOG_OWNER_EMAIL = "powellmonty13@gmail.com"
FIX_LOG_EMPTY_LINE = "Paste the log and send it again."
FIX_LOG_TOO_LONG_LINE = "That log is over 20000 characters. Send the first 20000."
FIX_LOG_BAD_EMAIL_LINE = "That email does not look right. Fix it or leave it empty."
FIX_LOG_BAD_FORM_LINE = "Send the form again from the page."


@app.post("/fix-log", response_class=PlainTextResponse)
async def fix_log_submit(request: Request):
    if not _same_origin(request):
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=403)
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if content_type not in ("application/x-www-form-urlencoded", "multipart/form-data"):
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    try:
        form = await request.form()
    except Exception:
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    if _form_is_ambiguous(form):
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    raw_log = form.get("log", "")
    raw_email = form.get("email", "")
    if not isinstance(raw_log, str) or not isinstance(raw_email, str):
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    log_text = raw_log.strip()
    email = raw_email.strip().lower()
    if any(ord(ch) == 127 for ch in log_text + email):
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    if not log_text:
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_EMPTY_LINE, status_code=400)
    if len(log_text) > FIX_LOG_MAX_CHARS:
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_TOO_LONG_LINE, status_code=400)
    if email and not EMAIL_RE.match(email):
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_EMAIL_LINE, status_code=400)
    address = security.client_address(request.scope)
    try:
        if not store.allow_request_address_attempt(
            address, limits.REQUEST_ADDRESS_LIMIT, limits.REQUEST_ADDRESS_WINDOW_SECONDS
        ):
            _record_refusal("fix_log")
            return PlainTextResponse(
                limits.REQUEST_TOO_MANY_LINE,
                status_code=429,
                headers={"Retry-After": str(limits.REQUEST_ADDRESS_WINDOW_SECONDS)},
            )
    except Exception:
        _record_refusal("fix_log")
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    status, request_id = store.add_service_request_with_id(
        "Broken build log",
        email or "no-reply@vacuainterval.com",
        "broken-build-log",
        note=log_text[: limits.REQUEST_NOTE_MAX_LENGTH],
        verified=False,
        mail_status="",
        status_key_hash="",
        plan="one_time",
    )
    if status != "ok" or request_id is None:
        return PlainTextResponse(FIX_LOG_BAD_FORM_LINE, status_code=400)
    number = ""
    try:
        store.mark_service_request_invoiced(request_id)
        number = store.service_request_invoice_number(request_id) or ""
    except Exception:
        number = ""
    if not number:
        number = store.allocate_invoice_number() or ""
    try:
        mail_status = emailer.send_fix_log(
            FIX_LOG_OWNER_EMAIL,
            number,
            log_text,
            email,
            str(request.url).split("?")[0],
        )
    except Exception:
        mail_status = "failed"
    try:
        store.set_service_request_invoice_mail_status(request_id, mail_status)
    except Exception:
        pass
    return PlainTextResponse(
        "Thanks. Invoice %s. I read the log and reply in one business day." % number,
        status_code=200,
    )

@app.get("/owner/export")
def owner_export(request: Request):
    # Owner token (query/cookie/bearer) first.
    owner_ok = False
    try:
        _owner_guard(request, allow_bearer=True)
        owner_ok = True
    except Exception:
        owner_ok = False
    if not owner_ok:
        # Fall back to a job token carrying the "export" scope.
        try:
            job_tokens.require_scope(request, "export")
        except StarletteHTTPException as exc:
            if getattr(exc, "status_code", None) == 401:
                raise StarletteHTTPException(status_code=404)
            raise
    try:
        tables = backup_lib.read_tables()
        document = backup_lib.build_document(tables)
    except Exception:
        logger.warning("owner export unavailable")
        return PlainTextResponse(
            "Export is not available.\n",
            status_code=503,
            headers={"X-Robots-Tag": "noindex, nofollow"},
        )
    body = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="vacua-store-backup.json"',
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


@app.api_route("/owner/requests/{request_id}/handled", methods=["GET", "HEAD", "POST"])
async def owner_request_handled(request: Request, request_id: int):
    await _owner_action_guard(request)
    if request.method != "POST":
        raise StarletteHTTPException(status_code=405)
    try:
        changed = store.mark_service_request_handled(request_id)
    except Exception:
        logger.warning("owner action failed")
        changed = False
    if not changed:
        raise StarletteHTTPException(status_code=404)
    return RedirectResponse("/owner?done=handled", status_code=303)


@app.api_route("/owner/requests/{request_id}/note", methods=["GET", "HEAD", "POST"])
async def owner_request_note(request: Request, request_id: int):
    form = await _owner_action_guard(request)
    if request.method != "POST":
        raise StarletteHTTPException(status_code=405)
    try:
        raw = form.get("note")
        if raw is None:
            raw = form.get("owner_note", "")
        note = raw.strip() if isinstance(raw, str) else ""
    except Exception:
        note = ""
    if len(note) > limits.REQUEST_NOTE_MAX_LENGTH:
        note = note[: limits.REQUEST_NOTE_MAX_LENGTH]
    try:
        changed = store.set_service_request_owner_note(request_id, note)
    except Exception:
        logger.warning("owner action failed")
        changed = False
    if not changed:
        raise StarletteHTTPException(status_code=404)
    return RedirectResponse("/owner?done=note", status_code=303)


@app.api_route("/owner/requests/{request_id}/start-audit", methods=["GET", "HEAD", "POST"])
async def owner_request_start_audit(request: Request, request_id: int):
    await _owner_action_guard(request)
    if request.method != "POST":
        raise StarletteHTTPException(status_code=405)
    if not audit.configured():
        return RedirectResponse("/owner?done=audit_unset", status_code=303)
    try:
        claimed = await asyncio.to_thread(
            store.claim_service_request_for_audit, request_id
        )
    except Exception:
        claimed = None
    if not claimed:
        raise StarletteHTTPException(status_code=404)
    thread = threading.Thread(
        target=_start_audit_worker,
        args=(
            request_id,
            claimed["name"],
            claimed["email"],
            claimed["repository"],
        ),
        daemon=True,
    )
    thread.start()
    return RedirectResponse("/owner?done=audit_started", status_code=303)


SECURITY_TXT = (
    "Contact: mailto:hello@vacuainterval.com\n"
    "Expires: 2027-12-01T00:00:00.000Z\n"
    "Preferred-Languages: en\n"
    "Canonical: https://vacuainterval.com/.well-known/security.txt\n"
    "Policy: https://vacuainterval.com/security\n"
)


@app.post("/owner/bot/run")
async def owner_bot_run(request: Request):
    await _owner_action_guard(request)
    from app import timezone as _bot_clock

    _utc = _bot_clock.now_utc()
    _central = _utc.astimezone(_bot_clock.CENTRAL_TZ)
    logger.info(
        "owner bot run: action=bot dry scan route=/owner/bot/run result=started "
        "client=%s time=%s (Central) | %s (UTC)",
        security.client_address(request.scope),
        _central.isoformat(),
        _utc.isoformat().replace("+00:00", "Z"),
    )
    thread = threading.Thread(
        target=kalshi_bot.dry_scan,
        kwargs={"timeout": kalshi_bot.DEFAULT_TIMEOUT},
        daemon=True,
    )
    thread.start()
    return RedirectResponse("/owner?done=bot_started", status_code=303)


@app.get("/.well-known/security.txt", response_class=PlainTextResponse)
def security_txt() -> str:
    return SECURITY_TXT


@app.get("/ads.txt", response_class=PlainTextResponse)
def ads_txt() -> str:
    return "google.com, pub-6339130486319082, DIRECT, f08c47fec0942fa0\n"


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots(request: Request) -> str:
    lines = [CONTENT["robots"]["user_agent"]]
    for path in PUBLIC_PAGES:
        lines.append(CONTENT["robots"]["allow"].format(path=path))
    lines.append(
        CONTENT["robots"]["sitemap"].format(
            base=site_address.public_base(request, CONTENT)
        )
    )
    return "\n".join(lines) + "\n"


@app.get("/sitemap.xml", response_class=Response)
def sitemap(request: Request) -> Response:
    base = site_address.public_base(request, CONTENT)
    image_url = xml_escape(base + CONTENT["site"]["preview_image"])
    from app import timezone as _clock
    lastmod = _clock.central_date()
    urls = [
        "<url><loc>%s</loc><lastmod>%s</lastmod><image:image><image:loc>%s</image:loc></image:image></url>"
        % (xml_escape(base + path), lastmod, image_url)
        for path in PUBLIC_PAGES
    ]
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )
    return Response(content=body, media_type="application/xml")


@app.get("/structured-data.json", response_class=Response)
def structured_data_json(request: Request) -> Response:
    base = site_address.public_base(request, CONTENT)
    bundle = discovery.jsonld_bundle(base)
    body = json.dumps(bundle, ensure_ascii=False)
    return Response(content=body, media_type="application/ld+json")


@app.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt() -> str:
    site = CONTENT["site"]
    pricing = CONTENT["pricing"]
    lines = [site["name"], "", site["default_description"], "", pricing["price"], "", "Pages:"]
    key_map = {
        "/": "home",
        "/universe": "universe",
        "/novel": "novel",
        "/game": "game",
        "/services": "services",
        "/services/sample": "services_sample",
        "/sample-report": "sample_report",
        "/sample-work": "sample_work",
        "/faq": "faq",
        "/limits": "limits",
        "/privacy": "privacy",
        "/terms": "terms",
        "/contact": "contact",
    }
    for path, template in PAGE_ROUTES:
        if path == "/fix":
            title = fix_pages.INDEX["title"]
            desc = fix_pages.INDEX["description"]
        elif path.startswith("/fix/"):
            slug = path[len("/fix/"):]
            if template == "fix_page.html":
                page = fix_pages.page(slug)
                title = page["title"]
                desc = page["description"]
            else:
                page = fixes_data.page(slug)
                title = page["title"] + " — VacuaInterval"
                desc = "GitHub Actions: " + page["symptom"]
        elif path == "/guides":
            title = guides.INDEX["title"]
            desc = guides.INDEX["description"]
        elif path.startswith("/guides/"):
            slug = path[len("/guides/"):]
            page = guides.page(slug)
            title = page["title"]
            desc = page["description"]
        else:
            key = key_map.get(path, "")
            content = CONTENT.get(key, {}) if key else {}
            title = content.get("title", path)
            desc = content.get("description", "")
        desc = str(desc).replace("{cancel}", str(pricing.get("note") or ""))
        lines.append("- [%s](%s): %s" % (title, path, desc))
    return "\n".join(lines) + "\n"


@app.post("/read")
async def read_submit(request: Request):
    form = None
    try:
        form = await request.form()
    except Exception:
        form = None
    address = security.client_address(request.scope)
    if not read_module.rate_allowed(address):
        return PlainTextResponse(limits.TOO_MANY_LINE, status_code=429)
    raw = ""
    if hasattr(form, "get"):
        value = form.get("log", "")
        raw = value if isinstance(value, str) else ""
    if len(raw) > read_module.MAX_LOG_CHARS:
        return PlainTextResponse(CONTENT["read"]["too_long"], status_code=400)
    result = read_module.match(raw)
    return templates.TemplateResponse(
        request,
        "read.html",
        {
            "content": CONTENT,
            "result": result,
        },
    )



def _first_form_value(form, names):
    for name in names:
        value = form.get(name, "")
        if isinstance(value, str) and value.strip():
            return value
    # fall back to first present even if empty
    for name in names:
        value = form.get(name, "")
        if value is not None:
            return value
    return ""


@app.post("/productions/submit", response_class=PlainTextResponse)
async def productions_submit(request: Request):
    if not _same_origin(request):
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=403)
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if content_type not in ("application/x-www-form-urlencoded", "multipart/form-data"):
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    try:
        form = await request.form()
    except Exception:
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if _form_is_ambiguous(form):
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)

    # Hidden trap field.
    trap_value = ""
    for trap_name in ("website", "company", "trap", "honeypot"):
        raw_trap = form.get(trap_name, "")
        if isinstance(raw_trap, str):
            trap_value = trap_value or raw_trap
    if trap_value.strip():
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)

    field_limits = {
        "name": limits.PRODUCTION_NAME_MAX_LENGTH,
        "link": limits.PRODUCTION_LINK_MAX_LENGTH,
        "summary": limits.PRODUCTION_SUMMARY_MAX_LENGTH,
        "tags": limits.PRODUCTION_TAGS_MAX_LENGTH,
    }
    gate_result = submission_gate.gate(
        form,
        request=request,
        scope="productions",
        field_limits=field_limits,
        check_duplicate=False,
    )
    if gate_result == "deny":
        _record_refusal("productions")
        reason = getattr(gate_result, "reason_code", "")
        if reason == "rate_limited" or getattr(gate_result, "retry_after", 0):
            return PlainTextResponse(
                limits.REQUEST_TOO_MANY_LINE,
                status_code=429,
                headers={"Retry-After": str(getattr(gate_result, "retry_after", 0) or limits.REQUEST_WINDOW_SECONDS)},
            )
        if reason == "payload_too_long":
            return PlainTextResponse(limits.REQUEST_TOO_LONG_LINE, status_code=400)
        if reason == "payload_too_big":
            return PlainTextResponse(limits.REQUEST_TOO_BIG_LINE, status_code=400)
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if gate_result == "hold":
        _record_refusal("productions")
        return PlainTextResponse(limits.HELD_LINE, status_code=200)

    name = str(_first_form_value(form, ("name", "title"))).strip()
    link = str(_first_form_value(form, ("link", "url", "repository"))).strip()
    summary = str(_first_form_value(form, ("summary", "description", "one_line", "line"))).strip()
    tags_raw = str(_first_form_value(form, ("tags", "stack", "stack_tags"))).strip()

    if not name or not link or not summary or not tags_raw:
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)
    if (
        len(name) > limits.PRODUCTION_NAME_MAX_LENGTH
        or len(link) > limits.PRODUCTION_LINK_MAX_LENGTH
        or len(summary) > limits.PRODUCTION_SUMMARY_MAX_LENGTH
        or len(tags_raw) > limits.PRODUCTION_TAGS_MAX_LENGTH
    ):
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_TOO_LONG_LINE, status_code=400)

    from app import productions as productions_module

    if not productions_module.is_public_repo(link):
        _record_refusal("productions")
        return PlainTextResponse(limits.REQUEST_BAD_FORM_LINE, status_code=400)

    tags = [part.strip() for part in re.split(r"[,\s]+", tags_raw) if part.strip()]
    build_state = productions_module.fetch_build_state(link)
    productions_module.add_entry(name, summary, tags, link, build_state)
    return PlainTextResponse(CONTENT["productions"]["success"], status_code=200)



@app.get("/feed.xml", response_class=Response)
def atom_feed(request: Request) -> Response:
    import xml.etree.ElementTree as ET
    base = site_address.public_base(request, CONTENT)
    updated = dates.LAST_UPDATED
    # Parse the date into ISO form.
    try:
        parsed = datetime.strptime(updated, "%B %d, %Y").date()
        iso = parsed.isoformat() + "T00:00:00Z"
    except ValueError:
        iso = updated
    feed = ET.Element("feed", {"xmlns": "http://www.w3.org/2005/Atom"})
    title = ET.SubElement(feed, "title")
    title.text = CONTENT["site"]["name"] + " updates"
    link = ET.SubElement(feed, "link", {"href": base + "/"})
    fid = ET.SubElement(feed, "id")
    fid.text = base + "/"
    upd = ET.SubElement(feed, "updated")
    upd.text = iso
    # One entry per page that carries a real date.
    dated_pages = (
        ("/sample-report", "Sample report"),
        ("/faq", "FAQ"),
        ("/limits", "Limits"),
    )
    for path, label in dated_pages:
        entry = ET.SubElement(feed, "entry")
        et = ET.SubElement(entry, "title")
        et.text = label
        el = ET.SubElement(entry, "link", {"href": base + path})
        eid = ET.SubElement(entry, "id")
        eid.text = base + path
        eu = ET.SubElement(entry, "updated")
        eu.text = iso
    body = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(feed, encoding="unicode")
    return Response(content=body, media_type="application/atom+xml")

