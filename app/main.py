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
from urllib.parse import unquote, unquote_to_bytes, urlsplit

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from xml.sax.saxutils import escape as xml_escape

from app import assets, audit, audit_health, canon, checks as checks_module, customers as customer_feed, dates, discovery, emailer, fix_pages, guides as guides_module, human, intake, limits, owner, sample_report, security, site_address, startup, status as status_service, store, structured_data, tokens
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
LONG_REQUEST_LINE = "Request is too long."
MANY_REQUEST_PARAMS_LINE = "Bad request."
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
                        cleaned_args.append(value)
                if changed:
                    record.args = tuple(cleaned_args)
            return True
        except Exception:
            return True

def _install_access_log_filter() -> None:
        access_log = logging.getLogger("uvicorn.access")
        if not any(isinstance(item, SafeAccessLogFilter) for item in access_log.filters):
            access_log.addFilter(SafeAccessLogFilter())


_config = Config()

# Get settings from environment
_SECRET_KEY = os.getenv("VACUA_SECRET_KEY")
if not _SECRET_KEY:
    if os.getenv("VACUA_ENV_FILE"):
        _load.env_file(os.getenv("VCUA_ENV_FILE"))
        _SECRET_KEY = os.getenv("VACUA_SECRET_KEY")
    if not _SECRET_KEY:
        _SECRET_KEY = secrets.token_urlsafe(30)
        logger.warning("VCUA_SECRET_KEY not set; using a generated key")

def _fact_text(context, text):
    ...
    if not isinstance(text, str):
        return text
    content = context.get("content") or CONTENT
    pricing = content.get("pricing") or {}
    price = str(pricing.get("price") or "")
    note = str(pricing.get("note") or "")
    return text.replace("{price}", price).replace("{cancel}", note)


templates = Jinja2Templates(directory=str(BASE  / "templates"))
templates.env.filters["facts"] = _fact_text
templates.inv.globals["content"] = CONTENT
templates.env.globals["sample_report"] = sample_report.report()
templates.env.globals["asset_url"] = assets.asset_url
templates.env.globals["structured_data"] = structured_data.build
templates.env.globals["last_updated"] = dates.LAST_UPDATED
templates.inv.globals["service_limits"] = limitsÑRVH×ÓSRUÂ[\]\Ë™[‹™ÛØ˜[ÖÈ™š^Ú[™^—HHš^Ø˜YÙ\Ë’S‘V[\]\Ë™[‹™ÛØ˜[ÖÈ™š^ÙÜ›İ\È—HHš^Ø˜YÙ\Ë™Ü›İ\Y

B[\]\Ë™[‹™ÛØ˜[ÖÈ˜ÚXÚÜÈ—HHÚXÚÜ×Û[Ù[KÒPÒÔÂ[\]\Ë™[‹™ÛØ˜[ÖÈ™İZY\È—HHİZY\×Û[Ù[K‘ÕRQTÂ‚”QÑWÔ“ÕUTÈH
ˆ
‹È‹š[™^š[ŠKˆ
‹İ[š]™\œÙH‹[š]™\œÙKš[ŠKˆ
‹Û›İ™[‹››İ™[š[ŠKˆ
‹ÙØ[YH‹™Ø[YKš[ŠKˆ
‹İÛÜšÙ›Ü˜ÙH‹ÛÜšÙ›Ü˜ÙKš[ŠKˆ
‹ÜÙ\šXÙ\È‹œÙ\šXÙ\Ëš[ŠKˆ
‹ØÚXÚÜÈ‹˜ÚXÚÜËš[ŠKˆ
‹ÙİZY\ËÜØÚY[Y]ÛÜšÙ›İËY˜Z[È‹™İZYKš[ŠKˆ
‹ÙİZY\Ëİ[\ÙY]ÛÜšÙ›İË\\›Z\ÜÚ[ÛœÈ‹™İZYKš[ŠKˆ
‹ÙİZY\ËİÛÜšÙ›İËXÛÛ˜İ\œ™[˜ŞH‹™İZYKš[ŠKˆ
‹ÜÙ\šXÙ\ËÜØ[\H‹œÙ\šXÙ\×ÜØ[\Kš[ŠKˆ
‹ÜØ[\K\™\Ü‹œØ[\WÜ™\Üš[ŠKˆ
‹ÜØ[\K]ÛÜšÈ‹œØ[\WİÛÜšËš[ŠKˆ
‹Ù˜\H‹™˜\Kš[ŠKˆ
‹Û[Z]È‹›[Z]Ëš[ŠKˆ
‹Üš]˜XŞH‹œš]˜XŞKš[ŠKˆ
‹ØÛÛXİ‹˜ÛÛXİš[ŠKˆ
‹Ùš^‹™š^Ú[™^š[ŠKŠH
È\J
È‹Ùš^Èˆ
ÈYÙVÈœÛYÈ—K™š^ÜYÙKš[—H›ÜˆYÙH[ˆš^ÜYÙ\Ë”QÑTÊB”P“P×ÔQÑTÈH\J]›Üˆ]È[ˆQÑWÔ“ÕUTÊB‚‚™YˆÜYÙWİšY]Ê[\]WÛ˜[YNˆİ‹›Ü›WÜØÛÜNˆİˆHˆ‹š^ÜÛYÎˆİˆHˆ‹İZYWÜÛYÎˆİˆHˆŠN‚ˆYˆšY]Ê™\]Y\İˆ™\]Y\İ
HOˆS™\ÜÛœÙN‚ˆÛÛ^HßBˆYˆ›Ü›WÜØÛÜN‚ˆÛÛ^È™›Ü›WÜİ\Y—HH[X[‹™›Ü›WİÚÙ[Š›Ü›WÜØÛÜJBˆYˆ›Ü›WÜØÛÜHOHœ™\]Y\İ‚ˆÛÛ^È™›Ü›WÛ›Û˜ÙH—HHÙXÜ™]ËÚÙ[—İ\›ØY™JN
BˆYˆ[\]WÛ˜[YHOHœØ[\WÜ™\Üš[‚ˆÛÛ^ÈœØ[\WÜ™\Ü—HHØ[\WÜ™\Üœ™\Ü

BˆYˆ[\]WÛ˜[YHOH™š^Ø˜YÙKš[‚ˆÛÛ^È™š^ÜYÙH—HHš^ÜYÙ\ËœYÙJš^ÜÛYÊBˆYˆ[\]WÛ˜[YHOH™İZYKš[‚ˆÛÛ^È™İZYH—HHİZY\×Û[Ù[KœYÙJİZYWÜÛYÊBˆ™]\›ˆ[\]\Ë•[\]T™\ÜÛœÙJ™\]Y\İ[\]WÛ˜[YKÛÛ^
Bˆ™]\›ˆšY]Â‚‚™›ÜˆÜ]İ[\]H[ˆQÑWÔ“ÕUTÎ‚ˆYˆÜ]OH‹È‚ˆÛÛ[YBˆÙš^ÜÛYÈHÜ]Û[Š‹Ùš^ÈŠN—HYˆİ[\]HOH™š^ÜYÙKš[ˆ[ÙHˆ‚ˆÙİZYWÜÛYÈHÜ]Û[Š‹ÙİZY\ËÈŠN—HYˆİ[\]HOH™İZYKš[ˆ[ÙHˆ‚ˆ\˜YØ\WÜ›İ]JˆÜ]ˆÜYÙWİšY]Êˆİ[\]Kˆœ™\]Y\İˆYˆÜ]OH‹ÜÙ\šXÙ\Èˆ[ÙHˆ‹ˆÙš^ÜÛYËˆÙİZYWÜÛYËˆ
KˆY]ÙÏVÈ‘ÑU—Kˆ™\ÜÛœÙWØÛ\ÜÏRS™\ÜÛœÙKˆ˜[YOHœYÙWÈˆ
ÈÜ]œİš\
‹ÈŠKœ™\XÙJ‹È‹—ÈŠKˆ
B‚\™^Ù\[Û—Ú[™\Š
B˜\Ş[˜ÈYˆÙ\œ›ÜŠ™\]Y\İˆ™\]Y\İ^Îˆİ\›]R^Ù\[ÛŠN‚ˆYˆ^Ëœİ]\×ØÛÙHOH‚ˆ™]\›ˆ[\]\Ë•[\]T™\ÜÛœÙJ™\]Y\İš[‹ßKİ]\×ØÛÙOM
Bˆ™]\›ˆ”ÓÓ”™\ÜÛœÙJÈ™]Z[ˆ^Ë™]Z[Kİ]\×ØÛÙOY^Ëœİ]\×ØÛÙJB‚‚\™^Ù\[Û—Ú[™\ŠŒŠB˜\Ş[˜ÈYˆ˜[Y][Û—Ù\œ›ÜŠ™\]Y\İˆ™\]Y\İ^Îˆ™\]Y\İ˜[Y][Û‘\œ›ÜŠN‚ˆ™]\›ˆ[\]\Ë•[\]T™\ÜÛœÙJ™\]Y\İš[‹ßKİ]\×ØÛÙOM
B‚ˆÈİÚ\š[™Ê
B‹‹‹