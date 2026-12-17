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
from html.parser import HTMLParser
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
    "Stocks-Financial",
    "apollyon-core",
    "vacua-bridge",
    "pre-push-audit",
    "VacuaInterval-Canon",
    "VacuaInterval-GraphicNovel",
    "VacuaInterval-RiftWardens",
    "vacua-site",
    "vacua-inbox",
    "vacua-prompt-library",
    "db-hygiene-audit",
    "my-device",
    "Helios",
    "Orca",
    "StepOne",
    ".yml",
    ".yaml",
    ".github/",
    "workflows/",
    "reports/",
    "scripts/",
    "app/",
    "config/",
    "docs/",
    "tests/",
    "hooks/",
    "customers/",
    "status/",
    "plans/",
    "contract/",
    "/tmp/",
    ".sh",
    ".json",
    ".log",
    ".db",
    ".sqlite",
    ".env",
    "token",
    "key=",
    "api key",
    "api_key",
    "secret key",
    "private key",
    "ssh key",
    "VACUA_",
    "RESEND_API_KEY",
    "Decision",
    "Reason",
    "First read",
    "PR #",
    "merge",
    "Accepted",
    "TODO",
    "owner",
    "internal",
    "private",
    "do not publish",
    "note to owner",
)

BANNED_PATTERNS = (
    (
        "token",
        re.compile(
            r"\b(?:ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,}|"
            r"re_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{10,}|"
            r"Bearer\s+[A-Za-z0-9._-]{10,})\b"
        ),
    ),
    ("key", re.compile(r"-----BEGIN [A-Z ]+-----")),
)

SAMPLE_REPORT_BANNED_WORDS = ("key", "note")
SAMPLE_REPORT_BANNED_PATTERNS = (
    ("note to owner", re.compile(r"\bFixed\b")),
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
    raw = _without_allowed_leave_href(html)
    text = raw.lower()
    found = []
    for word in BANNED_WORDS:
        if word == "CI":
            if CI_WORD.search(text):
                found.append(word)
        elif word.lower() in text:
            found.append(word)
    for label, pattern in BANNED_PATTERNS:
        if pattern.search(raw):
            found.append(label)
    return found


def find_sample_report_leaks(html: str) -> list[str]:
    """Return extra words banned only on the public sample report page."""
    raw = _without_allowed_leave_href(html)
    text = raw.lower()
    found = []
    for word in SAMPLE_REPORT_BANNED_WORDS:
        if word.lower() in text:
            found.append(word)
    for label, pattern in SAMPLE_REPORT_BANNED_PATTERNS:
        if pattern.search(raw):
            found.append(label)
    return found


DIRECTION_RE = re.compile(r"\b(below|above)\b", re.I)
DIRECTION_TARGETS = (
    (re.compile(r"\bforms?\b", re.I), frozenset({"form"})),
    (re.compile(r"\blinks?\b", re.I), frozenset({"a"})),
    (re.compile(r"\bbuttons?\b", re.I), frozenset({"button"})),
    (re.compile(r"\b(?:lists?|bullets?)\b", re.I), frozenset({"ul", "ol"})),
    (re.compile(r"\b(?:images?|pictures?|photos?)\b", re.I), frozenset({"img"})),
    (re.compile(r"\btables?\b", re.I), frozenset({"table"})),
    (
        re.compile(r"\b(?:fields?|inputs?|boxes?)\b", re.I),
        frozenset({"input", "select", "textarea"}),
    ),
    (re.compile(r"\bsections?\b", re.I), frozenset({"section"})),
    (
        re.compile(r"\bheadings?\b", re.I),
        frozenset({"h1", "h2", "h3", "h4", "h5", "h6"}),
    ),
)
DIRECTION_FALLBACK = frozenset(
    {"form", "a", "button", "ul", "ol", "img", "input", "select", "textarea", "table"}
)
VOID_HTML_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
SKIP_HTML_TAGS = {"head", "script", "style", "template"}
BLOCK_HTML_TAGS = {
    "a", "article", "blockquote", "button", "div", "figcaption", "figure",
    "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "label",
    "li", "main", "nav", "p", "section", "td", "th",
}


class _DirectionParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.order = 0
        self.elements: list[tuple[int, str]] = []
        self.blocks: list[dict] = []
        self.stack: list[tuple[str, int | None]] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        self.order += 1
        self.elements.append((self.order, tag))
        block_index = None
        if tag in BLOCK_HTML_TAGS:
            block_index = len(self.blocks)
            self.blocks.append({"order": None, "text": []})
        if tag in VOID_HTML_TAGS:
            return
        self.stack.append((tag, block_index))
        if tag in SKIP_HTML_TAGS:
            self.skip_depth += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in VOID_HTML_TAGS:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                for open_tag, _index in self.stack[index:]:
                    if open_tag in SKIP_HTML_TAGS:
                        self.skip_depth -= 1
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.skip_depth or not data.strip():
            return
        block_index = None
        for _tag, index in reversed(self.stack):
            if index is not None:
                block_index = index
                break
        if block_index is None:
            block_index = len(self.blocks)
            self.blocks.append({"order": None, "text": []})
        self.order += 1
        block = self.blocks[block_index]
        if block["order"] is None:
            block["order"] = self.order
        block["text"].append(data)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                for open_tag, _index in self.stack[index:]:
                    if open_tag in SKIP_HTML_TAGS:
                        self.skip_depth -= 1
                del self.stack[index:]
                break


def find_direction_problems(html: str) -> list[str]:
    """Return one line for each below/above word with no matching element."""
    parser = _DirectionParser()
    parser.feed(html)
    problems: list[str] = []
    for block in parser.blocks:
        if block["order"] is None:
            continue
        text = "".join(block["text"])
        if not DIRECTION_RE.search(text):
            continue
        targets: set[str] = set()
        for pattern, tags in DIRECTION_TARGETS:
            if pattern.search(text):
                targets.update(tags)
        if not targets:
            targets = set(DIRECTION_FALLBACK)
        for match in DIRECTION_RE.finditer(text):
            direction = match.group(1).lower()
            matched = False
            for order, tag in parser.elements:
                if tag not in targets:
                    continue
                if direction == "below" and order > block["order"]:
                    matched = True
                    break
                if direction == "above" and order < block["order"]:
                    matched = True
                    break
            if not matched:
                found = "line says '%s' but no matching %s element is %s" % (
                    direction,
                    "/".join(sorted(targets)),
                    direction,
                )
                if found not in problems:
                    problems.append(found)
    return problems


def direction_findings(pages: list[tuple[str, str]]) -> list[str]:
    findings = []
    for page_name, html in pages:
        for problem in find_direction_problems(html):
            findings.append("%s: %s" % (page_name, problem))
    return findings


def scan(pages: list[tuple[str, str]]) -> list[str]:
    """Check named pages for banned words and lost below/above pointers."""
    findings = []
    for page_name, html in pages:
        for word in find_banned_words(html):
            findings.append("%s: %s" % (page_name, word))
        if "sample report" in page_name.lower():
            for word in find_sample_report_leaks(html):
                findings.append("%s: %s" % (page_name, word))
    findings.extend(direction_findings(pages))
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
        ("workforce.html", "page: workforce", "workforce"),
        ("services.html", "page: services", "services"),
        ("services_sample.html", "page: services sample", "services_sample"),
        ("sample_report.html", "page: sample report", "sample_report"),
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
        for key in (
            "too_many",
            "too_big",
            "bad_form",
            "owner_wait",
            "health_ok",
            "health_down",
        ):
            line = responses.get(key)
            if isinstance(line, str):
                states.append(("response: %s" % key, line))
    security = content.get("security", {}) if isinstance(content, dict) else {}
    contact = content.get("contact", {}) if isinstance(content, dict) else {}
    if isinstance(security, dict) and isinstance(security.get("contact"), str):
        line = security["contact"]
        address = contact.get("address") if isinstance(contact, dict) else ""
        if isinstance(address, str):
            line = line.replace("{address}", address)
        states.append(("security contact", line))
    email = content.get("email", {}) if isinstance(content, dict) else {}
    if isinstance(email, dict):
        for key in ("subject", "text"):
            if isinstance(email.get(key), str):
                states.append(("email: %s" % key, email[key]))
        for group in ("request_owner", "request_visitor"):
            block = email.get(group)
            if not isinstance(block, dict):
                continue
            for key in ("subject", "text", "html"):
                if isinstance(block.get(key), str):
                    states.append(("email: %s %s" % (group, key), block[key]))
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
