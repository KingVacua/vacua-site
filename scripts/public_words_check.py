#!/usr/bin/env python3
"""Check that public pages show no internal words.

Render every public template state through the app's own Jinja environment,
then fail when the HTML contains an internal word. A normal removal link in an
href is allowed because a visitor needs it; the raw path as visible text is not
allowed.
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BANNED_WORDS = (
    "github.com",
    "KingVacua",
    "BRAIN",
    "canon/",
    "VacuaInterval- ",
    "workflow",
    "CI",
    "commit",
    "pull request",
    "token=",
    "not connected",
    "mail sender",
    "sender",
    "database",
    "Postgres",
    "Render",
    "placeholder",
    ".py",
    ".md",
)

ALLOWED_LEAVE_HREF = re.compile(r'href=(["\'])/leave\?token=[A-Za-z0-9_-]+\1')
CI_WORD = re.compile(r"(?<![a-z0-9])ci(?![a-z0-9])")

CHECK_ENV = {
    "DATABASE_URL": "sqlite:///:memory:",
    "VACUA_SECRET_KEY": "public-words-check-key",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
}


def _without_allowed_leave_href(html: str) -> str:
    return ALLOWED_LEAVE_HREF.sub('href="/leave"', html)


def find_banned_words(html: str) -> list[str]:
    """Return each banned word found in the page HTML, in list order."""
    text = _without_allowed_leave_href(html).lower()
    found = []
    for word in BANNED_WORDS:
        if word == "CI":
            if CI_WORD.search(text):
                found.append(word)
        elif word.lower() in text:
            found.append(word)
    return found


def scan(pages: list[tuple[str, str]]) -> list[str]:
    """Check named pages and return one finding per page and banned word."""
    findings = []
    for page_name, html in pages:
        for word in find_banned_words(html):
            findings.append("%s: %s" % (page_name, word))
    return findings


def _load_templates():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    previous = {key: os.environ.get(key) for key in CHECK_ENV}
    for key, value in CHECK_ENV.items():
        if not os.environ.get(key, "").strip():
            os.environ[key] = value
    try:
        from app import main
    finally:
        for key, old in previous.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
    return main.templates.env


def template_env(strict: bool = False):
    base = _load_templates()
    if not strict:
        return base
    from jinja2 import Environment, StrictUndefined

    env = Environment(
        loader=base.loader,
        autoescape=base.autoescape,
        undefined=StrictUndefined,
    )
    env.globals.update(base.globals)
    return env


def public_page_specs() -> list[tuple[str, str, str, dict]]:
    """Return (label, content page, template, context) for every page state."""
    page = {"state": "form", "error": "", "count": None, "panel": None}
    specs = [("page: form", "home", "index.html", page)]
    for error in ("bad", "offline", "link", "expired"):
        specs.append(
            ("page: error %s" % error, "home", "index.html", {**page, "error": error})
        )
    for state in (
        "confirmed",
        "already",
        "check",
        "waiting",
        "unsent",
        "unreachable",
    ):
        specs.append(
            ("page: %s" % state, "home", "index.html", {**page, "state": state})
        )

    panel = {
        "character": "Sample Character",
        "action": "Sample Character opens a door.",
        "image": "/static/panel.png",
        "image_alt": "A doorway",
        "caption": "First look",
        "source": {
            "repo": "KingVacua/VacuaInterval-Canon",
            "file": "characters/CHR-001.md",
            "commit": "a" * 40,
        },
    }
    specs.append(("page: canon panel", "home", "index.html", {**page, "panel": panel}))

    for template_name, label, page_name in (
        ("universe.html", "page: universe", "universe"),
        ("novel.html", "page: novel", "novel"),
        ("game.html", "page: game", "game"),
        ("services.html", "page: services", "services"),
        ("services_sample.html", "page: services sample", "services_sample"),
        ("privacy.html", "page: privacy", "privacy"),
        ("contact.html", "page: contact", "contact"),
        ("404.html", "page: 404", "not_found"),
    ):
        specs.append((label, page_name, template_name, {}))

    specs.append(
        (
            "signup link: check email",
            "signup_link",
            "signup_link.html",
            {"token": "Sample_leave-token0123456789ABCDEFGHIJ"},
        )
    )
    specs.append(
        ("leave result: removed", "leave_result", "leave_result.html", {"removed": True})
    )
    specs.append(
        ("leave result: invalid", "leave_result", "leave_result.html", {"removed": False})
    )
    return specs


def render_public_pages(
    content: dict | None = None, strict: bool = False
) -> list[tuple[str, str]]:
    """Render every public template state with the app's own Jinja templates."""
    env = template_env(strict=strict)
    pages: list[tuple[str, str]] = []
    for label, _page_name, template_name, context in public_page_specs():
        render_context = dict(context)
        if content is not None:
            render_context["content"] = content
        html = env.get_template(template_name).render(**render_context)
        pages.append((label, html))
    return pages


def response_text_states(content: dict | None = None) -> list[tuple[str, str]]:
    """Plain form and security text responses, checked like page text."""
    if content is None:
        from app.content import CONTENT as content
    services = content.get("services", {}) if isinstance(content, dict) else {}
    states: list[tuple[str, str]] = []
    sent = services.get("sent")
    if isinstance(sent, str):
        states.append(("services response: sent", sent))
    errors = services.get("errors", {})
    if isinstance(errors, dict):
        for key, line in errors.items():
            if isinstance(line, str):
                states.append(("services response: %s" % key, line))
    responses = content.get("responses", {}) if isinstance(content, dict) else {}
    if isinstance(responses, dict):
        line = responses.get("too_long")
        if isinstance(line, str):
            states.append(("signup response: too_long", line))
    security = content.get("security", {}) if isinstance(content, dict) else {}
    contact = content.get("contact", {}) if isinstance(content, dict) else {}
    if isinstance(security, dict) and isinstance(security.get("contact"), str):
        line = security["contact"]
        address = contact.get("address") if isinstance(contact, dict) else ""
        if isinstance(address, str):
            line = line.replace("{address}", address)
        states.append(("security contact", line))
    return states


def main(
    pages: list[tuple[str, str]] | None = None,
    out: Callable[[str], None] = print,
) -> int:
    if pages is None:
        checked = render_public_pages() + response_text_states()
    else:
        checked = pages
    findings = scan(checked)
    if findings:
        for finding in findings:
            out("FAIL: " + finding)
        return 1
    out("PASS: %d public pages checked, no banned words." % len(checked))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
