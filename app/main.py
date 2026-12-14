"""VacuaInterval landing page and waitlist.

Two routes do the work: "/" shows the page, "/join" takes one email.
No accounts and no payments yet. This proves the first step.
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import store

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE / "templates"))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

app = FastAPI(title="VacuaInterval", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


@app.get("/healthz")
def healthz() -> dict:
    """Tells a host that the app is alive. Also says if the list is wired up."""
    return {"ok": True, "waitlist": store.enabled()}


@app.get("/", response_class=HTMLResponse)
def index(request: Request, joined: int = 0, error: str = ""):
    return templates.TemplateResponse(
        request,
        "index.html",
        {"joined": bool(joined), "error": error, "count": store.count()},
    )


@app.post("/join")
def join(email: str = Form(default=""), source: str = Form(default="landing")):
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        return RedirectResponse("/?error=bad", status_code=303)
    if store.add(email, source) == "offline":
        return RedirectResponse("/?error=offline", status_code=303)
    return RedirectResponse("/?joined=1", status_code=303)


@app.get("/robots.txt", response_class=HTMLResponse)
def robots() -> str:
    return "User-agent: *\nAllow: /\n"
