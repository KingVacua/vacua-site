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


def render_public_pages() -> list[tuple[str, str]]:
    """Render every public template state with the app's own Jinja templates."""
    env = _load_templates()
    pages: list[tuple[str, str]] = []

    def add(page_name: str, template_name: str, context: dict) -> None:
        html = env.get_template(template_name).render(**context)
        pages.append((page_name, html))

    page = {"state": "form", "error": "", "count": None, "panel": None}
    add("page: form", "index.html", page)
    for error in ("bad", "offline", "link", "expired"):
        add("page: error %s" % error, "index.html", {**page, "error": error})
    for state in (
        "confirmed",
        "already",
        "check",
        "waiting",
        "unsent",
        "unreachable",
    ):
        add("page: %s" % state, "index.html", {**page, "state": state})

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
    add("page: canon panel", "index.html", {**page, "panel": panel})

    for template_name, label in (
        ("universe.html", "page: universe"),
        ("novel.html", "page: novel"),
        ("game.html", "page: game"),
        ("privacy.html", "page: privacy"),
        ("contact.html", "page: contact"),
        ("404.html", "page: 404"),
    ):
        add(label, template_name, {})

    add(
        "signup link: check email",
        "signup_link.html",
        {"token": "Sample_leave-token0123456789ABCDEFGHIJ"},
    )
    add("leave result: removed", "leave_result.html", {"removed": True})
    add("leave result: invalid", "leave_result.html", {"removed": False})
    return pages


def main(
    pages: list[tuple[str, str]] | None = None,
    out: Callable[[str], None] = print,
) -> int:
    checked = render_public_pages() if pages is None else pages
    findings = scan(checked)
    if findings:
        for finding in findings:
            out("FAIL: " + finding)
        return 1
    out("PASS: %d public pages checked, no banned words." % len(checked))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
