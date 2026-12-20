#!/usr/bin/env python3
"""Check that every public page state and form answer fits a phone screen.

Render every public page state and form answer through the app test client.
Check the viewport setting, fixed widths, nowrap text, scrollable overflow,
long unbroken words and elements that can overflow at 320px wide.

Usage:
    python scripts/check_phone_layout.py

It prints one plain line per finding and exits non-zero. When clean, it prints
one plain line with the number of pages and form answers checked.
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

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import guard_files
STYLE = ROOT / "app" / "static" / "style.css"

PHONE_WIDTH = 320
MAX_WORD_LENGTH = 40

CHECK_ENV = {
    "VACUA_SECRET_KEY": "phone-layout-check-key",
    "VACUA_EMAIL_SENDER": "check@example.com",
    "RESEND_API_KEY": "re_check",
    "VACUA_EMAIL_PROVIDER": "log",
    "VACUA_OWNER_TOKEN": "phone-owner-token-0123456789abcdef",
    "VACUA_INTAKE_URL": "",
    "VACUA_INTAKE_TOKEN": "",
    "VACUA_BASE_URL": "http://testserver",
    "VACUA_FORM_HOURLY_LIMIT": "1000",
    "VACUA_FORM_DAILY_LIMIT": "1000",
    "VACUA_MAIL_HOURLY_LIMIT": "1000",
    "VACUA_FORM_MIN_SECONDS": "2",
    "VACUA_TRUSTED_PROXY": "no",
}


class Page:
    def __init__(self, label: str, url: str, html: str):
        self.label = label
        self.url = url
        self.html = html


class FormAnswer:
    def __init__(
        self,
        label: str,
        body: str,
        status_code: int = 200,
        content_type: str = "text/plain",
    ):
        self.label = label
        self.body = body
        self.status_code = status_code
        self.content_type = content_type


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.viewport = ""
        self.text: list[str] = []
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.style_chunks: list[str] = []
        self._skip = 0
        self._in_style = 0
        self._style_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = {key.lower(): (value or "") for key, value in attrs}
        self.tags.append((tag, values))
        if tag == "meta" and values.get("name", "").lower() == "viewport":
            self.viewport = values.get("content", "")
        if tag == "style":
            self._in_style += 1
            self._style_parts = []
        if tag in ("head", "script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "style" and self._in_style:
            self._in_style -= 1
            self.style_chunks.append("".join(self._style_parts))
        if tag in ("head", "script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._in_style:
            self._style_parts.append(data)
            return
        if not self._skip and data.strip():
            self.text.append(" ".join(data.split()))


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _value_problems(prop: str, value: str) -> list[str]:
    problems: list[str] = []
    clean = value.replace("!important", "").strip().lower()
    if prop in ("width", "min-width"):
        for px in re.findall(r"(\d+(?:\.\d+)?)px", clean):
            if float(px) > PHONE_WIDTH:
                problems.append("%s %spx" % (prop, px))
        for amount, unit in re.findall(
            r"(\d+(?:\.\d+)?)(rem|em)\b", clean
        ):
            if float(amount) * 16 > PHONE_WIDTH:
                problems.append("%s %s%s" % (prop, amount, unit))
        for amount in re.findall(r"(\d+(?:\.\d+)?)vw\b", clean):
            if float(amount) >= 100:
                problems.append("%s %svw" % (prop, amount))
        for amount in re.findall(r"(\d+(?:\.\d+)?)%", clean):
            if float(amount) > 100:
                problems.append("%s %s%%" % (prop, amount))
    elif prop == "white-space" and clean in ("nowrap", "pre"):
        problems.append("white-space %s" % clean)
    elif prop == "overflow-x" and clean in ("auto", "scroll", "hidden"):
        problems.append("overflow-x %s" % clean)
    elif prop in ("font", "font-size"):
        for px in re.findall(r"(\d+(?:\.\d+)?)px", clean):
            if float(px) < 16:
                problems.append(
                    "small font-size %spx (below 16px)" % px
                )
        for amount, unit in re.findall(
            r"(\d+(?:\.\d+)?)(rem|em)\b", clean
        ):
            if float(amount) < 1:
                problems.append(
                    "small font-size %s%s (below 1%s)" % (amount, unit, unit)
                )
        if re.search(r"\bsmaller\b", clean):
            problems.append("small font-size smaller")
    return problems


DECL_RE = re.compile(
    r"(?<![\w-])(width|min-width|white-space|overflow-x)\s*:\s*"
    r"([^;{}]+?)\s*(?:;|(?=\}))",
    re.I,
)
FONT_RE = re.compile(
    r"(?<![\w-])(font-size|font)\s*:\s*([^;{}]+?)\s*(?:;|(?=\}))",
    re.I,
)


def _declaration_problems(css: str) -> list[str]:
    text = _strip_css_comments(css)
    problems: list[str] = []
    for pattern in (DECL_RE, FONT_RE):
        for match in pattern.finditer(text):
            problems.extend(
                _value_problems(match.group(1).lower(), match.group(2))
            )
    return problems


def check_css(css: str) -> list[str]:
    text = _strip_css_comments(css)
    if not text.strip():
        return ["stylesheet is empty"]
    problems = _declaration_problems(text)
    return list(dict.fromkeys(problems))


def _inline_style_problems(style: str) -> list[str]:
    problems: list[str] = []
    for part in style.split(";"):
        if ":" not in part:
            continue
        prop, value = part.split(":", 1)
        prop = prop.strip().lower()
        for problem in _value_problems(prop, value):
            problems.append("inline %s" % problem)
    return problems


def _word_problems(text: str) -> list[str]:
    problems: list[str] = []
    for chunk in text:
        for word in chunk.split():
            if len(word) > MAX_WORD_LENGTH:
                problems.append("long unbroken word: %s" % word[:20])
    return problems


def check_page(html: str, css: str) -> list[str]:
    parser = PageParser()
    parser.feed(html)
    clean_css = _strip_css_comments(css)
    problems: list[str] = []
    viewport_ok = bool(
        re.search(
            r"(?:^|[,;\s])width\s*=\s*device-width(?:\s*[,;]|$)",
            parser.viewport.strip(),
            re.I,
        )
    )
    if not viewport_ok:
        problems.append("viewport does not set width=device-width")
    if not re.search(r"overflow-wrap\s*:\s*anywhere", clean_css, re.I):
        problems.append("no overflow-wrap: anywhere rule")
    if not re.search(r"box-sizing\s*:\s*border-box", clean_css, re.I):
        problems.append("no box-sizing: border-box rule")
    problems.extend(check_css(css))
    for chunk in parser.style_chunks:
        problems.extend(_declaration_problems(chunk))
    problems.extend(_word_problems(parser.text))
    for tag, attrs in parser.tags:
        if tag in ("table", "pre"):
            problems.append("element can overflow: %s" % tag)
        style = attrs.get("style", "")
        if style.strip():
            problems.extend(_inline_style_problems(style))
    return list(dict.fromkeys(problems))


def check_answer(answer: FormAnswer) -> list[str]:
    body = answer.body or ""
    if not body.strip():
        return ["answer has no visible text"]
    return _word_problems([body])


# Render every public page state and form answer --------------------------

def _load_app():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import main as app_main
    from app import store, tokens

    return app_main, store, tokens


@contextmanager
def check_environment():
    """Use a temporary SQLite file and fake settings for the check."""
    with tempfile.TemporaryDirectory(prefix="vacua-phone-check-") as folder:
        overrides = dict(CHECK_ENV)
        overrides["DATABASE_URL"] = "sqlite:///" + os.path.join(folder, "phone.db")
        overrides["VACUA_EMAIL_LOG"] = os.path.join(folder, "mail.log")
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


def public_page_paths(app_main) -> list[str]:
    """Return the real GET route for every public page in route order."""
    paths: list[str] = []
    for path in app_main.PUBLIC_PAGES:
        get_routes = [
            route
            for route in app_main.app.routes
            if getattr(route, "path", "") == path
            and "GET" in (getattr(route, "methods", None) or set())
        ]
        if get_routes and path not in paths:
            paths.append(path)
    return paths


def _public_state_pages(client, app_main, store, tokens) -> list[Page]:
    client.cookies.clear()
    pages: list[Page] = []

    def add(label: str, url: str) -> None:
        answer = client.get(url, follow_redirects=False)
        pages.append(Page(label, url, answer.text))

    add("page: /", "/")
    for error in ("bad", "offline", "link", "expired"):
        add("page: /?error=%s" % error, "/?error=" + error)
    for query in (
        "?confirmed=1",
        "?already=1",
        "?joined=1",
        "?joined=1&mail=sent",
        "?joined=1&mail=pending",
        "?joined=1&mail=off",
        "?joined=1&mail=failed",
    ):
        add("page: /" + query, "/" + query)
    for path in public_page_paths(app_main):
        if path != "/":
            add("page: %s" % path, path)
    add("page: /no-such-page", "/no-such-page")

    client.cookies.set("vacua_leave", "sampleLeaveToken0123456789")
    add("signup link: check email", "/?joined=1&mail=sent")
    client.cookies.clear()

    add("leave result: invalid", "/leave")
    leave_token = "sampleLeaveToken0123456789"
    store.ensure_table()
    if store.add("phone-check@example.com") != "ok":
        raise RuntimeError("could not seed the leave row")
    if not store.set_leave_token(
        "phone-check@example.com", tokens.fingerprint(leave_token)
    ):
        raise RuntimeError("could not seed the leave token")
    add("leave result: removed", "/leave?token=" + leave_token)
    status_key = tokens.make_status_key()
    status, status_id = store.add_service_request_with_id(
        "Phone Reader",
        "phone-status@example.com",
        "https://example.org/example-org/sample-app",
        "",
        status_key_hash=tokens.fingerprint(status_key),
    )
    if status == "ok" and status_id is not None:
        add("page: /status/<key>", "/status/" + status_key)
    return pages


def _collect_form_answers(client, app_main) -> list[FormAnswer]:
    client.cookies.clear()
    answers: list[FormAnswer] = []

    def add(label: str, response) -> None:
        content_type = (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
        answers.append(
            FormAnswer(label, response.text, response.status_code, content_type)
        )

    # Waitlist plain-text refusal answers.
    add(
        "waitlist answer: bad_form",
        client.post(
            "/join",
            content=b'{"email":"x"}',
            headers={"content-type": "application/json"},
            follow_redirects=False,
        ),
    )
    add(
        "waitlist answer: too_big",
        client.post(
            "/join",
            content=("email=" + "a" * 4096).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ),
    )
    add(
        "waitlist answer: too_long",
        client.post(
            "/join",
            data={"email": "a" * 250 + "@example.com"},
            follow_redirects=False,
        ),
    )
    for _ in range(5):
        client.post(
            "/join",
            data={"email": "phone-too-many@example.com"},
            follow_redirects=False,
        )
    add(
        "waitlist answer: too_many",
        client.post(
            "/join",
            data={"email": "phone-too-many@example.com"},
            follow_redirects=False,
        ),
    )

    # Service request plain-text refusal and success answers.
    add(
        "services answer: bad_form",
        client.post(
            "/services/request",
            content=b'{"name":"Sam"}',
            headers={"content-type": "application/json"},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: too_big",
        client.post(
            "/services/request",
            content=("note=" + "a" * 2048).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=False,
        ),
    )
    valid_request = {
        "name": "Sam Reader",
        "email": "phone-request@example.com",
        "repository": "https://example.org/example-org/sample-app",
        "note": "Please check the build.",
    }
    add(
        "services answer: too_long",
        client.post(
            "/services/request",
            data={**valid_request, "name": "a" * 101},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: name",
        client.post(
            "/services/request",
            data={**valid_request, "name": "   "},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: email",
        client.post(
            "/services/request",
            data={**valid_request, "email": "not-an-email"},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: repository",
        client.post(
            "/services/request",
            data={**valid_request, "repository": "bad repo"},
            follow_redirects=False,
        ),
    )
    add(
        "services answer: sent",
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        ),
    )
    for _ in range(4):
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        )
    add(
        "services answer: too_many",
        client.post(
            "/services/request",
            data=valid_request,
            follow_redirects=False,
        ),
    )

    original_add = app_main.store.add_service_request_with_id

    def fail_request(*args, **kwargs):
        raise RuntimeError("check failure")

    try:
        app_main.store.add_service_request_with_id = fail_request
        add(
            "services answer: unavailable",
            client.post(
                "/services/request",
                data={
                    **valid_request,
                    "email": "phone-unavailable@example.com",
                },
                follow_redirects=False,
            ),
        )
    finally:
        app_main.store.add_service_request_with_id = original_add
    return answers


def render_site(client, app_main, store, tokens):
    """Return all rendered public page states and form answers."""
    pages = _public_state_pages(client, app_main, store, tokens)
    answers = _collect_form_answers(client, app_main)
    return pages, answers


def _report(pages, answers, css_text: str, out) -> int:
    findings: list[str] = []
    seen_problems: set[str] = set()
    for page in pages:
        for problem in check_page(page.html, css_text):
            if problem in seen_problems:
                continue
            seen_problems.add(problem)
            findings.append(
                "FAIL Phone layout: page=%s: %s" % (page.label, problem)
            )
    for answer in answers:
        for problem in check_answer(answer):
            if problem in seen_problems:
                continue
            seen_problems.add(problem)
            findings.append(
                "FAIL Phone layout: answer=%s: %s" % (answer.label, problem)
            )
    if not pages:
        findings.append("FAIL Phone layout: no pages were checked")
    findings = sorted(dict.fromkeys(findings))
    for finding in findings:
        out(finding)
    if findings:
        out(
            "FAIL Phone layout: %d pages and %d form answers checked, %d problem(s) found."
            % (len(pages), len(answers), len(findings))
        )
        return 1
    out(
        "PASS Phone layout: %d pages and %d form answers checked, no horizontal scroll at 320px."
        % (len(pages), len(answers))
    )
    return 0


def run(
    out=print,
    pages=None,
    answers=None,
    css=None,
    client=None,
    app_main=None,
    store=None,
    tokens=None,
) -> int:
    if pages is not None and answers is not None and css is not None:
        return _report(list(pages), list(answers), css, out)
    if css is None:
        for problem in guard_files.public_file_problems(ROOT):
            out("FAIL Phone layout: file=%s" % problem)
            return 1
    with check_environment():
        loaded_main, loaded_store, loaded_tokens = _load_app()
        app_obj = app_main or loaded_main
        store_obj = store or loaded_store
        tokens_obj = tokens or loaded_tokens
        active_client = client
        if pages is None or answers is None:
            if active_client is None:
                from fastapi.testclient import TestClient

                active_client = TestClient(app_obj.app)
        if pages is None:
            page_list, rendered_answers = render_site(
                active_client, app_obj, store_obj, tokens_obj
            )
        else:
            page_list = list(pages)
            rendered_answers = []
        if answers is None:
            if pages is None:
                answer_list = rendered_answers
            else:
                answer_list = _collect_form_answers(active_client, app_obj)
        else:
            answer_list = list(answers)
        if css is None:
            css_text, style_problem = guard_files.read_text_file(
                STYLE, ROOT, tree_root=STYLE.parent
            )
            if style_problem:
                out("FAIL Phone layout: file=%s" % style_problem)
                return 1
            css_text = css_text or ""
        else:
            css_text = css
        return _report(page_list, answer_list, css_text, out)


def main(argv: list[str] | None = None, out=print) -> int:
    if argv:
        out("Error: check_phone_layout takes no arguments")
        return 1
    try:
        return run(out=out)
    except Exception as error:
        out("FAIL Phone layout: could not render the pages: %s" % error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
