#!/usr/bin/env python3
"""Check that public pages show no internal words.

Render every public template state through the app's own Jinja environment,
then fail when the HTML contains an internal word. A normal removal link in an
href is allowed because a visitor needs it; the raw path as visible text is not
allowed.
"""
from __future__ import annotations

import html as html_lib
import json
import logging
import os
import re
import sys
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)
import guard_files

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
    "DATABASE_URL",
    "SECRET_KEY",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "ACCESS_TOKEN",
    "admin",
    "branch",
    "FIXME",
    "TBD",
    ".html",
    ".toml",
    ".ini",
    ".cfg",
    ".lock",
    "secret=",
    "password=",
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
    "Buffy",
    "Freebuff",
    "Apollyon",
    "staff",
    "employee",
    "ticket",
    "acme/widgets",
    "example-owner",
    "XXX",
    "example.com",
    "localhost",
    "127.0.0.1",
    "RESEND_",
    "Traceback",
    "sqlite",
    "render.com",
    "Rule:",
    "Added:",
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
    (
        "api",
        re.compile(
            r"(?i)(?<![a-z0-9])api(?![a-z0-9])|/api(?:/|$)|"
            r"\bopenapi\b|\bswagger\b|\bredoc\b|/docs(?:/|$)"
        ),
    ),
    (
        "issue link",
        re.compile(
            r"(?i)(?<![a-z0-9])issues?/\d+|(?<![a-z0-9])pull/\d+|"
            r"github\.com/[^/\s]+/[^/\s]+/(?:issues|pull)/\d+"
        ),
    ),
    (
        "branch",
        re.compile(
            r"(?i)\b(?:refs/heads|refs/tags|origin)/[A-Za-z0-9._/-]+|"
            r"\b(?:feat|fix|chore|audit|release|hotfix|feature)/"
            r"[A-Za-z0-9._-]+"
        ),
    ),
    (
        "repo URL",
        re.compile(
            r"(?i)git@[\w.-]+:\S+|"
            r"https?://(?:www\.)?(?:github|gitlab|bitbucket|codeberg)\.[\w.-]+/\S+"
        ),
    ),
    (
        "commit id",
        re.compile(
            r"(?i)(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])|"
            r"/(?:commit|commits|tree|blob)/[0-9a-f]{7,40}\b"
        ),
    ),
    (
        "internal id",
        re.compile(
            r"(?i:\b(?:chr|req|pr|issue|task|ticket|job|run|audit|int|id)[-_# ]?\d{1,10}\b)|"
            r"\b(?!UTF-(?:8|16|32)\b)[A-Z]{2,8}-\d{1,10}\b"
        ),
    ),
    (
        "file path",
        re.compile(
            r"(?<![A-Za-z0-9])(?:[A-Za-z]:\\|"
            r"~?/(?:home|root|workspace|Users|tmp|var|etc|opt|usr|srv)/)\S+|"
            r"(?:^|[\s\"'(])\.\./"
        ),
    ),
    (
        "environment variable",
        re.compile(
            r"\b(?:VACUA|RESEND|DATABASE|GITHUB|GH|RENDER|AWS|SMTP|STRIPE|"
            r"SENDGRID|MAILGUN|OPENAI|ANTHROPIC|HEROKU)_[A-Z0-9_]+\b"
        ),
    ),
    (
        "token-shaped",
        re.compile(
            r"(?<![A-Za-z0-9+/_-])(?:[A-Fa-f0-9]{32,}|"
            r"[A-Za-z0-9+/_-]{32,}={0,2})(?![A-Za-z0-9+/_-])"
        ),
    ),
    (
        "issue number",
        re.compile(r"(?<![A-Za-z0-9&])#\d{1,7}\b"),
    ),
)

SAMPLE_REPORT_BANNED_WORDS = ("key", "note")
SAMPLE_REPORT_BANNED_PATTERNS = (
    ("note to owner", re.compile(r"\bFixed\b")),
    (
        "date",
        re.compile(r"\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b"),
    ),
)

ALLOWED_LEAVE_HREF = re.compile(r'href=(["\'])/leave\?token=[A-Za-z0-9_-]+\1')
# Any hidden form token the page fills in at random (form_started, form_nonce,
# and any future form_* token). Its value is not page copy, so it is blanked
# before the banned-pattern scan.
FORM_TOKEN_INPUT = re.compile(
    r'<input\b(?=[^>]*\btype\s*=\s*["\']hidden["\'])'
    r'(?=[^>]*\bname\s*=\s*["\']form_[A-Za-z_]+["\'])[^>]*>',
    re.I,
)
FORM_INPUT_VALUE = re.compile(r'(\bvalue\s*=\s*)(["\'])[^"\']*\2', re.I)
CI_WORD = re.compile(r"(?<![a-z0-9])ci(?![a-z0-9])")
ALLOW_PATH = SCRIPTS_DIR / "public_words_allow.json"
PAGE_ROUTE_BY_LABEL = {
    "form": "/",
    "confirmed": "/",
    "already": "/",
    "check": "/",
    "waiting": "/",
    "unsent": "/",
    "unreachable": "/",
    "canon panel": "/",
    "canon panel (real)": "/",
    "universe": "/universe",
    "novel": "/novel",
    "game": "/game",
    "game loader": "/game/play/",
    "services": "/services",
    "services sample": "/services/sample",
    "sample report": "/sample-report",
    "what you get": "/sample-work",
    "faq": "/faq",
    "limits": "/limits",
    "privacy": "/privacy",
    "contact": "/contact",
    "fix index": "/fix",
    "404": "/no-such-page",
}
try:
    from app import fix_pages as _fix_pages

    PAGE_ROUTE_BY_LABEL.update(
        ("fix " + _item["slug"], "/fix/" + _item["slug"])
        for _item in _fix_pages.PAGES
    )
except Exception:
    pass

CHECK_ENV = {
    "DATABASE_URL": "sqlite:///:memory:",
    "VACUA_SECRET_KEY": "public-words-check-key",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
}


JSONLD_RE = re.compile(
    r'<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>'
    r'(.*?)</script>',
    re.I | re.S,
)
TAG_RE = re.compile(r"<[^>]*>", re.S)


def _without_allowed_leave_href(html: str) -> str:
    return ALLOWED_LEAVE_HREF.sub('href="/leave"', html)


LD_JSON_LINK_RE = re.compile(
    r'<link\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>',
    re.I,
)


def _without_ld_json_link(html: str) -> str:
    return LD_JSON_LINK_RE.sub("", html)


def _without_hidden_form_token(html: str) -> str:
    return FORM_TOKEN_INPUT.sub(
        lambda match: FORM_INPUT_VALUE.sub(r"\1\2\2", match.group(0)),
        html,
    )


def _jsonld_texts(raw: str) -> list[str]:
    found: list[str] = []
    for match in JSONLD_RE.finditer(raw):
        body = html_lib.unescape(match.group(1)).strip()
        try:
            parsed = json.loads(body)
        except (TypeError, ValueError):
            continue

        def collect(value) -> None:
            if isinstance(value, str):
                found.append(value)
            elif isinstance(value, dict):
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(parsed)
    return found


def _strip_markup(raw: str) -> str:
    def replace(match: re.Match) -> str:
        tag = match.group(0)
        if tag.startswith("<!--"):
            return ""
        name_match = re.match(r"</?\s*([A-Za-z0-9-]+)", tag)
        name = name_match.group(1).lower() if name_match else ""
        if name in BLOCK_HTML_TAGS or name in {
            "br", "hr", "meta", "title", "head", "body", "html",
        }:
            return " "
        return ""

    return TAG_RE.sub(replace, raw)


import re as _re


def _strip_csp_nonce(text: str) -> str:
    return _re.sub(r'nonce="[^"]*"', "", text)


def _scan_variants(raw: str) -> list[str]:
    raw = _strip_csp_nonce(raw)
    unescaped = html_lib.unescape(raw)
    variants = [raw, unescaped, _strip_markup(unescaped)]
    variants.extend(_jsonld_texts(raw))
    return variants


def _contains_word(word: str, variants: list[str]) -> bool:
    lower = word.lower()
    for variant in variants:
        if word == "CI":
            if CI_WORD.search(variant.lower()):
                return True
        elif lower in variant.lower():
            return True
    return False


def public_route(label) -> str:
    """Return the route an allow entry must name for one checked item."""
    text = str(label)
    if text.startswith("http: "):
        target = text[6:]
        for suffix in (" body", " headers"):
            if target.endswith(suffix):
                target = target[: -len(suffix)]
                break
        return target.split("?", 1)[0] or "/"
    if text.startswith("page: "):
        name = text[6:]
        if name.startswith("error "):
            return "/"
        return PAGE_ROUTE_BY_LABEL.get(name, "/")
    if text.startswith("signup link:"):
        return "/"
    if text.startswith("leave result:"):
        return "/leave"
    if text.startswith("services response:"):
        return "/services/request"
    if text.startswith("response:"):
        key = text.split(":", 1)[1].strip()
        if key.startswith("health_"):
            return "/healthz"
        return "/join"
    if text.startswith("security contact"):
        return "/.well-known/security.txt"
    if text.startswith("asset: "):
        return text[7:]
    return text


def load_allow_entries(path: Path | None = None) -> tuple[list, list[str]]:
    """Load the allow-list file and return (entries, plain load errors)."""
    target = Path(path) if path is not None else ALLOW_PATH
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as error:
        return [], ["allow-list %s could not be read (%s)" % (target.name, type(error).__name__)]
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return [], ["allow-list %s is not valid JSON" % target.name]
    if not isinstance(data, list):
        return [], ["allow-list %s must be a JSON list" % target.name]
    return data, []


def validate_allow_entries(entries) -> list[str]:
    """Return one plain line for each allow entry with a bad shape."""
    if not isinstance(entries, list):
        return ["allow-list must be a JSON list"]
    findings: list[str] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            findings.append("allow-list entry %d is not an object" % index)
            continue
        word = entry.get("word")
        route = entry.get("route")
        reason = entry.get("reason")
        if not isinstance(word, str) or not word.strip():
            findings.append("allow-list entry %d has no word" % index)
        if not isinstance(route, str) or not route.strip():
            findings.append("allow-list entry %d has no route" % index)
        if not isinstance(reason, str) or not reason.strip():
            findings.append("allow-list entry %d has no reason" % index)
        elif "\n" in reason or "\r" in reason:
            findings.append("allow-list entry %d reason must be one line" % index)
    return findings


def _valid_allow_entry(entry) -> bool:
    if not isinstance(entry, dict):
        return False
    word = entry.get("word")
    route = entry.get("route")
    reason = entry.get("reason")
    if not isinstance(word, str) or not word.strip():
        return False
    if not isinstance(route, str) or not route.strip():
        return False
    if not isinstance(reason, str) or not reason.strip():
        return False
    return "\n" not in reason and "\r" not in reason


def _allow_matches(word, label, allow_entries, used_allow=None) -> bool:
    route = public_route(label)
    for index, entry in enumerate(allow_entries or []):
        if not _valid_allow_entry(entry):
            continue
        if entry["word"] != word:
            continue
        allowed_route = entry["route"].strip()
        if allowed_route not in (route, str(label)):
            continue
        if used_allow is not None:
            used_allow.add(index)
        return True
    return False


def active_allow_entries(path: Path | None = None) -> list[dict]:
    """Return only well-formed allow entries from the allow-list file."""
    entries, errors = load_allow_entries(path)
    if errors or not isinstance(entries, list):
        return []
    return [entry for entry in entries if _valid_allow_entry(entry)]


def find_banned_words(
    html: str,
    allow_entries=None,
    label: str | None = None,
    used_allow=None,
) -> list[str]:
    """Return each banned word found in the page HTML, in list order."""
    raw = _without_ld_json_link(_without_hidden_form_token(_without_allowed_leave_href(html)))
    variants = _scan_variants(raw)
    found = []
    for word in BANNED_WORDS:
        if _contains_word(word, variants):
            found.append(word)
    for label_name, pattern in BANNED_PATTERNS:
        if label_name == "token-shaped":
            pattern_variants = [variants[0], variants[1]] + variants[3:]
        else:
            pattern_variants = variants
        if any(pattern.search(variant) for variant in pattern_variants):
            found.append(label_name)
    if allow_entries and label is not None:
        found = [
            word
            for word in found
            if not _allow_matches(word, label, allow_entries, used_allow)
        ]
    return found


def find_sample_report_leaks(html: str) -> list[str]:
    """Return extra words banned only on the public sample report page."""
    raw = _without_ld_json_link(_without_hidden_form_token(_without_allowed_leave_href(html)))
    variants = _scan_variants(raw)
    found = []
    for word in SAMPLE_REPORT_BANNED_WORDS:
        if _contains_word(word, variants):
            found.append(word)
    for label, pattern in SAMPLE_REPORT_BANNED_PATTERNS:
        if any(pattern.search(variant) for variant in variants):
            found.append(label)
    return found


def _header_text(headers) -> str:
    if headers is None:
        return ""
    if hasattr(headers, "multi_items"):
        items = list(headers.multi_items())
    elif hasattr(headers, "items"):
        items = list(headers.items())
    else:
        items = list(headers)
    lines = []
    for name, value in items:
        # Header names are standard protocol identifiers, not page copy.
        # Scanning them only creates false positives such as the long
        # Content-Security-Policy-Report-Only name.
        if str(name).lower() == "content-security-policy":
            continue
        lines.append(str(value))
    return "\n".join(lines)


def find_header_leaks(headers) -> list[str]:
    """Return banned words in HTTP response header names or values."""
    return find_banned_words(_header_text(headers))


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


def scan(
    pages: list[tuple[str, str]],
    allow_entries=None,
    used_allow=None,
) -> list[str]:
    """Check named pages for banned words and lost below/above pointers."""
    findings = []
    for page_name, html in pages:
        if not isinstance(html, str) or not html.strip():
            findings.append("%s: page is empty or unreadable" % page_name)
            continue
        for word in find_banned_words(html, allow_entries, page_name, used_allow):
            findings.append("%s: %s" % (page_name, word))
        label = re.sub(r"[-_]+", " ", page_name.lower())
        if "sample report" in label:
            for word in find_sample_report_leaks(html):
                if _allow_matches(word, page_name, allow_entries, used_allow):
                    continue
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
    env = main.templates.env
    # Offline renders (word checks, launch checks, tests) have no request, but
    # templates now read request.state.csp_nonce for the enforced CSP. Provide a
    # stand-in so those renders do not fail; a real request shadows this global.
    class _OfflineRequestState:
        csp_nonce = "offline-csp-nonce"

    class _OfflineRequest:
        state = _OfflineRequestState()

    env.globals.setdefault("request", _OfflineRequest())
    return env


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
    env.filters.update(base.filters)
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
    try:
        from app import canon as canon_module

        if Path(canon_module.PANEL).is_file():
            real_panel = canon_module.panel()
            if real_panel is not None:
                specs.append(
                    (
                        "page: canon panel (real)",
                        "home",
                        "index.html",
                        {**page, "panel": real_panel},
                    )
                )
    except Exception:
        pass

    try:
        from app import productions as _productions_module

        _production_entries = _productions_module.list_entries()
    except Exception:
        _production_entries = []
    specs.append(
        (
            "page: productions",
            "productions",
            "productions.html",
            {"productions": _production_entries},
        )
    )
    specs.append(
        (
            "page: productions submit",
            "productions_submit",
            "productions_submit.html",
            {"productions": _production_entries},
        )
    )

    for template_name, label, page_name in (
        ("universe.html", "page: universe", "universe"),
        ("novel.html", "page: novel", "novel"),
        ("game.html", "page: game", "game"),
        ("game_loader.html", "page: game loader", "game_loader"),
        ("services.html", "page: services", "services"),
        ("services_sample.html", "page: services sample", "services_sample"),
        ("sample_report.html", "page: sample report", "sample_report"),
        ("sample_work.html", "page: what you get", "sample_work"),
        ("faq.html", "page: faq", "faq"),
        ("limits.html", "page: limits", "limits"),
        ("privacy.html", "page: privacy", "privacy"),
        ("contact.html", "page: contact", "contact"),
        ("fix_index.html", "page: fix index", "fix"),
        ("404.html", "page: 404", "not_found"),
    ):
        specs.append((label, page_name, template_name, {}))
    try:
        from app import fix_pages as _fix_pages

        for _record in _fix_pages.PAGES:
            specs.append(
                (
                    "page: fix " + _record["slug"],
                    "fix",
                    "fix_page.html",
                    {"fix_page": _fix_pages.page(_record["slug"])},
                )
            )
    except Exception:
        pass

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
    content: dict | None = None,
    strict: bool = False,
    errors: list[str] | None = None,
) -> list[tuple[str, str]]:
    """Render every public template state with the app's own Jinja templates."""
    env = template_env(strict=strict)
    pages: list[tuple[str, str]] = []
    for label, _page_name, template_name, context in public_page_specs():
        render_context = dict(context)
        if content is not None:
            render_context["content"] = content
        try:
            html = env.get_template(template_name).render(**render_context)
        except Exception as error:  # noqa: BLE001 - report instead of skipping
            if errors is None:
                raise
            errors.append(
                "page %s: could not read template %s (%s)"
                % (label, template_name, type(error).__name__)
            )
            continue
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


@contextmanager
def check_environment():
    """Use a temporary SQLite file and fake settings for HTTP header checks."""
    with tempfile.TemporaryDirectory(prefix="vacua-words-check-") as folder:
        overrides = dict(CHECK_ENV)
        overrides["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "words.db")
        overrides["VACUA_EMAIL_LOG"] = os.path.join(folder, "mail.log")
        overrides["VACUA_EMAIL_PROVIDER"] = "log"
        overrides["VACUA_OWNER_TOKEN"] = ""
        overrides["VACUA_INTAKE_TOKEN"] = ""
        overrides["VACUA_BASE_URL"] = ""
        overrides["VACUA_TRUSTED_PROXY"] = "no"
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


def _response_states(label: str, response) -> list[tuple[str, str]]:
    states = [
        ("%s body" % label, response.text or ""),
        ("%s headers" % label, _header_text(response.headers)),
    ]
    return states


def http_response_states() -> list[tuple[str, str]]:
    """Fetch real public responses and scan both bodies and headers."""
    states: list[tuple[str, str]] = []
    with check_environment():
        from fastapi.testclient import TestClient
        from app import main as app_main
        from app import store, tokens

        with TestClient(app_main.app) as client:

            def add(label: str, response) -> None:
                states.extend(_response_states(label, response))

            add("http: /", client.get("/"))
            for error in ("bad", "offline", "link", "expired"):
                add(
                    "http: /?error=%s" % error,
                    client.get("/?error=" + error),
                )
            for query in (
                "confirmed=1",
                "already=1",
                "joined=1&mail=sent",
                "joined=1&mail=pending",
                "joined=1&mail=off",
                "joined=1&mail=failed",
            ):
                add("http: /?%s" % query, client.get("/?" + query))
            for path in app_main.PUBLIC_PAGES:
                if path != "/":
                    add("http: %s" % path, client.get(path))
            try:
                from app import ci_fixes as _ci_fixes

                for key, _label in getattr(_ci_fixes, "FAMILIES", ()):
                    first = _ci_fixes.family_page(key, "1")
                    for number in range(1, getattr(first, "get", lambda x, y: 1)("pages", 1) + 1):
                        url = "/fixes?family=" + key
                        if number > 1:
                            url += "&page=%d" % number
                        add("http: %s" % url, client.get(url))
            except Exception:  # noqa: BLE001
                pass
            add("http: /game/play/", client.get("/game/play/"))
            add("http: /healthz", client.get("/healthz"))
            add("http: /no-such-page", client.get("/no-such-page"))
            add("http: /terms", client.get("/terms"))
            add("http: /confirm?token=bad", client.get("/confirm?token=bad"))
            add("http: /leave", client.get("/leave"))
            add("http: /leave?token=bad", client.get("/leave?token=bad"))
            for path in ("/robots.txt", "/sitemap.xml", "/.well-known/security.txt"):
                add("http: %s" % path, client.get(path))

            client.cookies.set("vacua_leave", "sampleLeaveToken0123456789")
            add(
                "http: /?joined=1&mail=sent signup link",
                client.get("/?joined=1&mail=sent"),
            )
            client.cookies.clear()

            store.ensure_table()
            leave_token = "publicWordsLeaveToken0123456789"
            if store.add("public-words-leave@example.org") == "ok":
                store.set_leave_token(
                    "public-words-leave@example.org",
                    tokens.fingerprint(leave_token),
                )
                add(
                    "http: /leave removed",
                    client.get("/leave?token=" + leave_token),
                )
            else:
                raise RuntimeError("could not seed the leave row")

            status_key = tokens.make_status_key()
            status, status_id = store.add_service_request_with_id(
                "Public Words Reader",
                "public-words-status@example.org",
                "https://example.org/example-org/sample-app",
                "",
                status_key_hash=tokens.fingerprint(status_key),
            )
            if status == "ok" and status_id is not None:
                store.set_service_request_audit_outcome(
                    status_id, "running", run_url="https://audit.example/runs/1"
                )
                add("http: /status/<key>", client.get("/status/" + status_key))
            else:
                raise RuntimeError("could not seed the status row")

            add("http: /status", client.get("/status"))
            add("http: /status/bad-key", client.get("/status/bad-key"))
            add(
                "http: join refusal",
                client.post(
                    "/join",
                    content=b"not a form",
                    headers={"content-type": "application/json"},
                    follow_redirects=False,
                ),
            )
            add(
                "http: request refusal",
                client.post(
                    "/services/request",
                    content=b"not a form",
                    headers={"content-type": "application/json"},
                    follow_redirects=False,
                ),
            )
    return states


def _is_argv_list(value) -> bool:
    return (
        isinstance(value, (list, tuple))
        and len(value) > 0
        and all(isinstance(item, str) for item in value)
    )


def main(
    pages: list[tuple[str, str]] | None = None,
    out: Callable[[str], None] = print,
    argv: list[str] | None = None,
    allow_path: Path | None = None,
) -> int:
    if argv is None and _is_argv_list(pages):
        argv = list(pages)
        pages = None
    if argv:
        out("Error: public_words_check takes no arguments")
        return 1
    try:
        file_findings: list[str] = []
        render_errors: list[str] = []
        assets: list[tuple[str, str]] = []
        rendered: list[tuple[str, str]] = []
        http_states: list[tuple[str, str]] = []
        if pages is None:
            try:
                for problem in guard_files.public_file_problems(ROOT):
                    file_findings.append("file %s" % problem)
                assets, asset_problems = guard_files.public_text_assets(ROOT)
                for problem in asset_problems:
                    file_findings.append("file %s" % problem)
            except Exception as error:  # noqa: BLE001
                file_findings.append(
                    "public files could not be checked (%s)"
                    % type(error).__name__
                )
                assets = []
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            try:
                from app import canon as canon_module
                from app import sample_report as sample_module

                try:
                    sample_module.validate()
                except Exception:  # noqa: BLE001
                    render_errors.append(
                        "page: sample report: sample report data is not valid"
                    )
                panel_path = Path(canon_module.PANEL)
                if panel_path.exists() or panel_path.is_symlink():
                    if canon_module.panel() is None:
                        render_errors.append(
                            "page: canon panel: canon data is not valid"
                        )
            except Exception as error:  # noqa: BLE001
                render_errors.append(
                    "page: canon panel: canon data could not be checked (%s)"
                    % type(error).__name__
                )
            try:
                rendered = render_public_pages(errors=render_errors)
            except Exception as error:  # noqa: BLE001
                rendered = []
                render_errors.append(
                    "public templates could not be loaded (%s)"
                    % type(error).__name__
                )
            try:
                http_states = http_response_states()
            except Exception as error:  # noqa: BLE001
                http_states = []
                render_errors.append(
                    "public responses could not be checked (%s)"
                    % type(error).__name__
                )
            checked = rendered + response_text_states() + http_states + assets
        else:
            checked = list(pages)

        allow_entries_for_scan = None
        allow_findings: list[str] = []
        allow_valid: list[tuple[int, dict]] = []
        used_allow: set[int] = set()
        if pages is None or allow_path is not None:
            entries, load_errors = load_allow_entries(allow_path)
            allow_findings.extend(load_errors)
            if not load_errors:
                allow_findings.extend(validate_allow_entries(entries))
            if isinstance(entries, list):
                allow_valid = [
                    (index, entry)
                    for index, entry in enumerate(entries)
                    if _valid_allow_entry(entry)
                ]
            allow_entries_for_scan = [entry for _index, entry in allow_valid]

        findings = scan(checked, allow_entries_for_scan, used_allow)
        if pages is None:
            findings = file_findings + render_errors + findings
        findings.extend(allow_findings)
        for position, (_original_index, entry) in enumerate(allow_valid):
            if position not in used_allow:
                findings.append(
                    "allow-list: entry '%s' on '%s' matched nothing"
                    % (entry["word"].strip(), entry["route"].strip())
                )
        if not checked:
            findings.append("no public pages were checked")
        findings = sorted(dict.fromkeys(findings))
    except Exception as error:  # noqa: BLE001 - report plainly instead of a traceback
        out(
            "FAIL: public words check could not run (%s)"
            % type(error).__name__
        )
        return 1
    if findings:
        for finding in findings:
            out("FAIL: " + finding)
        return 1
    out("PASS: %d public pages checked, no banned words." % len(checked))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=sys.argv[1:]))
