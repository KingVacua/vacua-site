"""VacuaInterval landing page and waitlist.

Three routes do the work: "/" shows the page, "/join" takes one email, and
"/confirm" takes the link from the confirmation mail. No accounts and no
payments yet.

A signup saves the address as unconfirmed and sends one link. Only a confirmed
address is on the list. The page never says an address is on the list before
that, and never says a mail went out when it did not.
"""
from __future__ import annotations

import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import canon, emailer, store, tokens

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

STATE_FOR_MAIL = {
    "sent": "check",
    "pending": "waiting",
    "off": "unsent",
    "failed": "unreachable",
}

REQUIRED_SETTINGS = (
    "DATABASE_URL",
    "VACUA_EMAIL_SENDER",
    "RESEND_API_KEY",
    "VACUA_SECRET_KEY",
)


def missing_settings() -> list[str]:
    missing = [
        name for name in REQUIRED_SETTINGS if not os.environ.get(name, "").strip()
    ]
    if "VACUA_SECRET_KEY" not in missing and not tokens.configured():
        missing.append("VACUA_SECRET_KEY")
    if (
        "VACUA_EMAIL_SENDER" not in missing
        and "RESEND_API_KEY" not in missing
        and not emailer.configured()
    ):
        missing.append("VACUA_EMAIL_PROVIDER")
    return missing


def _startup_line(missing: list[str]) -> str:
    if len(missing) == 1:
        return "missing required setting: %s" % missing[0]
    return "missing required settings: %s" % ", ".join(missing)


def check_settings() -> None:
    """Stop startup before the app can serve while a required setting is missing."""
    missing = missing_settings()
    if missing:
        raise RuntimeError(_startup_line(missing))


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_settings()
    yield


_missing_at_import = missing_settings()
if _missing_at_import:
    # A host imports app.main before uvicorn does anything else. Stopping here
    # gives one plain line and a non-zero exit, with no half-ready server.
    raise SystemExit(_startup_line(_missing_at_import))

app = FastAPI(title="VacuaInterval", docs_url=None, redoc_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


def _wiring() -> dict:
    return {
        "waitlist": store.enabled(),
        "email": emailer.configured(),
        "signing": tokens.configured(),
    }


def _base_url(request: Request) -> str:
    fixed = os.environ.get("VACUA_BASE_URL", "").strip().rstrip("/")
    return fixed or str(request.base_url).rstrip("/")


@app.get("/healthz", response_class=PlainTextResponse)
def healthz() -> PlainTextResponse:
    """Say the app is up only when the database answers. Never show settings."""
    if store.ping():
        return PlainTextResponse("ok\n", status_code=200)
    return PlainTextResponse("database unavailable\n", status_code=503)


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    joined: int = 0,
    mail: str = "",
    already: int = 0,
    confirmed: int = 0,
    error: str = "",
):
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
        },
    )


@app.post("/join")
def join(request: Request, email: str = Form(default=""), source: str = Form(default="landing")):
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        return RedirectResponse("/?error=bad", status_code=303)

    token = ""
    expires_at = None
    if tokens.configured():
        token = tokens.make(email)
        expires_at = datetime.fromtimestamp(time.time() + tokens.TTL_SECONDS, timezone.utc)

    status = store.begin(email, tokens.fingerprint(token) if token else "", expires_at, source)

    if status == "offline":
        return RedirectResponse("/?error=offline", status_code=303)
    if status == "confirmed":
        return RedirectResponse("/?already=1", status_code=303)
    if status == "pending":
        return RedirectResponse("/?joined=1&mail=pending", status_code=303)
    if not token or not emailer.configured():
        store.forget_token(email)
        return RedirectResponse("/?joined=1&mail=off", status_code=303)

    answer = emailer.send_confirmation(email, _base_url(request) + "/confirm?token=" + token)
    if answer != "sent":
        store.forget_token(email)
        return RedirectResponse("/?joined=1&mail=failed", status_code=303)
    return RedirectResponse("/?joined=1&mail=sent", status_code=303)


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


@app.get("/robots.txt", response_class=HTMLResponse)
def robots() -> str:
    return "User-agent: *\nAllow: /\n"
